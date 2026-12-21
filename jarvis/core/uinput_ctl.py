"""Zero-daemon kernel /dev/uinput virtual mouse & keyboard controller for Wayland / Hyprland."""

from __future__ import annotations

import atexit
import json
import logging
import shutil
import subprocess
import threading
import time
from typing import Any

log = logging.getLogger("jarvis.uinput")

ABS_MAX = 10000

_TERMINAL_CLASSES = {
    "foot", "alacritty", "ghostty", "kitty", "wezterm",
    "org.wezfurlong.wezterm", "konsole", "gnome-terminal",
    "xfce4-terminal", "warp", "rio",
}


class WaylandInputController:
    """Persistent /dev/uinput absolute pointer + keyboard (1-pixel accuracy across any HiDPI scale)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ui: Any = None
        self._key_map: dict[str, int] = {}
        self._mon_size_cache: tuple[float, float] | None = None
        self._mon_size_ts: float = 0.0
        atexit.register(self.close)

    def _ensure_device(self) -> Any:
        if self._ui is not None:
            return self._ui

        from evdev import AbsInfo, UInput, ecodes as e

        self._key_map = {
            "esc": e.KEY_ESC, "escape": e.KEY_ESC,
            "tab": e.KEY_TAB, "enter": e.KEY_ENTER, "return": e.KEY_ENTER,
            "space": e.KEY_SPACE, "backspace": e.KEY_BACKSPACE,
            "delete": e.KEY_DELETE, "del": e.KEY_DELETE,
            "ctrl": e.KEY_LEFTCTRL, "control": e.KEY_LEFTCTRL, "leftctrl": e.KEY_LEFTCTRL,
            "shift": e.KEY_LEFTSHIFT, "leftshift": e.KEY_LEFTSHIFT,
            "alt": e.KEY_LEFTALT, "leftalt": e.KEY_LEFTALT,
            "super": e.KEY_LEFTMETA, "meta": e.KEY_LEFTMETA, "win": e.KEY_LEFTMETA,
            "up": e.KEY_UP, "down": e.KEY_DOWN, "left": e.KEY_LEFT, "right": e.KEY_RIGHT,
            "home": e.KEY_HOME, "end": e.KEY_END,
            "pageup": e.KEY_PAGEUP, "pgup": e.KEY_PAGEUP,
            "pagedown": e.KEY_PAGEDOWN, "pgdn": e.KEY_PAGEDOWN,
            "a": e.KEY_A, "b": e.KEY_B, "c": e.KEY_C, "d": e.KEY_D, "e": e.KEY_E,
            "f": e.KEY_F, "g": e.KEY_G, "h": e.KEY_H, "i": e.KEY_I, "j": e.KEY_J,
            "k": e.KEY_K, "l": e.KEY_L, "m": e.KEY_M, "n": e.KEY_N, "o": e.KEY_O,
            "p": e.KEY_P, "q": e.KEY_Q, "r": e.KEY_R, "s": e.KEY_S, "t": e.KEY_T,
            "u": e.KEY_U, "v": e.KEY_V, "w": e.KEY_W, "x": e.KEY_X, "y": e.KEY_Y,
            "z": e.KEY_Z,
            "0": e.KEY_0, "1": e.KEY_1, "2": e.KEY_2, "3": e.KEY_3, "4": e.KEY_4,
            "5": e.KEY_5, "6": e.KEY_6, "7": e.KEY_7, "8": e.KEY_8, "9": e.KEY_9,
            "f1": e.KEY_F1, "f2": e.KEY_F2, "f3": e.KEY_F3, "f4": e.KEY_F4,
            "f5": e.KEY_F5, "f6": e.KEY_F6, "f7": e.KEY_F7, "f8": e.KEY_F8,
            "f9": e.KEY_F9, "f10": e.KEY_F10, "f11": e.KEY_F11, "f12": e.KEY_F12,
            "minus": e.KEY_MINUS, "-": e.KEY_MINUS,
            "equal": e.KEY_EQUAL, "=": e.KEY_EQUAL,
            "comma": e.KEY_COMMA, ",": e.KEY_COMMA,
            "dot": e.KEY_DOT, "period": e.KEY_DOT, ".": e.KEY_DOT,
            "slash": e.KEY_SLASH, "/": e.KEY_SLASH,
            "backslash": e.KEY_BACKSLASH, "\\": e.KEY_BACKSLASH,
            "semicolon": e.KEY_SEMICOLON, ";": e.KEY_SEMICOLON,
            "grave": e.KEY_GRAVE, "`": e.KEY_GRAVE,
        }

        all_keys = sorted(set(self._key_map.values()) | {e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE})
        caps = {
            e.EV_KEY: all_keys,
            e.EV_ABS: [
                (e.ABS_X, AbsInfo(value=0, min=0, max=ABS_MAX, fuzz=0, flat=0, resolution=0)),
                (e.ABS_Y, AbsInfo(value=0, min=0, max=ABS_MAX, fuzz=0, flat=0, resolution=0)),
            ],
            e.EV_REL: [e.REL_WHEEL, e.REL_HWHEEL],
        }
        self._ui = UInput(caps, name="jarvis-virtual-input", input_props=[e.INPUT_PROP_DIRECT])
        # Give libinput / Hyprland a moment to register the new virtual input device
        time.sleep(0.14)
        log.info("Kernel /dev/uinput virtual mouse & keyboard ready")
        return self._ui

    def get_logical_monitor_size(self) -> tuple[float, float]:
        """Return active Hyprland monitor logical (width, height), cached briefly for speed."""
        now = time.monotonic()
        if self._mon_size_cache is not None and (now - self._mon_size_ts) < 5.0:
            return self._mon_size_cache
        if shutil.which("hyprctl"):
            try:
                out = subprocess.check_output(["hyprctl", "monitors", "-j"], text=True, timeout=1.5)
                monitors = json.loads(out)
                focused = next((m for m in monitors if m.get("focused")), monitors[0] if monitors else None)
                if focused:
                    scale = float(focused.get("scale", 1.0) or 1.0)
                    w = max(320.0, float(focused.get("width", 1920)) / scale)
                    h = max(240.0, float(focused.get("height", 1080)) / scale)
                    self._mon_size_cache = (w, h)
                    self._mon_size_ts = now
                    return self._mon_size_cache
            except Exception:
                pass
        return 1920.0, 1080.0

    @staticmethod
    def get_active_window_info() -> tuple[str, str]:
        """Return (class_lower, title) of the focused Hyprland window."""
        if shutil.which("hyprctl"):
            try:
                out = subprocess.check_output(["hyprctl", "activewindow", "-j"], text=True, timeout=1.0)
                info = json.loads(out or "{}")
                return str(info.get("class") or "").lower(), str(info.get("title") or "")
            except Exception:
                pass
        return "", ""

    def move_norm(self, nx: float, ny: float) -> tuple[int, int]:
        """Move cursor to normalized 0..1000 screen coordinates (scale-independent)."""
        from evdev import ecodes as e

        ax = int(max(0, min(ABS_MAX, round((float(nx) / 1000.0) * ABS_MAX))))
        ay = int(max(0, min(ABS_MAX, round((float(ny) / 1000.0) * ABS_MAX))))
        with self._lock:
            ui = self._ensure_device()
            ui.write(e.EV_ABS, e.ABS_X, ax)
            ui.write(e.EV_ABS, e.ABS_Y, ay)
            ui.syn()
        w, h = self.get_logical_monitor_size()
        return int(round((ax / ABS_MAX) * w)), int(round((ay / ABS_MAX) * h))

    def move_logical(self, x: float, y: float) -> tuple[int, int]:
        """Move cursor to logical screen pixel coordinates (x, y)."""
        w, h = self.get_logical_monitor_size()
        nx = max(0.0, min(1000.0, (float(x) / w) * 1000.0))
        ny = max(0.0, min(1000.0, (float(y) / h) * 1000.0))
        return self.move_norm(nx, ny)

    def click_norm(
        self,
        nx: float | None = None,
        ny: float | None = None,
        *,
        button: str = "left",
        double: bool = False,
    ) -> tuple[int, int] | None:
        from evdev import ecodes as e

        btn_code = e.BTN_RIGHT if button == "right" else (e.BTN_MIDDLE if button == "middle" else e.BTN_LEFT)
        moved: tuple[int, int] | None = None
        if nx is not None and ny is not None:
            moved = self.move_norm(nx, ny)
            time.sleep(0.025)

        with self._lock:
            ui = self._ensure_device()
            reps = 2 if double else 1
            for i in range(reps):
                ui.write(e.EV_KEY, btn_code, 1)
                ui.syn()
                time.sleep(0.018)
                ui.write(e.EV_KEY, btn_code, 0)
                ui.syn()
                if i + 1 < reps:
                    time.sleep(0.045)
        return moved

    def drag_norm(self, x1: float, y1: float, x2: float, y2: float, steps: int = 12) -> None:
        from evdev import ecodes as e

        self.move_norm(x1, y1)
        time.sleep(0.025)
        with self._lock:
            ui = self._ensure_device()
            ui.write(e.EV_KEY, e.BTN_LEFT, 1)
            ui.syn()
            for s in range(1, max(2, steps) + 1):
                t = s / float(max(2, steps))
                cx = x1 + (x2 - x1) * t
                cy = y1 + (y2 - y1) * t
                ax = int(max(0, min(ABS_MAX, round((cx / 1000.0) * ABS_MAX))))
                ay = int(max(0, min(ABS_MAX, round((cy / 1000.0) * ABS_MAX))))
                ui.write(e.EV_ABS, e.ABS_X, ax)
                ui.write(e.EV_ABS, e.ABS_Y, ay)
                ui.syn()
                time.sleep(0.010)
            ui.write(e.EV_KEY, e.BTN_LEFT, 0)
            ui.syn()

    def scroll(self, steps: int) -> None:
        from evdev import ecodes as e

        direction = 1 if steps > 0 else -1
        count = max(1, min(20, abs(int(steps))))
        with self._lock:
            ui = self._ensure_device()
            for _ in range(count):
                ui.write(e.EV_REL, e.REL_WHEEL, direction)
                ui.syn()
                time.sleep(0.015)

    def press_keys(self, keys: list[str]) -> bool:
        from evdev import ecodes as e

        with self._lock:
            ui = self._ensure_device()
            codes = [self._key_map[k.strip().lower()] for k in keys if k.strip().lower() in self._key_map]
            if not codes:
                return False
            for c in codes:
                ui.write(e.EV_KEY, c, 1)
            ui.syn()
            time.sleep(0.022)
            for c in reversed(codes):
                ui.write(e.EV_KEY, c, 0)
            ui.syn()
            return True

    def paste_text(self, text: str, *, press_enter: bool = False, clear_first: bool = False) -> tuple[bool, str]:
        """Layout-independent Unicode/Cyrillic text input (terminal-aware Ctrl+Shift+V vs Ctrl+V)."""
        win_cls, _ = self.get_active_window_info()
        is_terminal = win_cls in _TERMINAL_CLASSES

        if clear_first:
            if is_terminal:
                self.press_keys(["ctrl", "u"])
            else:
                self.press_keys(["ctrl", "a"])
                time.sleep(0.025)
                self.press_keys(["backspace"])
            time.sleep(0.025)

        if shutil.which("wl-copy"):
            subprocess.run(["wl-copy", "--type", "text/plain"], input=text, text=True, check=False, timeout=2.0)
            time.sleep(0.035)
            paste_combo = ["ctrl", "shift", "v"] if is_terminal else ["ctrl", "v"]
            if self.press_keys(paste_combo):
                if press_enter:
                    time.sleep(0.045)
                    self.press_keys(["enter"])
                return True, f"Текст введён ({len(text)} симв.)."

        if shutil.which("wtype"):
            subprocess.run(["wtype", text], check=False, timeout=5.0)
            if press_enter:
                time.sleep(0.035)
                self.press_keys(["enter"])
            return True, f"Текст напечатан ({len(text)} симв.)."

        return False, "Не удалось ввести текст: проверьте wl-copy / wtype и доступ к /dev/uinput."

    def close(self) -> None:
        with self._lock:
            if self._ui is not None:
                try:
                    self._ui.close()
                except Exception:
                    pass
                self._ui = None


# Shared singleton controller
input_ctl = WaylandInputController()
