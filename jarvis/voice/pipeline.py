"""Full-duplex voice pipeline for Omarchy Linux connecting ONNX VAD STT -> JarvisCore -> PipeWire TTS."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Any

from jarvis.core.engine import JarvisCore
from jarvis.core.safety import PendingConfirmation
from jarvis.voice.stt import JarvisSTT
from jarvis.voice.tts import JarvisTTS, StreamingTTSSession

log = logging.getLogger("jarvis.voice.pipeline")


class VoicePipeline:
    def __init__(
        self,
        core: JarvisCore,
        stt: JarvisSTT,
        tts: JarvisTTS,
        *,
        on_state: Any = None,
        on_user_text: Any = None,
        on_assistant_chunk: Any = None,
        on_assistant_done: Any = None,
        on_latency: Any = None,
        on_audio_level: Any = None,
        on_wake_triggered: Any = None,
    ) -> None:
        self.core = core
        self.stt = stt
        self.tts = tts
        self._on_state = on_state
        self._on_user_text = on_user_text
        self._on_assistant_chunk = on_assistant_chunk
        self._on_assistant_done = on_assistant_done
        self._on_latency = on_latency
        self._on_audio_level = on_audio_level
        self._on_wake_triggered = on_wake_triggered
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stt_thread: threading.Thread | None = None
        self._active_task: asyncio.Task[Any] | None = None
        self._active_tts_session: StreamingTTSSession | None = None
        self._utterance_lock = asyncio.Lock()

    def _emit_state(self, state: str) -> None:
        if self._on_state:
            try:
                self._on_state(state)
            except Exception:
                pass

    def _on_speech_start_barge_in(self) -> None:
        # Only transition UI & Dynamic Island to LISTENING if already awake or confirmation pending
        if self.core.is_awake or self.core.safety.has_pending:
            self._emit_state("LISTENING")

        if not self.core.settings.stt.barge_in:
            return
        if self.tts.is_playing():
            log.info("[BARGE-IN] Мгновенная остановка TTS.")
            self.abort_active()

    def _on_speech_end(self) -> None:
        if self.core.is_awake or self.core.safety.has_pending:
            self._emit_state("PROCESSING")

    def abort_active(self) -> bool:
        """Immediately stop TTS playback and cancel any running voice LLM/tool generation."""
        aborted = False
        if self._active_tts_session is not None:
            self._active_tts_session.abort()
            aborted = True
        if self.tts.is_playing():
            self.tts.stop()
            aborted = True
        if self._loop and not self._loop.is_closed() and self._active_task and not self._active_task.done():
            self._loop.call_soon_threadsafe(self._active_task.cancel)
            aborted = True
        return aborted

    def _on_transcription_threadsafe(self, text: str, stt_ms: float) -> None:
        if self._loop is None or self._loop.is_closed():
            return
        log.info("[USER VOICE | stt=%.1fms] %s", stt_ms, text)
        asyncio.run_coroutine_threadsafe(self._handle_utterance(text, stt_ms), self._loop)

    async def _handle_utterance(self, text: str, stt_ms: float) -> None:
        if self.core.safety.has_pending:
            handled, approved = self.core.safety.try_resolve_text(text, by="pc_voice")
            if handled:
                if self._on_user_text:
                    self._on_user_text(text)
                msg = "Подтверждение принято, сэр." if approved else "Действие отменено, сэр."
                if self._on_assistant_done:
                    self._on_assistant_done(msg)
                await self.tts.speak_text_async(msg)
                return

        if self._active_task and not self._active_task.done():
            self._active_task.cancel()
            self.tts.stop()

        self._active_task = asyncio.current_task()
        async with self._utterance_lock:
            t_req = time.perf_counter()
            session = self.tts.start_streaming_session(t0=t_req)
            self._active_tts_session = session
            announced_user = False

            def _chunk_fanout(delta: str) -> None:
                nonlocal announced_user
                if not announced_user:
                    announced_user = True
                    self._emit_state("PROCESSING")
                    if self._on_user_text:
                        self._on_user_text(text)
                session.push(delta)
                if self._on_assistant_chunk:
                    self._on_assistant_chunk(delta)

            try:
                response = await self.core.handle_input(
                    text,
                    source="pc_voice",
                    channel="voice",
                    stt_ms=stt_ms,
                    on_text_chunk=_chunk_fanout,
                )
                if response.tier in {"IGNORED", "EMPTY"}:
                    session.abort()
                    if not self.tts.is_playing():
                        self._emit_state("MUTED" if self.stt.is_muted else "STANDBY")
                    return

                if response.is_wake_ack:
                    if self._on_wake_triggered:
                        self._on_wake_triggered(response.text)
                    if response.sound_clip:
                        session.abort()
                        self.tts.play_wav_file(response.sound_clip)
                        await asyncio.sleep(0.15)
                    else:
                        session.finish()
                        await session.wait_first_audio_or_done(timeout=4.0)
                    # Wait briefly until wake acknowledgement finishes playing, then keep listening open!
                    while self.tts.is_playing():
                        await asyncio.sleep(0.05)
                    self.core.trigger_wake_window()
                    self._emit_state("LISTENING")
                    return

                if not announced_user and self._on_user_text:
                    self._on_user_text(text)
                if response.sound_clip:
                    session.abort()
                    self.tts.play_wav_file(response.sound_clip)
                else:
                    session.finish()
                if self._on_assistant_done and response.text:
                    self._on_assistant_done(response.text)
                await session.wait_first_audio_or_done()
                if session.first_audio_ms is not None:
                    total_fa = round((stt_ms or 0.0) + session.first_audio_ms, 1)
                    if self._on_latency:
                        self._on_latency(total_fa, response.tier)
                if response.expects_followup:
                    # Jarvis asked a clarifying question -> wait for TTS to finish, then keep mic listening for the answer!
                    while self.tts.is_playing():
                        await asyncio.sleep(0.05)
                    self.core.trigger_wake_window(15.0)
                    self._emit_state("LISTENING")
                else:
                    # Always return to STANDBY after handling a normal command so he won't keep listening
                    self.core.reset_wake_window()
                    if not self.tts.is_playing():
                        self._emit_state("MUTED" if self.stt.is_muted else "STANDBY")
            except asyncio.CancelledError:
                session.abort()
                self.tts.stop()
                self._emit_state("MUTED" if self.stt.is_muted else "STANDBY")
            except Exception as exc:
                session.abort()
                log.error("Voice turn failed: %s", exc, exc_info=True)
                await self.tts.speak_text_async("Произошла ошибка при обработке команды, сэр.")
            finally:
                self._active_tts_session = None
                if self._active_task is asyncio.current_task():
                    self._active_task = None

    async def _notify_safety_voice(self, item: PendingConfirmation) -> None:
        self._emit_state("CONFIRM")
        await self.tts.speak_text_async(
            f"Сэр, требуется подтверждение действия: {item.action}. Скажите «подтверждаю» или «отмена»."
        )

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self.core.safety.register_notifier(self._notify_safety_voice)
        # Pre-decode frequently used movie voice pack WAVs in background for instant (<5ms) playback
        def _preload_clips() -> None:
            from jarvis.voice.sound_pack import CLIPS
            paths = [
                self.core.sound_pack.pack_dir / name
                for names in CLIPS.values()
                for name in names
            ]
            self.tts.preload_wav_files(list(dict.fromkeys(paths)))

        threading.Thread(target=_preload_clips, name="jarvis_wav_preload", daemon=True).start()
        self._stt_thread = threading.Thread(
            target=self.stt.start_listening,
            kwargs={
                "on_speech_start": self._on_speech_start_barge_in,
                "on_speech_end": self._on_speech_end,
                "on_audio_level": self._on_audio_level,
                "on_transcription": self._on_transcription_threadsafe,
                "is_tts_playing": self.tts.is_playing,
            },
            name="jarvis_stt_thread",
            daemon=True,
        )
        self._stt_thread.start()

    def stop(self) -> None:
        self.abort_active()
        self.stt.stop()
        self.tts.stop()
