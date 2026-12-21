"""PyTorch-free streaming STT for Omarchy Linux: sounddevice + Silero ONNX VAD + faster-whisper (C++) or Groq Whisper."""

from __future__ import annotations

import asyncio
import collections
import io
import logging
import threading
import time
import wave
from pathlib import Path
from typing import Any, Callable

import numpy as np

from jarvis.config import STTConfig

log = logging.getLogger("jarvis.stt")

SAMPLE_RATE = 16000
CHUNK_SAMPLES = 512  # 32 ms @ 16 kHz (exact Silero VAD v5/v6 frame size)


class _SileroOnnxVAD:
    """Zero-PyTorch Silero VAD running directly on onnxruntime (<1% CPU, ~15 MB RAM)."""

    def __init__(self) -> None:
        import importlib.util
        import onnxruntime as ort

        onnx_path: Path | None = None
        local_model = Path(__file__).resolve().parent.parent.parent / "models" / "silero_vad.onnx"
        if local_model.exists():
            onnx_path = local_model
        else:
            spec = importlib.util.find_spec("silero_vad")
            if spec and spec.submodule_search_locations:
                cand = Path(next(iter(spec.submodule_search_locations))) / "data" / "silero_vad.onnx"
                if cand.exists():
                    onnx_path = cand
        if onnx_path is None or not onnx_path.exists():
            raise FileNotFoundError("silero_vad.onnx not found in models/ or silero_vad package")

        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        self._sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"], sess_options=opts)
        self._input_names = [i.name for i in self._sess.get_inputs()]
        self.reset()

    def reset(self) -> None:
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, 64), dtype=np.float32)
        self._sr = np.array(SAMPLE_RATE, dtype=np.int64)

    def speech_prob(self, chunk_f32: np.ndarray) -> float:
        x = chunk_f32.reshape(1, -1).astype(np.float32, copy=False)
        if "state" in self._input_names:
            x_ctx = np.concatenate([self._context, x], axis=1)
            out, self._state = self._sess.run(None, {"input": x_ctx, "state": self._state, "sr": self._sr})
            self._context = x_ctx[:, -64:]
            return float(out[0][0])
        # Legacy v4 ONNX fallback
        h = self._state[0:1]
        c = self._state[1:2]
        out, hn, cn = self._sess.run(None, {"input": x, "sr": self._sr, "h": h, "c": c})
        self._state = np.concatenate([hn, cn], axis=0)
        return float(out[0][0])


