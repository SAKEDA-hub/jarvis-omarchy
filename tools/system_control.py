"""Omarchy Linux / Hyprland / Arch system control: apps, PipeWire wpctl, MPRIS playerctl, Hyprland workspaces, processes, power."""

from __future__ import annotations

import asyncio
import difflib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import psutil

from tools.base import ToolContext, ToolResult, tool

# Omarchy Linux (Arch + Hyprland) native application & webapp aliases
APP_ALIASES: dict[str, list[str]] = {
    "браузер": ["omarchy-launch-browser", "chromium", "brave", "google-chrome-stable", "firefox"],
    "интернет": ["omarchy-launch-browser", "chromium", "firefox"],
    "хром": ["chromium", "google-chrome-stable"],
    "хромиум": ["chromium"],
    "chromium": ["chromium"],
    "chrome": ["chromium", "google-chrome-stable"],
    "brave": ["brave"],
    "firefox": ["firefox"],
    "фаерфокс": ["firefox"],
    "файрфокс": ["firefox"],
    "лиса": ["firefox"],
    "терминал": ["xdg-terminal-exec", "foot", "alacritty", "ghostty", "kitty"],
    "консоль": ["xdg-terminal-exec", "foot", "alacritty", "ghostty", "kitty"],
    "foot": ["foot"],
    "alacritty": ["alacritty"],
    "ghostty": ["ghostty"],
    "проводник": ["nautilus", "thunar", "dolphin"],
    "файлы": ["nautilus", "thunar", "dolphin"],
    "файловый менеджер": ["nautilus", "thunar", "dolphin"],
    "nautilus": ["nautilus"],
    "блокнот": ["xdg-terminal-exec nvim", "gnome-text-editor", "kate", "mousepad"],
    "редактор": ["code", "xdg-terminal-exec nvim"],
    "nvim": ["xdg-terminal-exec nvim"],
    "neovim": ["xdg-terminal-exec nvim"],
    "неовим": ["xdg-terminal-exec nvim"],
    "vscode": ["code"],
    "vs code": ["code"],
    "вскод": ["code"],
    "вс код": ["code"],
    "код": ["code"],
    "code": ["code"],
    "антигравити": ["antigravity"],
    "antigravity": ["antigravity"],
    "калькулятор": ["gnome-calculator", "qalculate-gtk", "kcalc"],
    "телеграм": ["Telegram", "telegram-desktop"],
    "телеграмм": ["Telegram", "telegram-desktop"],
    "телега": ["Telegram", "telegram-desktop"],
    "телегу": ["Telegram", "telegram-desktop"],
    "telegram": ["Telegram", "telegram-desktop"],
    "тг": ["Telegram", "telegram-desktop"],
    "дискорд": ["gtk-launch Discord", "discord", "vesktop"],
    "discord": ["gtk-launch Discord", "discord", "vesktop"],
    "ютуб": ["gtk-launch YouTube", "xdg-open https://www.youtube.com"],
    "ютьюб": ["gtk-launch YouTube", "xdg-open https://www.youtube.com"],
    "youtube": ["gtk-launch YouTube", "xdg-open https://www.youtube.com"],
    "ватсап": ["gtk-launch WhatsApp", "xdg-open https://web.whatsapp.com"],
    "ватсапп": ["gtk-launch WhatsApp", "xdg-open https://web.whatsapp.com"],
    "whatsapp": ["gtk-launch WhatsApp", "xdg-open https://web.whatsapp.com"],
    "чатгпт": ["gtk-launch chatgpt", "xdg-open https://chatgpt.com"],
    "чат гпт": ["gtk-launch chatgpt", "xdg-open https://chatgpt.com"],
    "chatgpt": ["gtk-launch chatgpt", "xdg-open https://chatgpt.com"],
    "зум": ["gtk-launch Zoom", "zoom"],
    "zoom": ["gtk-launch Zoom", "zoom"],
    "спотифай": ["spotify", "xdg-open https://open.spotify.com"],
    "spotify": ["spotify", "xdg-open https://open.spotify.com"],
    "стим": ["steam"],
    "steam": ["steam"],
    "obsidian": ["obsidian"],
    "обсидиан": ["obsidian"],
    "заметки": ["obsidian"],
    "диспетчер задач": ["xdg-terminal-exec btop", "xdg-terminal-exec htop"],
    "btop": ["xdg-terminal-exec btop"],
    "настройки": ["omarchy-menu", "pavucontrol"],
}


