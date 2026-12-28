"""Streaming async multi-provider LLM client (Local Qwen 4, any OpenAI-compatible API, Gemini, Groq).

Engineered for plug-and-play Local Qwen 4 readiness:
- Persistent HTTP Keep-Alive connection pool (zero TCP handshake lag on LAN)
- Automatic thinking suppression (chat_template_kwargs / <think> stripping) with safe fallback
- Fallback parser for text-embedded <tool_call>{...}</tool_call> emitted by some GGUF/llama.cpp builds
- Strict role/content normalization so Ollama, llama-server, vLLM, LM Studio, DeepSeek & OpenRouter all work cleanly
- Instant health-cached fallback to Gemini / Groq when the local PC is offline
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator

import httpx

from jarvis.config import AIProviderConfig, Settings, is_configured_secret

log = logging.getLogger("jarvis.llm")

# Fallback parser for Qwen/Hermes GGUF templates that emit tool calls inline in text
_TEXT_TOOL_CALL_RE = re.compile(
    r"<tool_call>\s*(\{[\s\S]*?\})\s*</tool_call>",
    re.IGNORECASE,
)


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


def _normalize_openai_base_url(raw_url: str) -> str:
    url = raw_url.strip().rstrip("/")
    if not url:
        return ""
    if not url.startswith(("http://", "https://")):
        url = "http://" + url
    if url.endswith("/chat/completions"):
        url = url[: -len("/chat/completions")]
    elif not url.endswith("/v1") and "/v1/" not in url:
        url = url + "/v1"
    return url.rstrip("/")


def _extract_inline_tool_calls(full_text: str) -> tuple[str, list[ToolCallRequest]]:
    """Extract Qwen/Hermes <tool_call>{...}</tool_call> blocks if a local server didn't parse them."""
    if "<tool_call>" not in full_text.lower():
        return full_text, []
    found: list[ToolCallRequest] = []
    for idx, match in enumerate(_TEXT_TOOL_CALL_RE.finditer(full_text)):
        try:
            obj = json.loads(match.group(1))
            if not isinstance(obj, dict):
                continue
            name = str(obj.get("name") or (obj.get("function") or {}).get("name") or "").strip()
            args = obj.get("arguments")
            if args is None and isinstance(obj.get("function"), dict):
                args = obj["function"].get("arguments")
            if isinstance(args, str):
                args = json.loads(args)
            if name:
                found.append(
                    ToolCallRequest(
                        id=f"qwen_tc_{idx}_{int(time.time() * 1000)}",
                        name=name,
                        arguments=args if isinstance(args, dict) else {},
                    )
                )
        except Exception:
            continue
    cleaned = _TEXT_TOOL_CALL_RE.sub("", full_text).strip()
    return cleaned, found


