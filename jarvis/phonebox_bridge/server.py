#!/usr/bin/env python3
"""PhoneBox HTTP + Voice + Multi-Device Mesh + Multi-Provider AI bridge for J.A.R.V.I.S."""

from __future__ import annotations

import asyncio
import hmac
import io
import json
import logging
import os
import re
import secrets
import signal
import socket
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

from jarvis.config import AIProviderConfig, load_settings, save_settings, upsert_env_secret
from jarvis.core.engine import JarvisCore
from jarvis.core.local_llm_setup import (
    discover_local_llm_servers,
    extract_host_from_url,
    warmup_local_model,
)
from jarvis.core.mesh import MeshDiscoveryResponder, read_local_clipboard, write_local_clipboard
from jarvis.core.safety import PendingConfirmation
from jarvis.core.theme_manager import (
    ALLOWED_ENVS,
    ALLOWED_PHONEBOX_THEMES,
    HEX_COLOR_RE,
    PRESETS,
    THEME_DIR,
    build_theme,
    load_theme,
    save_theme,
    theme_mtime,
)
from jarvis.logger import setup_logging
from jarvis.phonebox_bridge.theme_sync import (
    PHONEBOX_CONFIG,
    push_theme_to_phonebox,
    read_phonebox_display,
)
from jarvis.ui.island_ipc import get_socket_path, get_state_path
from jarvis.voice.tts import JarvisTTS, sanitize_for_speech

log = logging.getLogger("jarvis.phonebox")

HOST = os.environ.get("JARVIS_PHONEBOX_HOST", "0.0.0.0")
PORT = int(os.environ.get("JARVIS_PHONEBOX_PORT", "8777"))
PHONEBOX_LOCAL_URL = os.environ.get("PHONEBOX_LOCAL_URL", "http://127.0.0.1:8765")
TOKEN_DIR = THEME_DIR
TOKEN_FILE = TOKEN_DIR / "token"
STATIC_DIR = Path(__file__).resolve().parent
MAX_CMD_LEN = 4000
MAX_MESSAGES = 36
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


def _send_local_ipc(cmd: str) -> dict[str, Any]:
    """Send a fast control command ('ptt' | 'stop' | 'ping') to the running Jarvis Desktop/Voice daemon."""
    sock_path = get_socket_path()
    if not sock_path.exists():
        return {"ok": False, "error": "Голосовой демон Джарвиса не запущен на этом устройстве."}
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(1.8)
            s.connect(str(sock_path))
            s.sendall((json.dumps({"cmd": cmd, "args": []}) + "\n").encode("utf-8"))
            raw = s.recv(4096).decode("utf-8", errors="ignore").strip()
            if raw:
                return json.loads(raw)
            return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": f"Нет ответа от голосового ядра: {exc}"}


def _read_local_voice_state() -> dict[str, Any]:
    """Read live voice daemon state (listening / thinking / speaking / audio_level) from island IPC JSON."""
    p = get_state_path()
    try:
        if not p.exists():
            return {"alive": False, "state": "offline", "status": "", "audio_level": 0.0}
        data = json.loads(p.read_text(encoding="utf-8"))
        return {
            "alive": bool(data.get("alive")),
            "state": str(data.get("state", "offline")),
            "drop_down": bool(data.get("drop_down")),
            "status": str(data.get("status", "")),
            "audio_level": float(data.get("audio_level", 0.0) or 0.0),
            "last_reply": str(data.get("last_reply", "")),
        }
    except Exception:
        return {"alive": False, "state": "offline", "status": "", "audio_level": 0.0}