def _run_cmd(args: list[str], timeout: float = 5.0) -> tuple[int, str, str]:
    proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()


def _clean_app_query(raw: str) -> str:
    q = re.sub(r"[?!.,«»\"']+", " ", raw.lower()).strip()
    q = re.sub(r"^(?:мне|пожалуйста|сейчас|быстро|приложение|программу|прогу|окно)\s+", "", q).strip()
    q = re.sub(r"\s+(?:пожалуйста|сейчас|быстро|мне)$", "", q).strip()
    return q


def _resolve_alias(query: str) -> tuple[str, list[str]] | None:
    if query in APP_ALIASES:
        return query, APP_ALIASES[query]
    # Try stripping common Russian case endings (браузере -> браузер, телеграме -> телеграм, ютубе -> ютуб)
    for suffix in ("ами", "ями", "ом", "ем", "ой", "ей", "у", "ю", "е", "и", "а", "я"):
        if len(query) > len(suffix) + 3 and query.endswith(suffix):
            stem = query[: -len(suffix)]
            if stem in APP_ALIASES:
                return stem, APP_ALIASES[stem]
    # Fuzzy match typos (e.g. "тлеграмм" -> "телеграмм", "броузер" -> "браузер")
    matches = difflib.get_close_matches(query, list(APP_ALIASES.keys()), n=1, cutoff=0.72)
    if matches:
        best = matches[0]
        return best, APP_ALIASES[best]
    return None


def _list_desktop_entries() -> list[tuple[str, str]]:
    """Return list of (desktop_id, human_name_lower) across user and system desktop dirs."""
    entries: list[tuple[str, str]] = []
    seen: set[str] = set()
    dirs = [
        Path.home() / ".local/share/applications",
        Path("/usr/share/applications"),
        Path("/usr/local/share/applications"),
    ]
    for d in dirs:
        if not d.is_dir():
            continue
        for f in d.glob("*.desktop"):
            if f.stem in seen:
                continue
            seen.add(f.stem)
            name = f.stem.lower()
            try:
                for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("Name="):
                        name = line.split("=", 1)[1].strip().lower()
                        break
            except Exception:
                pass
            entries.append((f.stem, name))
    return entries


def _find_desktop_entry(query: str) -> str | None:
    q = _clean_app_query(query)
    if not q:
        return None
    entries = _list_desktop_entries()
    for stem, name in entries:
        if q == stem.lower() or q == name:
            return stem
    for stem, name in entries:
        if q in stem.lower() or q in name:
            return stem
    # Fuzzy match desktop entry names
    all_names = {name: stem for stem, name in entries}
    all_stems = {stem.lower(): stem for stem, _ in entries}
    m = difflib.get_close_matches(q, list(all_names.keys()), n=1, cutoff=0.72)
    if m:
        return all_names[m[0]]
    m2 = difflib.get_close_matches(q, list(all_stems.keys()), n=1, cutoff=0.72)
    if m2:
        return all_stems[m2[0]]
    return None


