"""Dynamic plugin discovery and guarded tool execution engine for tools/*.py."""

from __future__ import annotations

import importlib
import importlib.util
import inspect
import logging
import time
from pathlib import Path
from typing import Any

from tools.base import ToolContext, ToolResult, ToolSpec

log = logging.getLogger("jarvis.plugins")


class PluginRegistry:
    """Auto-discovers @tool functions from every *.py file in the tools/ directory."""

    def __init__(self, tools_dir: Path) -> None:
        self.tools_dir = tools_dir
        self._tools: dict[str, ToolSpec] = {}

    def discover(self) -> int:
        self._tools.clear()
        if not self.tools_dir.is_dir():
            log.warning("Tools directory not found: %s", self.tools_dir)
            return 0

        for py_file in sorted(self.tools_dir.glob("*.py")):
            if py_file.name.startswith("_") or py_file.name == "base.py":
                continue
            module_name = f"tools.{py_file.stem}"
            try:
                module = importlib.import_module(module_name)
                count_before = len(self._tools)
                for _, obj in inspect.getmembers(module):
                    spec = getattr(obj, "__jarvis_tool__", None)
                    if isinstance(spec, ToolSpec):
                        self._tools[spec.name] = spec
                added = len(self._tools) - count_before
                log.info("Loaded plugin module %-20s (%d tools)", py_file.name, added)
            except Exception as exc:
                log.error("Failed to load plugin %s: %s", py_file.name, exc, exc_info=True)

        return len(self._tools)

    @property
    def tools(self) -> dict[str, ToolSpec]:
        return self._tools

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def openai_schemas(self, names: list[str] | None = None) -> list[dict[str, Any]]:
        selected = (
            [self._tools[n] for n in names if n in self._tools]
            if names is not None
            else list(self._tools.values())
        )
        return [spec.to_openai_schema() for spec in selected]

    def select_schemas_for(self, query: str) -> list[dict[str, Any]] | None:
        """Smart tool-set pruning: attach only relevant categories to minimize LLM TTFT."""
        q = query.lower()
        categories: set[str] = set()

        if any(w in q for w in ("сайт", "браузер", "ютуб", "youtube", "гугл", "вкладк", "страниц", "ссылк", "http", "видео", "поиск", "найди", "поищ", "погугли", "загугли", "яндекс", "гитхаб", "пропиш", "впиш")):
            categories.add("browser")
            categories.add("screen")
        if any(w in q for w in ("экран", "скрин", "нажми", "клик", "кнопк", "мыш", "курсор", "прокрут", "скролл", "перетащ", "введи", "вбей", "напечат", "напиши", "пропиш", "впиш", "отправ", "сообщен", "контакт", "чат", "переписк", "выбери", "клавиш", "окно", "окон", "переключ", "видишь", "посмотри")):
            categories.add("screen")
            categories.add("system")
        if any(w in q for w in ("открой", "запусти", "файл", "папк", "громк", "тише", "громче", "звук", "трек", "пауз", "процесс", "закрой", "статус", "систему", "телефон", "пришли", "воркспейс", "hyprland", "плавающ", "выключи пк", "перезагруз", "заблокируй", "телеграм", "telegram", "тг", "дискорд", "discord", "спотифай", "spotify", "стим", "steam", "обсидиан", "obsidian", "вскод", "vscode", "код", "терминал", "браузер", "хром", "фаерфокс", "проводник", "ватсап", "чатгпт", "зум", "приложен", "программ")):
            categories.add("system")
        if any(w in q for w in ("запомни", "заметк", "памят", "напомни", "вспомни", "прошл", "обсуждали", "факт")):
            categories.add("memory")
        if any(w in q for w in ("команд", "терминал", "bash", "sudo", "удали", "скрипт", "shell", "консол", "пакет", "установи", "pacman", "yay", "обнови систему", "прочитай файл")):
            categories.add("shell")
        if any(w in q for w in ("устройств", "пк", "комп", "ноут", "сервер", "mesh", "буфер", "синхрониз", "передай", "забери", "возьми", "удалён", "удален", "qwen", "квен", "ollama", "оллам", "сети", "сканир")):
            categories.add("mesh")
        if any(w in q for w in ("сценари", "макрос", "workflow", "повторя", "цепочк")):
            categories.add("workflow")

        if not categories:
            # Check if it's clearly a pure chat / knowledge question -> send ZERO tool schemas for minimal latency
            question_starters = ("кто ", "что такое", "почему ", "зачем ", "как ", "когда ", "где ", "расскажи", "объясни", "привет", "как дела", "спасибо", "переведи", "сколько ")
            action_verbs = (
                "откр", "запуст", "закр", "нажм", "клик", "найд", "скач", "удал", "включ",
                "выключ", "сдел", "покаж", "переключ", "сверн", "запиш", "запомн", "пришл", "выполн", "зайди", "перейд",
            )
            if any(v in q for v in action_verbs):
                categories = {"system", "browser", "screen"}
            elif len(q.split()) <= 3 and not q.startswith(question_starters):
                # Short non-question phrase (might be an app/site name with typo) -> attach system & browser!
                categories = {"system", "browser"}
            else:
                return None

        selected = [spec.to_openai_schema() for spec in self._tools.values() if spec.category in categories]
        return selected or None

    async def execute(
        self,
        name: str,
        args: dict[str, Any],
        ctx: ToolContext,
    ) -> tuple[ToolResult, float]:
        """Execute a registered tool with automatic SafetyGate confirmation for dangerous tools."""
        t0 = time.perf_counter()
        spec = self._tools.get(name)
        if spec is None:
            return ToolResult(ok=False, message=f"Инструмент '{name}' не найден."), 0.0

        # Enforce confirmation gate for destructive actions
        if spec.dangerous:
            summary = f"{spec.name}({', '.join(f'{k}={v!r}' for k, v in args.items())})"
            approved = await ctx.safety.request_confirmation(
                action=spec.name,
                details=summary,
                source=ctx.source,
            )
            if not approved:
                elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
                return (
                    ToolResult(
                        ok=False,
                        message="Действие отменено: подтверждение не получено.",
                        spoken_hint="Действие отменено, сэр.",
                    ),
                    elapsed,
                )

        try:
            # Filter unexpected extra keys that LLMs occasionally hallucinate
            sig = inspect.signature(spec.func)
            valid_params = set(sig.parameters.keys()) - {"ctx"}
            filtered_args = {k: v for k, v in (args or {}).items() if k in valid_params}
            result = await spec.func(ctx, **filtered_args)
            if not isinstance(result, ToolResult):
                result = ToolResult(ok=True, message=str(result))
        except Exception as exc:
            log.error("Tool %s failed: %s", name, exc, exc_info=True)
            result = ToolResult(ok=False, message=f"Ошибка выполнения {name}: {exc}")

        elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
        log.info("Tool %-24s ok=%-5s (%sms)", name, result.ok, elapsed)
        return result, elapsed