class JarvisPhoneBoxBridge:
    def __init__(self, core: JarvisCore, tts: JarvisTTS, token: str) -> None:
        self.core = core
        self.tts = tts
        self.token = token
        self.messages: list[dict[str, Any]] = []
        self.audio_cache: OrderedDict[str, bytes] = OrderedDict()
        self.audio_mode: str = "phone"  # phone | pc | both | off
        self.target_device: str = core.settings.node.default_target or "local"
        self._last_pb_mtime: float = PHONEBOX_CONFIG.stat().st_mtime if PHONEBOX_CONFIG.exists() else 0.0
        self._last_theme_mtime: float = theme_mtime()
        self._last_db_msg_id: int = 0
        self.theme: dict[str, Any] = load_theme()
        self.busy: bool = False
        self.current_tool: str = ""
        self._active_tools: list[str] = []
        self._cmd_lock = asyncio.Lock()
        self._http_client: ClientSession | None = None

        self.core.on_tool_status = self._on_tool_status
        self.core.safety.register_notifier(self._on_safety_request)

    async def bootstrap_history(self) -> None:
        try:
            rows = await self.core.memory.get_recent_messages(limit=12)
            for r in rows:
                rid = int(r.get("id", 0))
                if rid > self._last_db_msg_id:
                    self._last_db_msg_id = rid
                role = "user" if r.get("role") == "user" else "jarvis"
                self.messages.append(
                    {
                        "id": f"db-{rid}",
                        "role": role,
                        "text": str(r.get("content", "")),
                        "source": str(r.get("source", "desktop")),
                        "node": self.core.settings.node.name,
                        "tier": "",
                        "tools": [],
                        "status": "done",
                        "has_audio": False,
                        "ts": time.time(),
                    }
                )
            self.messages = self.messages[-MAX_MESSAGES:]
        except Exception as exc:
            log.debug("History seed skipped: %s", exc)

    async def _sync_external_messages(self) -> None:
        if self.busy:
            return
        try:
            rows = await self.core.memory.get_recent_messages(limit=8)
            for r in rows:
                rid = int(r.get("id", 0))
                if rid <= self._last_db_msg_id:
                    continue
                self._last_db_msg_id = rid
                src = str(r.get("source", ""))
                if src.startswith("phonebox") or src.startswith("mesh:"):
                    continue
                role = "user" if r.get("role") == "user" else "jarvis"
                self.messages.append(
                    {
                        "id": f"db-{rid}",
                        "role": role,
                        "text": str(r.get("content", "")),
                        "source": src or "desktop",
                        "node": self.core.settings.node.name,
                        "tier": "",
                        "tools": [],
                        "status": "done",
                        "has_audio": False,
                        "ts": time.time(),
                    }
                )
            self.messages = self.messages[-MAX_MESSAGES:]
        except Exception:
            pass

    def _sync_theme_files(self) -> None:
        # 1. Shared theme.json (updated by Desktop HUD or Mesh peer)
        try:
            t_mt = theme_mtime()
            if t_mt > self._last_theme_mtime:
                self._last_theme_mtime = t_mt
                loaded = load_theme()
                if (
                    loaded.get("accent") != self.theme.get("accent")
                    or loaded.get("env") != self.theme.get("env")
                    or loaded.get("preset") != self.theme.get("preset")
                    or loaded.get("pb_theme") != self.theme.get("pb_theme")
                ):
                    self.theme = loaded
                    return
        except Exception:
            pass

        # 2. PhoneBox Settings config.json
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
            if pb_theme != self.theme.get("pb_theme") or accent.lower() != str(self.theme.get("accent", "")).lower():
                self.theme = save_theme(
                    build_theme(
                        {"preset": "custom", "pb_theme": pb_theme, "accent": accent},
                        base=self.theme,
                        source="phonebox_settings",
                    )
                )
                self._last_theme_mtime = theme_mtime()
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
        if not provided:
            return False
        if hmac.compare_digest(provided, self.token):
            return True
        mesh_tok = (self.core.settings.mesh_token or "").strip()
        if mesh_tok and hmac.compare_digest(provided, mesh_tok):
            return True
        return False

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

    async def _execute_and_record(
        self,
        text: str,
        *,
        source: str = "phonebox",
        target: str | None = None,
    ) -> dict[str, Any]:
        cleaned = self._clean_spoken_text(text)
        effective_target = (target or self.target_device or "local").strip().lower()
        msg_id = uuid.uuid4().hex[:10]

        if effective_target in ("local", "", self.core.settings.node.id.lower()):
            nl_target, nl_cmd = self.core.mesh.extract_target_device(cleaned)
            if nl_target and nl_target != "local":
                effective_target = nl_target
                cleaned = nl_cmd
            elif nl_target == "local" and nl_cmd:
                cleaned = nl_cmd

        peer = None if effective_target in ("local", "all", self.core.settings.node.id.lower()) else self.core.mesh.resolve_peer(effective_target)
        target_label = (
            "Все устройства"
            if effective_target == "all"
            else (peer.name if peer is not None else self.core.settings.node.name)
        )

        user_msg = {
            "id": msg_id + "-u",
            "role": "user",
            "text": cleaned,
            "source": source,
            "node": target_label,
            "ts": time.time(),
        }
        bot_msg: dict[str, Any] = {
            "id": msg_id,
            "role": "jarvis",
            "text": "",
            "source": source,
            "node": target_label,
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
                if effective_target == "all" or peer is not None:
                    self.current_tool = f"mesh:{target_label}"
                    res = await self.core.mesh.dispatch_command(effective_target, cleaned, source=source)
                    if res.get("ok"):
                        bot_msg["text"] = str(res.get("reply") or "Выполнено, сэр.")
                        bot_msg["tier"] = str(res.get("tier") or "MESH")
                        bot_msg["tools"] = list(res.get("tools") or [f"mesh:{target_label}"])
                        bot_msg["has_audio"] = await self._prepare_audio(msg_id, bot_msg["text"])
                        bot_msg["status"] = "done"
                    else:
                        bot_msg["text"] = str(res.get("error") or f"Не удалось связаться с {target_label}.")
                        bot_msg["status"] = "error"
                else:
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

    # ── Core PhoneBox Endpoints ───────────────────────────────────────────

    async def handle_health(self, _request: web.Request) -> web.Response:
        return web.json_response(
            {
                "ok": True,
                "node_id": self.core.settings.node.id,
                "node_name": self.core.settings.node.name,
                "llm": self.core.llm.get_status()["badge"],
            }
        )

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
        self._sync_theme_files()
        llm_status = self.core.llm.get_status()
        nodes = await self.core.mesh.list_nodes(llm_status=llm_status, theme=self.theme)
        return web.json_response(
            {
                "busy": self.busy,
                "current_tool": self.current_tool,
                "audio_mode": self.audio_mode,
                "target_device": self.target_device,
                "theme": self.theme,
                "presets": PRESETS,
                "llm": llm_status,
                "node": nodes[0] if nodes else {},
                "nodes": nodes,
                "pending": self._pending_list(),
                "messages": self.messages[-MAX_MESSAGES:],
            },
            headers={"Cache-Control": "no-store"},
        )

    async def handle_listen(self, request: web.Request) -> web.Response:
        """Triggered by tapping the spinning Arc Reactor on PhoneBox — wakes Jarvis voice listening immediately."""
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        res = await asyncio.to_thread(_send_local_ipc, "ptt")
        if res.get("ok"):
            return web.json_response({"ok": True, "voice": _read_local_voice_state()})
        return web.json_response({"ok": False, "error": res.get("error", "Voice daemon offline")}, status=503)

    async def handle_stop(self, request: web.Request) -> web.Response:
        """Stop active voice listening/speaking immediately."""
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        self.tts.stop()
        res = await asyncio.to_thread(_send_local_ipc, "stop")
        return web.json_response({"ok": True, "ipc": res, "voice": _read_local_voice_state()})

    async def _apply_and_sync_theme(
        self,
        body: dict[str, Any],
        *,
        source: str = "phonebox",
        propagate: bool = True,
    ) -> tuple[dict[str, Any], bool, list[str]]:
        if "pb_theme" in body and str(body["pb_theme"]) not in ALLOWED_PHONEBOX_THEMES:
            raise ValueError("Invalid PhoneBox theme")
        if "accent" in body and not HEX_COLOR_RE.match(str(body["accent"])):
            raise ValueError("Invalid accent color")
        if "env" in body and str(body["env"]) not in ALLOWED_ENVS:
            raise ValueError("Invalid environment")

        next_theme = build_theme(body, base=self.theme, source=source)
        # Never get stuck on green-locked terminal when user picks a color/preset
        if next_theme.get("pb_theme") == "terminal":
            next_theme["pb_theme"] = "depth"
        self.theme = save_theme(next_theme)
        self._last_theme_mtime = theme_mtime()

        synced = False
        try:
            synced = await asyncio.to_thread(push_theme_to_phonebox, self.theme)
            if PHONEBOX_CONFIG.exists():
                self._last_pb_mtime = PHONEBOX_CONFIG.stat().st_mtime
        except Exception as exc:
            log.warning("Failed to push theme to PhoneBox: %s", exc)

        mesh_synced: list[str] = []
        if propagate:
            try:
                mesh_synced = await self.core.mesh.broadcast_theme(self.theme)
            except Exception as exc:
                log.debug("Mesh theme broadcast skipped: %s", exc)

        return self.theme, synced, mesh_synced

    async def handle_theme(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("JSON object expected")
            theme, synced, mesh_synced = await self._apply_and_sync_theme(
                body,
                source=str(body.get("source") or "phonebox"),
                propagate=bool(body.get("propagate", True)),
            )
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"error": f"Theme update failed: {exc}"}, status=500)

        return web.json_response(
            {
                "ok": True,
                "theme": theme,
                "phonebox_synced": synced,
                "mesh_synced": mesh_synced,
            }
        )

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

    async def handle_target(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            target = str(body.get("target", "local")).strip().lower() or "local"
        except Exception:
            return web.json_response({"error": "Bad request"}, status=400)
        if target not in ("local", "all", self.core.settings.node.id.lower()):
            if self.core.mesh.resolve_peer(target) is None:
                return web.json_response({"error": f"Устройство '{target}' не найдено"}, status=404)
        self.target_device = target
        return web.json_response({"ok": True, "target_device": self.target_device})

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
        target = body.get("target")
        if not text:
            return web.json_response({"error": "Команда не может быть пустой"}, status=400)
        if len(text) > MAX_CMD_LEN:
            return web.json_response({"error": "Команда слишком длинная"}, status=400)

        if self._cmd_lock.locked():
            handled, approved = self.core.safety.try_resolve_text(text, by="phonebox")
            if handled:
                return web.json_response({"ok": True, "safety_resolved": True, "approved": approved})
            return web.json_response({"error": "Джарвис уже выполняет предыдущую команду"}, status=409)

        asyncio.create_task(
            self._execute_and_record(
                text,
                source="phonebox",
                target=str(target) if target else None,
            )
        )
        return web.json_response({"ok": True})

    async def handle_ha_conversation(self, request: web.Request) -> web.Response:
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

    # ── Universal AI Providers & Local Qwen 4 Endpoints ───────────────────

    async def handle_providers_get(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        return web.json_response({"ok": True, "llm": self.core.llm.get_status()}, headers={"Cache-Control": "no-store"})

    async def handle_providers_post(self, request: web.Request) -> web.Response:
        """Add, edit, activate, toggle, or remove any AI API provider (Qwen 4, DeepSeek, OpenRouter, Gemini, Groq)."""
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("JSON object expected")
        except Exception as exc:
            return web.json_response({"error": f"Bad request: {exc}"}, status=400)

        action = str(body.get("action", "upsert")).strip().lower()
        s = self.core.settings

        if action == "activate":
            pid = str(body.get("id", "auto")).strip() or "auto"
            s.llm.active_provider_id = pid
            save_settings(s)
            self.core.apply_settings_update()
            return web.json_response({"ok": True, "llm": self.core.llm.get_status()})

        if action == "remove":
            pid = str(body.get("id", "")).strip()
            if pid in ("qwen4_local", "gemini_cloud", "groq_cloud"):
                return web.json_response({"error": "Встроенный провайдер нельзя удалить, его можно отключить."}, status=400)
            s.llm.providers = [p for p in s.llm.providers if p.id != pid]
            if s.llm.active_provider_id == pid:
                s.llm.active_provider_id = "auto"
            save_settings(s)
            self.core.apply_settings_update()
            return web.json_response({"ok": True, "llm": self.core.llm.get_status()})

        if action == "toggle":
            pid = str(body.get("id", "")).strip()
            enabled = bool(body.get("enabled", True))
            if pid == "qwen4_local":
                s.local_llm.enabled = enabled
            found = False
            for p in s.llm.providers:
                if p.id == pid:
                    p.enabled = enabled
                    found = True
                    break
            if not found and pid != "qwen4_local":
                for eff in s.effective_providers():
                    if eff.id == pid:
                        eff.enabled = enabled
                        s.llm.providers.append(eff)
                        break
            save_settings(s)
            self.core.apply_settings_update()
            return web.json_response({"ok": True, "llm": self.core.llm.get_status()})

        # action == "upsert"
        name = str(body.get("name", "")).strip() or "Custom AI"
        raw_id = str(body.get("id", "")).strip().lower()
        pid = re.sub(r"[^a-z0-9_-]", "_", raw_id) if raw_id else re.sub(r"[^a-z0-9_-]", "_", name.lower())[:24]
        pid = pid.strip("_") or f"api_{uuid.uuid4().hex[:6]}"
        kind = str(body.get("kind", "openai_compatible")).strip().lower()
        if kind not in ("openai_compatible", "gemini", "groq"):
            return web.json_response({"error": "Поддерживаются типы: openai_compatible, gemini, groq"}, status=400)

        base_url = str(body.get("base_url", "")).strip()
        model = str(body.get("model", "")).strip() or ("qwen4" if kind == "openai_compatible" else "")
        vision_model = str(body.get("vision_model", "")).strip()
        priority = int(body.get("priority", 5 if pid == "qwen4_local" else 10))
        enabled = bool(body.get("enabled", True))
        disable_thinking = bool(body.get("disable_thinking", True))
        api_key_env = str(body.get("api_key_env", "")).strip().upper()
        raw_secret = str(body.get("api_key", "")).strip()

        if raw_secret:
            if not api_key_env:
                if kind == "gemini":
                    api_key_env = "GEMINI_API_KEY"
                elif kind == "groq":
                    api_key_env = "GROQ_API_KEY"
                elif pid == "qwen4_local":
                    api_key_env = "LOCAL_LLM_API_KEY"
                else:
                    api_key_env = f"AI_API_KEY_{re.sub(r'[^A-Z0-9]', '_', pid.upper())}"
            try:
                api_key_env = upsert_env_secret(api_key_env, raw_secret)
            except ValueError as exc:
                return web.json_response({"error": str(exc)}, status=400)
            if api_key_env == "GEMINI_API_KEY":
                s.gemini_api_key = raw_secret
            elif api_key_env == "GROQ_API_KEY":
                s.groq_api_key = raw_secret
            elif api_key_env == "LOCAL_LLM_API_KEY":
                s.local_llm_api_key = raw_secret

        entry = AIProviderConfig(
            id=pid,
            name=name,
            kind=kind,  # type: ignore[arg-type]
            base_url=base_url,
            model=model,
            vision_model=vision_model,
            api_key_env=api_key_env,
            enabled=enabled,
            priority=priority,
            disable_thinking=disable_thinking,
        )

        # Keep local_llm shorthand synced when editing qwen4_local
        if pid == "qwen4_local":
            s.local_llm.enabled = enabled
            s.local_llm.provider_name = name
            s.local_llm.base_url = base_url
            s.local_llm.model = model or "qwen4"
            s.local_llm.vision_model = vision_model
            s.local_llm.disable_thinking = disable_thinking

        replaced = False
        new_list: list[AIProviderConfig] = []
        for existing in s.llm.providers:
            if existing.id == pid:
                new_list.append(entry)
                replaced = True
            else:
                new_list.append(existing)
        if not replaced:
            new_list.append(entry)
        s.llm.providers = new_list

        if body.get("make_primary"):
            s.llm.active_provider_id = pid

        save_settings(s)
        self.core.apply_settings_update()
        return web.json_response({"ok": True, "provider": entry.model_dump(), "llm": self.core.llm.get_status()})

    async def handle_providers_test(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        body: dict[str, Any] = {}
        try:
            if request.can_read_body:
                raw = await request.json()
                if isinstance(raw, dict):
                    body = raw
        except Exception:
            pass
        ok, ms, detail, models = await self.core.llm.ping_provider(
            provider_id=str(body.get("id", "")).strip() or None,
            kind=str(body.get("kind", "openai_compatible")).strip().lower(),
            base_url=str(body.get("base_url", "")).strip(),
            api_key=str(body.get("api_key", "")).strip() if "api_key" in body and str(body.get("api_key", "")).strip() else None,
        )
        return web.json_response(
            {"ok": ok, "latency_ms": ms, "detail": detail, "models": models, "llm": self.core.llm.get_status()}
        )

    async def handle_llm_config(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("JSON object expected")
        except Exception as exc:
            return web.json_response({"error": f"Bad request: {exc}"}, status=400)

        cfg = self.core.settings.local_llm
        if "enabled" in body:
            cfg.enabled = bool(body["enabled"])
        if "base_url" in body:
            cfg.base_url = str(body["base_url"]).strip()
        if "model" in body and str(body["model"]).strip():
            cfg.model = str(body["model"]).strip()
        if "vision_model" in body:
            cfg.vision_model = str(body["vision_model"]).strip()
        if "provider_name" in body and str(body["provider_name"]).strip():
            cfg.provider_name = str(body["provider_name"]).strip()
        if "fallback_to_cloud" in body:
            cfg.fallback_to_cloud = bool(body["fallback_to_cloud"])

        save_settings(self.core.settings)
        self.core.apply_settings_update()
        return web.json_response({"ok": True, "llm": self.core.llm.get_status()})

    async def handle_llm_test(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        base_url = None
        try:
            if request.can_read_body:
                body = await request.json()
                if isinstance(body, dict) and body.get("base_url"):
                    base_url = str(body["base_url"]).strip()
        except Exception:
            pass
        ok, ms, detail, models = await self.core.llm.ping_local_llm(base_url_override=base_url)
        return web.json_response(
            {"ok": ok, "latency_ms": ms, "detail": detail, "models": models, "llm": self.core.llm.get_status()}
        )

    async def handle_providers_autodiscover(self, request: web.Request) -> web.Response:
        """Scan localhost, configured Mesh peer hosts, and optional extra hosts for local Qwen/Ollama/vLLM/llama.cpp."""
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        extra_hosts: list[str] = []
        scan_lan = True
        try:
            if request.can_read_body:
                body = await request.json()
                if isinstance(body, dict):
                    if isinstance(body.get("hosts"), list):
                        extra_hosts.extend(str(h).strip() for h in body["hosts"] if str(h).strip())
                    if "scan_lan" in body:
                        scan_lan = bool(body["scan_lan"])
        except Exception:
            pass

        for peer in self.core.settings.node.peers:
            h = extract_host_from_url(peer.url)
            if h:
                extra_hosts.append(h)

        if scan_lan:
            try:
                lan_nodes = await self.core.mesh.discover_lan_nodes(timeout_sec=0.8)
                for n in lan_nodes:
                    if n.get("ip"):
                        extra_hosts.append(str(n["ip"]))
            except Exception:
                pass

        servers = await discover_local_llm_servers(extra_hosts=extra_hosts)
        return web.json_response({"ok": True, "servers": servers})

    async def handle_providers_warmup(self, request: web.Request) -> web.Response:
        """Pre-load the configured local Qwen model into GPU VRAM so the next voice command is instant."""
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        body: dict[str, Any] = {}
        try:
            if request.can_read_body:
                raw = await request.json()
                if isinstance(raw, dict):
                    body = raw
        except Exception:
            pass

        base_url = str(body.get("base_url", "")).strip() or self.core.settings.effective_local_llm_url
        model = str(body.get("model", "")).strip() or self.core.settings.effective_local_llm_model
        api_key = str(body.get("api_key", "")).strip() or self.core.settings.local_llm_api_key
        if not base_url:
            return web.json_response(
                {"ok": False, "error": "Сначала укажите адрес локального Qwen (например http://192.168.1.50:11434/v1)."},
                status=400,
            )
        ok, ms, detail = await warmup_local_model(base_url, model, api_key=api_key)
        if ok:
            self.core.llm.clear_provider_cooldown()
        return web.json_response(
            {"ok": ok, "latency_ms": ms, "detail": detail, "llm": self.core.llm.get_status()}
        )

    # ── Multi-Device Mesh Endpoints ───────────────────────────────────────

    async def handle_mesh_info(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        self._sync_theme_files()
        return web.json_response(
            self.core.mesh.local_node_info(
                llm_status=self.core.llm.get_status(),
                theme=self.theme,
            ),
            headers={"Cache-Control": "no-store"},
        )

    async def handle_mesh_nodes(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        refresh = request.query.get("refresh", "0") in ("1", "true", "yes")
        nodes = await self.core.mesh.list_nodes(
            force_refresh=refresh,
            llm_status=self.core.llm.get_status(),
            theme=self.theme,
        )
        return web.json_response({"ok": True, "nodes": nodes}, headers={"Cache-Control": "no-store"})

    async def handle_mesh_command(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("JSON object expected")
        except Exception as exc:
            return web.json_response({"error": f"Bad request: {exc}"}, status=400)

        text = str(body.get("text", "")).strip()
        target = str(body.get("target", "local")).strip().lower() or "local"
        src = str(body.get("source", "mesh:remote"))
        if not text:
            return web.json_response({"error": "Empty command"}, status=400)
        if len(text) > MAX_CMD_LEN:
            return web.json_response({"error": "Command too long"}, status=400)

        if target not in ("local", self.core.settings.node.id.lower()):
            res = await self.core.mesh.dispatch_command(target, text, source=src)
            status = 200 if res.get("ok") else 502
            return web.json_response(res, status=status)

        bot_msg = await self._execute_and_record(text, source=src, target="local")
        return web.json_response(
            {
                "ok": bot_msg.get("status") == "done",
                "node_id": self.core.settings.node.id,
                "node_name": self.core.settings.node.name,
                "reply": bot_msg.get("text", ""),
                "tier": bot_msg.get("tier", ""),
                "tools": bot_msg.get("tools", []),
            }
        )

    async def handle_mesh_theme(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("JSON object expected")
            theme_payload = body.get("theme") if isinstance(body.get("theme"), dict) else body
            propagate = bool(body.get("propagate", False))
            origin = str(body.get("origin_node") or "mesh")
            theme, synced, mesh_synced = await self._apply_and_sync_theme(
                theme_payload,
                source=f"mesh:{origin}",
                propagate=propagate,
            )
            return web.json_response(
                {"ok": True, "theme": theme, "phonebox_synced": synced, "mesh_synced": mesh_synced}
            )
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    async def handle_mesh_peers(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("JSON object expected")
        except Exception as exc:
            return web.json_response({"error": f"Bad request: {exc}"}, status=400)

        action = str(body.get("action", "upsert")).strip().lower()
        if action == "remove":
            peer_id = str(body.get("id", "")).strip()
            removed = self.core.mesh.remove_peer(peer_id)
            if self.target_device == peer_id.lower():
                self.target_device = "local"
            nodes = await self.core.mesh.list_nodes(force_refresh=True, llm_status=self.core.llm.get_status(), theme=self.theme)
            return web.json_response({"ok": removed, "nodes": nodes})

        peer_id = str(body.get("id", "")).strip() or "pc"
        name = str(body.get("name", "")).strip() or "Основной ПК"
        url = str(body.get("url", "")).strip()
        if not url:
            return web.json_response({"error": "Укажите URL узла (например http://192.168.1.50:8777)"}, status=400)
        aliases_raw = body.get("aliases")
        if isinstance(aliases_raw, str):
            aliases = [x.strip() for x in aliases_raw.split(",") if x.strip()]
        elif isinstance(aliases_raw, list):
            aliases = [str(x).strip() for x in aliases_raw if str(x).strip()]
        else:
            aliases = ["пк", "комп", "компьютер", "pc"] if peer_id.lower() == "pc" else []

        token_env = str(body.get("token_env", "")).strip().upper()
        raw_tok = str(body.get("token", "")).strip()
        if raw_tok:
            token_env = token_env or f"JARVIS_NODE_TOKEN_{re.sub(r'[^A-Z0-9]', '_', peer_id.upper())}"
            token_env = upsert_env_secret(token_env, raw_tok)

        caps_raw = body.get("capabilities")
        caps = [str(x).strip() for x in caps_raw] if isinstance(caps_raw, list) else ["desktop_control", "qwen4"]
        peer = self.core.mesh.upsert_peer(
            peer_id=peer_id,
            name=name,
            url=url,
            aliases=aliases,
            capabilities=caps,
            token_env=token_env,
            enabled=bool(body.get("enabled", True)),
        )
        nodes = await self.core.mesh.list_nodes(force_refresh=True, llm_status=self.core.llm.get_status(), theme=self.theme)
        return web.json_response({"ok": True, "peer": peer.model_dump(), "nodes": nodes})

    async def handle_mesh_clipboard_get(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        text = await asyncio.to_thread(read_local_clipboard)
        return web.json_response({"ok": True, "text": text, "node_id": self.core.settings.node.id})

    async def handle_mesh_clipboard_post(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            text = str(body.get("text", ""))
        except Exception:
            return web.json_response({"error": "Bad request"}, status=400)
        ok = await asyncio.to_thread(write_local_clipboard, text)
        return web.json_response({"ok": ok, "length": len(text)})

    async def handle_mesh_clipboard_sync(self, request: web.Request) -> web.Response:
        """Push local clipboard to a remote peer or pull clipboard from a remote peer."""
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("JSON object expected")
        except Exception as exc:
            return web.json_response({"error": f"Bad request: {exc}"}, status=400)

        target = str(body.get("target", "")).strip()
        direction = str(body.get("direction", "push")).strip().lower()
        if not target:
            return web.json_response({"error": "Укажите целевой узел"}, status=400)

        if direction == "pull":
            res = await self.core.mesh.pull_clipboard(target, write_local=True)
            return web.json_response(res, status=200 if res.get("ok") else 502)

        text = str(body.get("text", "")).strip() or await asyncio.to_thread(read_local_clipboard)
        if not text:
            return web.json_response({"ok": False, "error": "Локальный буфер обмена пуст."}, status=400)
        res = await self.core.mesh.push_clipboard(target, text)
        return web.json_response(res, status=200 if res.get("ok") else 502)

    async def handle_mesh_discover(self, request: web.Request) -> web.Response:
        """Discover other J.A.R.V.I.S. Omarchy nodes on the local network via UDP broadcast."""
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        discovered = await self.core.mesh.discover_lan_nodes(timeout_sec=1.4)
        return web.json_response(
            {
                "ok": True,
                "discovered": discovered,
                "pairing": self.core.mesh.get_pairing_info(),
            },
            headers={"Cache-Control": "no-store"},
        )

    async def handle_mesh_pair_info(self, request: web.Request) -> web.Response:
        """Return non-secret LAN pairing details (LAN IP, port, node ID) for easy setup."""
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        return web.json_response(
            {"ok": True, **self.core.mesh.get_pairing_info()},
            headers={"Cache-Control": "no-store"},
        )

    async def handle_mesh_memory_sync(self, request: web.Request) -> web.Response:
        if not self._is_authorized(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("JSON object expected")
        except Exception as exc:
            return web.json_response({"error": f"Bad request: {exc}"}, status=400)

        kind = str(body.get("kind", "note")).strip().lower()
        if kind == "fact":
            key = str(body.get("key", "")).strip()
            val = str(body.get("value", "")).strip()
            if not key:
                return web.json_response({"error": "key required"}, status=400)
            await self.core.memory.set_fact(key, val)
            return web.json_response({"ok": True, "kind": "fact"})

        title = str(body.get("title", "")).strip() or "Синхронизированная заметка"
        content = str(body.get("content", "")).strip()
        tags = str(body.get("tags", "")).strip()
        if not content:
            return web.json_response({"error": "content required"}, status=400)
        note_id = await self.core.memory.save_note(title=title, content=content, tags=tags)
        return web.json_response({"ok": True, "kind": "note", "note_id": note_id})

    def create_app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/health", self.handle_health)
        app.router.add_get("/", self.handle_index)
        app.router.add_get("/index.html", self.handle_index)
        app.router.add_get("/api/state", self.handle_state)
        app.router.add_post("/api/listen", self.handle_listen)
        app.router.add_post("/api/stop", self.handle_stop)
        app.router.add_get("/api/audio/{msg_id}", self.handle_audio)
        app.router.add_post("/api/audio-mode", self.handle_audio_mode)
        app.router.add_post("/api/target", self.handle_target)
        app.router.add_post("/api/theme", self.handle_theme)
        app.router.add_post("/api/command", self.handle_command)
        app.router.add_post("/api/conversation/process", self.handle_ha_conversation)
        app.router.add_post("/api/confirm", self.handle_confirm)
        app.router.add_post("/api/clear", self.handle_clear)
        # Universal AI Providers & Local Qwen 4 routes
        app.router.add_get("/api/providers", self.handle_providers_get)
        app.router.add_post("/api/providers", self.handle_providers_post)
        app.router.add_post("/api/providers/test", self.handle_providers_test)
        app.router.add_post("/api/providers/autodiscover", self.handle_providers_autodiscover)
        app.router.add_post("/api/providers/warmup", self.handle_providers_warmup)
        app.router.add_post("/api/llm/config", self.handle_llm_config)
        app.router.add_post("/api/llm/test", self.handle_llm_test)
        # Multi-device Mesh routes
        app.router.add_get("/api/mesh/info", self.handle_mesh_info)
        app.router.add_get("/api/mesh/nodes", self.handle_mesh_nodes)
        app.router.add_get("/api/mesh/pair-info", self.handle_mesh_pair_info)
        app.router.add_post("/api/mesh/discover", self.handle_mesh_discover)
        app.router.add_post("/api/mesh/command", self.handle_mesh_command)
        app.router.add_post("/api/mesh/theme", self.handle_mesh_theme)
        app.router.add_post("/api/mesh/peers", self.handle_mesh_peers)
        app.router.add_get("/api/mesh/clipboard", self.handle_mesh_clipboard_get)
        app.router.add_post("/api/mesh/clipboard", self.handle_mesh_clipboard_post)
        app.router.add_post("/api/mesh/clipboard/sync", self.handle_mesh_clipboard_sync)
        app.router.add_post("/api/mesh/memory/sync", self.handle_mesh_memory_sync)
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
    await bridge.bootstrap_history()
    bridge._http_client = ClientSession()

    discovery_responder = MeshDiscoveryResponder(core.settings)
    await discovery_responder.start()

    async def _mesh_heartbeat_loop() -> None:
        while True:
            try:
                await asyncio.sleep(20.0)
                discovery_responder.reload_settings(core.settings)
                await core.mesh.heartbeat_tick(llm_client=core.llm, theme=bridge.theme)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                log.debug("Mesh heartbeat tick skipped: %s", exc)

    heartbeat_task = asyncio.create_task(_mesh_heartbeat_loop())

    app = bridge.create_app()
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, HOST, PORT)
    await site.start()
    log.info(
        "J.A.R.V.I.S. PhoneBox + Mesh bridge [%s] listening on http://%s:%d",
        settings.node.id,
        HOST,
        PORT,
    )

    stop_ev = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_ev.set)

    try:
        await stop_ev.wait()
    finally:
        heartbeat_task.cancel()
        try:
            await heartbeat_task
        except asyncio.CancelledError:
            pass
        discovery_responder.stop()
        await runner.cleanup()
        if bridge._http_client and not bridge._http_client.closed:
            await bridge._http_client.close()
        tts.stop()
        await core.shutdown()


def main() -> None:
    asyncio.run(run_server())


if __name__ == "__main__":
    main()