def _exec_in_hyprland(cmd: str) -> None:
    subprocess.Popen(
        cmd,
        shell=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def _launch_app_sync(app_name: str, args: str = "") -> tuple[bool, str]:
    raw = app_name.strip()
    key = _clean_app_query(raw)
    resolved = _resolve_alias(key)
    display_name = resolved[0] if resolved else key
    candidates = resolved[1] if resolved else [key, raw]

    chosen_cmd: str | None = None
    for cand in candidates:
        parts = cand.split()
        if not parts:
            continue
        if parts[0] == "gtk-launch" and len(parts) >= 2:
            # Verify the .desktop file exists before choosing gtk-launch
            if _find_desktop_entry(parts[1]) and shutil.which("gtk-launch"):
                chosen_cmd = cand
                break
        elif shutil.which(parts[0]):
            chosen_cmd = f"{cand} {args}".strip() if args else cand
            break

    if not chosen_cmd and Path(raw).exists():
        chosen_cmd = f'"{raw}" {args}'.strip()

    if chosen_cmd:
        _exec_in_hyprland(chosen_cmd)
        return True, f"Запускаю {display_name}."

    # Fallback: search .desktop files via gtk-launch (inside Hyprland dispatch)
    desktop_id = _find_desktop_entry(key)
    if desktop_id and shutil.which("gtk-launch"):
        _exec_in_hyprland(f"gtk-launch {desktop_id}")
        return True, f"Запускаю {desktop_id}."

    return False, f"Приложение «{raw}» не найдено в системе."


@tool(
    name="open_application",
    description="Запустить любое приложение в Omarchy Linux / Hyprland (Chromium, Alacritty, Neovim, VS Code, Telegram, Discord, Spotify, Nautilus, Steam, btop и др.).",
    parameters={
        "type": "object",
        "properties": {
            "app_name": {"type": "string", "description": "Название приложения или бинарника"},
            "args": {"type": "string", "description": "Необязательные аргументы"},
        },
        "required": ["app_name"],
    },
    category="system",
)
async def open_application(ctx: ToolContext, app_name: str, args: str = "") -> ToolResult:
    ok, msg = await asyncio.to_thread(_launch_app_sync, app_name, args)
    return ToolResult(ok=ok, message=msg)


@tool(
    name="open_path",
    description="Открыть любой файл или папку в Omarchy через xdg-open (рабочий стол, загрузки, документы, домашняя или путь).",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Путь или алиас папки"},
        },
        "required": ["path"],
    },
    category="system",
)
async def open_path(ctx: ToolContext, path: str) -> ToolResult:
    home = Path.home()
    shortcuts = {
        "рабочий стол": home / "Desktop",
        "desktop": home / "Desktop",
        "загрузки": home / "Downloads",
        "downloads": home / "Downloads",
        "документы": home / "Documents",
        "documents": home / "Documents",
        "изображения": home / "Pictures",
        "картинки": home / "Pictures",
        "видео": home / "Videos",
        "музыка": home / "Music",
        "домашняя": home,
        "home": home,
    }
    resolved = shortcuts.get(path.strip().lower(), Path(os.path.expandvars(path.strip())).expanduser())
    if not resolved.exists():
        return ToolResult(ok=False, message=f"Путь не найден: {resolved}")

    def _open() -> None:
        subprocess.Popen(
            ["xdg-open", str(resolved)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

    await asyncio.to_thread(_open)
    return ToolResult(ok=True, message=f"Открыто: {resolved}")


def _search_files_sync(query: str, directory: str = "", max_results: int = 10) -> list[str]:
    q = query.strip()
    home = Path.home()
    search_root = Path(os.path.expandvars(directory)).expanduser() if directory else home

    # Fast native fd search if installed (standard in Omarchy!)
    if shutil.which("fd"):
        rc, out, _ = _run_cmd(
            ["fd", "--ignore-case", "--max-results", str(max_results), q, str(search_root)],
            timeout=4.0,
        )
        if rc == 0 and out:
            return [line.strip() for line in out.splitlines() if line.strip()][:max_results]

    ql = q.lower()
    roots = [search_root] if directory else [home / "Desktop", home / "Downloads", home / "Documents", Path.cwd()]
    matches: list[str] = []
    deadline = time.perf_counter() + 4.0
    for root in roots:
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [
                d for d in dirnames if not d.startswith(".") and d not in {"node_modules", "__pycache__", "venv"}
            ]
            if time.perf_counter() > deadline:
                return matches
            for name in filenames + dirnames:
                if ql in name.lower():
                    matches.append(str(Path(dirpath) / name))
                    if len(matches) >= max_results:
                        return matches
    return matches


@tool(
    name="find_files",
    description="Быстро найти файлы или папки на ПК (использует fd в Omarchy или локальный поиск).",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Часть имени файла"},
            "directory": {"type": "string", "description": "Необязательная папка поиска"},
            "max_results": {"type": "integer", "description": "Максимум результатов (по умолчанию 10)"},
        },
        "required": ["query"],
    },
    category="system",
)
async def find_files(ctx: ToolContext, query: str, directory: str = "", max_results: int = 10) -> ToolResult:
    matches = await asyncio.to_thread(_search_files_sync, query, directory, max_results)
    if not matches:
        return ToolResult(ok=False, message=f"По запросу «{query}» ничего не найдено.")
    return ToolResult(ok=True, message=f"Найдено объектов: {len(matches)}.", data="\n".join(matches))


@tool(
    name="send_file_to_phone",
    description="Отправить файл с ПК пользователю в Telegram.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Путь к файлу на ПК"},
        },
        "required": ["path"],
    },
    category="system",
)
async def send_file_to_phone(ctx: ToolContext, path: str) -> ToolResult:
    p = Path(os.path.expandvars(path.strip())).expanduser()
    if not p.is_file():
        return ToolResult(ok=False, message=f"Файл не найден: {p}")
    return ToolResult(ok=True, message=f"Файл «{p.name}» подготовлен к отправке.", attachments=[p])


