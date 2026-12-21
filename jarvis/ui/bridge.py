"""Linux/Omarchy thread-safe Qt6 <-> Asyncio bridge with Dynamic Island IPC, Unified Theme Sync & Mesh."""

from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import psutil
from PySide6.QtCore import QObject, Signal

from jarvis.config import AIProviderConfig, Settings, load_settings, save_settings, upsert_env_secret
from jarvis.core.engine import JarvisCore
from jarvis.core.local_llm_setup import (
    discover_local_llm_servers,
    extract_host_from_url,
    warmup_local_model,
)
from jarvis.core.mesh import MeshDiscoveryResponder, read_local_clipboard
from jarvis.core.safety import PendingConfirmation
from jarvis.core.theme_manager import (
    apply_unified_theme,
    load_theme,
    theme_mtime,
)
from jarvis.telegram_bridge.bot import TelegramBridge
from jarvis.ui.island_ipc import IslandIPCBridge
from jarvis.ui.status_pill import TOOL_LABELS_RU
from jarvis.voice.pipeline import VoicePipeline
from jarvis.voice.stt import JarvisSTT
from jarvis.voice.tts import JarvisTTS, StreamingTTSSession

log = logging.getLogger("jarvis.ui.bridge")


def _detect_cpu_label() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text(errors="ignore").splitlines():
            if line.lower().startswith("model name"):
                raw = line.split(":", 1)[1].strip()
                raw = raw.replace("(R)", "").replace("(TM)", "").replace("CPU", "").split("@")[0].strip()
                return raw[:26]
    except Exception:
        pass
    return f"Linux CPU ({psutil.cpu_count(logical=True) or 4}T)"


def _read_gpu_metrics() -> dict[str, Any]:
    data = {"gpu_name": "GPU", "gpu_util": 0.0, "gpu_temp": 0, "vram_used_gb": 0.0, "vram_total_gb": 0.0}
    if shutil.which("nvidia-smi"):
        try:
            out = subprocess.check_output(
                [
                    "nvidia-smi",
                    "--query-gpu=name,utilization.gpu,temperature.gpu,memory.used,memory.total",
                    "--format=csv,noheader,nounits",
                ],
                text=True,
                timeout=1.5,
            ).strip()
            if out:
                name, util, temp, vu, vt = [x.strip() for x in out.split(",")]
                return {
                    "gpu_name": name.replace("NVIDIA GeForce ", ""),
                    "gpu_util": float(util),
                    "gpu_temp": int(float(temp)),
                    "vram_used_gb": round(float(vu) / 1024.0, 2),
                    "vram_total_gb": round(float(vt) / 1024.0, 1),
                }
        except Exception:
            pass

    for card in sorted(Path("/sys/class/drm").glob("card[0-9]/device")):
        busy = card / "gpu_busy_percent"
        if busy.exists():
            try:
                data["gpu_name"] = "AMD / DRM GPU"
                data["gpu_util"] = float(busy.read_text().strip())
                v_used = card / "mem_info_vram_used"
                v_tot = card / "mem_info_vram_total"
                if v_used.exists() and v_tot.exists():
                    data["vram_used_gb"] = round(int(v_used.read_text().strip()) / (1024**3), 2)
                    data["vram_total_gb"] = round(int(v_tot.read_text().strip()) / (1024**3), 1)
                for hw in (card / "hwmon").glob("hwmon*/temp1_input"):
                    data["gpu_temp"] = int(hw.read_text().strip()) // 1000
                    break
                return data
            except Exception:
                pass
    return data


