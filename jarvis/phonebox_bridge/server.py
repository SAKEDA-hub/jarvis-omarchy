#!/usr/bin/env python3
"""PhoneBox HTTP + Voice bridge for J.A.R.V.I.S. on Omarchy Linux."""

from __future__ import annotations

import asyncio
import hmac
import io
import logging
import os
import re
import secrets
import signal
import sys
import time
import uuid
import wave
from collections import OrderedDict
from pathlib import Path
from typing import Any

import numpy as np
from aiohttp import ClientSession, ClientTimeout, web

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from jarvis.bootstrap import setup_environment

setup_environment()

from jarvis.config import load_settings
from jarvis.core.engine import JarvisCore
from jarvis.core.safety import PendingConfirmation
from jarvis.logger import setup_logging
from jarvis.phonebox_bridge.theme_sync import (
    ALLOWED_ENVS,
    ALLOWED_PHONEBOX_THEMES,
    DEFAULT_THEME,
    HEX_COLOR_RE,
    PHONEBOX_CONFIG,
    PRESETS,
    derive_palette,
    push_theme_to_phonebox,
    read_phonebox_display,
)
from jarvis.voice.tts import JarvisTTS, sanitize_for_speech

log = logging.getLogger("jarvis.phonebox")

HOST = os.environ.get("JARVIS_PHONEBOX_HOST", "0.0.0.0")
PORT = int(os.environ.get("JARVIS_PHONEBOX_PORT", "8777"))
PHONEBOX_LOCAL_URL = os.environ.get("PHONEBOX_LOCAL_URL", "http://127.0.0.1:8765")
TOKEN_DIR = Path.home() / ".config" / "jarvis-phonebox"
TOKEN_FILE = TOKEN_DIR / "token"
THEME_FILE = TOKEN_DIR / "theme.json"
STATIC_DIR = Path(__file__).resolve().parent
MAX_CMD_LEN = 4000
MAX_MESSAGES = 30
MAX_AUDIO_CACHE = 20
ALLOWED_AUDIO_MODES = ("phone", "pc", "both", "off")
WAKE_STRIP_RE = re.compile(
    r"^(?:(?:эй|привет|слушай|окей|ок|хей|hey|ok)\s*,?\s*)?(?:джарвис|джервис|джарвиз|жарвис|jarvis)[\s,.:;!?—-]*",
    re.IGNORECASE,
)


def load_or_create_token() -> str:
    TOKEN_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(TOKEN_DIR, 0o700)
    if TOKEN_FILE.exists():
        tok = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if len(tok) >= 24:
            return tok
    tok = secrets.token_urlsafe(32)
    TOKEN_FILE.write_text(tok + "\n", encoding="utf-8")
    os.chmod(TOKEN_FILE, 0o600)
    return tok