def _volume_pipewire_sync(action: str, level: int | None = None) -> tuple[bool, str]:
    act = action.lower().strip()
    if shutil.which("wpctl"):
        sink = "@DEFAULT_AUDIO_SINK@"
        if act == "up":
            step = level if level is not None else 10
            _run_cmd(["wpctl", "set-mute", sink, "0"])
            _run_cmd(["wpctl", "set-volume", "-l", "1.0", sink, f"{step}%+"])
        elif act == "down":
            step = level if level is not None else 10
            _run_cmd(["wpctl", "set-volume", sink, f"{step}%-"])
        elif act == "set":
            if level is None:
                return False, "Укажите уровень от 0 до 100."
            pct = max(0, min(100, int(level)))
            _run_cmd(["wpctl", "set-mute", sink, "0"])
            _run_cmd(["wpctl", "set-volume", sink, f"{pct}%"])
        elif act == "mute":
            _run_cmd(["wpctl", "set-mute", sink, "1"])
            return True, "Звук выключен."
        elif act == "unmute":
            _run_cmd(["wpctl", "set-mute", sink, "0"])
        elif act != "get":
            return False, f"Неизвестное действие громкости: {action}"

        _, out, _ = _run_cmd(["wpctl", "get-volume", sink])
        # Output format: "Volume: 0.65" or "Volume: 0.65 [MUTED]"
        pct_str = out
        try:
            parts = out.split()
            val = round(float(parts[1]) * 100)
            muted = "[MUTED]" in out
            pct_str = f"Громкость {val}%{' (без звука)' if muted else ''}."
        except Exception:
            pass
        return True, pct_str

    if shutil.which("pactl"):
        sink = "@DEFAULT_SINK@"
        if act == "up":
            _run_cmd(["pactl", "set-sink-volume", sink, f"+{level or 10}%"])
            return True, "Громкость увеличена."
        if act == "down":
            _run_cmd(["pactl", "set-sink-volume", sink, f"-{level or 10}%"])
            return True, "Громкость снижена."
        if act == "set" and level is not None:
            _run_cmd(["pactl", "set-sink-volume", sink, f"{max(0, min(100, int(level)))}%"])
            return True, f"Громкость установлена на {level}%."
        if act == "mute":
            _run_cmd(["pactl", "set-sink-mute", sink, "1"])
            return True, "Звук выключен."
        if act == "unmute":
            _run_cmd(["pactl", "set-sink-mute", sink, "0"])
            return True, "Звук включён."

    return False, "Не найден wpctl (PipeWire) или pactl."


@tool(
    name="set_volume",
    description="Управление громкостью PipeWire (wpctl): громче (up), тише (down), процент (set), mute, unmute, get.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["up", "down", "set", "mute", "unmute", "get"]},
            "level": {"type": "integer", "description": "Уровень 0..100 или шаг изменения"},
        },
        "required": ["action"],
    },
    category="system",
)
async def set_volume(ctx: ToolContext, action: str, level: int | None = None) -> ToolResult:
    ok, msg = await asyncio.to_thread(_volume_pipewire_sync, action, level)
    return ToolResult(ok=ok, message=msg)


@tool(
    name="media_control",
    description="Управление медиа (Spotify, браузер, плееры) через MPRIS playerctl: playpause, next, prev, stop.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["playpause", "next", "prev", "stop"]},
        },
        "required": ["action"],
    },
    category="system",
)
async def media_control(ctx: ToolContext, action: str) -> ToolResult:
    if not shutil.which("playerctl"):
        return ToolResult(ok=False, message="Установите пакет playerctl (sudo pacman -S playerctl).")
    cmd_map = {"playpause": "play-pause", "next": "next", "prev": "previous", "stop": "stop"}
    sub = cmd_map.get(action.lower())
    if not sub:
        return ToolResult(ok=False, message=f"Неизвестная команда: {action}")
    rc, _, err = await asyncio.to_thread(_run_cmd, ["playerctl", sub])
    if rc != 0:
        return ToolResult(ok=False, message=f"Активный медиаплеер не найден ({err}).")
    return ToolResult(ok=True, message=f"Медиа-команда «{action}» выполнена.")


_HYPRCTL_MODE: str | None = None


