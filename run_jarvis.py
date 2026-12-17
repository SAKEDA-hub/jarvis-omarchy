#!/usr/bin/env python3
"""Headless / CLI entry point for J.A.R.V.I.S. on Omarchy Linux (Voice + CLI + Telegram)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import time

from jarvis.bootstrap import check_system_capabilities, setup_environment

setup_environment()

from jarvis.config import load_settings
from jarvis.core.engine import JarvisCore
from jarvis.logger import setup_logging
from jarvis.telegram_bridge.bot import TelegramBridge
from jarvis.voice.pipeline import VoicePipeline
from jarvis.voice.stt import JarvisSTT
from jarvis.voice.tts import JarvisTTS


async def cli_loop(core: JarvisCore, tts: JarvisTTS | None, speak: bool, stop_ev: asyncio.Event) -> None:
    print("\n[J.A.R.V.I.S. Omarchy CLI] Введите команду ('exit' — выход, '/tts piper|edge' — смена голоса):\n")
    loop = asyncio.get_running_loop()
    while not stop_ev.is_set():
        try:
            line = await loop.run_in_executor(None, input, "Вы > ")
        except (EOFError, KeyboardInterrupt):
            stop_ev.set()
            break
        txt = line.strip()
        if not txt:
            continue
        if txt.lower() in {"exit", "quit", "выход"}:
            stop_ev.set()
            break
        if txt.lower().startswith("/tts "):
            eng = txt.split(maxsplit=1)[1].strip().lower()
            if tts and eng in {"piper", "edge"}:
                tts.switch_engine(eng)
                print(f"Д.Ж.А.Р.В.И.С. > Движок переключён на {eng}, сэр.")
            continue

        t0 = time.perf_counter()
        sess = tts.start_streaming_session(t0=t0) if (tts and speak) else None
        print("Д.Ж.А.Р.В.И.С. > ", end="", flush=True)

        def _cb(delta: str) -> None:
            print(delta, end="", flush=True)
            if sess:
                sess.push(delta)

        resp = await core.handle_input(txt, source="pc_text", channel="voice" if speak else "text", on_text_chunk=_cb)
        print()
        if sess:
            sess.finish()
            await sess.wait_first_audio_or_done()
        if resp.attachments:
            print("  [Файлы]:", ", ".join(str(p) for p in resp.attachments))


async def async_main(args: argparse.Namespace) -> int:
    settings = load_settings()
    if args.tts_engine:
        settings.tts.engine = args.tts_engine
    setup_logging(settings.logging.level, settings.resolve_path(settings.logging.file_path))
    log = logging.getLogger("jarvis.main")

    caps = check_system_capabilities()
    log.info("Omarchy caps: wayland=%s hyprland=%s cuda_devs=%s", caps["wayland"], caps["hyprland"], caps["ctranslate2_cuda_devices"])

    core = JarvisCore(settings)
    await core.init()
    stt = JarvisSTT(settings.stt, groq_api_key=settings.groq_api_key)
    tts = None if args.no_tts else JarvisTTS(settings)
    tg = TelegramBridge(core=core, stt=stt, tts=tts)
    vp: VoicePipeline | None = None
    stop_ev = asyncio.Event()

    if not args.no_telegram:
        await tg.start()
    if not args.text_only:
        if tts is None:
            tts = JarvisTTS(settings)
        vp = VoicePipeline(core=core, stt=stt, tts=tts)
        vp.start(asyncio.get_running_loop())
        await tts.speak_text_async(f"Системы Omarchy в норме, {settings.assistant.user_title}.")

    try:
        if args.headless:
            await stop_ev.wait()
        else:
            await cli_loop(core, tts, speak=(not args.no_tts), stop_ev=stop_ev)
    finally:
        if vp:
            vp.stop()
        await tg.stop()
        if tts:
            tts.shutdown()
        await core.shutdown()
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="J.A.R.V.I.S. for Omarchy Linux (CLI / Headless)")
    p.add_argument("--text-only", action="store_true")
    p.add_argument("--no-tts", action="store_true")
    p.add_argument("--no-telegram", action="store_true")
    p.add_argument("--headless", action="store_true")
    p.add_argument("--tts-engine", choices=["piper", "edge"])
    return asyncio.run(async_main(p.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
