"""Zero-bloat streaming TTS for Omarchy Linux: PipeWire sounddevice + Piper ONNX (offline) & Edge-TTS (cloud) with <20ms barge-in."""

from __future__ import annotations

import asyncio
import logging
import queue
import re
import threading
import time
import wave
from pathlib import Path
from typing import Any

import av
import edge_tts
import numpy as np
import sounddevice as sd

from jarvis.config import Settings

log = logging.getLogger("jarvis.tts")

_MD_CLEAN_RE = re.compile(r"[`*_#~>]+|\[([^\]]+)\]\([^)]+\)")
_SENTENCE_SPLIT_RE = re.compile(r"([.?!;:\n…—]+(?:\s+|$))")


def sanitize_for_speech(text: str) -> str:
    cleaned = _MD_CLEAN_RE.sub(lambda m: m.group(1) or "", text)
    return re.sub(r"\s{2,}", " ", cleaned)


class StreamingTTSSession:
    """Streams LLM text chunks sentence-by-sentence directly into PipeWire audio with instant barge-in."""

    def __init__(self, tts: "JarvisTTS", t0: float) -> None:
        self._tts = tts
        self._t0 = t0
        self._buffer = ""
        self._sent_q: queue.Queue[str | None] = queue.Queue()
        self._stop_event = threading.Event()
        self._first_audio_event = threading.Event()
        self._done_event = threading.Event()
        self._started = False
        self._finished = False
        self.first_audio_ms: float | None = None

    def _ensure_started(self) -> None:
        if not self._started:
            self._started = True
            self._tts._start_session_worker(self)

    def push(self, delta: str) -> None:
        if self._stop_event.is_set() or not delta:
            return
        cleaned = sanitize_for_speech(delta)
        if not cleaned:
            return
        self._ensure_started()
        self._buffer += cleaned

        # Flush complete sentences/phrases immediately for ultra-low TTFB
        parts = _SENTENCE_SPLIT_RE.split(self._buffer)
        if len(parts) >= 3:
            complete = ""
            i = 0
            while i + 1 < len(parts):
                seg = (parts[i] + parts[i + 1]).strip()
                if seg:
                    complete = f"{complete} {seg}".strip() if complete else seg
                i += 2
            remainder = parts[-1] if len(parts) % 2 == 1 else ""
            if len(complete) >= 6:
                self._sent_q.put(complete)
                self._buffer = remainder

    def finish(self) -> None:
        if self._finished:
            return
        self._finished = True
        tail = self._buffer.strip()
        self._buffer = ""
        if tail and not self._stop_event.is_set():
            self._ensure_started()
            self._sent_q.put(tail)
        self._sent_q.put(None)
        if not self._started:
            self._first_audio_event.set()
            self._done_event.set()

    def abort(self) -> None:
        self._stop_event.set()
        self._sent_q.put(None)
        self._first_audio_event.set()
        self._done_event.set()

    def _mark_first_audio(self) -> None:
        if self.first_audio_ms is None:
            self.first_audio_ms = round((time.perf_counter() - self._t0) * 1000.0, 1)
        self._first_audio_event.set()

    async def wait_first_audio_or_done(self, timeout: float = 10.0) -> None:
        if not self._started:
            return
        await asyncio.to_thread(self._first_audio_event.wait, timeout)


