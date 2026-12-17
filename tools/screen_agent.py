"""Wayland / Hyprland Screen & Input Agent: grim screenshots, Gemini Vision click, ydotool, wl-copy, hyprctl."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from PIL import Image

from tools.base import ToolContext, ToolResult, tool

# Linux evdev keycodes for ydotool (subset covering hotkeys & common keys)
_EVDEV_KEYS: dict[str, int] = {
    "esc": 1, "escape": 1, "tab": 15, "enter": 28, "return": 28,
    "ctrl": 29, "leftctrl": 29, "shift": 42, "leftshift": 42,
    "alt": 56, "leftalt": 56, "space": 57, "super": 125, "win": 125,
    "backspace": 14, "delete": 111, "del": 111,
    "up": 103, "down": 108, "left": 105, "right": 106,
    "a": 30, "b": 48, "c": 46, "d": 32, "e": 18, "f": 33, "g": 34, "h": 35,
    "i": 23, "j": 36, "k": 37, "l": 38, "m": 50, "n": 49, "o": 24, "p": 25,
    "q": 16, "r": 19, "s": 31, "t": 20, "u": 22, "v": 47, "w": 17, "x": 45,
    "y": 21, "z": 44,
    "f1": 59, "f2": 60, "f3": 61, "f4": 62, "f5": 63, "f6": 64,
    "f7": 65, "f8": 66, "f9": 67, "f10": 68, "f11": 87, "f12": 88,
}


def _capture_wayland_screenshot_sync(output_dir: Path) -> tuple[Path, int, int]:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"screen_{int(time.time() * 1000)}.png"

    if shutil.which("grim"):
        proc = subprocess.run(["grim", str(path)], capture_output=True, text=True, timeout=6)
        if proc.returncode == 0 and path.exists():
            with Image.open(path) as im:
                return path, im.width, im.height

    if shutil.which("scrot"):
        proc = subprocess.run(["scrot", str(path)], capture_output=True, text=True, timeout=6)
        if proc.returncode == 0 and path.exists():
            with Image.open(path) as im:
                return path, im.width, im.height

    raise RuntimeError("Не найден grim (Wayland) или scrot. Установите: sudo pacman -S grim")


@tool(
    name="take_screenshot",
    description="Сделать мгновенный скриншот экрана Wayland/Hyprland через grim (в Telegram автоматически отправится фото).",
    parameters={"type": "object", "properties": {}, "required": []},
    category="screen",
)
async def take_screenshot(ctx: ToolContext) -> ToolResult:
    out_dir = ctx.settings.resolve_path("data/screenshots")
    path, w, h = await asyncio.to_thread(_capture_wayland_screenshot_sync, out_dir)
    return ToolResult(
        ok=True,
        message=f"Скриншот экрана ({w}x{h}) готов.",
        attachments=[path],
        spoken_hint="Скриншот готов, сэр.",
    )


@tool(
    name="analyze_screen",
    description="Посмотреть на экран через grim + Gemini Vision и ответить на вопрос о том, что сейчас отображается.",
    parameters={
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "Что проанализировать или прочитать на экране"},
        },
        "required": ["question"],
    },
    category="screen",
)
async def analyze_screen(ctx: ToolContext, question: str = "Что сейчас на экране?") -> ToolResult:
    if ctx.llm is None or not ctx.settings.has_gemini:
        return ToolResult(ok=False, message="Для Vision-анализа нужен GEMINI_API_KEY в .env.")
    out_dir = ctx.settings.resolve_path("data/screenshots")
    path, _, _ = await asyncio.to_thread(_capture_wayland_screenshot_sync, out_dir)
    answer = await ctx.llm.analyze_image(
        path,
        prompt=f"Ты — Джарвис. Коротко ответь на русском по этому скриншоту экрана: {question}",
    )
    return ToolResult(ok=True, message=answer, attachments=[path])


def _ydotool_click_sync(x: int | None, y: int | None, *, double: bool = False, right: bool = False) -> tuple[bool, str]:
    if shutil.which("ydotool"):
        if x is not None and y is not None:
            subprocess.run(["ydotool", "mousemove", "--absolute", "-x", str(x), "-y", str(y)], check=False)
            time.sleep(0.05)
        btn = "0xC1" if right else "0xC0"
        subprocess.run(["ydotool", "click", btn], check=False)
        if double:
            time.sleep(0.06)
            subprocess.run(["ydotool", "click", btn], check=False)
        return True, f"Клик выполнен{f' ({x}, {y})' if x is not None else ''}."
    if shutil.which("xdotool"):
        if x is not None and y is not None:
            subprocess.run(["xdotool", "mousemove", str(x), str(y)], check=False)
        b = "3" if right else "1"
        subprocess.run(["xdotool", "click", "--repeat", "2" if double else "1", b], check=False)
        return True, f"Клик выполнен{f' ({x}, {y})' if x is not None else ''}."
    return False, "Установите ydotool и запустите ydotoold для управления мышью в Wayland."


@tool(
    name="click_on_screen_visual",
    description="Найти визуальный элемент на экране через Gemini Vision и кликнуть по нему мышью (ydotool).",
    parameters={
        "type": "object",
        "properties": {
            "target_description": {"type": "string", "description": "Описание кнопки/элемента на экране"},
            "double_click": {"type": "boolean"},
            "right_click": {"type": "boolean"},
        },
        "required": ["target_description"],
    },
    category="screen",
)
async def click_on_screen_visual(
    ctx: ToolContext,
    target_description: str,
    double_click: bool = False,
    right_click: bool = False,
) -> ToolResult:
    if ctx.llm is None or not ctx.settings.has_gemini:
        return ToolResult(ok=False, message="Визуальный клик требует GEMINI_API_KEY.")

    out_dir = ctx.settings.resolve_path("data/screenshots")
    path, width, height = await asyncio.to_thread(_capture_wayland_screenshot_sync, out_dir)

    prompt = (
        f'Найди на этом скриншоте элемент: "{target_description}".\n'
        "Верни ТОЛЬКО валидный JSON без markdown:\n"
        '{"found": true, "x": 500, "y": 300, "label": "название"}\n'
        "где x и y в шкале 0..1000. Если не найден: {\"found\": false}."
    )
    raw = await ctx.llm.analyze_image(path, prompt=prompt)
    match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
    if not match:
        return ToolResult(ok=False, message=f"Vision не вернул координаты: {raw[:180]}")

    data = json.loads(match.group(0))
    if not data.get("found"):
        return ToolResult(ok=False, message=f"Элемент «{target_description}» не найден на экране.")

    if "x" in data and "y" in data:
        nx, ny = float(data["x"]), float(data["y"])
    elif "box_2d" in data and isinstance(data["box_2d"], list) and len(data["box_2d"]) == 4:
        ymin, xmin, ymax, xmax = [float(v) for v in data["box_2d"]]
        nx, ny = (xmin + xmax) / 2.0, (ymin + ymax) / 2.0
    else:
        return ToolResult(ok=False, message=f"Некорректные координаты Vision: {data}")

    px = int(max(0, min(width - 1, (nx / 1000.0) * width)))
    py = int(max(0, min(height - 1, (ny / 1000.0) * height)))
    ok, msg = await asyncio.to_thread(_ydotool_click_sync, px, py, double=double_click, right=right_click)
    return ToolResult(ok=ok, message=f"{msg} ({data.get('label') or target_description})")


@tool(
    name="mouse_action",
    description="Управление мышью в Wayland/Hyprland (ydotool): click, double_click, right_click, move, scroll.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["click", "double_click", "right_click", "move", "scroll"]},
            "x": {"type": "integer"},
            "y": {"type": "integer"},
            "scroll_amount": {"type": "integer", "description": ">0 вверх, <0 вниз (например -5)"},
        },
        "required": ["action"],
    },
    category="screen",
)
async def mouse_action(
    ctx: ToolContext,
    action: str,
    x: int | None = None,
    y: int | None = None,
    scroll_amount: int = 0,
) -> ToolResult:
    def _run() -> tuple[bool, str]:
        if action == "scroll":
            amt = scroll_amount if scroll_amount != 0 else -5
            steps = max(1, min(15, abs(amt) // 100 if abs(amt) > 20 else abs(amt)))
            direction = steps if amt > 0 else -steps
            if shutil.which("ydotool"):
                subprocess.run(["ydotool", "mousemove", "-w", "-x", "0", "-y", str(direction)], check=False)
                return True, f"Прокрутка ({direction}) выполнена."
            if shutil.which("xdotool"):
                btn = "4" if amt > 0 else "5"
                subprocess.run(["xdotool", "click", "--repeat", str(steps), btn], check=False)
                return True, "Прокрутка выполнена."
            return False, "Не найден ydotool/xdotool."
        if action == "move" and x is not None and y is not None:
            if shutil.which("ydotool"):
                subprocess.run(["ydotool", "mousemove", "--absolute", "-x", str(x), "-y", str(y)], check=False)
                return True, f"Курсор перемещён в ({x}, {y})."
            return False, "Не найден ydotool."
        return _ydotool_click_sync(x, y, double=(action == "double_click"), right=(action == "right_click"))

    ok, msg = await asyncio.to_thread(_run)
    return ToolResult(ok=ok, message=msg)


def _send_ydotool_combo(keys: list[str]) -> bool:
    codes = [_EVDEV_KEYS[k] for k in keys if k in _EVDEV_KEYS]
    if not codes or not shutil.which("ydotool"):
        return False
    seq = [f"{c}:1" for c in codes] + [f"{c}:0" for c in reversed(codes)]
    subprocess.run(["ydotool", "key", *seq], check=False)
    return True


@tool(
    name="type_text",
    description="Ввести любой текст (поддерживает русский/кириллицу) в активное окно через wl-copy + вставку или wtype.",
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Текст для ввода"},
            "press_enter": {"type": "boolean", "description": "Нажать Enter после ввода"},
        },
        "required": ["text"],
    },
    category="screen",
)
async def type_text(ctx: ToolContext, text: str, press_enter: bool = False) -> ToolResult:
    def _do() -> tuple[bool, str]:
        if shutil.which("wtype"):
            subprocess.run(["wtype", text], check=False)
            if press_enter:
                subprocess.run(["wtype", "-k", "Return"], check=False)
            return True, f"Текст введён ({len(text)} симв.)."
        if shutil.which("wl-copy"):
            subprocess.run(["wl-copy"], input=text, text=True, check=False)
            time.sleep(0.05)
            if not _send_ydotool_combo(["ctrl", "v"]):
                if shutil.which("hyprctl"):
                    subprocess.run(["hyprctl", "dispatch", "sendshortcut", "CTRL,V,"], check=False)
            if press_enter:
                time.sleep(0.05)
                _send_ydotool_combo(["enter"])
            return True, f"Текст вставлен ({len(text)} симв.)."
        return False, "Установите wtype или wl-clipboard + ydotool."

    ok, msg = await asyncio.to_thread(_do)
    return ToolResult(ok=ok, message=msg)


@tool(
    name="press_hotkey",
    description="Нажать клавишу или комбинацию (ctrl+c, ctrl+v, alt+tab, super+return, enter, escape).",
    parameters={
        "type": "object",
        "properties": {
            "keys": {"type": "string", "description": "Клавиши через '+'"},
        },
        "required": ["keys"],
    },
    category="screen",
)
async def press_hotkey(ctx: ToolContext, keys: str) -> ToolResult:
    parts = [k.strip().lower() for k in keys.replace(" ", "+").split("+") if k.strip()]

    def _press() -> tuple[bool, str]:
        if _send_ydotool_combo(parts):
            return True, f"Нажато: {'+'.join(parts)}"
        if shutil.which("hyprctl") and len(parts) >= 2:
            mods = " ".join(p.upper() for p in parts[:-1])
            key = parts[-1].upper()
            subprocess.run(["hyprctl", "dispatch", "sendshortcut", f"{mods},{key},"], check=False)
            return True, f"Отправлено в Hyprland: {'+'.join(parts)}"
        return False, "Не найден ydotool/hyprctl для отправки клавиш."

    ok, msg = await asyncio.to_thread(_press)
    return ToolResult(ok=ok, message=msg)


@tool(
    name="focus_window",
    description="Переключиться на открытое окно Hyprland по заголовку/классу (или показать список всех окон, если пусто).",
    parameters={
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Часть названия окна или программы (пусто = список окон)"},
        },
        "required": [],
    },
    category="screen",
)
async def focus_window(ctx: ToolContext, title: str = "") -> ToolResult:
    def _run() -> tuple[bool, str, str | None]:
        if not shutil.which("hyprctl"):
            return False, "hyprctl не найден.", None
        proc = subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True, timeout=3)
        if proc.returncode != 0:
            return False, "Не удалось получить список окон Hyprland.", None
        clients = json.loads(proc.stdout or "[]")
        if not title.strip():
            lines = [
                f"[WS {c.get('workspace', {}).get('id', '?')}] {c.get('class', '')} — {c.get('title', '')}"
                for c in clients[:20]
            ]
            return True, f"Открыто окон: {len(clients)}.", "\n".join(lines)
        needle = title.lower().strip()
        for c in clients:
            t = (c.get("title") or "").lower()
            cls = (c.get("class") or "").lower()
            if needle in t or needle in cls:
                addr = c.get("address")
                if addr:
                    subprocess.run(["hyprctl", "dispatch", "focuswindow", f"address:{addr}"], check=False)
                    return True, f"Активировано окно «{c.get('title') or c.get('class')}».", None
        return False, f"Окно «{title}» не найдено.", None

    ok, msg, data = await asyncio.to_thread(_run)
    return ToolResult(ok=ok, message=msg, data=data)
