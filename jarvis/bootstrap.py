"""Linux/Wayland (Omarchy / Hyprland) runtime bootstrap: UTF-8, Qt Wayland hints, and hardware probe."""

from __future__ import annotations

import os
import shutil
import sys
from typing import Any

_BOOTSTRAPPED = False


def setup_environment() -> dict[str, Any]:
    """Configure clean Wayland/Hyprland Qt6 hints and UTF-8 stdio before importing AI/Qt libs."""
    global _BOOTSTRAPPED
    info: dict[str, Any] = {
        "session_type": os.environ.get("XDG_SESSION_TYPE", "unknown"),
        "hyprland": bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")),
    }
    if _BOOTSTRAPPED:
        return info

    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    os.environ.setdefault("ORT_LOGGING_LEVEL", "3")

    # Prefer native Wayland on Omarchy/Hyprland with clean XWayland fallback
    if sys.platform.startswith("linux"):
        if os.environ.get("WAYLAND_DISPLAY"):
            os.environ.setdefault("QT_QPA_PLATFORM", "wayland;xcb")
        os.environ.setdefault("QT_AUTO_SCREEN_SCALE_FACTOR", "1")

    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    _BOOTSTRAPPED = True
    return info


def check_system_capabilities() -> dict[str, Any]:
    """Inspect Omarchy/Hyprland CLI tools and CTranslate2 GPU availability (without PyTorch)."""
    setup_environment()
    report: dict[str, Any] = {
        "platform": sys.platform,
        "wayland": bool(os.environ.get("WAYLAND_DISPLAY")),
        "hyprland": bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")),
        "tools": {
            cmd: bool(shutil.which(cmd))
            for cmd in ("hyprctl", "grim", "wl-copy", "ydotool", "wtype", "wpctl", "playerctl", "pacman", "yay")
        },
        "ctranslate2_cuda_devices": 0,
    }
    try:
        import ctranslate2

        report["ctranslate2_cuda_devices"] = ctranslate2.get_cuda_device_count()
    except Exception:
        pass
    return report