class JarvisPhoneBoxBridge:
    def __init__(self, core: JarvisCore, tts: JarvisTTS, token: str) -> None:
        self.core = core
        self.tts = tts
        self.token = token
        self.messages: list[dict[str, Any]] = []
        self.audio_cache: OrderedDict[str, bytes] = OrderedDict()
        self.audio_mode: str = "phone"  # phone | pc | both | off
        self._last_pb_mtime: float = 0.0
        self.theme: dict[str, str] = self._load_theme()
        self.busy: bool = False
        self.current_tool: str = ""
        self._active_tools: list[str] = []
        self._cmd_lock = asyncio.Lock()
        self._http_client: ClientSession | None = None

        self.core.on_tool_status = self._on_tool_status
        self.core.safety.register_notifier(self._on_safety_request)

    def _load_theme(self) -> dict[str, str]:
        try:
            import json

            if THEME_FILE.exists():
                raw = json.loads(THEME_FILE.read_text(encoding="utf-8"))
                merged = dict(DEFAULT_THEME)
                for k in DEFAULT_THEME:
                    if isinstance(raw.get(k), str):
                        merged[k] = raw[k]
                if merged["env"] in ALLOWED_ENVS and HEX_COLOR_RE.match(merged["accent"]):
                    return merged
        except Exception:
            pass
        return dict(DEFAULT_THEME)

    def _save_theme(self) -> None:
        try:
            import json

            TOKEN_DIR.mkdir(parents=True, exist_ok=True)
            THEME_FILE.write_text(json.dumps(self.theme, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _sync_from_phonebox(self) -> None:
        """If the user changed display.theme or display.accent in PhoneBox Settings, adapt Jarvis to match."""
        try:
            if not PHONEBOX_CONFIG.exists():
                return
            mt = PHONEBOX_CONFIG.stat().st_mtime
            if mt <= self._last_pb_mtime:
                return
            self._last_pb_mtime = mt
            info = read_phonebox_display()
            if not info:
                return
            pb_theme, accent = info
            if pb_theme != self.theme.get("pb_theme") or accent.lower() != self.theme.get("accent", "").lower():
                self.theme["pb_theme"] = pb_theme
                self.theme["accent"] = accent
                self.theme["preset"] = "custom"
                self.theme.update(derive_palette(accent))
                self._save_theme()
        except Exception:
            pass

    def _on_tool_status(self, phase: str, tool_name: str) -> None:
        if phase == "start":
            self.current_tool = tool_name
            if tool_name and tool_name not in self._active_tools:
                self._active_tools.append(tool_name)
        elif phase in ("done", "end", "error"):
            if self.current_tool == tool_name:
                self.current_tool = ""

    def _synthesize_wav_sync(self, text: str) -> bytes:
        clean = sanitize_for_speech(text).strip()
        if not clean:
            return b""
        from piper_tts import SynthesisConfig

        voice = self.tts._ensure_piper()
        cfg = self.tts.settings.tts.piper
        syn = SynthesisConfig(
            length_scale=cfg.length_scale,
            noise_scale=cfg.noise_scale,
            noise_w_scale=cfg.noise_w,
        )
        chunks = [c.audio_int16_array for c in voice.synthesize(clean, syn_config=syn) if c.audio_int16_array.size]
        if not chunks:
            return b""
        pcm = np.concatenate(chunks)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.tts._piper_sr)
            wf.writeframes(pcm.tobytes())
        return buf.getvalue()

    async def _prepare_audio(self, msg_id: str, text: str, clip_path: Path | None = None) -> bool:
        if self.audio_mode == "off" or (not text.strip() and clip_path is None):
            return False
        if clip_path is not None and clip_path.is_file():
            if self.audio_mode in ("pc", "both"):
                try:
                    self.tts.play_wav_file(clip_path)
                except Exception as exc:
                    log.warning("PC movie clip playback failed: %s", exc)
            if self.audio_mode in ("phone", "both"):
                try:
                    wav = await asyncio.to_thread(clip_path.read_bytes)
                    if wav:
                        self.audio_cache[msg_id] = wav
                        while len(self.audio_cache) > MAX_AUDIO_CACHE:
                            self.audio_cache.popitem(last=False)
                        return True
                except Exception as exc:
                    log.warning("Phone movie clip read failed: %s", exc)
            return False

        if self.audio_mode in ("pc", "both"):
            try:
                sess = self.tts.start_streaming_session()
                sess.push(text)
                sess.finish()
            except Exception as exc:
                log.warning("PC TTS playback failed: %s", exc)
        if self.audio_mode in ("phone", "both"):
            try:
                wav = await asyncio.to_thread(self._synthesize_wav_sync, text)
                if wav:
                    self.audio_cache[msg_id] = wav
                    while len(self.audio_cache) > MAX_AUDIO_CACHE:
                        self.audio_cache.popitem(last=False)
                    return True
            except Exception as exc:
                log.warning("Phone WAV synthesis failed: %s", exc)
        return False

    async def _notify_phonebox(self, title: str, body: str) -> None:
        if self._http_client is None or self._http_client.closed:
            return
        try:
            async with self._http_client.post(
                f"{PHONEBOX_LOCAL_URL}/api/notify",
                json={"title": title, "body": body[:240], "wake": True},
                timeout=ClientTimeout(total=3),
            ):
                pass
        except Exception:
            pass

    async def _on_safety_request(self, item: PendingConfirmation) -> None:
        await self._notify_phonebox(
            f"Д.Ж.А.Р.В.И.С.: подтверждение ({item.action})",
            item.details,
        )

    def _is_authorized(self, request: web.Request) -> bool:
        auth = request.headers.get("Authorization", "")
        provided = auth[7:].strip() if auth.startswith("Bearer ") else request.query.get("token", "")
        return bool(provided) and hmac.compare_digest(provided, self.token)

    def _pending_list(self) -> list[dict[str, str]]:
        return [
            {
                "confirm_id": item.confirm_id,
                "action": item.action,
                "details": item.details,
                "source": item.source,
            }
            for item in self.core.safety._pending.values()
        ]

    def _clean_spoken_text(self, text: str) -> str:
        stripped = WAKE_STRIP_RE.sub("", text.strip()).strip()
        return stripped or text.strip()

    async def _execute_and_record(self, text: str, *, source: str = "phonebox") -> dict[str, Any]:
        cleaned = self._clean_spoken_text(text)
        msg_id = uuid.uuid4().hex[:10]
        user_msg = {"id": msg_id + "-u", "role": "user", "text": cleaned, "ts": time.time()}
        bot_msg: dict[str, Any] = {
            "id": msg_id,
            "role": "jarvis",
            "text": "",
            "tier": "",
            "tools": [],
            "status": "running",
            "has_audio": False,
            "ts": time.time(),
        }
        self.messages.extend([user_msg, bot_msg])
        self.messages = self.messages[-MAX_MESSAGES:]

        async with self._cmd_lock:
            self.busy = True
            self.current_tool = ""
            self._active_tools = []
            try:
                def on_chunk(delta: str) -> None:
                    bot_msg["text"] += delta
                    bot_msg["tools"] = list(self._active_tools)

                resp = await self.core.handle_input(
                    cleaned,
                    source=source,
                    channel="voice",
                    on_text_chunk=on_chunk,
                )
                if resp.text and not bot_msg["text"].strip():
                    bot_msg["text"] = resp.text
                # Ensure Jarvis keeps his signature persona ("сэр") just like on PC
                final_text = bot_msg["text"].strip()
                if final_text and self.core.settings.assistant.use_sir:
                    title = self.core.settings.assistant.user_title.strip()
                    if title and title.lower() not in final_text.lower():
                        final_text = final_text.rstrip(".") + f", {title}."
                        bot_msg["text"] = final_text
                bot_msg["tier"] = resp.tier
                bot_msg["tools"] = list(self._active_tools)
                clip = resp.sound_clip or self.core.sound_pack.pick_for_tools(self._active_tools, cleaned)
                if clip is not None:
                    bot_msg["clip"] = clip.stem
                bot_msg["has_audio"] = await self._prepare_audio(msg_id, bot_msg["text"], clip_path=clip)
                bot_msg["status"] = "done"
            except Exception as exc:
                log.exception("PhoneBox command failed")
                bot_msg["text"] = f"Ошибка: {exc}"
                bot_msg["status"] = "error"
            finally:
                self.busy = False
                self.current_tool = ""
        return bot_msg

    async def handle_health(self, _request: web.Request) -> web.Response:
        return web.json_response({"ok": True})

    async def handle_index(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        return web.Response(
            text=html,
            content_type="text/html",
            charset="utf-8",
            headers={"Cache-Control": "no-store"},
        )

    async def handle_state(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        self._sync_from_phonebox()
        return web.json_response(
            {
                "busy": self.busy,
                "current_tool": self.current_tool,
                "audio_mode": self.audio_mode,
                "theme": self.theme,
                "pending": self._pending_list(),
                "messages": self.messages[-MAX_MESSAGES:],
            },
            headers={"Cache-Control": "no-store"},
        )

    async def handle_theme(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("JSON object expected")
        except Exception as exc:
            return web.json_response({"error": f"Bad request: {exc}"}, status=400)

        preset = str(body.get("preset", self.theme.get("preset", "custom")))
        next_theme = dict(self.theme)
        if preset in PRESETS:
            pr = PRESETS[preset]
            next_theme.update(
                {
                    "preset": preset,
                    "pb_theme": pr["pb_theme"],
                    "accent": pr["accent"],
                    "env": pr["env"],
                }
            )
        else:
            next_theme["preset"] = "custom"

        if "pb_theme" in body:
            pbt = str(body["pb_theme"])
            if pbt not in ALLOWED_PHONEBOX_THEMES:
                return web.json_response({"error": "Invalid PhoneBox theme"}, status=400)
            next_theme["pb_theme"] = pbt
        if "accent" in body:
            acc = str(body["accent"])
            if not HEX_COLOR_RE.match(acc):
                return web.json_response({"error": "Invalid accent color"}, status=400)
            next_theme["accent"] = acc
        if "env" in body:
            env = str(body["env"])
            if env not in ALLOWED_ENVS:
                return web.json_response({"error": "Invalid environment"}, status=400)
            next_theme["env"] = env

        next_theme.update(derive_palette(next_theme["accent"]))
        self.theme = next_theme
        self._save_theme()
        synced = False
        try:
            synced = await asyncio.to_thread(push_theme_to_phonebox, self.theme)
            if PHONEBOX_CONFIG.exists():
                self._last_pb_mtime = PHONEBOX_CONFIG.stat().st_mtime
        except Exception as exc:
            log.warning("Failed to push theme to PhoneBox: %s", exc)
        return web.json_response({"ok": True, "theme": self.theme, "phonebox_synced": synced})

    async def handle_audio(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        msg_id = request.match_info.get("msg_id", "")
        wav = self.audio_cache.get(msg_id)
        if not wav:
            return web.json_response({"error": "Audio not found"}, status=404)
        return web.Response(
            body=wav,
            content_type="audio/wav",
            headers={"Cache-Control": "no-store"},
        )

    async def handle_audio_mode(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            mode = str(body.get("mode", "")).strip()
        except Exception:
            mode = ""
        if mode not in ALLOWED_AUDIO_MODES:
            return web.json_response({"error": "Invalid audio mode"}, status=400)
        self.audio_mode = mode
        return web.json_response({"ok": True, "audio_mode": self.audio_mode})

    async def handle_command(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("JSON object expected")
        except Exception as exc:
            return web.json_response({"error": f"Bad request: {exc}"}, status=400)

        text = str(body.get("text", "")).strip()
        if not text:
            return web.json_response({"error": "Команда не может быть пустой"}, status=400)
        if len(text) > MAX_CMD_LEN:
            return web.json_response({"error": "Команда слишком длинная"}, status=400)

        if self._cmd_lock.locked():
            handled, approved = self.core.safety.try_resolve_text(text, by="phonebox")
            if handled:
                return web.json_response({"ok": True, "safety_resolved": True, "approved": approved})
            return web.json_response({"error": "Джарвис уже выполняет предыдущую команду"}, status=409)

        asyncio.create_task(self._execute_and_record(text, source="phonebox"))
        return web.json_response({"ok": True})

    async def handle_ha_conversation(self, request: web.Request) -> web.Response:
        """Home Assistant-compatible endpoint used by PhoneBox's native Android mic widget."""
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("JSON object expected")
        except Exception as exc:
            return web.json_response({"error": f"Bad request: {exc}"}, status=400)

        text = str(body.get("text", "")).strip()
        if not text:
            return web.json_response({"error": "Empty text"}, status=400)

        if self._cmd_lock.locked():
            handled, approved = self.core.safety.try_resolve_text(text, by="phonebox_voice")
            if handled:
                reply = "Подтверждение принято, сэр." if approved else "Действие отменено, сэр."
                return web.json_response(
                    {"response": {"response_type": "action_done", "speech": {"plain": {"speech": reply}}}}
                )
            return web.json_response(
                {"response": {"response_type": "error", "speech": {"plain": {"speech": "Секунду, сэр, я ещё занят."}}}}
            )

        bot_msg = await self._execute_and_record(text, source="phonebox_voice")
        reply_text = bot_msg.get("text") or "Готово, сэр."
        return web.json_response(
            {
                "response": {
                    "response_type": "action_done" if bot_msg.get("status") == "done" else "error",
                    "speech": {"plain": {"speech": reply_text}},
                }
            }
        )

    async def handle_confirm(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("JSON object expected")
        except Exception as exc:
            return web.json_response({"error": f"Bad request: {exc}"}, status=400)

        confirm_id = body.get("confirm_id") or None
        approved = bool(body.get("approved", False))
        ok = self.core.safety.resolve(confirm_id, approved, by="phonebox")
        return web.json_response({"ok": ok, "approved": approved})

    async def handle_clear(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if not self.busy:
            self.messages.clear()
            self.audio_cache.clear()
        return web.json_response({"ok": True})

    def create_app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/health", self.handle_health)
        app.router.add_get("/", self.handle_index)
        app.router.add_get("/index.html", self.handle_index)
        app.router.add_get("/api/state", self.handle_state)
        app.router.add_get("/api/audio/{msg_id}", self.handle_audio)
        app.router.add_post("/api/audio-mode", self.handle_audio_mode)
        app.router.add_post("/api/theme", self.handle_theme)
        app.router.add_post("/api/command", self.handle_command)
        app.router.add_post("/api/conversation/process", self.handle_ha_conversation)
        app.router.add_post("/api/confirm", self.handle_confirm)
        app.router.add_post("/api/clear", self.handle_clear)
        return app


async def run_server() -> None:
    settings = load_settings()
    setup_logging(
        level=settings.logging.level,
        log_file=settings.resolve_path("logs/jarvis_phonebox.log"),
    )
    core = JarvisCore(settings)
    await core.init()
    tts = JarvisTTS(settings)

    token = load_or_create_token()
    bridge = JarvisPhoneBoxBridge(core, tts, token)
    bridge._http_client = ClientSession()

    app = bridge.create_app()
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, HOST, PORT)
    await site.start()
    log.info("J.A.R.V.I.S. PhoneBox voice bridge listening on http://%s:%d", HOST, PORT)

    stop_ev = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_ev.set)

    try:
        await stop_ev.wait()
    finally:
        await runner.cleanup()
        if bridge._http_client and not bridge._http_client.closed:
            await bridge._http_client.close()
        tts.stop()
        await core.shutdown()


def main() -> None:
    asyncio.run(run_server())


if __name__ == "__main__":
    main()