class JarvisSTT:
    """Lightweight PipeWire/sounddevice VAD recorder + faster-whisper (CPU/CUDA) or Groq cloud Whisper."""

    INITIAL_PROMPT = (
        "Джарвис, сэр, открой браузер, YouTube, Telegram, Discord, терминал, "
        "воркспейс, сделай скриншот, громче, тише, пауза, подтверждаю, отмена."
    )

    def __init__(self, config: STTConfig, groq_api_key: str | None = None) -> None:
        self.config = config
        self._groq_api_key = groq_api_key
        self._groq_client: Any = None
        self._model: Any = None
        self._model_lock = threading.Lock()
        self._running = False
        self._muted = False

    def _get_groq_client(self) -> Any:
        if self._groq_client is None and self._groq_api_key:
            from groq import Groq

            self._groq_client = Groq(api_key=self._groq_api_key, timeout=8.0)
        return self._groq_client

    @property
    def is_muted(self) -> bool:
        return self._muted

    def set_muted(self, muted: bool) -> None:
        self._muted = bool(muted)
        log.info("Microphone %s", "MUTED" if self._muted else "ACTIVE")

    def _resolve_device(self) -> tuple[str, str]:
        dev = self.config.device
        ctype = self.config.compute_type
        if dev == "auto":
            try:
                import ctranslate2

                if ctranslate2.get_cuda_device_count() > 0:
                    return "cuda", "float16" if ctype == "auto" else ctype
            except Exception:
                pass
            return "cpu", "int8" if ctype == "auto" else ctype
        if ctype == "auto":
            ctype = "float16" if dev == "cuda" else "int8"
        return dev, ctype

    def _ensure_local_model(self) -> Any:
        with self._model_lock:
            if self._model is None:
                from faster_whisper import WhisperModel

                device, compute_type = self._resolve_device()
                t0 = time.perf_counter()
                self._model = WhisperModel(
                    self.config.model,
                    device=device,
                    compute_type=compute_type,
                    cpu_threads=max(2, min(8, os.cpu_count() or 4)),
                )
                log.info(
                    "faster-whisper '%s' loaded on %s (%s) in %.0fms",
                    self.config.model,
                    device,
                    compute_type,
                    (time.perf_counter() - t0) * 1000.0,
                )
            return self._model

    def _transcribe_array_sync(self, audio_f32: np.ndarray) -> tuple[str, float]:
        t0 = time.perf_counter()

        # Zero-RAM cloud option: Groq whisper-large-v3-turbo (~180–250ms, 0 MB local VRAM/RAM)
        if self.config.backend == "groq" and self._groq_api_key:
            try:
                pcm16 = np.clip(audio_f32 * 32767.0, -32768, 32767).astype(np.int16)
                buf = io.BytesIO()
                with wave.open(buf, "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(SAMPLE_RATE)
                    wf.writeframes(pcm16.tobytes())
                buf.seek(0)
                client = self._get_groq_client()
                resp = client.audio.transcriptions.create(
                    file=("speech.wav", buf.read()),
                    model="whisper-large-v3-turbo",
                    language=self.config.language,
                    prompt=self.INITIAL_PROMPT,
                    temperature=0.0,
                    response_format="text",
                )
                text = str(resp).strip()
                return text, round((time.perf_counter() - t0) * 1000.0, 1)
            except Exception as exc:
                log.warning("Groq Whisper failed (%s); falling back to local faster-whisper.", exc)

        model = self._ensure_local_model()
        segments, _ = model.transcribe(
            audio_f32,
            language=self.config.language,
            beam_size=self.config.beam_size,
            initial_prompt=self.INITIAL_PROMPT,
            vad_filter=False,
        )
        text = " ".join(seg.text.strip() for seg in segments).strip()
        return text, round((time.perf_counter() - t0) * 1000.0, 1)

    @staticmethod
    def _decode_file_to_16k_f32(audio_path: Path) -> np.ndarray:
        import av

        resampler = av.AudioResampler(format="flt", layout="mono", rate=SAMPLE_RATE)
        chunks: list[np.ndarray] = []
        with av.open(str(audio_path), mode="r") as container:
            for frame in container.decode(audio=0):
                for resampled in resampler.resample(frame):
                    chunks.append(resampled.to_ndarray().reshape(-1))
            for resampled in resampler.resample(None):
                chunks.append(resampled.to_ndarray().reshape(-1))
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(chunks).astype(np.float32, copy=False)

    async def transcribe_file(self, audio_path: Path) -> tuple[str, float]:
        """Decode & transcribe Telegram OGG/Opus/WAV voice messages cleanly."""

        def _work() -> tuple[str, float]:
            arr = self._decode_file_to_16k_f32(audio_path)
            if arr.size < 800:
                return "", 0.0
            return self._transcribe_array_sync(arr)

        return await asyncio.to_thread(_work)

    def start_listening(
        self,
        *,
        on_speech_start: Callable[[], None] | None = None,
        on_speech_end: Callable[[], None] | None = None,
        on_audio_level: Callable[[float], None] | None = None,
        on_transcription: Callable[[str, float], None],
        is_tts_playing: Callable[[], bool] | None = None,
    ) -> None:
        """Blocking lightweight PipeWire/sounddevice VAD loop (run inside daemon thread)."""
        import queue
        import sounddevice as sd

        vad = _SileroOnnxVAD()
        if self.config.backend == "local":
            self._ensure_local_model()

        self._running = True
        audio_q: queue.Queue[np.ndarray] = queue.Queue(maxsize=120)

        def _sd_callback(indata: np.ndarray, frames: int, _time_info: Any, status: Any) -> None:
            if not self._running or self._muted:
                return
            chunk = indata[:, 0].copy()
            try:
                audio_q.put_nowait(chunk)
            except queue.Full:
                pass

        pre_ring: collections.deque[np.ndarray] = collections.deque(maxlen=10)  # ~320 ms pre-roll
        recorded: list[np.ndarray] = []
        in_speech = False
        speech_streak = 0
        silence_frames = 0
        silence_limit = max(6, int(self.config.post_speech_silence_sec / (CHUNK_SAMPLES / SAMPLE_RATE)))
        max_frames = int(18.0 / (CHUNK_SAMPLES / SAMPLE_RATE))
        tts_cooldown_until = 0.0

        log.info(
            "Lightweight ONNX VAD listening active (backend=%s, model=%s, barge_in=%s)",
            self.config.backend,
            self.config.model,
            self.config.barge_in,
        )

        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="float32",
            blocksize=CHUNK_SAMPLES,
            callback=_sd_callback,
        ):
            while self._running:
                try:
                    chunk = audio_q.get(timeout=0.15)
                except queue.Empty:
                    continue

                if self._muted:
                    in_speech = False
                    recorded.clear()
                    speech_streak = 0
                    silence_frames = 0
                    continue

                # Echo-guard: avoid self-triggering on laptop speakers while TTS is playing (unless barge_in is enabled)
                tts_active = bool(is_tts_playing and is_tts_playing())
                if tts_active and not self.config.barge_in:
                    tts_cooldown_until = time.monotonic() + 0.35
                    if in_speech or recorded:
                        in_speech = False
                        recorded.clear()
                        speech_streak = 0
                        silence_frames = 0
                        vad.reset()
                    pre_ring.clear()
                    continue
                if not self.config.barge_in and time.monotonic() < tts_cooldown_until:
                    pre_ring.clear()
                    continue

                rms = float(np.sqrt(np.mean(chunk * chunk)))
                if on_audio_level is not None and (in_speech or rms > 0.015):
                    on_audio_level(min(1.0, rms * 5.2))

                prob = vad.speech_prob(chunk)
                # Require higher speech confidence when barge_in during active speaker playback
                thresh = max(self.config.vad_threshold, 0.78) if tts_active else self.config.vad_threshold
                is_voice = prob >= thresh and (not tts_active or rms >= 0.045)

                if not in_speech:
                    pre_ring.append(chunk)
                    if is_voice:
                        speech_streak += 1
                        if speech_streak >= 2:
                            in_speech = True
                            silence_frames = 0
                            recorded = list(pre_ring)
                            if on_speech_start:
                                on_speech_start()
                    else:
                        speech_streak = 0
                else:
                    recorded.append(chunk)
                    if is_voice:
                        silence_frames = 0
                    else:
                        silence_frames += 1

                    if silence_frames >= silence_limit or len(recorded) >= max_frames:
                        in_speech = False
                        speech_streak = 0
                        silence_frames = 0
                        vad.reset()

                        audio_arr = np.concatenate(recorded)
                        recorded.clear()
                        if audio_arr.size < int(SAMPLE_RATE * 0.28):
                            continue
                        # Skip very quiet ambient noise bursts so STT isn't wasted on silence/clicks
                        if float(np.sqrt(np.mean(audio_arr * audio_arr))) < 0.012:
                            continue

                        if on_speech_end:
                            on_speech_end()
                        try:
                            text, stt_ms = self._transcribe_array_sync(audio_arr)
                            low_txt = text.lower().strip(" .!,?")
                            if low_txt in {
                                "субтитры сделал dimatorzok",
                                "субтитры добавил dimatorzok",
                                "спасибо за просмотр",
                                "продолжение следует",
                            }:
                                continue
                            if text and self._running and not self._muted:
                                on_transcription(text, stt_ms)
                        except Exception as exc:
                            log.error("STT transcription error: %s", exc)

    def stop(self) -> None:
        self._running = False


import os  # noqa: E402
