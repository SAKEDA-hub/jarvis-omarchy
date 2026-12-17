"""JarvisCore — unified async brain with fuzzy 'Джарвис' wake-word, active window & fast tool replies."""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from jarvis.config import Settings
from jarvis.core.llm import LLMClient, ToolCallRequest
from jarvis.core.memory import MemoryStore
from jarvis.core.plugin_loader import PluginRegistry
from jarvis.core.router import CommandRouter
from jarvis.core.safety import SafetyGate
from jarvis.logger import LatencyMetrics
from tools.base import ToolContext

log = logging.getLogger("jarvis.core")

TextChunkCallback = Callable[[str], Awaitable[None] | None]

# Common Russian Whisper phonetic transcriptions of "Джарвис"
_JARVIS_PHONETIC_VARIANTS = {
    "джарвис",
    "джарвіс",
    "джервис",
    "джарвес",
    "джарвиз",
    "жарвис",
    "шарвис",
    "шервис",
    "ярвис",
    "чарвис",
    "дарвис",
    "джэрвис",
    "jarvis",
    "jarviz",
    "gervis",
}

_WAKE_PREFIX_FILLERS = {"эй", "привет", "слушай", "окей", "ок", "алло", "хей", "hey", "ok", "hi"}

# Action tools whose crisp Russian message can be spoken immediately without a 2nd LLM round-trip
_DIRECT_REPLY_TOOLS = {
    "open_application",
    "open_path",
    "hyprland_control",
    "set_volume",
    "media_control",
    "browser_open_url",
    "browser_search",
    "browser_click",
    "browser_fill",
    "browser_media",
    "take_screenshot",
    "mouse_action",
    "type_text",
    "press_hotkey",
    "focus_window",
    "remember_note",
    "remember_fact",
    "click_ui_element",
    "click_on_screen_visual",
}


def _levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        curr = [i]
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


@dataclass
class CoreResponse:
    text: str
    tier: str
    attachments: list[Path] = field(default_factory=list)
    metrics: LatencyMetrics = field(default_factory=LatencyMetrics)
    handled_safety: bool = False
    is_wake_ack: bool = False


