"""Streaming async LLM clients for Groq (ultra-fast Tier 1) and Google GenAI (Gemini Flash/Pro + Vision)."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Callable

from jarvis.config import Settings

log = logging.getLogger("jarvis.llm")


@dataclass
class ToolCallRequest:
    id: str
    name: str
    arguments: dict[str, Any]
    thought_signature: bytes | None = None


@dataclass
class StreamEvent:
    """Single event yielded from a streaming LLM turn."""

    kind: str  # "text" | "tool_calls" | "done"
    text: str = ""
    tool_calls: list[ToolCallRequest] = field(default_factory=list)


def _clean_schema_for_gemini(schema: dict[str, Any]) -> dict[str, Any]:
    """Ensure JSON schema dicts are clean for google-genai FunctionDeclaration."""
    allowed_keys = {"type", "description", "properties", "required", "enum", "items"}
    out: dict[str, Any] = {}
    for k, v in schema.items():
        if k not in allowed_keys:
            continue
        if k == "properties" and isinstance(v, dict):
            out[k] = {pk: _clean_schema_for_gemini(pv) for pk, pv in v.items()}
        elif k == "items" and isinstance(v, dict):
            out[k] = _clean_schema_for_gemini(v)
        else:
            out[k] = v
    return out


class LLMClient:
    """Unified async client for Groq (Tier 1) and Gemini (Tier 1 fallback, Tier 2 Pro, Vision)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._groq: Any = None
        self._gemini: Any = None
        self._gemini_vertex_mode: bool = settings.use_vertex_express

        if settings.has_groq:
            from groq import AsyncGroq

            self._groq = AsyncGroq(api_key=settings.groq_api_key, timeout=15.0)
            log.info("Groq async client initialized (fast model: %s)", settings.llm.groq_fast_model)

        if settings.has_gemini:
            self._init_gemini(vertexai=self._gemini_vertex_mode)

    def _init_gemini(self, *, vertexai: bool) -> None:
        from google import genai

        if vertexai:
            self._gemini = genai.Client(vertexai=True, api_key=self.settings.gemini_api_key)
            log.info("Google GenAI client initialized in Vertex AI Express Mode")
        else:
            self._gemini = genai.Client(api_key=self.settings.gemini_api_key)
            log.info("Google GenAI client initialized in Gemini Developer API mode")
        self._gemini_vertex_mode = vertexai

    async def _gemini_retry_mode_if_auth_error(self, exc: Exception) -> bool:
        """If Vertex/AI Studio key mode mismatches on first call, flip once automatically."""
        msg = str(exc).lower()
        if any(tok in msg for tok in ("api key not valid", "api_key_invalid", "401", "403", "unauthenticated")):
            new_mode = not self._gemini_vertex_mode
            log.warning("Gemini auth error (%s); switching vertexai=%s and retrying.", exc, new_mode)
            self._init_gemini(vertexai=new_mode)
            return True
        return False

    # ── Vision Analysis (Gemini Multimodal) ───────────────────────────────

    async def analyze_image(self, image_path: Path, prompt: str) -> str:
        """Analyze a desktop screenshot with Gemini Vision asynchronously."""
        if self._gemini is None:
            raise RuntimeError("Gemini API key is not configured for Vision analysis.")

        from google.genai import types

        img_bytes = await asyncio.to_thread(image_path.read_bytes)
        mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"

        async def _call() -> str:
            response = await self._gemini.aio.models.generate_content(
                model=self.settings.llm.vision_model,
                contents=[
                    types.Part.from_bytes(data=img_bytes, mime_type=mime),
                    prompt,
                ],
                config=types.GenerateContentConfig(temperature=0.2),
            )
            return (response.text or "").strip()

        try:
            return await _call()
        except Exception as exc:
            if await self._gemini_retry_mode_if_auth_error(exc):
                return await _call()
            raise

    # ── Tier 1 / Tier 2 Streaming Turn ────────────────────────────────────

    async def stream_turn(
        self,
        *,
        tier: str,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Stream a single model turn (text deltas or tool calls) for Tier 1 or Tier 2."""
        use_groq = (
            tier == "T1_FAST"
            and self.settings.llm.tier1_provider == "groq"
            and self._groq is not None
        )

        if use_groq:
            try:
                async for ev in self._stream_groq(
                    model=self.settings.llm.groq_fast_model,
                    system_prompt=system_prompt,
                    messages=messages,
                    tools=tools,
                ):
                    yield ev
                return
            except Exception as exc:
                log.warning("Groq Tier 1 failed (%s); falling back to Gemini Flash.", exc)
                if self._gemini is None:
                    raise

        if self._gemini is not None:
            model = (
                self.settings.llm.tier2_model
                if tier == "T2_SMART"
                else self.settings.llm.gemini_fast_model
            )
            try:
                async for ev in self._stream_gemini(
                    model=model,
                    system_prompt=system_prompt,
                    messages=messages,
                    tools=tools,
                    disable_thinking=(tier == "T1_FAST"),
                ):
                    yield ev
                return
            except Exception as exc:
                # Fallback Pro -> Flash, retry transient 503/429 overload once, or Gemini -> Groq
                err_low = str(exc).lower()
                is_transient = any(tok in err_low for tok in ("503", "unavailable", "overloaded", "high demand", "429", "rate"))
                if tier == "T2_SMART" and model != self.settings.llm.gemini_fast_model:
                    log.warning("Gemini Pro failed (%s); retrying with Gemini Flash.", exc)
                    try:
                        async for ev in self._stream_gemini(
                            model=self.settings.llm.gemini_fast_model,
                            system_prompt=system_prompt,
                            messages=messages,
                            tools=tools,
                            disable_thinking=False,
                        ):
                            yield ev
                        return
                    except Exception as exc2:
                        exc = exc2
                elif is_transient:
                    log.warning("Gemini transient error (%s); retrying once after brief backoff.", exc)
                    await asyncio.sleep(0.35)
                    try:
                        async for ev in self._stream_gemini(
                            model=model,
                            system_prompt=system_prompt,
                            messages=messages,
                            tools=tools,
                            disable_thinking=(tier == "T1_FAST"),
                        ):
                            yield ev
                        return
                    except Exception as exc2:
                        exc = exc2
                if self._groq is not None:
                    log.warning("Gemini failed (%s); falling back to Groq.", exc)
                    async for ev in self._stream_groq(
                        model=self.settings.llm.groq_fast_model,
                        system_prompt=system_prompt,
                        messages=messages,
                        tools=tools,
                    ):
                        yield ev
                    return
                raise

        if self._groq is not None:
            async for ev in self._stream_groq(
                model=self.settings.llm.groq_fast_model,
                system_prompt=system_prompt,
                messages=messages,
                tools=tools,
            ):
                yield ev
            return

        raise RuntimeError("Ни один LLM-провайдер не настроен (укажите GEMINI_API_KEY или GROQ_API_KEY в .env).")

    async def _stream_groq(
        self,
        *,
        model: str,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
    ) -> AsyncIterator[StreamEvent]:
        payload_msgs: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for m in messages:
            if m.get("role") == "assistant" and m.get("tool_calls"):
                clean_tcs = [
                    {k: v for k, v in tc.items() if k != "thought_signature"}
                    for tc in m["tool_calls"]
                ]
                payload_msgs.append({**m, "tool_calls": clean_tcs})
            else:
                payload_msgs.append(m)

        kwargs: dict[str, Any] = {
            "model": model,
            "messages": payload_msgs,
            "temperature": self.settings.llm.temperature,
            "stream": True,
        }
        # Disable slow <think> chains on Qwen3 / reasoning models for ultra-low-latency Tier 1
        if "qwen" in model.lower():
            kwargs["reasoning_effort"] = "none"
        elif "gpt-oss" in model.lower():
            kwargs["reasoning_effort"] = "low"

        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        stream = await self._groq.chat.completions.create(**kwargs)
        tc_acc: dict[int, dict[str, str]] = {}
        in_think = False
        think_buf = ""

        async for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta and delta.content:
                text_piece = delta.content
                # Filter out any <think>...</think> reasoning tags so TTS never speaks internal thoughts
                if in_think:
                    think_buf += text_piece
                    if "</think>" in think_buf:
                        _, after = think_buf.split("</think>", 1)
                        in_think = False
                        think_buf = ""
                        if after:
                            yield StreamEvent(kind="text", text=after)
                elif "<think>" in text_piece:
                    before, rest = text_piece.split("<think>", 1)
                    if before:
                        yield StreamEvent(kind="text", text=before)
                    if "</think>" in rest:
                        _, after = rest.split("</think>", 1)
                        if after:
                            yield StreamEvent(kind="text", text=after)
                    else:
                        in_think = True
                        think_buf = rest
                else:
                    yield StreamEvent(kind="text", text=text_piece)
            if delta and delta.tool_calls:
                for tc in delta.tool_calls:
                    idx = tc.index or 0
                    slot = tc_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                    if tc.id:
                        slot["id"] = tc.id
                    if tc.function and tc.function.name:
                        slot["name"] += tc.function.name
                    if tc.function and tc.function.arguments:
                        slot["arguments"] += tc.function.arguments

        if tc_acc:
            calls: list[ToolCallRequest] = []
            for idx in sorted(tc_acc):
                item = tc_acc[idx]
                try:
                    parsed_args = json.loads(item["arguments"]) if item["arguments"] else {}
                except json.JSONDecodeError:
                    parsed_args = {}
                calls.append(
                    ToolCallRequest(
                        id=item["id"] or f"call_{idx}",
                        name=item["name"],
                        arguments=parsed_args if isinstance(parsed_args, dict) else {},
                    )
                )
            yield StreamEvent(kind="tool_calls", tool_calls=calls)

        yield StreamEvent(kind="done")

    async def _stream_gemini(
        self,
        *,
        model: str,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        disable_thinking: bool = False,
    ) -> AsyncIterator[StreamEvent]:
        from google.genai import types

        contents: list[types.Content] = []
        i = 0
        while i < len(messages):
            m = messages[i]
            role = m["role"]
            if role == "user":
                contents.append(
                    types.Content(role="user", parts=[types.Part.from_text(text=str(m["content"]))])
                )
                i += 1
            elif role == "assistant":
                parts: list[types.Part] = []
                if m.get("content"):
                    parts.append(types.Part.from_text(text=str(m["content"])))
                for idx_tc, tc in enumerate(m.get("tool_calls", [])):
                    fn = tc["function"]
                    raw_args = fn.get("arguments", "{}")
                    parsed = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    sig = tc.get("thought_signature")
                    if sig is None and idx_tc == 0:
                        sig = b"skip_thought_signature_validator"
                    part_kwargs: dict[str, Any] = {
                        "function_call": types.FunctionCall(name=fn["name"], args=parsed or {}),
                    }
                    if sig is not None:
                        part_kwargs["thought_signature"] = sig
                    parts.append(types.Part(**part_kwargs))
                if parts:
                    contents.append(types.Content(role="model", parts=parts))
                i += 1
            elif role == "tool":
                # Merge consecutive tool responses into one user Content turn (required by Gemini)
                resp_parts: list[types.Part] = []
                while i < len(messages) and messages[i]["role"] == "tool":
                    tm = messages[i]
                    resp_parts.append(
                        types.Part.from_function_response(
                            name=tm.get("name", "tool"),
                            response={"result": str(tm.get("content", ""))},
                        )
                    )
                    i += 1
                contents.append(types.Content(role="user", parts=resp_parts))
            else:
                i += 1

        gemini_tools = None
        if tools:
            decls = [
                types.FunctionDeclaration(
                    name=t["function"]["name"],
                    description=t["function"]["description"],
                    parameters_json_schema=_clean_schema_for_gemini(t["function"]["parameters"]),
                )
                for t in tools
            ]
            gemini_tools = [types.Tool(function_declarations=decls)]

        cfg_kwargs: dict[str, Any] = {
            "system_instruction": system_prompt,
            "temperature": self.settings.llm.temperature,
        }
        if disable_thinking:
            cfg_kwargs["max_output_tokens"] = 256
        if gemini_tools:
            cfg_kwargs["tools"] = gemini_tools

        config = types.GenerateContentConfig(**cfg_kwargs)

        async def _run_stream() -> AsyncIterator[StreamEvent]:
            response_stream = await self._gemini.aio.models.generate_content_stream(
                model=model,
                contents=contents,
                config=config,
            )
            found_calls: list[ToolCallRequest] = []
            async for chunk in response_stream:
                candidates = getattr(chunk, "candidates", None) or []
                handled_parts = False
                for cand in candidates:
                    content = getattr(cand, "content", None)
                    c_parts = getattr(content, "parts", None) or []
                    for idx, part in enumerate(c_parts):
                        handled_parts = True
                        fc = getattr(part, "function_call", None)
                        if fc is not None:
                            found_calls.append(
                                ToolCallRequest(
                                    id=getattr(fc, "id", None) or f"gem_call_{len(found_calls)}_{int(time.time()*1000)}",
                                    name=fc.name,
                                    arguments=dict(fc.args or {}),
                                    thought_signature=getattr(part, "thought_signature", None),
                                )
                            )
                        elif getattr(part, "text", None) and not getattr(part, "thought", False):
                            yield StreamEvent(kind="text", text=part.text)
                if not handled_parts:
                    if getattr(chunk, "function_calls", None):
                        for idx, fc in enumerate(chunk.function_calls):
                            found_calls.append(
                                ToolCallRequest(
                                    id=getattr(fc, "id", None) or f"gem_call_{len(found_calls)}_{int(time.time()*1000)}",
                                    name=fc.name,
                                    arguments=dict(fc.args or {}),
                                )
                            )
                    elif getattr(chunk, "text", None):
                        yield StreamEvent(kind="text", text=chunk.text)

            if found_calls:
                yield StreamEvent(kind="tool_calls", tool_calls=found_calls)
            yield StreamEvent(kind="done")

        try:
            async for ev in _run_stream():
                yield ev
        except Exception as exc:
            if await self._gemini_retry_mode_if_auth_error(exc):
                async for ev in _run_stream():
                    yield ev
            else:
                raise

    # ── Fast Quick Health Check ───────────────────────────────────────────

    async def ping_groq(self) -> tuple[bool, float, str]:
        if self._groq is None:
            return False, 0.0, "GROQ_API_KEY not configured"
        t0 = time.perf_counter()
        try:
            resp = await self._groq.chat.completions.create(
                model=self.settings.llm.groq_router_model,
                messages=[{"role": "user", "content": "Ответь одним словом: Готов."}],
                max_tokens=12,
                temperature=0.0,
            )
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return True, ms, (resp.choices[0].message.content or "").strip()
        except Exception as exc:
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return False, ms, str(exc)

    async def ping_gemini(self) -> tuple[bool, float, str]:
        if self._gemini is None:
            return False, 0.0, "GEMINI_API_KEY not configured"
        t0 = time.perf_counter()
        try:
            from google.genai import types

            async def _call() -> str:
                r = await self._gemini.aio.models.generate_content(
                    model=self.settings.llm.gemini_fast_model,
                    contents="Ответь одним словом: Готов.",
                    config=types.GenerateContentConfig(
                        max_output_tokens=24,
                        temperature=0.0,
                    ),
                )
                return (r.text or "").strip()

            try:
                txt = await _call()
            except Exception as exc:
                if await self._gemini_retry_mode_if_auth_error(exc):
                    txt = await _call()
                else:
                    raise
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return True, ms, txt
        except Exception as exc:
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return False, ms, str(exc)
