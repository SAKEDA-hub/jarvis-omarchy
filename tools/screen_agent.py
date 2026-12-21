"""Wayland / Hyprland Screen & Input Agent: grim screenshots, Gemini Vision click, kernel /dev/uinput mouse & keyboard."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from PIL import Image

from jarvis.core.uinput_ctl import input_ctl
from tools.base import ToolContext, ToolResult, tool

log = logging.getLogger("jarvis.tools.screen")

# Cache detected hyprctl dispatch mode ("lua" | "legacy") to avoid failed subprocess probes on every call
_HYPRCTL_MODE: str | None = None
_MAX_SCREENSHOTS_KEEP = 20


def _prune_old_screenshots(output_dir: Path, keep: int = _MAX_SCREENSHOTS_KEEP) -> None:
    try:
        files = sorted(output_dir.glob("screen_*.*"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[keep:]:
            old.unlink(missing_ok=True)
    except Exception:
        pass


def _capture_wayland_screenshot_sync(output_dir: Path, *, for_vision: bool = False) -> tuple[Path, int, int]:
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = int(time.time() * 1000)
    raw_path = output_dir / f"screen_{stamp}.png"

    captured = False
    if shutil.which("grim"):
        proc = subprocess.run(["grim", str(raw_path)], capture_output=True, text=True, timeout=6)
        captured = proc.returncode == 0 and raw_path.exists()
    elif shutil.which("scrot"):
        proc = subprocess.run(["scrot", str(raw_path)], capture_output=True, text=True, timeout=6)
        captured = proc.returncode == 0 and raw_path.exists()
    else:
        raise RuntimeError("Не найден grim (Wayland) или scrot. Установите: sudo pacman -S grim")

    if not captured:
        raise RuntimeError("Не удалось сделать скриншот экрана.")

    with Image.open(raw_path) as im:
        w, h = im.width, im.height
        if for_vision:
            # Resize & compress to JPEG for ~10x faster Vision upload while keeping sharp UI legibility
            max_dim = 1280
            if max(w, h) > max_dim:
                scale = max_dim / float(max(w, h))
                im = im.resize((int(round(w * scale)), int(round(h * scale))), Image.Resampling.LANCZOS)
            jpg_path = output_dir / f"screen_{stamp}.jpg"
            im.convert("RGB").save(jpg_path, format="JPEG", quality=82, optimize=False)
            raw_path.unlink(missing_ok=True)
            _prune_old_screenshots(output_dir)
            return jpg_path, w, h

    _prune_old_screenshots(output_dir)
    return raw_path, w, h


async def _prepare_screen_for_gui(ctx: ToolContext) -> None:
    """Hide J.A.R.V.I.S. floating HUD before taking a screenshot/clicking so it never blocks target apps."""
    if ctx.on_before_gui_action is not None:
        try:
            ctx.on_before_gui_action()
            await asyncio.sleep(0.10)
        except Exception:
            pass


async def _locate_visual_target(ctx: ToolContext, target_description: str) -> tuple[bool, float, float, str]:
    """Use Gemini Vision on a fresh grim screenshot to return exact 0..1000 normalized (nx, ny) coordinates."""
    if ctx.llm is None or not ctx.settings.has_gemini:
        return False, 0.0, 0.0, "Для визуального поиска на экране нужен GEMINI_API_KEY."

    await _prepare_screen_for_gui(ctx)
    out_dir = ctx.settings.resolve_path("data/screenshots")
    path, _, _ = await asyncio.to_thread(_capture_wayland_screenshot_sync, out_dir, for_vision=True)
    win_cls, win_title = await asyncio.to_thread(input_ctl.get_active_window_info)
    ctx_hint = f"Активное окно: {win_cls} — {win_title}.\n" if (win_cls or win_title) else ""

    prompt = (
        f"{ctx_hint}"
        f'Найди на этом скриншоте UI-элемент: "{target_description}".\n'
        "Выдели плотную рамку box_2d [ymin, xmin, ymax, xmax] ТОЛЬКО вокруг самого кликабельного элемента "
        "(кнопки, иконки, текста, строки поля ввода), а не всего родительского блока. "
        "Координаты нормализованы от 0 до 1000 (x=0 слева, x=1000 справа; y=0 сверху, y=1000 снизу).\n"
        "Верни ТОЛЬКО валидный JSON без markdown:\n"
        '{"found": true, "x": 500, "y": 300, "box_2d": [ymin, xmin, ymax, xmax], "label": "название"}\n'
        'Если элемент не виден на экране: {"found": false, "reason": "что видно вместо него"}.'
    )
    raw = await ctx.llm.analyze_image(path, prompt=prompt)
    match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
    if not match:
        return False, 0.0, 0.0, f"Vision не вернул координаты: {raw[:180]}"

    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return False, 0.0, 0.0, f"Некорректный JSON от Vision: {raw[:160]}"

    if not data.get("found"):
        reason = data.get("reason") or "элемент не виден"
        return False, 0.0, 0.0, f"Элемент «{target_description}» не найден на экране ({reason})."

    if "box_2d" in data and isinstance(data["box_2d"], list) and len(data["box_2d"]) == 4:
        ymin, xmin, ymax, xmax = [float(v) for v in data["box_2d"]]
        nx, ny = (xmin + xmax) / 2.0, (ymin + ymax) / 2.0
    elif "x" in data and "y" in data:
        nx, ny = float(data["x"]), float(data["y"])
    else:
        return False, 0.0, 0.0, f"Некорректные координаты Vision: {data}"

    nx = max(0.0, min(1000.0, nx))
    ny = max(0.0, min(1000.0, ny))
    label = str(data.get("label") or target_description)
    return True, nx, ny, label


@tool(
    name="take_screenshot",
    description="Сделать мгновенный скриншот экрана Wayland/Hyprland через grim.",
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
    description="Посмотреть на экран через grim + Gemini Vision и описать, какие окна, кнопки, поля ввода или чаты сейчас видны.",
    parameters={
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "Что проанализировать или найти на экране"},
        },
        "required": ["question"],
    },
    category="screen",
)
async def analyze_screen(ctx: ToolContext, question: str = "Что сейчас на экране?") -> ToolResult:
    if ctx.llm is None or not ctx.settings.has_gemini:
        return ToolResult(ok=False, message="Для Vision-анализа нужен GEMINI_API_KEY в .env.")
    await _prepare_screen_for_gui(ctx)
    out_dir = ctx.settings.resolve_path("data/screenshots")
    path, _, _ = await asyncio.to_thread(_capture_wayland_screenshot_sync, out_dir, for_vision=True)
    answer = await ctx.llm.analyze_image(
        path,
        prompt=f"Ты — Джарвис. Коротко и точно ответь на русском по этому скриншоту экрана: {question}",
    )
    return ToolResult(ok=True, message=answer, attachments=[path])


@tool(
    name="click_on_screen_visual",
    description="Найти визуальный элемент (кнопку, контакт, иконку, поле, ссылку) на экране через Gemini Vision и точно кликнуть по нему мышью.",
    parameters={
        "type": "object",
        "properties": {
            "target_description": {"type": "string", "description": "Подробное описание элемента на экране (например: 'чат с контактом Любимая в левом списке Telegram')"},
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
    ok, nx, ny, label = await _locate_visual_target(ctx, target_description)
    if not ok:
        return ToolResult(ok=False, message=label)

    btn = "right" if right_click else "left"
    try:
        pos = await asyncio.to_thread(input_ctl.click_norm, nx, ny, button=btn, double=double_click)
        log.info("Visual click '%s' at norm=(%.1f, %.1f) logical=%s", label, nx, ny, pos)
        return ToolResult(ok=True, message=f"Клик выполнен по элементу «{label}» ({pos}).")
    except Exception as exc:
        return ToolResult(ok=False, message=f"Ошибка клика мышью: {exc}")


@tool(
    name="click_and_type",
    description="Найти поле ввода (поиск, строка сообщения, адресная строка и т.д.) через Vision, кликнуть по нему мышью и ввести текст (поддерживает кириллицу и Enter).",
    parameters={
        "type": "object",
        "properties": {
            "target_description": {"type": "string", "description": "Описание поля ввода на экране (например: 'поле поиска чатов в левом верхнем углу Telegram' или 'поле ввода сообщения внизу чата')"},
            "text": {"type": "string", "description": "Текст для ввода"},
            "press_enter": {"type": "boolean", "description": "Нажать Enter после ввода (например, чтобы отправить сообщение или выполнить поиск)"},
            "clear_first": {"type": "boolean", "description": "Очистить поле (Ctrl+A, Backspace) перед вводом"},
        },
        "required": ["target_description", "text"],
    },
    category="screen",
)
async def click_and_type(
    ctx: ToolContext,
    target_description: str,
    text: str,
    press_enter: bool = False,
    clear_first: bool = False,
) -> ToolResult:
    ok, nx, ny, label = await _locate_visual_target(ctx, target_description)
    if not ok:
        return ToolResult(ok=False, message=label)

    def _click_and_paste() -> tuple[bool, str]:
        pos = input_ctl.click_norm(nx, ny, button="left", double=False)
        time.sleep(0.06)
        pasted, msg = input_ctl.paste_text(text, press_enter=press_enter, clear_first=clear_first)
        if not pasted:
            return False, msg
        return True, f"Кликнул по «{label}» ({pos}) и ввёл текст ({len(text)} симв.){' + Enter' if press_enter else ''}."

    try:
        res_ok, res_msg = await asyncio.to_thread(_click_and_paste)
        return ToolResult(ok=res_ok, message=res_msg)
    except Exception as exc:
        return ToolResult(ok=False, message=f"Ошибка ввода: {exc}")


@tool(
    name="mouse_action",
    description="Точное управление мышью в Wayland/Hyprland: click, double_click, right_click, move, scroll, drag. Координаты x, y задаются в шкале 0..1000.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["click", "double_click", "right_click", "move", "scroll", "drag"]},
            "x": {"type": "number", "description": "Координата X (0..1000)"},
            "y": {"type": "number", "description": "Координата Y (0..1000)"},
            "x2": {"type": "number", "description": "Конечная X для drag (0..1000)"},
            "y2": {"type": "number", "description": "Конечная Y для drag (0..1000)"},
            "scroll_amount": {"type": "integer", "description": ">0 вверх, <0 вниз (например -5)"},
        },
        "required": ["action"],
    },
    category="screen",
)
async def mouse_action(
    ctx: ToolContext,
    action: str,
    x: float | None = None,
    y: float | None = None,
    x2: float | None = None,
    y2: float | None = None,
    scroll_amount: int = 0,
) -> ToolResult:
    if action in ("click", "double_click", "right_click", "drag"):
        await _prepare_screen_for_gui(ctx)

    def _run() -> tuple[bool, str]:
        if action == "scroll":
            amt = scroll_amount if scroll_amount != 0 else -5
            steps = max(1, min(15, abs(amt) // 100 if abs(amt) > 20 else abs(amt)))
            input_ctl.scroll(steps if amt > 0 else -steps)
            return True, f"Прокрутка {'вверх' if amt > 0 else 'вниз'} выполнена."
        if action == "drag" and x is not None and y is not None and x2 is not None and y2 is not None:
            input_ctl.drag_norm(x, y, x2, y2)
            return True, f"Перетаскивание ({x:.0f},{y:.0f}) -> ({x2:.0f},{y2:.0f}) выполнено."
        if action == "move" and x is not None and y is not None:
            pos = input_ctl.move_norm(x, y)
            return True, f"Курсор перемещён в {pos}."
        btn = "right" if action == "right_click" else "left"
        pos = input_ctl.click_norm(x, y, button=btn, double=(action == "double_click"))
        return True, f"Клик выполнен{f' в {pos}' if pos else ''}."

    try:
        ok, msg = await asyncio.to_thread(_run)
        return ToolResult(ok=ok, message=msg)
    except Exception as exc:
        return ToolResult(ok=False, message=f"Ошибка управления мышью: {exc}")


@tool(
    name="type_text",
    description="Ввести любой текст (поддерживает кириллицу, эмодзи, знаки препинания) в текущее активное поле ввода.",
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Текст для ввода"},
            "press_enter": {"type": "boolean", "description": "Нажать Enter после ввода"},
            "clear_first": {"type": "boolean", "description": "Очистить поле (Ctrl+A, Backspace) перед вводом"},
        },
        "required": ["text"],
    },
    category="screen",
)
async def type_text(ctx: ToolContext, text: str, press_enter: bool = False, clear_first: bool = False) -> ToolResult:
    try:
        ok, msg = await asyncio.to_thread(
            input_ctl.paste_text, text, press_enter=press_enter, clear_first=clear_first
        )
        return ToolResult(ok=ok, message=msg)
    except Exception as exc:
        return ToolResult(ok=False, message=f"Ошибка ввода текста: {exc}")


@tool(
    name="press_hotkey",
    description="Нажать клавишу или комбинацию (enter, escape, tab, ctrl+k, ctrl+f, ctrl+c, ctrl+v, ctrl+a, backspace, alt+tab, down, up).",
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
        if input_ctl.press_keys(parts):
            return True, f"Нажато: {'+'.join(parts)}"
        return False, f"Неизвестная клавиша или комбинация: {keys}"

    try:
        ok, msg = await asyncio.to_thread(_press)
        return ToolResult(ok=ok, message=msg)
    except Exception as exc:
        return ToolResult(ok=False, message=f"Ошибка нажатия клавиш: {exc}")


@tool(
    name="wait_seconds",
    description="Подождать указанное количество секунд (0.2–5.0), чтобы окно приложения успело открыться или прогрузиться.",
    parameters={
        "type": "object",
        "properties": {
            "seconds": {"type": "number", "description": "Время ожидания в секундах (например 1.2)"},
        },
        "required": ["seconds"],
    },
    category="screen",
)
async def wait_seconds(ctx: ToolContext, seconds: float = 1.0) -> ToolResult:
    clamped = max(0.2, min(5.0, float(seconds)))
    await asyncio.sleep(clamped)
    return ToolResult(ok=True, message=f"Пауза {clamped:.1f} с завершена.")


@tool(
    name="focus_window",
    description="Переключиться на открытое окно Hyprland по названию/классу (или показать список всех окон, если пусто).",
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
                global _HYPRCTL_MODE
                addr = c.get("address")
                ws_id = c.get("workspace", {}).get("id")
                if _HYPRCTL_MODE == "legacy":
                    if ws_id is not None:
                        subprocess.run(["hyprctl", "dispatch", "workspace", str(int(ws_id))], capture_output=True, check=False)
                    if addr:
                        subprocess.run(["hyprctl", "dispatch", "focuswindow", f"address:{addr}"], capture_output=True, check=False)
                else:
                    if ws_id is not None:
                        subprocess.run(
                            ["hyprctl", "dispatch", f"hl.dsp.focus({{ workspace = {int(ws_id)} }})"],
                            capture_output=True,
                            check=False,
                        )
                    if addr:
                        r = subprocess.run(
                            ["hyprctl", "dispatch", f'hl.dsp.focus({{ window = "address:{addr}" }})'],
                            capture_output=True,
                            check=False,
                        )
                        if r.returncode != 0:
                            _HYPRCTL_MODE = "legacy"
                            if ws_id is not None:
                                subprocess.run(["hyprctl", "dispatch", "workspace", str(int(ws_id))], capture_output=True, check=False)
                            subprocess.run(["hyprctl", "dispatch", "focuswindow", f"address:{addr}"], capture_output=True, check=False)
                        else:
                            _HYPRCTL_MODE = "lua"
                return True, f"Активировано окно «{c.get('title') or c.get('class')}».", None
        return False, f"Окно «{title}» не найдено.", None

    ok, msg, data = await asyncio.to_thread(_run)
    return ToolResult(ok=ok, message=msg, data=data)