class JarvisCore:
    """Central asynchronous brain shared by Desktop HUD, PC voice loop, CLI, and Telegram."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.memory = MemoryStore(settings.resolve_path(settings.memory.db_path))
        self.safety = SafetyGate(settings.safety)
        self.plugins = PluginRegistry(settings.project_root / "tools")
        self.router = CommandRouter(
            use_sir=settings.assistant.use_sir,
            user_title=settings.assistant.user_title,
        )
        self.llm = LLMClient(settings)
        self._initialized = False
        self._active_until: float = 0.0
        self.on_tool_status: Callable[[str, str], None] | None = None
        self.on_before_gui_action: Callable[[], None] | None = None

    def _emit_tool_status(self, phase: str, tool_name: str) -> None:
        if self.on_tool_status is not None:
            try:
                self.on_tool_status(phase, tool_name)
            except Exception:
                pass

    async def init(self) -> None:
        if self._initialized:
            return
        await self.memory.init()
        tool_count = self.plugins.discover()
        log.info("JarvisCore ready: %d tools discovered across tools/", tool_count)
        self._initialized = True

    async def shutdown(self) -> None:
        try:
            from tools.browser_agent import _browser

            await _browser.close()
        except Exception:
            pass
        await self.memory.close()

    def apply_settings_update(self) -> None:
        """Refresh router persona immediately after live UI customization."""
        self.router.update_persona(
            use_sir=self.settings.assistant.use_sir,
            user_title=self.settings.assistant.user_title,
        )

    @property
    def is_awake(self) -> bool:
        """True if wake word is not required or we are currently inside the active post-wake window."""
        if not self.settings.assistant.require_wake_word:
            return True
        return time.monotonic() <= self._active_until

    def trigger_wake_window(self, seconds: float | None = None) -> None:
        """Open/extend the active conversation window (e.g. after PTT or wake word)."""
        dur = float(seconds) if seconds is not None else max(8.0, float(self.settings.assistant.conversation_window_sec))
        self._active_until = time.monotonic() + dur

    def reset_wake_window(self) -> None:
        """Close the active conversation window immediately."""
        self._active_until = 0.0

    def _is_wake_token(self, word: str) -> bool:
        clean = re.sub(r"[^\wа-яА-ЯёЁ]", "", word.lower())
        if len(clean) < 4:
            return False
        configured = {re.sub(r"[^\wа-яА-ЯёЁ]", "", w.lower()) for w in self.settings.assistant.wake_words}
        if clean in configured or clean in _JARVIS_PHONETIC_VARIANTS:
            return True
        for target in configured:
            if len(target) >= 5 and _levenshtein(clean, target) <= 2:
                return True
        return False

    def _match_wake_word(self, text: str) -> tuple[bool, bool, str]:
        """Return (activated, wake_only, cleaned_command_text)."""
        raw = text.strip()
        if not raw:
            return False, False, ""

        tokens = re.findall(r"[^\s]+", raw)
        # Check first 1-3 words for wake word (handles "Эй, Джарвис, открой..." or "Джарвис?")
        wake_idx: int | None = None
        for idx, tok in enumerate(tokens[:3]):
            norm = re.sub(r"[^\wа-яА-ЯёЁ]", "", tok.lower())
            if self._is_wake_token(norm):
                wake_idx = idx
                break
            if norm not in _WAKE_PREFIX_FILLERS:
                break

        now = time.monotonic()
        window = max(0, int(self.settings.assistant.conversation_window_sec))

        if wake_idx is not None:
            self._active_until = now + window
            remaining = " ".join(tokens[wake_idx + 1 :]).strip()
            remaining = re.sub(r"^[\s,.:;!?—-]+", "", remaining).strip()
            if not remaining:
                return True, True, ""
            return True, False, remaining

        # If require_wake_word is OFF or we're inside the active post-wake window
        if not self.settings.assistant.require_wake_word or now <= self._active_until:
            if window > 0 and now <= self._active_until:
                self._active_until = now + window
            return True, False, raw

        return False, False, raw

    def _format_sir_reply(self, text: str) -> str:
        out = text.strip()
        title = self.settings.assistant.user_title.strip()
        if self.settings.assistant.use_sir and title and title.lower() not in out.lower():
            out = out.rstrip(".") + f", {title}."
        return out

    async def _emit_chunk(self, cb: TextChunkCallback | None, chunk: str) -> None:
        if cb is None or not chunk:
            return
        res = cb(chunk)
        if isinstance(res, Awaitable):
            await res

    async def handle_input(
        self,
        user_text: str,
        *,
        source: str = "pc_voice",
        channel: str = "voice",
        stt_ms: float | None = None,
        on_text_chunk: TextChunkCallback | None = None,
    ) -> CoreResponse:
        """Process user command end-to-end with streaming output, wake-word & latency profiling."""
        metrics = LatencyMetrics(stt_ms=stt_ms)
        t_start = time.perf_counter()

        # 0. Intercept voice/text confirmation for pending destructive actions (< 1 ms)
        handled, approved = self.safety.try_resolve_text(user_text, by=source)
        if handled:
            reply = self._format_sir_reply(
                "Подтверждение принято, выполняю" if approved else "Принято, действие отменено"
            )
            await self._emit_chunk(on_text_chunk, reply)
            metrics.tier = "T0_SAFETY"
            metrics.route_ms = metrics.mark_elapsed_ms(t_start)
            log.info(metrics.format_summary())
            return CoreResponse(text=reply, tier="T0_SAFETY", metrics=metrics, handled_safety=True)

        # Wake-word handling for voice source (supports fuzzy "Джарвис" + 12s active follow-up window)
        if source == "pc_voice":
            activated, wake_only, cleaned_text = self._match_wake_word(user_text)
            if not activated:
                log.debug("Ignored voice without wake word: %s", user_text)
                return CoreResponse(text="", tier="IGNORED", metrics=metrics)
            if wake_only:
                ack = self._format_sir_reply(self.settings.assistant.wake_reply or "Слушаю")
                await self._emit_chunk(on_text_chunk, ack)
                metrics.tier = "T0_WAKE"
                metrics.route_ms = metrics.mark_elapsed_ms(t_start)
                metrics.llm_total_ms = metrics.route_ms
                log.info("%s | wake_ack", metrics.format_summary())
                return CoreResponse(text=ack, tier="T0_WAKE", metrics=metrics, is_wake_ack=True)
        else:
            cleaned_text = user_text.strip()

        if not cleaned_text:
            return CoreResponse(text="", tier="EMPTY", metrics=metrics)

        # Route decision
        t_route = time.perf_counter()
        decision = self.router.route(cleaned_text)
        metrics.tier = decision.tier
        metrics.route_ms = metrics.mark_elapsed_ms(t_route)

        # ── TIER 0A: Direct Local Reply (Clock / Date, < 1 ms!) ──
        if decision.tier == "T0_INSTANT" and decision.direct_reply:
            await self._emit_chunk(on_text_chunk, decision.direct_reply)
            metrics.llm_total_ms = metrics.mark_elapsed_ms(t_start)
            log.info("%s | reason=%s", metrics.format_summary(), decision.reason)
            return CoreResponse(text=decision.direct_reply, tier="T0_INSTANT", metrics=metrics)

        ctx = ToolContext(
            settings=self.settings,
            memory=self.memory,
            safety=self.safety,
            llm=self.llm,
            source=source,
            on_before_gui_action=self.on_before_gui_action,
        )

        # ── TIER 0B: Instant Fast-Path Tool (< 5 ms routing + direct tool execution) ──
        if decision.tier == "T0_INSTANT" and decision.fast_tool:
            await self.memory.add_message("user", cleaned_text, source=source)
            self._emit_tool_status("start", decision.fast_tool)
            try:
                result, tool_ms = await self.plugins.execute(
                    decision.fast_tool, decision.fast_args, ctx
                )
            finally:
                self._emit_tool_status("done", decision.fast_tool)
            metrics.tool_ms = tool_ms
            reply = (
                result.spoken_hint
                or (decision.fast_reply if result.ok and decision.fast_reply else result.message)
            )
            if result.ok:
                reply = self._format_sir_reply(reply)

            await self._emit_chunk(on_text_chunk, reply)
            await self.memory.add_message("assistant", reply, source=source)
            metrics.llm_total_ms = metrics.mark_elapsed_ms(t_start)
            log.info("%s | reason=%s", metrics.format_summary(), decision.reason)
            return CoreResponse(
                text=reply,
                tier=decision.tier,
                attachments=list(result.attachments),
                metrics=metrics,
            )

        # ── TIER 1 (Fast LLM with reasoning_effort=none) & TIER 2 (Smart / Vision) ──
        await self.memory.add_message("user", cleaned_text, source=source)

        history_rows = await self.memory.get_recent_messages(
            limit=self.settings.assistant.max_history_messages
        )
        memory_context = await self.memory.build_context_snippet(cleaned_text)
        system_prompt = self.settings.build_system_prompt(
            channel=channel, memory_context=memory_context
        )

        messages: list[dict[str, Any]] = [
            {"role": r["role"], "content": r["content"]} for r in history_rows
        ]
        # Smart tool pruning: only send relevant tool schemas (drastically cuts TTFT!)
        tool_schemas = (
            self.plugins.openai_schemas()
            if decision.tier == "T2_SMART"
            else self.plugins.select_schemas_for(cleaned_text)
        )

        all_attachments: list[Path] = []
        final_text_parts: list[str] = []
        total_tool_ms = 0.0
        first_token_seen = False

        for _step in range(self.settings.assistant.max_tool_steps):
            t_turn = time.perf_counter()
            step_text_chunks: list[str] = []
            step_tool_calls: list[ToolCallRequest] = []

            async for event in self.llm.stream_turn(
                tier=decision.tier,
                system_prompt=system_prompt,
                messages=messages,
                tools=tool_schemas,
            ):
                if event.kind == "text" and event.text:
                    if not first_token_seen:
                        first_token_seen = True
                        metrics.llm_ttft_ms = metrics.mark_elapsed_ms(t_turn)
                    step_text_chunks.append(event.text)
                    final_text_parts.append(event.text)
                    await self._emit_chunk(on_text_chunk, event.text)
                elif event.kind == "tool_calls":
                    step_tool_calls.extend(event.tool_calls)

            if not step_tool_calls:
                break

            # Execute requested tool(s)
            tool_results = []
            for tc in step_tool_calls:
                self._emit_tool_status("start", tc.name)
                try:
                    res, elapsed = await self.plugins.execute(tc.name, tc.arguments, ctx)
                finally:
                    self._emit_tool_status("done", tc.name)
                total_tool_ms += elapsed
                all_attachments.extend(res.attachments)
                tool_results.append((tc, res))

            # ULTRA-LOW LATENCY SHORTCUT: single direct-action tool succeeded with no data payload
            # ONLY short-circuit for simple single-step requests (never interrupt multi-step GUI/messaging chains!)
            _multi_step_markers = (
                "напиши", "отправ", "сообщен", "контакт", "чат", "клик", "нажм",
                "введ", "напечат", "выбер", "потом", "затем", " и ", "чтобы",
            )
            is_multi_step_intent = (
                decision.tier == "T2_SMART"
                or any(m in cleaned_text.lower() for m in _multi_step_markers)
            )
            if (
                not is_multi_step_intent
                and len(tool_results) == 1
                and not final_text_parts
                and tool_results[0][0].name in _DIRECT_REPLY_TOOLS
                and tool_results[0][1].ok
                and tool_results[0][1].data is None
            ):
                direct_msg = self._format_sir_reply(
                    tool_results[0][1].spoken_hint or tool_results[0][1].message
                )
                final_text_parts.append(direct_msg)
                await self._emit_chunk(on_text_chunk, direct_msg)
                if not first_token_seen:
                    metrics.llm_ttft_ms = metrics.mark_elapsed_ms(t_turn)
                break

            messages.append(
                {
                    "role": "assistant",
                    "content": "".join(step_text_chunks) or None,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "thought_signature": tc.thought_signature,
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                            },
                        }
                        for tc, _ in tool_results
                    ],
                }
            )
            for tc, res in tool_results:
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": res.to_llm_text(),
                    }
                )

        if total_tool_ms > 0:
            metrics.tool_ms = round(total_tool_ms, 1)

        final_reply = "".join(final_text_parts).strip()
        if not final_reply:
            final_reply = self._format_sir_reply("Задача выполнена")
            await self._emit_chunk(on_text_chunk, final_reply)

        await self.memory.add_message("assistant", final_reply, source=source)
        metrics.llm_total_ms = metrics.mark_elapsed_ms(t_start)
        log.info("%s | reason=%s", metrics.format_summary(), decision.reason)

        return CoreResponse(
            text=final_reply,
            tier=decision.tier,
            attachments=all_attachments,
            metrics=metrics,
        )