class LLMClient:
    """Unified multi-provider async client with Keep-Alive pooling, priority routing & zero-lag fallback."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._groq: Any = None
        self._gemini: Any = None
        self._gemini_vertex_mode: bool = settings.use_vertex_express
        self._http_pool: httpx.AsyncClient | None = None
        self._no_extra_kwargs_hosts: set[str] = set()
        self._cooldown_until: dict[str, float] = {}
        self._last_ok: dict[str, float] = {}
        self._last_error: dict[str, str] = {}
        self._last_active_provider: str = ""
        self._dynamic_local_base_url: str = ""

        self._init_cloud_clients()
        self._last_active_provider = self._initial_provider_label()

    def _get_http_pool(self) -> httpx.AsyncClient:
        """Return persistent Keep-Alive AsyncClient for ultra-low-latency LAN calls to Qwen 4."""
        if self._http_pool is None or self._http_pool.is_closed:
            self._http_pool = httpx.AsyncClient(
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=8, keepalive_expiry=60.0),
                timeout=httpx.Timeout(
                    connect=float(self.settings.local_llm.connect_timeout_sec or 2.0),
                    read=float(self.settings.local_llm.timeout_sec or 45.0),
                    write=15.0,
                    pool=5.0,
                ),
            )
        return self._http_pool

    async def close(self) -> None:
        if self._http_pool is not None and not self._http_pool.is_closed:
            try:
                await self._http_pool.aclose()
            except Exception:
                pass
            self._http_pool = None

    def _ordered_candidates(self) -> list[AIProviderConfig]:
        providers = self.settings.effective_providers()
        if self._dynamic_local_base_url:
            rewritten: list[AIProviderConfig] = []
            for p in providers:
                if p.id == "qwen4_local":
                    rewritten.append(p.model_copy(update={"base_url": self._dynamic_local_base_url}))
                else:
                    rewritten.append(p)
            providers = rewritten
        active_id = (self.settings.llm.active_provider_id or "auto").strip()
        if active_id and active_id != "auto":
            primary = [p for p in providers if p.id == active_id]
            rest = [p for p in providers if p.id != active_id]
            providers = primary + rest
        return providers

    def _is_provider_ready(self, p: AIProviderConfig) -> bool:
        if not p.enabled:
            return False
        if p.kind == "openai_compatible":
            return bool(p.base_url.strip())
        if p.kind == "gemini":
            return self._gemini is not None or is_configured_secret(self.settings.resolve_provider_key(p))
        if p.kind == "groq":
            return self._groq is not None or is_configured_secret(self.settings.resolve_provider_key(p))
        return False

    def _initial_provider_label(self) -> str:
        for p in self._ordered_candidates():
            if self._is_provider_ready(p):
                return f"{p.name} ({p.model})" if p.model else p.name
        return "Не настроен"

    def _init_cloud_clients(self) -> None:
        if self.settings.has_groq and self._groq is None:
            from groq import AsyncGroq

            self._groq = AsyncGroq(api_key=self.settings.groq_api_key, timeout=15.0)
            log.info("Groq async client initialized (fast model: %s)", self.settings.llm.groq_fast_model)

        if self.settings.has_gemini and self._gemini is None:
            self._init_gemini(vertexai=self._gemini_vertex_mode)

        if self.settings.has_local_llm:
            log.info(
                "Local Qwen/OpenAI endpoint configured: %s (model=%s, fallback=%s)",
                _normalize_openai_base_url(self.settings.local_llm.base_url),
                self.settings.local_llm.model,
                self.settings.local_llm.fallback_to_cloud,
            )

    def reload_settings(self, settings: Settings) -> None:
        """Apply live provider/API settings updates without restarting Jarvis."""
        self.settings = settings
        self._cooldown_until.clear()
        self._last_error.clear()
        self._no_extra_kwargs_hosts.clear()
        self._init_cloud_clients()
        self._last_active_provider = self._initial_provider_label()

    def clear_provider_cooldown(self, provider_id: str | None = None) -> None:
        """Immediately re-enable a provider (called when Mesh heartbeat detects the Primary PC is online!)."""
        if provider_id:
            self._cooldown_until.pop(provider_id, None)
            self._last_error.pop(provider_id, None)
        else:
            self._cooldown_until.clear()
            self._last_error.clear()

    def set_dynamic_local_base_url(self, base_url: str) -> None:
        """Dynamically switch qwen4_local endpoint between LAN and Tailscale without mutating config.yaml."""
        clean = _normalize_openai_base_url(base_url) if base_url.strip() else ""
        if clean != self._dynamic_local_base_url:
            self._dynamic_local_base_url = clean
            if clean:
                log.info("Dynamic Primary PC LLM route active: %s", clean)

    def mark_provider_offline(self, provider_id: str = "qwen4_local", reason: str = "Primary PC offline") -> None:
        """Immediately put Primary PC LLM into cooldown so cloud fallback happens with zero hang."""
        self._mark_failure(provider_id, reason)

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
        msg = str(exc).lower()
        if any(tok in msg for tok in ("api key not valid", "api_key_invalid", "401", "403", "unauthenticated")):
            new_mode = not self._gemini_vertex_mode
            log.warning("Gemini auth error (%s); switching vertexai=%s and retrying.", exc, new_mode)
            self._init_gemini(vertexai=new_mode)
            return True
        return False

    def _openai_headers(self, api_key: str | None) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        key = (api_key or "").strip()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _in_cooldown(self, provider_id: str) -> bool:
        return time.monotonic() < self._cooldown_until.get(provider_id, 0.0)

    def _mark_failure(self, provider_id: str, err: str) -> None:
        ttl = max(3.0, float(self.settings.local_llm.health_ttl_sec or 15.0))
        self._cooldown_until[provider_id] = time.monotonic() + ttl
        self._last_error[provider_id] = err[:180]

    def _mark_success(self, p: AIProviderConfig) -> None:
        self._cooldown_until.pop(p.id, None)
        self._last_ok[p.id] = time.time()
        self._last_error.pop(p.id, None)
        self._last_active_provider = f"{p.name} ({p.model})" if p.model else p.name

    def list_providers_status(self) -> list[dict[str, Any]]:
        active_id = (self.settings.llm.active_provider_id or "auto").strip()
        out: list[dict[str, Any]] = []
        for p in self._ordered_candidates():
            key = self.settings.resolve_provider_key(p)
            has_key = bool(key and len(key.strip()) >= 4)
            ready = self._is_provider_ready(p)
            cooldown = self._in_cooldown(p.id)
            out.append(
                {
                    "id": p.id,
                    "name": p.name,
                    "kind": p.kind,
                    "base_url": p.base_url,
                    "model": p.model,
                    "vision_model": p.vision_model,
                    "api_key_env": p.api_key_env,
                    "has_api_key": has_key,
                    "enabled": p.enabled,
                    "priority": p.priority,
                    "disable_thinking": p.disable_thinking,
                    "is_active_selected": active_id == p.id,
                    "ready": ready,
                    "cooldown": cooldown,
                    "online": bool(ready and not cooldown and self._last_ok.get(p.id, 0) > 0),
                    "last_error": self._last_error.get(p.id, ""),
                    "builtin": p.id in ("qwen4_local", "gemini_cloud", "groq_cloud"),
                }
            )
        return out

    def get_status(self) -> dict[str, Any]:
        providers = self.list_providers_status()
        selected_live = next((p for p in providers if p["ready"] and not p["cooldown"]), None)
        if selected_live is None:
            selected_live = next((p for p in providers if p["ready"]), None)

        local_entry = next((p for p in providers if p["id"] == "qwen4_local"), None)
        local_enabled = bool(local_entry and local_entry["enabled"] and local_entry["base_url"])
        local_cooldown = bool(local_entry and local_entry["cooldown"])
        cloud_name = (
            "Gemini"
            if self._gemini is not None
            else ("Groq" if self._groq is not None else "Нет")
        )

        if local_enabled and local_cooldown and (selected_live is None or selected_live["id"] == "qwen4_local"):
            mode = "fallback"
            badge = f"{cloud_name} (резерв)"
        elif selected_live and selected_live["kind"] == "openai_compatible":
            mode = "local"
            badge = selected_live["name"]
        elif selected_live:
            mode = "cloud"
            badge = selected_live["name"]
        else:
            mode = "cloud"
            badge = cloud_name

        return {
            "mode": mode,
            "badge": badge,
            "active_provider": self._last_active_provider,
            "active_provider_id": self.settings.llm.active_provider_id,
            "providers": providers,
            "local_enabled": bool(self.settings.local_llm.enabled),
            "local_configured": bool(self.settings.local_llm.base_url.strip()),
            "local_online": bool(local_entry and local_entry["online"]),
            "local_cooldown": local_cooldown,
            "local_base_url": self.settings.local_llm.base_url,
            "local_model": self.settings.local_llm.model,
            "local_vision_model": self.settings.local_llm.vision_model,
            "local_provider_name": self.settings.local_llm.provider_name,
            "local_last_error": self._last_error.get("qwen4_local", ""),
            "fallback_to_cloud": bool(self.settings.local_llm.fallback_to_cloud),
            "cloud_available": bool(self._gemini is not None or self._groq is not None),
            "cloud_provider": cloud_name,
        }

    # ── Vision Analysis ───────────────────────────────────────────────────

    @property
    def has_vision(self) -> bool:
        """True if Gemini Vision or any configured local/custom Vision model (e.g. Qwen 4 VL) is ready."""
        if self._gemini is not None:
            return True
        return any(
            p.kind == "openai_compatible"
            and self._is_provider_ready(p)
            and bool(p.vision_model.strip())
            for p in self._ordered_candidates()
        )

    async def analyze_image(self, image_path: Path, prompt: str) -> str:
        img_bytes = await asyncio.to_thread(image_path.read_bytes)
        mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"

        for p in self._ordered_candidates():
            if p.kind == "openai_compatible" and self._is_provider_ready(p) and not self._in_cooldown(p.id) and p.vision_model.strip():
                try:
                    text = await self._analyze_image_openai(p, img_bytes, mime, prompt)
                    self._mark_success(p)
                    return text
                except Exception as exc:
                    self._mark_failure(p.id, str(exc))
                    log.warning("Vision provider %s failed (%s); trying next.", p.id, exc)

        if self._gemini is None:
            raise RuntimeError("Gemini API key is not configured for Vision analysis.")

        from google.genai import types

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

    async def _analyze_image_openai(
        self,
        provider: AIProviderConfig,
        img_bytes: bytes,
        mime: str,
        prompt: str,
    ) -> str:
        base_url = _normalize_openai_base_url(provider.base_url)
        b64 = base64.b64encode(img_bytes).decode("ascii")
        payload = {
            "model": provider.vision_model.strip() or provider.model,
            "temperature": 0.2,
            "stream": False,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                    ],
                }
            ],
        }
        client = self._get_http_pool()
        resp = await client.post(
            f"{base_url}/chat/completions",
            headers=self._openai_headers(self.settings.resolve_provider_key(provider)),
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            return ""
        msg = choices[0].get("message") or {}
        content = str(msg.get("content") or "").strip()
        if "</think>" in content:
            content = content.split("</think>", 1)[1].strip()
        return content

    # ── Streaming Multi-Provider Turn with Automatic Fallback ─────────────

    async def stream_turn(
        self,
        *,
        tier: str,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        candidates = [p for p in self._ordered_candidates() if self._is_provider_ready(p)]
        last_exc: Exception | None = None

        for idx, provider in enumerate(candidates):
            if self._in_cooldown(provider.id) and idx < len(candidates) - 1:
                continue

            yielded_any = False
            try:
                if provider.kind == "openai_compatible":
                    async for ev in self._stream_openai_compatible(
                        provider=provider,
                        system_prompt=system_prompt,
                        messages=messages,
                        tools=tools,
                    ):
                        yielded_any = True
                        yield ev
                    self._mark_success(provider)
                    return

                if provider.kind == "gemini" and self._gemini is not None:
                    model = (
                        self.settings.llm.tier2_model
                        if tier == "T2_SMART"
                        else (provider.model or self.settings.llm.gemini_fast_model)
                    )
                    async for ev in self._stream_gemini(
                        model=model,
                        system_prompt=system_prompt,
                        messages=messages,
                        tools=tools,
                        disable_thinking=(tier == "T1_FAST"),
                    ):
                        yielded_any = True
                        yield ev
                    self._mark_success(provider)
                    return

                if provider.kind == "groq" and self._groq is not None:
                    model = provider.model or self.settings.llm.groq_fast_model
                    async for ev in self._stream_groq(
                        model=model,
                        system_prompt=system_prompt,
                        messages=messages,
                        tools=tools,
                    ):
                        yielded_any = True
                        yield ev
                    self._mark_success(provider)
                    return

            except Exception as exc:
                last_exc = exc
                self._mark_failure(provider.id, str(exc))
                log.warning("Provider %s (%s) failed: %s", provider.id, provider.name, exc)
                if yielded_any:
                    raise
                if provider.id == "qwen4_local" and not self.settings.local_llm.fallback_to_cloud:
                    raise

        if last_exc is not None:
            raise last_exc
        raise RuntimeError(
            "Ни один AI API провайдер не настроен. Добавьте Qwen 4 / OpenAI-compatible API или укажите GEMINI_API_KEY в .env."
        )

    @staticmethod
    def _build_openai_messages(system_prompt: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Normalize messages strictly for local llama.cpp / Ollama / vLLM / OpenAI servers."""
        payload_msgs: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for idx, m in enumerate(messages):
            role = m.get("role")
            if role == "assistant" and m.get("tool_calls"):
                clean_tcs = [
                    {
                        "id": str(tc.get("id") or f"call_{idx}_{j}"),
                        "type": "function",
                        "function": {
                            "name": str((tc.get("function") or {}).get("name") or ""),
                            "arguments": (
                                (tc.get("function") or {}).get("arguments")
                                if isinstance((tc.get("function") or {}).get("arguments"), str)
                                else json.dumps((tc.get("function") or {}).get("arguments") or {}, ensure_ascii=False)
                            ),
                        },
                    }
                    for j, tc in enumerate(m["tool_calls"])
                ]
                payload_msgs.append(
                    {
                        "role": "assistant",
                        "content": str(m.get("content") or ""),
                        "tool_calls": clean_tcs,
                    }
                )
            elif role == "tool":
                payload_msgs.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(m.get("tool_call_id") or f"call_{idx}"),
                        "name": str(m.get("name") or "tool"),
                        "content": str(m.get("content") or ""),
                    }
                )
            else:
                payload_msgs.append({"role": str(role or "user"), "content": str(m.get("content") or "")})
        return payload_msgs

    def _build_local_payload(
        self,
        *,
        provider: AIProviderConfig,
        base_url: str,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        allow_extra_kwargs: bool,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": provider.model or "qwen4",
            "messages": self._build_openai_messages(system_prompt, messages),
            "temperature": self.settings.llm.temperature,
            "stream": True,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        # Optimize local Qwen/Ollama/vLLM latency (skip slow <think> chains & keep GPU weights warm)
        if allow_extra_kwargs and base_url not in self._no_extra_kwargs_hosts:
            low_model = (provider.model or "").lower()
            is_local_lan = any(tok in base_url for tok in ("127.0.0.1", "localhost", "192.168.", "10.", "172."))
            if provider.disable_thinking and ("qwen" in low_model or is_local_lan):
                if ":11434" in base_url:
                    # Ollama's /v1/chat/completions ignores `think: false` and ONLY disables
                    # hidden Qwen 3 reasoning when `reasoning_effort: "none"` is sent (~8-10x faster!).
                    payload["reasoning_effort"] = "none"
                    payload["keep_alive"] = "30m"
                elif is_local_lan:
                    # vLLM / llama.cpp / LM Studio support chat_template_kwargs (auto-retries on 400/422)
                    payload["chat_template_kwargs"] = {"enable_thinking": False}
        return payload

    async def _stream_openai_compatible(
        self,
        *,
        provider: AIProviderConfig,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
    ) -> AsyncIterator[StreamEvent]:
        base_url = _normalize_openai_base_url(provider.base_url)
        if not base_url:
            raise RuntimeError(f"Base URL для {provider.name} не указан")

        api_key = self.settings.resolve_provider_key(provider)
        client = self._get_http_pool()

        # Try with Qwen speed optimizations first; if a strict server returns 400/422, auto-retry clean payload!
        for attempt_extra in (True, False):
            if attempt_extra and base_url in self._no_extra_kwargs_hosts:
                continue
            payload = self._build_local_payload(
                provider=provider,
                base_url=base_url,
                system_prompt=system_prompt,
                messages=messages,
                tools=tools,
                allow_extra_kwargs=attempt_extra,
            )
            had_extra = any(k in payload for k in ("reasoning_effort", "think", "keep_alive", "chat_template_kwargs"))

            tc_acc: dict[int, dict[str, str]] = {}
            in_think = False
            think_buf = ""
            raw_text_buf: list[str] = []
            buffering_inline_tc = False

            async with client.stream(
                "POST",
                f"{base_url}/chat/completions",
                headers=self._openai_headers(api_key),
                json=payload,
            ) as resp:
                if resp.status_code in (400, 422) and had_extra and attempt_extra:
                    # Server rejected optional think/keep_alive kwargs -> remember & retry standard OpenAI payload
                    self._no_extra_kwargs_hosts.add(base_url)
                    log.info("Server %s rejected optional Qwen kwargs (%d); retrying standard OpenAI payload.", base_url, resp.status_code)
                    continue
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", errors="ignore")[:300]
                    raise RuntimeError(f"HTTP {resp.status_code}: {body}")

                ctype = resp.headers.get("content-type", "").lower()
                if "application/json" in ctype and "text/event-stream" not in ctype:
                    data = json.loads((await resp.aread()).decode("utf-8", errors="ignore"))
                    choices = data.get("choices") or []
                    if choices:
                        msg = choices[0].get("message") or {}
                        text = str(msg.get("content") or "")
                        if provider.disable_thinking and "</think>" in text:
                            text = text.split("</think>", 1)[1]
                        text, inline_calls = _extract_inline_tool_calls(text)
                        if text:
                            yield StreamEvent(kind="text", text=text)
                        for idx, tc in enumerate(msg.get("tool_calls") or []):
                            fn = tc.get("function") or {}
                            raw_args = fn.get("arguments", "{}")
                            parsed = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                            tc_acc[idx] = {
                                "id": str(tc.get("id") or f"call_{idx}"),
                                "name": str(fn.get("name") or ""),
                                "arguments": json.dumps(parsed if isinstance(parsed, dict) else {}),
                            }
                        if inline_calls and not tc_acc:
                            yield StreamEvent(kind="tool_calls", tool_calls=inline_calls)
                else:
                    async for raw_line in resp.aiter_lines():
                        line = raw_line.strip()
                        if not line or line.startswith(":"):
                            continue
                        if line.startswith("data:"):
                            line = line[5:].strip()
                        if line == "[DONE]":
                            break
                        try:
                            chunk = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        content = delta.get("content")
                        if content:
                            text_piece = str(content)
                            cleaned_piece = ""
                            if provider.disable_thinking:
                                if in_think:
                                    think_buf += text_piece
                                    if "</think>" in think_buf:
                                        _, after = think_buf.split("</think>", 1)
                                        in_think = False
                                        think_buf = ""
                                        cleaned_piece = after
                                elif "<think>" in text_piece:
                                    before, rest = text_piece.split("<think>", 1)
                                    if "</think>" in rest:
                                        _, after = rest.split("</think>", 1)
                                        cleaned_piece = before + after
                                    else:
                                        cleaned_piece = before
                                        in_think = True
                                        think_buf = rest
                                else:
                                    cleaned_piece = text_piece
                            else:
                                cleaned_piece = text_piece

                            if cleaned_piece:
                                raw_text_buf.append(cleaned_piece)
                                if "<tool_call" in cleaned_piece.lower() or buffering_inline_tc:
                                    buffering_inline_tc = True
                                else:
                                    yield StreamEvent(kind="text", text=cleaned_piece)

                        for tc in delta.get("tool_calls") or []:
                            idx = int(tc.get("index", 0) or 0)
                            slot = tc_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                            if tc.get("id"):
                                slot["id"] = str(tc["id"])
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                slot["name"] += str(fn["name"])
                            if fn.get("arguments") is not None:
                                arg_val = fn["arguments"]
                                slot["arguments"] += (
                                    json.dumps(arg_val, ensure_ascii=False)
                                    if isinstance(arg_val, dict)
                                    else str(arg_val)
                                )

            # Emit structured tool calls or fallback-parsed inline Qwen <tool_call> blocks
            if tc_acc:
                calls: list[ToolCallRequest] = []
                for idx in sorted(tc_acc):
                    item = tc_acc[idx]
                    if not item["name"]:
                        continue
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
                if calls:
                    yield StreamEvent(kind="tool_calls", tool_calls=calls)
            elif buffering_inline_tc:
                full = "".join(raw_text_buf)
                cleaned_full, inline_calls = _extract_inline_tool_calls(full)
                if inline_calls:
                    yield StreamEvent(kind="tool_calls", tool_calls=inline_calls)
                elif cleaned_full:
                    yield StreamEvent(kind="text", text=cleaned_full)

            yield StreamEvent(kind="done")
            return

    async def _stream_groq(
        self,
        *,
        model: str,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
    ) -> AsyncIterator[StreamEvent]:
        payload_msgs = self._build_openai_messages(system_prompt, messages)
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": payload_msgs,
            "temperature": self.settings.llm.temperature,
            "stream": True,
        }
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
                    for part in c_parts:
                        handled_parts = True
                        fc = getattr(part, "function_call", None)
                        if fc is not None:
                            found_calls.append(
                                ToolCallRequest(
                                    id=getattr(fc, "id", None)
                                    or f"gem_call_{len(found_calls)}_{int(time.time()*1000)}",
                                    name=fc.name,
                                    arguments=dict(fc.args or {}),
                                    thought_signature=getattr(part, "thought_signature", None),
                                )
                            )
                        elif getattr(part, "text", None) and not getattr(part, "thought", False):
                            yield StreamEvent(kind="text", text=part.text)
                if not handled_parts:
                    if getattr(chunk, "function_calls", None):
                        for fc in chunk.function_calls:
                            found_calls.append(
                                ToolCallRequest(
                                    id=getattr(fc, "id", None)
                                    or f"gem_call_{len(found_calls)}_{int(time.time()*1000)}",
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

    # ── Health Checks ─────────────────────────────────────────────────────

    async def ping_openai_endpoint(
        self,
        base_url: str,
        *,
        api_key: str | None = None,
        provider_id: str = "qwen4_local",
    ) -> tuple[bool, float, str, list[str]]:
        norm = _normalize_openai_base_url(base_url)
        if not norm:
            return False, 0.0, "Адрес API (Base URL) не указан", []

        t0 = time.perf_counter()
        client = self._get_http_pool()
        try:
            resp = await client.get(
                f"{norm}/models",
                headers=self._openai_headers(api_key),
                timeout=httpx.Timeout(connect=2.0, read=4.0, write=3.0, pool=3.0),
            )
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            if resp.status_code >= 400:
                return False, ms, f"HTTP {resp.status_code}", []
            data = resp.json()
            models = [str(m.get("id", "")) for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]
            self._cooldown_until.pop(provider_id, None)
            self._last_ok[provider_id] = time.time()
            summary = f"Онлайн ({len(models)} мод.)" if models else "Онлайн"
            return True, ms, summary, models[:25]
        except Exception as exc:
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            self._mark_failure(provider_id, str(exc))
            return False, ms, str(exc), []

    async def ping_local_llm(self, base_url_override: str | None = None) -> tuple[bool, float, str, list[str]]:
        raw_url = (base_url_override if base_url_override is not None else self.settings.local_llm.base_url).strip()
        return await self.ping_openai_endpoint(
            raw_url,
            api_key=self.settings.local_llm_api_key,
            provider_id="qwen4_local",
        )

    async def ping_provider(
        self,
        *,
        provider_id: str | None = None,
        kind: str = "openai_compatible",
        base_url: str = "",
        api_key: str | None = None,
    ) -> tuple[bool, float, str, list[str]]:
        if provider_id:
            for p in self.settings.effective_providers():
                if p.id == provider_id:
                    kind = p.kind
                    base_url = base_url or p.base_url
                    api_key = api_key if api_key is not None else self.settings.resolve_provider_key(p)
                    break
        if kind == "gemini":
            ok, ms, txt = await self.ping_gemini()
            return ok, ms, txt, [self.settings.llm.gemini_fast_model]
        if kind == "groq":
            ok, ms, txt = await self.ping_groq()
            return ok, ms, txt, [self.settings.llm.groq_fast_model]
        return await self.ping_openai_endpoint(base_url, api_key=api_key, provider_id=provider_id or "custom")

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