@tool(
    name="hyprland_control",
    description="Управление Hyprland в Omarchy: переключить workspace (switch_workspace), перенести окно (move_to_workspace), плавающий режим (toggle_floating), на весь экран (toggle_fullscreen), перезагрузить конфиг (reload).",
    parameters={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "switch_workspace",
                    "move_to_workspace",
                    "toggle_floating",
                    "toggle_fullscreen",
                    "reload",
                ],
            },
            "workspace": {"type": "integer", "description": "Номер рабочего пространства (1..10)"},
        },
        "required": ["action"],
    },
    category="system",
)
async def hyprland_control(ctx: ToolContext, action: str, workspace: int = 1) -> ToolResult:
    global _HYPRCTL_MODE
    if not shutil.which("hyprctl"):
        return ToolResult(ok=False, message="hyprctl не найден (не сессия Hyprland).")

    lua_cmds = {
        "switch_workspace": ["hyprctl", "dispatch", f"hl.dsp.focus({{ workspace = {int(workspace)} }})"],
        "move_to_workspace": ["hyprctl", "dispatch", f"hl.dsp.window.move({{ workspace = {int(workspace)} }})"],
        "toggle_floating": ["hyprctl", "dispatch", 'hl.dsp.window.float({ action = "toggle" })'],
        "toggle_fullscreen": ["hyprctl", "dispatch", 'hl.dsp.window.fullscreen({ mode = "fullscreen" })'],
        "reload": ["hyprctl", "reload"],
    }
    legacy_cmds = {
        "switch_workspace": ["hyprctl", "dispatch", "workspace", str(workspace)],
        "move_to_workspace": ["hyprctl", "dispatch", "movetoworkspace", str(workspace)],
        "toggle_floating": ["hyprctl", "dispatch", "togglefloating"],
        "toggle_fullscreen": ["hyprctl", "dispatch", "fullscreen", "1"],
        "reload": ["hyprctl", "reload"],
    }
    if action not in lua_cmds:
        return ToolResult(ok=False, message=f"Неизвестное действие Hyprland: {action}")
    if _HYPRCTL_MODE == "legacy" and action != "reload":
        rc, _, err = await asyncio.to_thread(_run_cmd, legacy_cmds[action])
    else:
        rc, _, err = await asyncio.to_thread(_run_cmd, lua_cmds[action])
        if rc != 0 and action != "reload":
            rc, _, err = await asyncio.to_thread(_run_cmd, legacy_cmds[action])
            if rc == 0:
                _HYPRCTL_MODE = "legacy"
        elif rc == 0 and action != "reload":
            _HYPRCTL_MODE = "lua"
    if rc != 0:
        return ToolResult(ok=False, message=f"Ошибка hyprctl: {err}")
    return ToolResult(ok=True, message=f"Hyprland: {action} выполнено.")


def _read_linux_gpu_summary() -> str | None:
    if shutil.which("nvidia-smi"):
        try:
            rc, out, _ = _run_cmd(
                [
                    "nvidia-smi",
                    "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                    "--format=csv,noheader,nounits",
                ],
                timeout=2.0,
            )
            if rc == 0 and out:
                name, util, used, total, temp = [x.strip() for x in out.split(",")]
                return f"GPU {name.replace('NVIDIA GeForce ', '')}: {util}%, VRAM {used}/{total} МБ, {temp}°C"
        except Exception:
            pass
    # AMD / Intel GPU fallback via sysfs
    for card in sorted(Path("/sys/class/drm").glob("card[0-9]/device")):
        busy = card / "gpu_busy_percent"
        if busy.exists():
            try:
                pct = busy.read_text().strip()
                return f"GPU: загрузка {pct}%"
            except Exception:
                pass
    return None


@tool(
    name="system_status",
    description="Получить статус Omarchy Linux: CPU, RAM, диск, GPU и батарея (если ноутбук).",
    parameters={"type": "object", "properties": {}, "required": []},
    category="system",
)
async def system_status(ctx: ToolContext) -> ToolResult:
    def _collect() -> str:
        cpu = psutil.cpu_percent(interval=0.05)
        vm = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        lines = [
            f"CPU: {cpu:.0f}%",
            f"RAM: {vm.used / (1024**3):.1f} / {vm.total / (1024**3):.1f} ГБ ({vm.percent:.0f}%)",
            f"Диск /: свободно {disk.free / (1024**3):.1f} ГБ",
        ]
        gpu = _read_linux_gpu_summary()
        if gpu:
            lines.append(gpu)
        batt = psutil.sensors_battery()
        if batt is not None:
            plug = "от сети" if batt.power_plugged else "от батареи"
            lines.append(f"Заряд: {batt.percent:.0f}% ({plug})")
        return " | ".join(lines)

    return ToolResult(ok=True, message=await asyncio.to_thread(_collect))


