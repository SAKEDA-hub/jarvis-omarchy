#!/usr/bin/env python3
"""Desktop Command Center & Omarchy Dynamic Island Core entry point for J.A.R.V.I.S."""

from __future__ import annotations

import argparse
import json
import signal
import socket
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from jarvis.bootstrap import setup_environment

setup_environment()

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from jarvis.config import load_settings
from jarvis.logger import setup_logging
from jarvis.ui.bridge import JarvisDesktopBridge
from jarvis.ui.hud_window import JarvisHudWindow
from jarvis.ui.icon_gen import generate_jarvis_icon
from jarvis.ui.island_ipc import get_socket_path


def _notify_existing_instance(cmd: str) -> bool:
    sock_path = get_socket_path()
    if not sock_path.exists():
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(1.5)
            s.connect(str(sock_path))
            s.sendall((json.dumps({"cmd": cmd, "args": []}) + "\n").encode("utf-8"))
            raw = s.recv(1024).decode("utf-8", errors="ignore").strip()
            return bool(raw)
    except Exception:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="J.A.R.V.I.S. Desktop HUD & Dynamic Island Core for Omarchy Linux")
    parser.add_argument("--no-voice", action="store_true", help="Отключить микрофон")
    parser.add_argument("--no-telegram", action="store_true", help="Отключить Telegram-мост")
    parser.add_argument("--mini", action="store_true", help="Запустить сразу в режиме мини-сферы")
    parser.add_argument(
        "--background",
        action="store_true",
        help="Запустить в фоне (Dynamic Island + системный трей, без открытия окна HUD)",
    )
    args = parser.parse_args()

    # Single-instance guard: if already running, focus HUD (or silently exit for --background)
    if _notify_existing_instance("ping" if args.background else "show-hud"):
        return 0

    settings = load_settings()
    setup_logging(
        level=settings.logging.level,
        log_file=settings.resolve_path(settings.logging.file_path),
    )

    icon_png = settings.resolve_path("assets/jarvis_icon.png")
    if not icon_png.exists():
        _, icon_png = generate_jarvis_icon(settings.resolve_path("assets"))

    app = QApplication(sys.argv)
    app.setApplicationName("J.A.R.V.I.S.")
    app.setDesktopFileName("jarvis")
    app.setQuitOnLastWindowClosed(False)

    bridge = JarvisDesktopBridge(
        enable_voice=not args.no_voice,
        enable_telegram=not args.no_telegram,
        silent_start=args.background,
    )
    window = JarvisHudWindow(bridge=bridge, icon_path=icon_png, start_hidden=args.background)
    if not args.background:
        window.show()
        if args.mini:
            window.toggle_compact_mode()

    # Graceful POSIX signal shutdown (marks Dynamic Island offline cleanly)
    def _handle_signal(_signum: int, _frame) -> None:
        QTimer.singleShot(0, window._quit_app)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle_signal)
        except Exception:
            pass

    # Allow Python signal handlers to run inside Qt event loop
    sig_timer = QTimer()
    sig_timer.setInterval(300)
    sig_timer.timeout.connect(lambda: None)
    sig_timer.start()

    bridge.start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
