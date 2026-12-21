"""Omarchy Dynamic Island state publisher + Unix Domain Socket IPC server for J.A.R.V.I.S."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

log = logging.getLogger("jarvis.island_ipc")


def get_runtime_dir() -> Path:
    raw = os.environ.get("XDG_RUNTIME_DIR")
    if raw:
        p = Path(raw)
        if p.is_dir():
            return p
    return Path("/tmp")


def get_state_path() -> Path:
    return get_runtime_dir() / "jarvis-island.json"


def get_socket_path() -> Path:
    return get_runtime_dir() / "jarvis.ipc"


# Map Desktop HUD internal states -> Dynamic Island QML states
_STATE_MAP = {
    "STANDBY": "idle",
    "MUTED": "idle",
    "LISTENING": "listening",
    "PROCESSING": "thinking",
    "SPEAKING": "speaking",
    "CONFIRM": "awaiting_confirmation",
    "ERROR": "error",
    "OFFLINE": "offline",
}


class IslandIPCBridge:
    """Publishes atomic state JSON for Omarchy Dynamic Island and serves local IPC control commands."""

    def __init__(self, command_handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]) -> None:
        self._handler = command_handler
        self._state_path = get_state_path()
        self._socket_path = get_socket_path()
        self._server: asyncio.AbstractServer | None = None
        self._last_audio_write = 0.0

        self._state: dict[str, Any] = {
            "alive": False,
            "state": "offline",
            "drop_down": False,
            "status": "Ядро остановлено",
            "last_reply": "",
            "wake_word": True,
            "mic_muted": False,
            "sys_mic_muted": False,
            "audio_level": 0.0,
            "pending": None,
            "done_at": 0,
            "accent_hex": "#29d3ff",
            "theme_preset": "mark7",
            "theme_name": "Mark VII",
            "llm_badge": "",
            "node_name": "",
            "ts": int(time.time() * 1000),
        }

    def snapshot(self) -> dict[str, Any]:
        return dict(self._state)

    def _write_atomic(self) -> None:
        self._state["ts"] = int(time.time() * 1000)
        tmp = self._state_path.with_suffix(".json.tmp")
        try:
            tmp.write_text(json.dumps(self._state, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._state_path)
        except Exception as exc:
            log.debug("Failed to write island state JSON: %s", exc)

    def publish_online(self, *, wake_word: bool, mic_muted: bool) -> None:
        self._state["alive"] = True
        self._state["state"] = "idle"
        self._state["drop_down"] = False
        self._state["wake_word"] = wake_word
        self._state["mic_muted"] = mic_muted
        self._state["status"] = (
            "Микрофон выключен"
            if mic_muted
            else ("Жду команду «Джарвис», сэр." if wake_word else "Свободный режим активен")
        )
        self._write_atomic()

    def publish_offline(self) -> None:
        self._state["alive"] = False
        self._state["state"] = "offline"
        self._state["drop_down"] = False
        self._state["audio_level"] = 0.0
        self._state["pending"] = None
        self._state["status"] = "Ядро остановлено"
        self._write_atomic()

    def update(
        self,
        *,
        hud_state: str | None = None,
        drop_down: bool | None = None,
        status: str | None = None,
        last_reply: str | None = None,
        wake_word: bool | None = None,
        mic_muted: bool | None = None,
        pending: dict[str, str] | None = ...,  # type: ignore[assignment]
        accent_hex: str | None = None,
        theme_preset: str | None = None,
        theme_name: str | None = None,
        llm_badge: str | None = None,
        node_name: str | None = None,
        mark_done: bool = False,
    ) -> None:
        self._state["alive"] = True
        if hud_state is not None:
            mapped = _STATE_MAP.get(hud_state.upper(), "idle")
            self._state["state"] = mapped
            if mapped != "listening" and drop_down is None:
                self._state["drop_down"] = False
        if drop_down is not None:
            self._state["drop_down"] = bool(drop_down)
        if status is not None:
            self._state["status"] = status[:140]
        if last_reply is not None:
            self._state["last_reply"] = last_reply[:280]
        if wake_word is not None:
            self._state["wake_word"] = bool(wake_word)
        if mic_muted is not None:
            self._state["mic_muted"] = bool(mic_muted)
        if pending is not ...:
            self._state["pending"] = pending
        if accent_hex is not None:
            self._state["accent_hex"] = accent_hex
        if theme_preset is not None:
            self._state["theme_preset"] = theme_preset
        if theme_name is not None:
            self._state["theme_name"] = theme_name
        if llm_badge is not None:
            self._state["llm_badge"] = llm_badge[:48]
        if node_name is not None:
            self._state["node_name"] = node_name[:48]
        if mark_done:
            self._state["done_at"] = int(time.time() * 1000)
        self._write_atomic()

    def update_audio_level(self, level: float) -> None:
        if not self._state.get("alive"):
            return
        if self._state.get("state") not in ("listening", "speaking"):
            return
        now = time.monotonic()
        if (now - self._last_audio_write) < 0.08:
            return
        self._last_audio_write = now
        self._state["audio_level"] = round(max(0.0, min(1.0, float(level))), 3)
        self._write_atomic()

    async def start_server(self) -> None:
        if self._socket_path.exists():
            try:
                self._socket_path.unlink()
            except OSError:
                pass
        self._server = await asyncio.start_unix_server(self._handle_client, path=str(self._socket_path))
        try:
            os.chmod(self._socket_path, 0o600)
        except OSError:
            pass
        log.info("Dynamic Island IPC server listening at %s", self._socket_path)

    async def stop_server(self) -> None:
        if self._server is not None:
            self._server.close()
            try:
                await self._server.wait_closed()
            except Exception:
                pass
            self._server = None
        if self._socket_path.exists():
            try:
                self._socket_path.unlink()
            except OSError:
                pass
        self.publish_offline()

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw = await asyncio.wait_for(reader.readline(), timeout=2.5)
            if not raw:
                return
            req = json.loads(raw.decode("utf-8", errors="ignore"))
            if not isinstance(req, dict):
                resp = {"ok": False, "error": "invalid_request"}
            else:
                resp = await self._handler(req)
            writer.write((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
            await writer.drain()
        except Exception as exc:
            log.debug("IPC client error: %s", exc)
            try:
                writer.write((json.dumps({"ok": False, "error": str(exc)}) + "\n").encode("utf-8"))
                await writer.drain()
            except Exception:
                pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
