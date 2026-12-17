"""Full Omarchy / Arch Linux OS shell, pacman/yay package manager & filesystem tools with human confirmation."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from pathlib import Path

from tools.base import ToolContext, ToolResult, tool


@tool(
    name="read_file",
    description="Безопасно прочитать содержимое текстового файла или конфига Linux (только чтение, без подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Путь к файлу"},
            "max_chars": {"type": "integer", "description": "Лимит символов (по умолчанию 3000)"},
        },
        "required": ["path"],
    },
    category="shell",
)
async def read_file(ctx: ToolContext, path: str, max_chars: int = 3000) -> ToolResult:
    p = Path(os.path.expandvars(path.strip())).expanduser()
    if not p.is_file():
        return ToolResult(ok=False, message=f"Файл не найден: {p}")
    content = await asyncio.to_thread(p.read_text, encoding="utf-8", errors="replace")
    return ToolResult(ok=True, message=f"Прочитан файл {p.name}.", data=content[:max_chars])


@tool(
    name="run_shell_command",
    description="Выполнить любую команду bash в Omarchy Linux (полный доступ к ОС, включая systemctl, конфиги, скрипты). Всегда требует подтверждения человека.",
    parameters={
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "Команда bash для выполнения"},
            "use_sudo": {"type": "boolean", "description": "Запустить через pkexec/sudo (по умолчанию false)"},
        },
        "required": ["command"],
    },
    dangerous=True,
    category="shell",
)
async def run_shell_command(ctx: ToolContext, command: str, use_sudo: bool = False) -> ToolResult:
    def _exec() -> subprocess.CompletedProcess[str]:
        if use_sudo:
            prefix = ["pkexec", "bash", "-lc", command] if shutil.which("pkexec") else ["sudo", "-n", "bash", "-lc", command]
        else:
            prefix = ["bash", "-lc", command]
        return subprocess.run(prefix, capture_output=True, text=True, timeout=45)

    proc = await asyncio.to_thread(_exec)
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    combined = "\n".join(x for x in (out, f"STDERR: {err}" if err else "") if x)
    return ToolResult(
        ok=(proc.returncode == 0),
        message=f"Команда завершилась с кодом {proc.returncode}.",
        data=combined[:2500] if combined else "(пустой вывод)",
    )


@tool(
    name="manage_packages",
    description="Установить, удалить или обновить пакеты Arch / AUR в Omarchy через yay / pacman. Всегда требует подтверждения человека.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["install", "remove", "update_system", "search"]},
            "package": {"type": "string", "description": "Имя пакета (не нужно для update_system)"},
        },
        "required": ["action"],
    },
    dangerous=True,
    category="shell",
)
async def manage_packages(ctx: ToolContext, action: str, package: str = "") -> ToolResult:
    helper = shutil.which("yay") or shutil.which("paru")
    pkg = package.strip()

    if action == "search":
        cmd = [helper or "pacman", "-Ss", pkg]
    elif action == "install" and pkg:
        cmd = [helper, "-S", "--noconfirm", pkg] if helper else ["pkexec", "pacman", "-S", "--noconfirm", pkg]
    elif action == "remove" and pkg:
        cmd = [helper, "-Rns", "--noconfirm", pkg] if helper else ["pkexec", "pacman", "-Rns", "--noconfirm", pkg]
    elif action == "update_system":
        cmd = [helper, "-Syu", "--noconfirm"] if helper else ["pkexec", "pacman", "-Syu", "--noconfirm"]
    else:
        return ToolResult(ok=False, message="Укажите корректное действие и имя пакета.")

    proc = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True, timeout=180)
    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return ToolResult(
        ok=(proc.returncode == 0),
        message=f"Пакетный менеджер завершился с кодом {proc.returncode}.",
        data=combined[-2000:] if combined else "(готово)",
    )


@tool(
    name="delete_file_or_folder",
    description="Удалить файл или папку с диска. Деструктивное действие — всегда требует подтверждения человека.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Путь к файлу или папке"},
        },
        "required": ["path"],
    },
    dangerous=True,
    category="shell",
)
async def delete_file_or_folder(ctx: ToolContext, path: str) -> ToolResult:
    target = Path(os.path.expandvars(path.strip())).expanduser()
    if not target.exists():
        return ToolResult(ok=False, message=f"Объект не найден: {target}")

    def _del() -> None:
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()

    await asyncio.to_thread(_del)
    return ToolResult(ok=True, message=f"Удалено: {target}")