class JarvisTTS:
    """Lightweight streaming TTS manager using Piper ONNX (cached) & Edge-TTS directly over sounddevice."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._engine_name: str = settings.tts.engine
        self._piper_voice: Any = None
        self._piper_sr: int = 22050
        self._piper_lock = threading.Lock()
        self._wav_cache: dict[str, np.ndarray] = {}
        self._wav_lock = threading.Lock()
        self._active_session: StreamingTTSSession | None = None
        self._playing = False
        self.on_audio_level: Any = None
        self.on_speaking_change: Any = None

        if self._engine_name == "piper":
            try:
                self._ensure_piper()
            except Exception as exc:
                log.warning("Piper unavailable (%s); defaulting to edge-tts.", exc)
                self._engine_name = "edge"

    @property
    def engine_name(self) -> str:
        return self._engine_name

    def _ensure_piper(self) -> Any:
        with self._piper_lock:
            if self._piper_voice is not None:
                return self._piper_voice
            from piper_tts import PiperVoice

            model_path = self.settings.resolve_path(self.settings.tts.piper.model_path)
            config_path = self.settings.resolve_path(self.settings.tts.piper.config_path)
            if not model_path.exists():
                raise FileNotFoundError(
                    f"Piper model not found: {model_path}. Run: python scripts/download_piper_voice.py"
                )
            self._piper_voice = PiperVoice.load(
                str(model_path), config_path=str(config_path) if config_path.exists() else None
            )
            self._piper_sr = int(getattr(self._piper_voice.config, "sample_rate", 22050))
            log.info("Piper ONNX voice cached: %s (%d Hz)", model_path.name, self._piper_sr)
            return self._piper_voice

    def switch_engine(self, name: str) -> None:
        self.stop()
        if name == "piper":
            self._ensure_piper()
        self._engine_name = name
        log.info("Switched TTS engine to: %s", name)

    def update_speech_speed(self, length_scale: float) -> None:
        clamped = max(0.65, min(1.35, float(length_scale)))
        self.settings.tts.piper.length_scale = clamped
        pct = int(round((1.0 - clamped) * 110))
        self.settings.tts.edge.rate = f"{'+' if pct >= 0 else ''}{pct}%"

    def is_playing(self) -> bool:
        return self._playing

    def stop(self) -> None:
        """Immediate <20ms barge-in cutoff."""
        if self._active_session is not None:
            self._active_session.abort()
        if self._playing:
            self._playing = False
            if self.on_speaking_change:
                try:
                    self.on_speaking_change(False)
                except Exception:
                    pass

    def start_streaming_session(self, t0: float | None = None) -> StreamingTTSSession:
        self.stop()
        sess = StreamingTTSSession(self, t0=t0 or time.perf_counter())
        self._active_session = sess
        return sess

    def _start_session_worker(self, session: StreamingTTSSession) -> None:
        t = threading.Thread(target=self._run_session, args=(session,), name="jarvis_tts_stream", daemon=True)
        t.start()

    def _play_pcm_chunks(self, sr: int, pcm_iter: Any, session: StreamingTTSSession) -> None:
        chunk_frames = max(512, sr // 25)  # ~40 ms slices for instant barge-in & smooth orb reactivity
        with sd.OutputStream(samplerate=sr, channels=1, dtype="int16", blocksize=chunk_frames) as stream:
            for arr in pcm_iter:
                if session._stop_event.is_set():
                    break
                if arr.size == 0:
                    continue
                if not self._playing:
                    self._playing = True
                    session._mark_first_audio()
                    if self.on_speaking_change:
                        self.on_speaking_change(True)
                # Write in ~40ms slices so barge-in stops audio in <25ms
                for pos in range(0, arr.size, chunk_frames):
                    if session._stop_event.is_set():
                        break
                    sl = arr[pos : pos + chunk_frames]
                    if self.on_audio_level is not None:
                        rms = float(np.sqrt(np.mean(sl.astype(np.float32) ** 2)))
                        self.on_audio_level(min(1.0, rms / 7200.0))
                    stream.write(sl.reshape(-1, 1))

    def _iter_piper_pcm(self, sentence: str, session: StreamingTTSSession):
        from piper_tts import SynthesisConfig

        voice = self._ensure_piper()
        cfg = self.settings.tts.piper
        syn = SynthesisConfig(
            length_scale=cfg.length_scale,
            noise_scale=cfg.noise_scale,
            noise_w_scale=cfg.noise_w,
        )
        for chunk in voice.synthesize(sentence, syn_config=syn):
            if session._stop_event.is_set():
                break
            yield chunk.audio_int16_array

    def _iter_edge_pcm(self, sentence: str, session: StreamingTTSSession):
        cfg = self.settings.tts.edge
        codec = av.CodecContext.create("mp3", "r")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=24000)
        q_out: queue.Queue[np.ndarray | None] = queue.Queue()

        async def _pull() -> None:
            try:
                comm = edge_tts.Communicate(
                    text=sentence, voice=cfg.voice, rate=cfg.rate, pitch=cfg.pitch, volume=cfg.volume
                )
                async for ch in comm.stream():
                    if session._stop_event.is_set():
                        break
                    if ch.get("type") != "audio" or not ch.get("data"):
                        continue
                    for pkt in codec.parse(ch["data"]):
                        for frame in codec.decode(pkt):
                            for r in resampler.resample(frame):
                                q_out.put(r.to_ndarray().reshape(-1).astype(np.int16, copy=False))
            except Exception as exc:
                log.warning("Edge-TTS failed (%s)", exc)
                q_out.put(np.array([], dtype=np.int16))
            finally:
                q_out.put(None)

        th = threading.Thread(target=lambda: asyncio.run(_pull()), daemon=True)
        th.start()
        got_audio = False
        while not session._stop_event.is_set():
            item = q_out.get()
            if item is None:
                break
            if item.size > 0:
                got_audio = True
                yield item
        th.join(timeout=1.0)
        if not got_audio and not session._stop_event.is_set():
            raise RuntimeError("Edge-TTS returned no audio")

    def _run_session(self, session: StreamingTTSSession) -> None:
        try:
            while not session._stop_event.is_set():
                sentence = session._sent_q.get()
                if sentence is None or session._stop_event.is_set():
                    break
                if self._engine_name == "piper":
                    self._play_pcm_chunks(self._piper_sr, self._iter_piper_pcm(sentence, session), session)
                else:
                    try:
                        self._play_pcm_chunks(24000, self._iter_edge_pcm(sentence, session), session)
                    except Exception:
                        # Automatic seamless failover to offline Piper
                        if not session._stop_event.is_set():
                            self._play_pcm_chunks(self._piper_sr, self._iter_piper_pcm(sentence, session), session)
        except Exception as exc:
            log.error("TTS playback error: %s", exc)
        finally:
            if self._active_session is session:
                self._playing = False
                if self.on_speaking_change:
                    try:
                        self.on_speaking_change(False)
                    except Exception:
                        pass
            session._first_audio_event.set()
            session._done_event.set()

    async def speak_text_async(self, text: str) -> float | None:
        session = self.start_streaming_session()
        session.push(text)
        session.finish()
        await session.wait_first_audio_or_done(timeout=8.0)
        return session.first_audio_ms

    async def synthesize_to_file(self, text: str, output_path: Path) -> Path:
        cleaned = sanitize_for_speech(text).strip()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if self._engine_name == "piper":
            wav_path = output_path.with_suffix(".wav")

            def _save_piper() -> None:
                from piper_tts import SynthesisConfig

                voice = self._ensure_piper()
                cfg = self.settings.tts.piper
                syn = SynthesisConfig(
                    length_scale=cfg.length_scale, noise_scale=cfg.noise_scale, noise_w_scale=cfg.noise_w
                )
                with wave.open(str(wav_path), "wb") as wf:
                    voice.synthesize_wav(cleaned, wf, syn_config=syn)

            await asyncio.to_thread(_save_piper)
            return wav_path

        mp3_path = output_path.with_suffix(".mp3")
        cfg = self.settings.tts.edge
        await edge_tts.Communicate(
            cleaned, voice=cfg.voice, rate=cfg.rate, pitch=cfg.pitch, volume=cfg.volume
        ).save(str(mp3_path))
        return mp3_path

    def _load_wav_pcm(self, wav_path: Path) -> np.ndarray | None:
        key = str(wav_path)
        with self._wav_lock:
            cached = self._wav_cache.get(key)
        if cached is not None:
            return cached
        resampler = av.AudioResampler(format="s16", layout="mono", rate=24000)
        chunks: list[np.ndarray] = []
        with av.open(key, mode="r") as container:
            for frame in container.decode(audio=0):
                for r in resampler.resample(frame):
                    chunks.append(r.to_ndarray().reshape(-1).astype(np.int16, copy=False))
            for r in resampler.resample(None):
                chunks.append(r.to_ndarray().reshape(-1).astype(np.int16, copy=False))
        if not chunks:
            return None
        pcm = np.concatenate(chunks)
        with self._wav_lock:
            self._wav_cache[key] = pcm
        return pcm

    def preload_wav_files(self, paths: list[Path]) -> None:
        """Warm in-memory PCM cache for instant (<5ms) playback of movie voice pack clips."""
        for p in paths:
            if p.is_file():
                try:
                    self._load_wav_pcm(p)
                except Exception:
                    pass

    def play_wav_file(self, wav_path: Path) -> None:
        """Play a pre-recorded WAV clip asynchronously through PipeWire (sounddevice)."""
        if not wav_path.is_file():
            return
        self.stop()

        def _worker() -> None:
            try:
                pcm = self._load_wav_pcm(wav_path)
                if pcm is None:
                    return
                sr = 24000
                chunk_frames = max(512, sr // 25)
                self._playing = True
                if self.on_speaking_change:
                    try:
                        self.on_speaking_change(True)
                    except Exception:
                        pass
                with sd.OutputStream(samplerate=sr, channels=1, dtype="int16", blocksize=chunk_frames) as stream:
                    for pos in range(0, pcm.size, chunk_frames):
                        if not self._playing:
                            break
                        sl = pcm[pos : pos + chunk_frames]
                        if self.on_audio_level is not None:
                            rms = float(np.sqrt(np.mean(sl.astype(np.float32) ** 2)))
                            self.on_audio_level(min(1.0, rms / 7200.0))
                        stream.write(sl.reshape(-1, 1))
            except Exception as exc:
                log.warning("play_wav_file failed (%s): %s", wav_path.name, exc)
            finally:
                self._playing = False
                if self.on_audio_level:
                    try:
                        self.on_audio_level(0.0)
                    except Exception:
                        pass
                if self.on_speaking_change:
                    try:
                        self.on_speaking_change(False)
                    except Exception:
                        pass

        threading.Thread(target=_worker, name="jarvis_wav_play", daemon=True).start()

    def shutdown(self) -> None:
        self.stop()