@tool(
    name="list_processes",
    description="Показать топ процессов по памяти в Linux (опционально с фильтром).",
    parameters={
        "type": "object",
        "properties": {
            "filter_name": {"type": "string", "description": "Фильтр имени"},
            "limit": {"type": "integer", "description": "Количество (по умолчанию 12)"},
        },
        "required": [],
    },
    category="system",
)
async def list_processes(ctx: ToolContext, filter_name: str = "", limit: int = 12) -> ToolResult:
    def _scan() -> list[str]:
        rows: list[tuple[float, int, str]] = []
        flt = filter_name.lower().strip()
        for p in psutil.process_iter(["pid", "name", "memory_info"]):
            try:
                name = p.info["name"] or ""
                if flt and flt not in name.lower():
                    continue
                mem_mb = (p.info["memory_info"].rss / (1024**2)) if p.info["memory_info"] else 0.0
                rows.append((mem_mb, p.info["pid"], name))
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        rows.sort(reverse=True)
        return [f"PID {pid}: {name} ({mem:.0f} МБ)" for mem, pid, name in rows[:limit]]

    items = await asyncio.to_thread(_scan)
    if not items:
        return ToolResult(ok=False, message="Подходящие процессы не найдены.")
    return ToolResult(ok=True, message=f"Процессов: {len(items)}.", data="\n".join(items))


@tool(
    name="kill_process",
    description="Завершить процесс по имени или PID. Деструктивное действие — запрашивает подтверждение человека.",
    parameters={
        "type": "object",
        "properties": {
            "target": {"type": "string", "description": "Имя процесса или PID"},
        },
        "required": ["target"],
    },
    dangerous=True,
    category="system",
)
async def kill_process(ctx: ToolContext, target: str) -> ToolResult:
    def _kill() -> tuple[bool, str]:
        raw = target.strip()
        if raw.isdigit():
            p = psutil.Process(int(raw))
            name = p.name()
            p.terminate()
            return True, f"Процесс {name} (PID {raw}) завершён."
        killed = 0
        needle = raw.lower()
        for p in psutil.process_iter(["pid", "name"]):
            try:
                pname = (p.info["name"] or "").lower()
                if pname == needle or needle in pname:
                    p.terminate()
                    killed += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        if killed == 0:
            return False, f"Процесс «{target}» не найден."
        return True, f"Завершено процессов «{target}»: {killed}."

    ok, msg = await asyncio.to_thread(_kill)
    return ToolResult(ok=ok, message=msg)


@tool(
    name="close_active_window",
    description="Закрыть активное окно в Hyprland. Деструктивное действие — запрашивает подтверждение человека.",
    parameters={"type": "object", "properties": {}, "required": []},
    dangerous=True,
    category="system",
)
async def close_active_window(ctx: ToolContext) -> ToolResult:
    if shutil.which("hyprctl"):
        rc, _, err = await asyncio.to_thread(_run_cmd, ["hyprctl", "dispatch", "killactive"])
        return ToolResult(ok=(rc == 0), message="Активное окно закрыто." if rc == 0 else err)
    return ToolResult(ok=False, message="hyprctl не найден.")


@tool(
    name="system_power",
    description="Питание ПК: lock (блокировка экрана), suspend (сон), reboot (перезагрузка), poweroff (выключение). Требует подтверждения человека.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["lock", "suspend", "reboot", "poweroff"]},
        },
        "required": ["action"],
    },
    dangerous=True,
    category="system",
)
async def system_power(ctx: ToolContext, action: str) -> ToolResult:
    act = action.lower().strip()
    if act == "lock":
        cmd = ["hyprlock"] if shutil.which("hyprlock") else ["loginctl", "lock-session"]
    elif act == "suspend":
        cmd = ["systemctl", "suspend"]
    elif act == "reboot":
        cmd = ["systemctl", "reboot"]
    elif act == "poweroff":
        cmd = ["systemctl", "poweroff"]
    else:
        return ToolResult(ok=False, message=f"Неизвестное действие питания: {action}")

    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return ToolResult(ok=True, message=f"Команда питания «{act}» отправлена.")