class JarvisDesktopBridge(QObject):
    state_changed = Signal(str)
    audio_level = Signal(float)
    user_text = Signal(str)
    assistant_chunk = Signal(str)
    assistant_done = Signal(str)
    latency_updated = Signal(float, str)
    telemetry_data = Signal(dict)
    safety_requested = Signal(str, str, str)
    safety_cleared = Signal()
    tool_status = Signal(str, str)
    tts_engine_changed = Signal(str)
    tts_muted_changed = Signal(bool)
    mic_changed = Signal(bool)
    wake_mode_changed = Signal(bool)
    theme_changed = Signal(dict)
    llm_status_changed = Signal(dict)
    mesh_nodes_changed = Signal(list)
    qwen_test_result = Signal(bool, float, str)
    qwen_autodiscover_result = Signal(list)
    mesh_discover_result = Signal(list, dict)
    mesh_action_status = Signal(str)
    show_hud_requested = Signal()
    hide_hud_requested = Signal()
    toggle_hud_requested = Signal()
    shutdown_requested = Signal()
    ready = Signal(str)

    def __init__(
        self,
        *,
        enable_voice: bool = True,
        enable_telegram: bool = True,
        silent_start: bool = False,
    ) -> None:
        super().__init__()
        self._enable_voice = enable_voice
        self._enable_telegram = enable_telegram
        self._silent_start = silent_start
        self._settings: Settings | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._telemetry_stop = threading.Event()
        self._telemetry_thread: threading.Thread | None = None
        self._cpu_label = _detect_cpu_label()

        self._core: JarvisCore | None = None
        self._stt: JarvisSTT | None = None
        self._tts: JarvisTTS | None = None
        self._pipeline: VoicePipeline | None = None
        self._telegram: TelegramBridge | None = None
        self._island: IslandIPCBridge | None = None
        self._discovery_responder: MeshDiscoveryResponder | None = None
        self._heartbeat_task: asyncio.Task[Any] | None = None
        self._active_text_task: asyncio.Task[Any] | None = None
        self._active_text_tts: StreamingTTSSession | None = None
        self._wake_retract_handle: asyncio.TimerHandle | None = None
        self._pending_confirm_id: str | None = None
        self._current_hud_state = "STANDBY"
        self._tts_muted = False
        self._shutting_down = False
        self._target_device: str = "local"
        self._current_theme: dict[str, Any] = load_theme()
        self._last_theme_mtime: float = theme_mtime()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run_loop, name="jarvis_async", daemon=True)
        self._thread.start()
        self._telemetry_thread = threading.Thread(
            target=self._poll_telemetry, name="jarvis_hw_telemetry", daemon=True
        )
        self._telemetry_thread.start()

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._bootstrap_async())
            loop.run_forever()
        except Exception as exc:
            log.error("Async runtime error: %s", exc, exc_info=True)
        finally:
            try:
                loop.run_until_complete(self._cleanup_async())
            except Exception:
                pass
            loop.close()

    def _idle_status_text(self) -> str:
        if self._stt and self._stt.is_muted:
            return "Микрофон выключен"
        s = self._settings
        if s and s.assistant.require_wake_word:
            wk = (s.assistant.wake_words[0] if s.assistant.wake_words else "Джарвис").capitalize()
            return f"Жду команду «{wk}», сэр."
        return "Готов к работе, сэр."

    def _emit_state(self, state: str, *, drop_down: bool | None = None, status: str | None = None) -> None:
        st = state.upper()
        self._current_hud_state = st
        self.state_changed.emit(st)
        if self._island is None:
            return
        if status is None:
            status = {
                "LISTENING": "Слушаю вас, сэр…",
                "PROCESSING": "Думаю над ответом…",
                "SPEAKING": "Отвечаю…",
                "CONFIRM": "Требуется подтверждение",
                "MUTED": "Микрофон выключен",
                "STANDBY": self._idle_status_text(),
            }.get(st, self._idle_status_text())
        computed_drop = drop_down if drop_down is not None else (st == "LISTENING")
        self._island.update(
            hud_state=st,
            drop_down=computed_drop,
            status=status,
            mic_muted=bool(self._stt and self._stt.is_muted),
            wake_word=bool(self._settings.assistant.require_wake_word) if self._settings else True,
            accent_hex=str(self._current_theme.get("accent", "#29d3ff")),
            theme_preset=str(self._current_theme.get("preset", "mark7")),
            theme_name=str(self._current_theme.get("name", "Mark VII")),
            llm_badge=self._core.llm.get_status().get("badge", "") if self._core else "",
            node_name=self._settings.node.name if self._settings else "",
        )

    def _emit_audio_level(self, lvl: float) -> None:
        self.audio_level.emit(lvl)
        if self._island is not None:
            self._island.update_audio_level(lvl)

    def _schedule_wake_retract(self, delay_sec: float = 12.0) -> None:
        if self._loop is None or self._loop.is_closed():
            return
        if self._wake_retract_handle is not None:
            self._wake_retract_handle.cancel()

        def _retract() -> None:
            self._wake_retract_handle = None
            if self._current_hud_state == "LISTENING" and not (self._tts and self._tts.is_playing()):
                self._emit_state("MUTED" if (self._stt and self._stt.is_muted) else "STANDBY", drop_down=False)

        self._wake_retract_handle = self._loop.call_later(max(3.0, delay_sec), _retract)

    async def _bootstrap_async(self) -> None:
        self._island = IslandIPCBridge(self._handle_ipc_command)
        await self._island.start_server()
        self._emit_state("PROCESSING", drop_down=False, status="Запуск нейросети…")

        self._settings = load_settings()
        self._target_device = self._settings.node.default_target or "local"
        self._core = JarvisCore(self._settings)
        self._core.on_tool_status = self._on_tool_status
        self._core.on_before_gui_action = lambda: self.hide_hud_requested.emit()
        await self._core.init()

        self._stt = JarvisSTT(self._settings.stt, groq_api_key=self._settings.groq_api_key)
        self._tts = JarvisTTS(self._settings)
        self._tts.on_audio_level = self._emit_audio_level
        self._tts.on_speaking_change = self._on_tts_speaking_change
        self.tts_engine_changed.emit(self._tts.engine_name)
        self.wake_mode_changed.emit(self._settings.assistant.require_wake_word)

        self._core.safety.register_notifier(self._on_safety_requested)

        self._telegram = TelegramBridge(core=self._core, stt=self._stt, tts=self._tts)
        if self._enable_telegram:
            await self._telegram.start()

        if self._enable_voice:
            self._pipeline = VoicePipeline(
                core=self._core,
                stt=self._stt,
                tts=self._tts,
                on_state=self._on_pipeline_state,
                on_user_text=lambda txt: self.user_text.emit(txt),
                on_assistant_chunk=lambda ch: self.assistant_chunk.emit(ch),
                on_assistant_done=self._on_pipeline_assistant_done,
                on_latency=lambda ms, tier: self.latency_updated.emit(ms, tier),
                on_audio_level=self._emit_audio_level,
                on_wake_triggered=self._on_wake_triggered,
            )
            self._pipeline.start(asyncio.get_running_loop())
            self.mic_changed.emit(True)
        else:
            self.mic_changed.emit(False)

        self._current_theme = load_theme()
        self._last_theme_mtime = theme_mtime()
        self.theme_changed.emit(dict(self._current_theme))
        llm_st = self._core.llm.get_status()
        self.llm_status_changed.emit(llm_st)
        nodes = await self._core.mesh.list_nodes(llm_status=llm_st, theme=self._current_theme)
        self.mesh_nodes_changed.emit(nodes)

        self._discovery_responder = MeshDiscoveryResponder(self._core.settings)
        await self._discovery_responder.start()
        self._heartbeat_task = asyncio.create_task(self._mesh_heartbeat_loop())

        greeting = (
            f"Системы Omarchy в норме, {self._settings.assistant.user_title}."
            if self._settings.assistant.use_sir
            else "Системы Omarchy в норме."
        )
        self.ready.emit(greeting)
        self._island.publish_online(
            wake_word=self._settings.assistant.require_wake_word,
            mic_muted=bool(self._stt and self._stt.is_muted) or not self._enable_voice,
        )
        self._emit_state("STANDBY" if self._enable_voice else "MUTED", drop_down=False)
        if self._enable_voice and self._tts and not self._silent_start:
            await self._tts.speak_text_async(greeting)

    def _on_tool_status(self, phase: str, name: str) -> None:
        self.tool_status.emit(phase, name)
        if self._island is None:
            return
        if phase == "start":
            label = TOOL_LABELS_RU.get(name, name)
            self._island.update(hud_state="PROCESSING", drop_down=False, status=f"{label}…")

    def _on_pipeline_state(self, state: str) -> None:
        st = state.upper()
        self._emit_state(st, drop_down=(st == "LISTENING"))
        if st == "LISTENING" and self._settings:
            self._schedule_wake_retract(float(self._settings.assistant.conversation_window_sec or 12))

    def _on_wake_triggered(self, ack_text: str) -> None:
        self.assistant_done.emit(ack_text)
        if self._island is not None:
            self._island.update(hud_state="LISTENING", drop_down=True, status=ack_text)
        if self._settings:
            self._schedule_wake_retract(float(self._settings.assistant.conversation_window_sec or 12))

    def _on_pipeline_assistant_done(self, full_text: str) -> None:
        self.assistant_done.emit(full_text)
        if self._island is not None:
            self._island.update(last_reply=full_text, mark_done=True)

    async def _handle_ipc_command(self, req: dict[str, Any]) -> dict[str, Any]:
        cmd = str(req.get("cmd", "")).strip().lower()
        if cmd == "ping":
            return {"ok": True, "alive": True}
        if cmd == "status":
            return {"ok": True, "state": self._island.snapshot() if self._island else {}}
        if cmd == "ptt":
            self.trigger_ptt()
            return {"ok": True, "action": "ptt"}
        if cmd in ("stop", "quiet", "abort"):
            stopped = self.stop_response(clear_pending=(cmd == "abort"))
            return {"ok": True, "action": cmd, "stopped": stopped}
        if cmd == "confirm":
            self.confirm_pending()
            return {"ok": True, "action": "confirm"}
        if cmd == "cancel":
            self.cancel_pending()
            return {"ok": True, "action": "cancel"}
        if cmd == "wake":
            enabled = self.toggle_wake_word()
            return {"ok": True, "wake_word": enabled}
        if cmd == "mic":
            self.toggle_mic()
            return {"ok": True, "mic_muted": bool(self._stt and self._stt.is_muted)}
        if cmd in ("show-hud", "hud"):
            self.show_hud_requested.emit()
            return {"ok": True, "action": "show-hud"}
        if cmd in ("toggle-hud", "toggle"):
            self.toggle_hud_requested.emit()
            return {"ok": True, "action": "toggle-hud"}
        if cmd == "shutdown":
            self.shutdown_requested.emit()
            return {"ok": True, "action": "shutdown"}
        return {"ok": False, "error": f"unknown_command:{cmd}"}

    def trigger_ptt(self) -> None:
        if self._stt and self._stt.is_muted:
            self._stt.set_muted(False)
            self.mic_changed.emit(True)
        if self._tts and self._tts.is_playing():
            self.stop_response()
        if self._core is not None:
            win = max(10, int(self._settings.assistant.conversation_window_sec)) if self._settings else 12
            self._core.trigger_wake_window(win)
        self._emit_state("LISTENING", drop_down=True, status="Слушаю вас, сэр…")
        if self._loop and not self._loop.is_closed():
            win = float(self._settings.assistant.conversation_window_sec or 12) if self._settings else 12.0
            self._loop.call_soon_threadsafe(self._schedule_wake_retract, win)

    def toggle_wake_word(self) -> bool:
        s = self._settings or load_settings()
        self._settings = s
        s.assistant.require_wake_word = not s.assistant.require_wake_word
        save_settings(s)
        enabled = s.assistant.require_wake_word
        if self._core and enabled:
            self._core.reset_wake_window()
        self.wake_mode_changed.emit(enabled)
        if self._island is not None:
            self._island.update(wake_word=enabled, status=self._idle_status_text())
        return enabled

    def get_settings_snapshot(self) -> dict[str, Any]:
        s = self._settings or load_settings()
        th = load_theme()
        self._current_theme = th
        return {
            "theme": th.get("preset", s.ui.theme),
            "unified_theme": th,
            "opacity": s.ui.opacity,
            "always_on_top": s.ui.always_on_top,
            "chat_open_by_default": s.ui.chat_open_by_default,
            "require_wake_word": s.assistant.require_wake_word,
            "wake_word": s.assistant.wake_words[0] if s.assistant.wake_words else "джарвис",
            "conversation_window_sec": s.assistant.conversation_window_sec,
            "user_title": s.assistant.user_title if s.assistant.use_sir else "",
            "tts_engine": self._tts.engine_name if self._tts else s.tts.engine,
            "speech_speed": round(1.0 / max(0.65, s.tts.piper.length_scale), 2),
            "stt_backend": s.stt.backend,
            "stt_model": s.stt.model,
            "cpu_label": self._cpu_label,
            "node_id": s.node.id,
            "node_name": s.node.name,
            "local_llm_enabled": s.local_llm.enabled,
            "local_llm_base_url": s.local_llm.base_url,
            "local_llm_model": s.local_llm.model,
            "local_llm_vision_model": s.local_llm.vision_model,
        }

    # ── Unified Theme Sync (Desktop HUD -> PhoneBox + Island + Mesh Peers) ──

    def set_unified_theme(self, patch: dict[str, Any]) -> None:
        """Apply a Stark style across Desktop HUD, PhoneBox, Dynamic Island & connected Mesh peers."""
        def _worker() -> None:
            try:
                saved, _pb = apply_unified_theme(patch, sync_phonebox=True, source="desktop_hud")
                self._current_theme = saved
                self._last_theme_mtime = theme_mtime()
                s = self._settings or load_settings()
                self._settings = s
                s.ui.theme = str(saved.get("preset", "mark7"))
                save_settings(s)
                self.theme_changed.emit(dict(saved))
                if self._island is not None:
                    self._island.update(
                        accent_hex=str(saved.get("accent", "#29d3ff")),
                        theme_preset=str(saved.get("preset", "mark7")),
                        theme_name=str(saved.get("name", "Mark VII")),
                    )
                if self._core and self._loop and not self._loop.is_closed():
                    asyncio.run_coroutine_threadsafe(
                        self._core.mesh.broadcast_theme(saved),
                        self._loop,
                    )
            except Exception as exc:
                log.warning("Unified theme sync error: %s", exc)

        threading.Thread(target=_worker, name="jarvis_theme_sync", daemon=True).start()

    # ── Local Qwen 4 & Multi-Device Mesh Controls ─────────────────────────

    def set_target_device(self, target: str) -> None:
        self._target_device = (target or "local").strip().lower() or "local"

    def update_local_llm(self, *, enabled: bool, base_url: str, model: str, vision_model: str = "") -> None:
        s = self._settings or load_settings()
        self._settings = s
        s.local_llm.enabled = bool(enabled)
        s.local_llm.base_url = base_url.strip()
        s.local_llm.model = model.strip() or "qwen4"
        s.local_llm.vision_model = vision_model.strip()
        save_settings(s)
        if self._core:
            self._core.apply_settings_update()
            st = self._core.llm.get_status()
            self.llm_status_changed.emit(st)
            if self._island is not None:
                self._island.update(llm_badge=st.get("badge", ""))

    def upsert_ai_provider(
        self,
        *,
        provider_id: str,
        name: str,
        kind: str,
        base_url: str,
        model: str,
        api_key: str = "",
        priority: int = 1,
        enabled: bool = True,
        make_primary: bool = False,
    ) -> None:
        import re as _re

        s = self._settings or load_settings()
        self._settings = s
        clean_name = name.strip() or "Custom AI"
        raw_id = provider_id.strip().lower()
        pid = _re.sub(r"[^a-z0-9_-]", "_", raw_id or clean_name.lower()).strip("_")[:24] or "custom_ai"
        k = kind.strip().lower()
        if k not in ("openai_compatible", "gemini", "groq"):
            k = "openai_compatible"

        api_key_env = ""
        if api_key.strip():
            if k == "gemini":
                api_key_env = "GEMINI_API_KEY"
            elif k == "groq":
                api_key_env = "GROQ_API_KEY"
            elif pid == "qwen4_local":
                api_key_env = "LOCAL_LLM_API_KEY"
            else:
                api_key_env = f"AI_API_KEY_{_re.sub(r'[^A-Z0-9]', '_', pid.upper())}"
            api_key_env = upsert_env_secret(api_key_env, api_key.strip())
            if api_key_env == "GEMINI_API_KEY":
                s.gemini_api_key = api_key.strip()
            elif api_key_env == "GROQ_API_KEY":
                s.groq_api_key = api_key.strip()
            elif api_key_env == "LOCAL_LLM_API_KEY":
                s.local_llm_api_key = api_key.strip()
        else:
            for existing in s.effective_providers():
                if existing.id == pid:
                    api_key_env = existing.api_key_env
                    break

        entry = AIProviderConfig(
            id=pid,
            name=clean_name,
            kind=k,  # type: ignore[arg-type]
            base_url=base_url.strip(),
            model=model.strip() or ("qwen4" if k == "openai_compatible" else ""),
            api_key_env=api_key_env,
            enabled=bool(enabled),
            priority=max(1, min(99, int(priority))),
            disable_thinking=True,
        )
        if pid == "qwen4_local":
            s.local_llm.enabled = entry.enabled
            s.local_llm.provider_name = entry.name
            s.local_llm.base_url = entry.base_url
            s.local_llm.model = entry.model or "qwen4"

        new_list: list[AIProviderConfig] = []
        replaced = False
        for ex in s.llm.providers:
            if ex.id == pid:
                new_list.append(entry)
                replaced = True
            else:
                new_list.append(ex)
        if not replaced:
            new_list.append(entry)
        s.llm.providers = new_list
        if make_primary:
            s.llm.active_provider_id = pid

        save_settings(s)
        if self._core:
            self._core.apply_settings_update()
            st = self._core.llm.get_status()
            self.llm_status_changed.emit(st)
            if self._island is not None:
                self._island.update(llm_badge=st.get("badge", ""))

    def activate_ai_provider(self, provider_id: str) -> None:
        s = self._settings or load_settings()
        self._settings = s
        s.llm.active_provider_id = provider_id.strip() or "auto"
        save_settings(s)
        if self._core:
            self._core.apply_settings_update()
            st = self._core.llm.get_status()
            self.llm_status_changed.emit(st)
            if self._island is not None:
                self._island.update(llm_badge=st.get("badge", ""))

    def remove_ai_provider(self, provider_id: str) -> None:
        if provider_id in ("qwen4_local", "gemini_cloud", "groq_cloud"):
            return
        s = self._settings or load_settings()
        self._settings = s
        s.llm.providers = [p for p in s.llm.providers if p.id != provider_id]
        if s.llm.active_provider_id == provider_id:
            s.llm.active_provider_id = "auto"
        save_settings(s)
        if self._core:
            self._core.apply_settings_update()
            self.llm_status_changed.emit(self._core.llm.get_status())

    def test_ai_provider(self, *, provider_id: str = "", kind: str = "openai_compatible", base_url: str = "", api_key: str = "") -> None:
        if self._core is None or self._loop is None or self._loop.is_closed():
            return

        async def _run() -> None:
            if not self._core:
                return
            ok, ms, detail, models = await self._core.llm.ping_provider(
                provider_id=provider_id or None,
                kind=kind,
                base_url=base_url,
                api_key=api_key.strip() or None,
            )
            extra = f" · {', '.join(models[:3])}" if ok and models else ""
            self.qwen_test_result.emit(ok, float(ms), f"{detail}{extra}")
            self.llm_status_changed.emit(self._core.llm.get_status())

        asyncio.run_coroutine_threadsafe(_run(), self._loop)

    def test_local_llm(self, base_url: str) -> None:
        self.test_ai_provider(provider_id="qwen4_local", kind="openai_compatible", base_url=base_url)

    def autodiscover_local_llm(self) -> None:
        if self._core is None or self._loop is None or self._loop.is_closed():
            return

        async def _run() -> None:
            if not self._core:
                return
            extra_hosts = [extract_host_from_url(p.url) for p in self._core.settings.node.peers if p.url]
            try:
                lan_nodes = await self._core.mesh.discover_lan_nodes(timeout_sec=0.8)
                extra_hosts.extend(str(n["ip"]) for n in lan_nodes if n.get("ip"))
            except Exception:
                pass
            servers = await discover_local_llm_servers(extra_hosts=extra_hosts)
            self.qwen_autodiscover_result.emit(servers)

        asyncio.run_coroutine_threadsafe(_run(), self._loop)

    def warmup_local_llm(self, base_url: str = "", model: str = "") -> None:
        if self._core is None or self._loop is None or self._loop.is_closed():
            return

        async def _run() -> None:
            if not self._core:
                return
            url = base_url.strip() or self._core.settings.effective_local_llm_url
            mdl = model.strip() or self._core.settings.effective_local_llm_model
            if not url:
                self.qwen_test_result.emit(False, 0.0, "Укажите адрес локального Qwen")
                return
            ok, ms, detail = await warmup_local_model(url, mdl, api_key=self._core.settings.local_llm_api_key)
            if ok:
                self._core.llm.clear_provider_cooldown()
            self.qwen_test_result.emit(ok, float(ms), detail)
            self.llm_status_changed.emit(self._core.llm.get_status())

        asyncio.run_coroutine_threadsafe(_run(), self._loop)

    def discover_mesh_nodes(self) -> None:
        if self._core is None or self._loop is None or self._loop.is_closed():
            return

        async def _run() -> None:
            if not self._core:
                return
            found = await self._core.mesh.discover_lan_nodes(timeout_sec=1.3)
            pairing = self._core.mesh.get_pairing_info()
            self.mesh_discover_result.emit(found, pairing)

        asyncio.run_coroutine_threadsafe(_run(), self._loop)

    def sync_clipboard_with_peer(self, target: str, direction: str = "push") -> None:
        if self._core is None or self._loop is None or self._loop.is_closed():
            return

        async def _run() -> None:
            if not self._core:
                return
            if not target or target in ("local", "all", self._core.settings.node.id.lower()):
                self.mesh_action_status.emit("Выберите удалённый узел в списке выше.")
                return
            if direction == "pull":
                res = await self._core.mesh.pull_clipboard(target, write_local=True)
                if res.get("ok"):
                    self.mesh_action_status.emit(
                        f"Буфер получен с {res.get('node_name', target)} ({res.get('length', 0)} симв.)."
                    )
                else:
                    self.mesh_action_status.emit(f"Ошибка буфера: {res.get('error', 'неизвестно')}")
            else:
                text = await asyncio.to_thread(read_local_clipboard)
                if not text:
                    self.mesh_action_status.emit("Локальный буфер обмена пуст.")
                    return
                res = await self._core.mesh.push_clipboard(target, text)
                if res.get("ok"):
                    self.mesh_action_status.emit(
                        f"Буфер отправлен на {res.get('node_name', target)} ({res.get('length', 0)} симв.)."
                    )
                else:
                    self.mesh_action_status.emit(f"Ошибка буфера: {res.get('error', 'неизвестно')}")

        asyncio.run_coroutine_threadsafe(_run(), self._loop)

    async def _mesh_heartbeat_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(20.0)
                if self._core is None:
                    continue
                if self._discovery_responder is not None:
                    self._discovery_responder.reload_settings(self._core.settings)
                res = await self._core.mesh.heartbeat_tick(
                    llm_client=self._core.llm,
                    theme=self._current_theme,
                )
                if res.get("came_online") or res.get("went_offline"):
                    llm_st = self._core.llm.get_status()
                    self.llm_status_changed.emit(llm_st)
                    nodes = await self._core.mesh.list_nodes(llm_status=llm_st, theme=self._current_theme)
                    self.mesh_nodes_changed.emit(nodes)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                log.debug("Desktop mesh heartbeat tick skipped: %s", exc)

    def refresh_mesh_nodes(self) -> None:
        if self._core is None or self._loop is None or self._loop.is_closed():
            return

        async def _run() -> None:
            if not self._core:
                return
            nodes = await self._core.mesh.list_nodes(
                force_refresh=True,
                llm_status=self._core.llm.get_status(),
                theme=self._current_theme,
            )
            self.mesh_nodes_changed.emit(nodes)

        asyncio.run_coroutine_threadsafe(_run(), self._loop)

    def add_mesh_peer(self, peer_id: str, name: str, url: str, aliases: str = "", token: str = "") -> None:
        import re as _re

        if self._core is None or not url.strip():
            return
        clean_id = _re.sub(r"[^a-z0-9_-]", "_", (peer_id or "pc").strip().lower()).strip("_") or "pc"
        alias_list = [a.strip() for a in aliases.split(",") if a.strip()] if aliases.strip() else (
            ["пк", "комп", "компьютер", "pc"] if clean_id == "pc" else []
        )
        token_env = ""
        if token.strip():
            token_env = upsert_env_secret(f"JARVIS_NODE_TOKEN_{clean_id.upper()}", token.strip())
        self._core.mesh.upsert_peer(
            peer_id=clean_id,
            name=name.strip() or "Основной ПК",
            url=url.strip(),
            aliases=alias_list,
            token_env=token_env,
            capabilities=["desktop_control", "qwen4"],
        )
        self.refresh_mesh_nodes()

    def remove_mesh_peer(self, peer_id: str) -> None:
        if self._core is None:
            return
        self._core.mesh.remove_peer(peer_id)
        if self._target_device == peer_id.lower():
            self._target_device = "local"
        self.refresh_mesh_nodes()

    def apply_customization(self, cfg: dict[str, Any]) -> None:
        s = self._settings or load_settings()
        self._settings = s
        if "theme" in cfg:
            s.ui.theme = str(cfg["theme"])
        if "opacity" in cfg:
            s.ui.opacity = max(65, min(100, int(cfg["opacity"])))
        if "always_on_top" in cfg:
            s.ui.always_on_top = bool(cfg["always_on_top"])
        if "require_wake_word" in cfg:
            s.assistant.require_wake_word = bool(cfg["require_wake_word"])
        if "wake_word" in cfg:
            w = str(cfg["wake_word"]).strip().lower() or "джарвис"
            s.assistant.wake_words = [w] if w == "jarvis" else [w, "jarvis"]
        if "conversation_window_sec" in cfg:
            s.assistant.conversation_window_sec = max(0, min(60, int(cfg["conversation_window_sec"])))
        if "user_title" in cfg:
            title = str(cfg["user_title"]).strip()
            s.assistant.use_sir = bool(title)
            s.assistant.user_title = title or "сэр"
        if "speech_speed" in cfg:
            length_scale = round(1.0 / max(0.75, min(1.4, float(cfg["speech_speed"]))), 2)
            if self._tts:
                self._tts.update_speech_speed(length_scale)
            else:
                s.tts.piper.length_scale = length_scale
        if "stt_backend" in cfg and cfg["stt_backend"] in {"local", "groq"}:
            s.stt.backend = cfg["stt_backend"]
        if "stt_model" in cfg and cfg["stt_model"] in {"tiny", "base", "small"}:
            s.stt.model = cfg["stt_model"]
        if self._core:
            self._core.apply_settings_update()
        save_settings(s)
        self.wake_mode_changed.emit(s.assistant.require_wake_word)
        if self._island is not None:
            self._island.update(wake_word=s.assistant.require_wake_word, status=self._idle_status_text())

    def speak_test_phrase(self) -> None:
        if self._tts is None or self._loop is None or self._loop.is_closed():
            return
        s = self._settings or load_settings()
        phrase = (
            f"Настройки применены, {s.assistant.user_title}."
            if s.assistant.use_sir
            else "Настройки применены."
        )
        asyncio.run_coroutine_threadsafe(self._tts.speak_text_async(phrase), self._loop)

    def _on_tts_speaking_change(self, speaking: bool) -> None:
        if speaking:
            self._emit_state("SPEAKING", drop_down=False)
        elif self._core and self._core.safety.has_pending:
            self._emit_state("CONFIRM", drop_down=False)
        elif self._stt and self._stt.is_muted:
            self._emit_state("MUTED", drop_down=False)
        else:
            self._emit_state("STANDBY", drop_down=False)

    async def _on_safety_requested(self, item: PendingConfirmation) -> None:
        self._pending_confirm_id = item.confirm_id
        self._emit_state("CONFIRM", drop_down=False, status=f"Подтвердите: {item.action}")
        if self._island is not None:
            self._island.update(
                hud_state="CONFIRM",
                drop_down=False,
                pending={"id": item.confirm_id, "description": item.details},
            )
        self.safety_requested.emit(item.confirm_id, item.action, item.details)

    def send_text(self, text: str) -> None:
        cleaned = text.strip()
        if not cleaned or self._loop is None or self._loop.is_closed():
            return
        self.user_text.emit(cleaned)
        asyncio.run_coroutine_threadsafe(self._spawn_text_task(cleaned), self._loop)

    async def _spawn_text_task(self, text: str) -> None:
        if self._active_text_task and not self._active_text_task.done():
            self._active_text_task.cancel()
        if self._active_text_tts is not None:
            self._active_text_tts.abort()
        self._active_text_task = asyncio.create_task(self._handle_text_async(text))

    async def _handle_text_async(self, text: str) -> None:
        if self._core is None:
            return
        t0 = time.perf_counter()
        self._emit_state("PROCESSING", drop_down=False)
        session = self._tts.start_streaming_session(t0=t0) if (self._tts and not self._tts_muted) else None
        self._active_text_tts = session

        def _on_chunk(delta: str) -> None:
            self.assistant_chunk.emit(delta)
            if session is not None:
                session.push(delta)

        try:
            # Explicit remote target selected in Desktop HUD ("pc" / "all")
            tgt = self._target_device
            if tgt not in ("local", "", self._core.settings.node.id.lower()):
                res = await self._core.mesh.dispatch_command(tgt, text, source="pc_text")
                reply = str(res.get("reply") if res.get("ok") else (res.get("error") or "Нет связи с устройством."))
                _on_chunk(reply)
                if session is not None:
                    session.finish()
                    await session.wait_first_audio_or_done(timeout=8.0)
                self.assistant_done.emit(reply)
                if self._island is not None:
                    self._island.update(last_reply=reply, mark_done=True)
                self.latency_updated.emit(round((time.perf_counter() - t0) * 1000.0, 1), "MESH")
                if session is None:
                    self._emit_state("MUTED" if (self._stt and self._stt.is_muted) else "STANDBY", drop_down=False)
                return

            resp = await self._core.handle_input(
                text, source="pc_text", channel="voice", on_text_chunk=_on_chunk
            )
            if resp.sound_clip:
                if session is not None:
                    session.abort()
                if self._tts and not self._tts_muted:
                    self._tts.play_wav_file(resp.sound_clip)
            elif session is not None:
                session.finish()
                await session.wait_first_audio_or_done(timeout=8.0)
            if resp.text:
                self.assistant_done.emit(resp.text)
                if self._island is not None:
                    self._island.update(last_reply=resp.text, mark_done=True)
            if resp.handled_safety:
                self._clear_pending_state()
            ms = (
                session.first_audio_ms
                if (session and session.first_audio_ms is not None)
                else (resp.metrics.llm_total_ms or round((time.perf_counter() - t0) * 1000.0, 1))
            )
            self.latency_updated.emit(float(ms), resp.tier)
            self.llm_status_changed.emit(self._core.llm.get_status())
            if session is None:
                self._emit_state("MUTED" if (self._stt and self._stt.is_muted) else "STANDBY", drop_down=False)
        except asyncio.CancelledError:
            if session is not None:
                session.abort()
            if self._tts:
                self._tts.stop()
            self._emit_state("MUTED" if (self._stt and self._stt.is_muted) else "STANDBY", drop_down=False)
        except Exception as exc:
            if session is not None:
                session.abort()
            self.assistant_done.emit(f"Ошибка: {exc}")
            self._emit_state("STANDBY", drop_down=False)
        finally:
            if self._active_text_tts is session:
                self._active_text_tts = None
            if self._active_text_task is asyncio.current_task():
                self._active_text_task = None

    def _clear_pending_state(self) -> None:
        self._pending_confirm_id = None
        self.safety_cleared.emit()
        if self._island is not None:
            self._island.update(pending=None)

    def resolve_safety(self, confirm_id: str, approved: bool) -> None:
        if self._core is None or self._loop is None:
            return

        def _do() -> None:
            if self._core:
                self._core.safety.resolve(confirm_id, approved, by="desktop_hud")
            self._clear_pending_state()
            self._emit_state("STANDBY", drop_down=False)

        self._loop.call_soon_threadsafe(_do)

    def confirm_pending(self) -> None:
        if self._pending_confirm_id:
            self.resolve_safety(self._pending_confirm_id, True)

    def cancel_pending(self) -> None:
        if self._pending_confirm_id:
            self.resolve_safety(self._pending_confirm_id, False)

    def toggle_mic(self) -> None:
        if self._stt is None:
            return
        new_muted = not self._stt.is_muted
        self._stt.set_muted(new_muted)
        self.mic_changed.emit(not new_muted)
        if not (self._tts and self._tts.is_playing()):
            self._emit_state("MUTED" if new_muted else "STANDBY", drop_down=False)
        elif self._island is not None:
            self._island.update(mic_muted=new_muted)

    def toggle_tts_mute(self) -> None:
        self._tts_muted = not self._tts_muted
        if self._tts_muted and self._tts and self._tts.is_playing():
            self._tts.stop()
        self.tts_muted_changed.emit(self._tts_muted)

    def toggle_tts_engine(self) -> None:
        if self._tts is None:
            return
        target = "edge" if self._tts.engine_name == "piper" else "piper"
        threading.Thread(target=self._switch_tts_worker, args=(target,), daemon=True).start()

    def _switch_tts_worker(self, target: str) -> None:
        if self._tts is None:
            return
        try:
            self._tts.switch_engine(target)
            self.tts_engine_changed.emit(self._tts.engine_name)
        except Exception as exc:
            log.error("TTS switch failed: %s", exc)

    def interrupt_or_toggle(self) -> None:
        if self._current_hud_state in ("PROCESSING", "SPEAKING") or (self._tts and self._tts.is_playing()):
            self.stop_response()
            return
        self.toggle_mic()

    def stop_response(self, *, clear_pending: bool = False) -> bool:
        stopped = False
        if self._pipeline is not None:
            stopped = self._pipeline.abort_active() or stopped
        if self._active_text_tts is not None:
            self._active_text_tts.abort()
            stopped = True
        if self._loop and not self._loop.is_closed():
            if self._active_text_task and not self._active_text_task.done():
                self._loop.call_soon_threadsafe(self._active_text_task.cancel)
                stopped = True
            if self._wake_retract_handle is not None:
                self._loop.call_soon_threadsafe(self._wake_retract_handle.cancel)
        if self._tts and self._tts.is_playing():
            self._tts.stop()
            stopped = True
        if clear_pending and self._pending_confirm_id:
            self.cancel_pending()
        if self._core is not None:
            self._core.reset_wake_window()
        next_state = "MUTED" if (self._stt and self._stt.is_muted) else "STANDBY"
        self._emit_state(next_state, drop_down=False, status="Ответ остановлен.")
        return stopped

    def stop_speaking(self) -> None:
        self.stop_response()

    def _poll_telemetry(self) -> None:
        psutil.cpu_percent(interval=None)
        while not self._telemetry_stop.is_set():
            try:
                # Watch shared ~/.config/jarvis-phonebox/theme.json for changes from PhoneBox or Mesh peers!
                t_mt = theme_mtime()
                if t_mt > self._last_theme_mtime:
                    self._last_theme_mtime = t_mt
                    loaded = load_theme()
                    if (
                        loaded.get("accent") != self._current_theme.get("accent")
                        or loaded.get("env") != self._current_theme.get("env")
                        or loaded.get("preset") != self._current_theme.get("preset")
                    ):
                        self._current_theme = loaded
                        self.theme_changed.emit(dict(loaded))
                        if self._island is not None:
                            self._island.update(
                                accent_hex=str(loaded.get("accent", "#29d3ff")),
                                theme_preset=str(loaded.get("preset", "mark7")),
                                theme_name=str(loaded.get("name", "Mark VII")),
                            )

                cpu = float(psutil.cpu_percent(interval=None))
                vm = psutil.virtual_memory()
                disk_path = "/" if Path("/").exists() else "C:\\"
                disk = psutil.disk_usage(disk_path)
                gpu = _read_gpu_metrics()
                batt = psutil.sensors_battery()
                payload: dict[str, Any] = {
                    "cpu_label": self._cpu_label,
                    "cpu_pct": round(cpu, 1),
                    "ram_pct": round(vm.percent, 1),
                    "ram_used_gb": round(vm.used / (1024**3), 1),
                    "ram_total_gb": round(vm.total / (1024**3), 1),
                    "disk_free_gb": round(disk.free / (1024**3), 1),
                    "battery_pct": round(batt.percent) if batt is not None else None,
                    **gpu,
                }
                self.telemetry_data.emit(payload)
            except Exception:
                pass
            self._telemetry_stop.wait(1.5)

    async def _cleanup_async(self) -> None:
        if self._heartbeat_task and not self._heartbeat_task.done():
            self._heartbeat_task.cancel()
        if self._discovery_responder is not None:
            self._discovery_responder.stop()
        if self._active_text_task and not self._active_text_task.done():
            self._active_text_task.cancel()
        if self._pipeline:
            self._pipeline.stop()
        if self._telegram:
            await self._telegram.stop()
        if self._tts:
            self._tts.shutdown()
        if self._core:
            await self._core.shutdown()
        try:
            from jarvis.core.uinput_ctl import input_ctl

            input_ctl.close()
        except Exception:
            pass
        if self._island:
            await self._island.stop_server()

    def shutdown(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        self._telemetry_stop.set()
        if self._island is not None:
            self._island.publish_offline()
        if self._tts is not None:
            self._tts.stop()
        if self._loop and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
