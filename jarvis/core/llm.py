"""Streaming async LLM clients for Local Qwen 4 (OpenAI-compatible), Groq, and Google GenAI (Gemini)."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator

import httpx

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


class LLMClient:
    """Unified async client: Local Qwen 4 (primary when online) + instant fallback to Gemini / Groq."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._groq: Any = None
        self._gemini: Any = None
        self._gemini_vertex_mode: bool = settings.use_vertex_express
        self._local_unhealthy_until: float = 0.0
        self._local_last_ok: float = 0.0
        self._local_last_error: str = ""
        self._last_active_provider: str = self._initial_provider_label()

        self._init_cloud_clients()

    def _initial_provider_label(self) -> str:
        if self.settings.has_local_llm:
            return f"{self.settings.local_llm.provider_name} ({self.settings.local_llm.model})"
        if self.settings.has_gemini:
            return f"Gemini ({self.settings.llm.gemini_fast_model})"
        if self.settings.has_groq:
            return f"Groq ({self.settings.llm.groq_fast_model})"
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
        """Apply live settings updates (e.g., enabling/pointing to PC Qwen 4 API) without restart."""
        self.settings = settings
        self._local_unhealthy_until = 0.0
        self._local_last_error = ""
        self._init_cloud_clients()
        self._last_active_provider = self._initial_provider_label()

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

    def _local_headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        key = (self.settings.local_llm_api_key or "").strip()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _should_try_local(self) -> bool:
        if not self.settings.has_local_llm:
            return False
        if time.monotonic() < self._local_unhealthy_until:
            return False
        return True

    def _mark_local_failure(self, err: str) -> None:
        ttl = max(3.0, float(self.settings.local_llm.health_ttl_sec or 15.0))
        self._local_unhealthy_until = time.monotonic() + ttl
        self._local_last_error = err[:180]

    def _mark_local_success(self) -> None:
        self._local_unhealthy_until = 0.0
        self._local_last_ok = time.time()
        self._local_last_error = ""
        self._last_active_provider = f"{self.settings.local_llm.provider_name} ({self.settings.local_llm.model})"

    def get_status(self) -> dict[str, Any]:
        now_m = time.monotonic()
        local_enabled = self.settings.has_local_llm
        local_cooldown = local_enabled and (now_m < self._local_unhealthy_until)
        cloud_name = (
            "Gemini"
            if self._gemini is not None
            else ("Groq" if self._groq is not None else "Нет")
        )
        if local_enabled and not local_cooldown:
            mode = "local"
            badge = f"{self.settings.local_llm.provider_name}"
        elif local_enabled and local_cooldown:
            mode = "fallback"
            badge = f"{cloud_name} (резерв)"
        else:
            mode = "cloud"
            badge = cloud_name
        return {
            "mode": mode,
            "badge": badge,
            "active_provider": self._last_active_provider,
            "local_enabled": bool(self.settings.local_llm.enabled),
            "local_configured": bool(self.settings.local_llm.base_url.strip()),
            "local_online": bool(local_enabled and not local_cooldown and self._local_last_ok > 0),
            "local_cooldown": local_cooldown,
            "local_base_url": self.settings.local_llm.base_url,
            "local_model": self.settings.local_llm.model,
            "local_vision_model": self.settings.local_llm.vision_model,
            "local_provider_name": self.settings.local_llm.provider_name,
            "local_last_error": self._local_last_error,
            "fallback_to_cloud": bool(self.settings.local_llm.fallback_to_cloud),
            "cloud_available": bool(self._gemini is not None or self._groq is not None),
            "cloud_provider": cloud_name,
        }

    # ── Vision Analysis (Local Qwen-VL optional -> Gemini Multimodal fallback) ──

    async def analyze_image(self, image_path: Path, prompt: str) -> str:
        """Analyze a desktop screenshot with local Qwen-VL (if configured & online) or Gemini Vision."""
        img_bytes = await asyncio.to_thread(image_path.read_bytes)
        mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"

        if self._should_try_local() and self.settings.local_llm.vision_model.strip():
            try:
                text = await self._analyze_image_local_openai(img_bytes, mime, prompt)
                self._mark_local_success()
                return text
            except Exception as exc:
                self._mark_local_failure(str(exc))
                log.warning("Local Qwen Vision failed (%s); falling back to Gemini Vision.", exc)
                if not self.settings.local_llm.fallback_to_cloud or self._gemini is None:
                    raise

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

    async def _analyze_image_local_openai(self, img_bytes: bytes, mime: str, prompt: str) -> str:
        base_url = _normalize_openai_base_url(self.settings.local_llm.base_url)
        b64 = base64.b64encode(img_bytes).decode("ascii")
        payload = {
            "model": self.settings.local_llm.vision_model.strip() or self.settings.local_llm.model,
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
        timeout = httpx.Timeout(
            connect=float(self.settings.local_llm.connect_timeout_sec or 2.0),
            read=float(self.settings.local_llm.timeout_sec or 45.0),
            write=15.0,
            pool=5.0,
        )
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                f"{base_url}/chat/completions",
                headers=self._local_headers(),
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

    # ── Tier 1 / Tier 2 Streaming Turn ────────────────────────────────────

    async def stream_turn(
        self,
        *,
        tier: str,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Stream a single model turn: Local Qwen 4 first (when online) -> seamless Gemini/Groq fallback."""
        # 1. Primary local Qwen 4 OpenAI-compatible API (when enabled & reachable)
        if self._should_try_local():
            yielded_any = False
            try:
                async for ev in self._stream_local_openai(
                    model=self.settings.local_llm.model,
                    system_prompt=system_prompt,
                    messages=messages,
                    tools=tools,
                ):
                    yielded_any = True
                    yield ev
                self._mark_local_success()
                return
            except Exception as exc:
                self._mark_local_failure(str(exc))
                log.warning(
                    "Local Qwen (%s) unavailable (%s); %s",
                    self.settings.local_llm.base_url,
                    exc,
                    "falling back to cloud LLM." if (not yielded_any and self.settings.local_llm.fallback_to_cloud) else "aborting.",
                )
                if yielded_any or not self.settings.local_llm.fallback_to_cloud:
                    raise

        # 2. Groq fast Tier 1 (if explicitly chosen)
        use_groq = (
            tier == "T1_FAST"
            and self.settings.llm.tier1_provider == "groq"
            and self._groq is not None
        )

        if use_groq:
            try:
                self._last_active_provider = f"Groq ({self.settings.llm.groq_fast_model})"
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

        # 3. Gemini (primary cloud brain & default when local PC is offline)
        if self._gemini is not None:
            model = (
                self.settings.llm.tier2_model
                if tier == "T2_SMART"
                else self.settings.llm.gemini_fast_model
            )
            self._last_active_provider = f"Gemini ({model})"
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
                err_low = str(exc).lower()
                is_transient = any(
                    tok in err_low for tok in ("503", "unavailable", "overloaded", "high demand", "429", "rate")
                )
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
                    self._last_active_provider = f"Groq ({self.settings.llm.groq_fast_model})"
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
            self._last_active_provider = f"Groq ({self.settings.llm.groq_fast_model})"
            async for ev in self._stream_groq(
                model=self.settings.llm.groq_fast_model,
                system_prompt=system_prompt,
                messages=messages,
                tools=tools,
            ):
                yield ev
            return

        raise RuntimeError(
            "Ни один LLM-провайдер не доступен (настройте локальный Qwen 4 или GEMINI_API_KEY / GROQ_API_KEY в .env)."
        )

    @staticmethod
    def _build_openai_messages(system_prompt: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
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
        return payload_msgs

    async def _stream_local_openai(
        self,
        *,
        model: str,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
    ) -> AsyncIterator[StreamEvent]:
        """Stream OpenAI-compatible SSE chat completions from local Qwen 4 (Ollama/vLLM/llama.cpp)."""
        base_url = _normalize_openai_base_url(self.settings.local_llm.base_url)
        if not base_url:
            raise RuntimeError("Local LLM base_url is empty")

        payload: dict[str, Any] = {
            "model": model,
            "messages": self._build_openai_messages(system_prompt, messages),
            "temperature": self.settings.llm.temperature,
            "stream": True,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        timeout = httpx.Timeout(
            connect=float(self.settings.local_llm.connect_timeout_sec or 2.0),
            read=float(self.settings.local_llm.timeout_sec or 45.0),
            write=10.0,
            pool=5.0,
        )

        tc_acc: dict[int, dict[str, str]] = {}
        in_think = False
        think_buf = ""

        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST",
                f"{base_url}/chat/completions",
                headers=self._local_headers(),
                json=payload,
            ) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", errors="ignore")[:300]
                    raise RuntimeError(f"HTTP {resp.status_code}: {body}")

                ctype = resp.headers.get("content-type", "").lower()
                # Handle servers that return a single non-stream JSON response
                if "application/json" in ctype and "text/event-stream" not in ctype:
                    data = json.loads((await resp.aread()).decode("utf-8", errors="ignore"))
                    choices = data.get("choices") or []
                    if choices:
                        msg = choices[0].get("message") or {}
                        text = str(msg.get("content") or "")
                        if "</think>" in text:
                            text = text.split("</think>", 1)[1]
                        if text:
                            yield StreamEvent(kind="text", text=text)
                        for idx, tc in enumerate(msg.get("tool_calls") or []):
                            fn = tc.get("function") or {}
                            raw_args = fn.get("arguments", "{}")
                            parsed = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                            tc_acc[idx] = {
                                "id": str(tc.get("id") or f"local_call_{idx}"),
                                "name": str(fn.get("name") or ""),
                                "arguments": json.dumps(parsed if isinstance(parsed, dict) else {}),
                            }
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
                            if self.settings.local_llm.disable_thinking:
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
                            else:
                                yield StreamEvent(kind="text", text=text_piece)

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
                        id=item["id"] or f"local_call_{idx}",
                        name=item["name"],
                        arguments=parsed_args if isinstance(parsed_args, dict) else {},
                    )
                )
            if calls:
                yield StreamEvent(kind="tool_calls", tool_calls=calls)

        yield StreamEvent(kind="done")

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

    # ── Fast Health Checks ────────────────────────────────────────────────

    async def ping_local_llm(self, base_url_override: str | None = None) -> tuple[bool, float, str, list[str]]:
        """Check local Qwen 4 OpenAI-compatible API reachability and list available models."""
        raw_url = (base_url_override if base_url_override is not None else self.settings.local_llm.base_url).strip()
        base_url = _normalize_openai_base_url(raw_url)
        if not base_url:
            return False, 0.0, "URL локального Qwen не указан", []

        t0 = time.perf_counter()
        timeout = httpx.Timeout(connect=2.5, read=5.0, write=5.0, pool=5.0)
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.get(f"{base_url}/models", headers=self._local_headers())
                ms = round((time.perf_counter() - t0) * 1000.0, 1)
                if resp.status_code >= 400:
                    return False, ms, f"HTTP {resp.status_code}", []
                data = resp.json()
                models = [str(m.get("id", "")) for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]
                self._mark_local_success()
                summary = f"Онлайн ({len(models)} мод.)" if models else "Онлайн"
                return True, ms, summary, models[:20]
        except Exception as exc:
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            self._mark_local_failure(str(exc))
            return False, ms, str(exc), []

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
