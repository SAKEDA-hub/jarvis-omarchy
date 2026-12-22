"""Reusable parameterized workflow tools (save / run / list / delete) inspired by OpenSky."""

from __future__ import annotations

import asyncio
import json
import re

from jarvis.core.workflows import WorkflowStore, bind_workflow_steps
from tools.base import ToolContext, ToolResult, tool


def _store(ctx: ToolContext) -> WorkflowStore:
    return WorkflowStore(ctx.settings.resolve_path("data/workflows.json"))


@tool(
    name="save_workflow",
    description="Сохранить повторяемый локальный сценарий (макрос) из 1–10 шагов с параметрами {{param}}, например ['найди на странице', 'wait 200', 'напечатай {{query}} и нажми энтер'].",
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Короткое имя сценария (например: поиск-на-странице, рабочее-место)"},
            "steps": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Список шагов (локальные команды или 'wait 300'). Поддерживаются плейсхолдеры {{query}}.",
            },
            "description": {"type": "string", "description": "Краткое описание сценария (опционально)"},
        },
        "required": ["name", "steps"],
    },
    category="workflow",
)
async def save_workflow(ctx: ToolContext, name: str, steps: list[str], description: str = "") -> ToolResult:
    try:
        saved = _store(ctx).save_workflow(name, steps, description=description)
    except ValueError as exc:
        return ToolResult(ok=False, message=str(exc))
    params_hint = f" (параметры: {', '.join(saved['fields'])})" if saved["fields"] else ""
    return ToolResult(
        ok=True,
        message=f"Сценарий «{saved['name']}» сохранён: {len(saved['steps'])} шаг(ов){params_hint}.",
        data=saved,
        spoken_hint=f"Сценарий {saved['name']} сохранён, сэр.",
    )


@tool(
    name="list_workflows",
    description="Показать все сохранённые сценарии (макросы) J.A.R.V.I.S.",
    category="workflow",
)
async def list_workflows(ctx: ToolContext) -> ToolResult:
    items = _store(ctx).list_workflows()
    if not items:
        return ToolResult(
            ok=True,
            message="Сохранённых сценариев пока нет.",
            data=[],
            spoken_hint="Сохранённых сценариев пока нет, сэр.",
        )
    lines = [
        f"• {w['name']} ({len(w['steps'])} шагов"
        + (f", параметры: {', '.join(w['fields'])}" if w["fields"] else "")
        + f"): {' -> '.join(w['steps'])}"
        for w in items
    ]
    return ToolResult(
        ok=True,
        message=f"Сохранённые сценарии ({len(items)}):\n" + "\n".join(lines),
        data=items,
        spoken_hint=f"Доступно сценариев: {len(items)}. " + ", ".join(w["name"] for w in items[:5]),
    )


@tool(
    name="delete_workflow",
    description="Удалить сохранённый сценарий по имени.",
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Имя сценария для удаления"},
        },
        "required": ["name"],
    },
    category="workflow",
)
async def delete_workflow(ctx: ToolContext, name: str) -> ToolResult:
    try:
        removed = _store(ctx).delete_workflow(name)
    except ValueError as exc:
        return ToolResult(ok=False, message=str(exc))
    if not removed:
        return ToolResult(ok=False, message=f"Сценарий «{name}» не найден.")
    return ToolResult(
        ok=True,
        message=f"Сценарий «{name}» удалён.",
        spoken_hint=f"Сценарий {name} удалён, сэр.",
    )


@tool(
    name="run_workflow",
    description="Выполнить сохранённый сценарий (макрос) локально без лишних запросов к LLM. Можно передать значение параметра.",
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Имя сохранённого сценария"},
            "value": {"type": "string", "description": "Значение для сценария с одним параметром (опционально)"},
            "params_json": {"type": "string", "description": "JSON-объект параметров для сценария с несколькими полями (опционально)"},
        },
        "required": ["name"],
    },
    category="workflow",
)
async def run_workflow(
    ctx: ToolContext,
    name: str,
    value: str = "",
    params_json: str = "",
) -> ToolResult:
    try:
        wf = _store(ctx).get_workflow(name)
    except ValueError as exc:
        return ToolResult(ok=False, message=str(exc))
    if wf is None:
        return ToolResult(ok=False, message=f"Сценарий «{name}» не найден.")

    params_dict: dict[str, str] | None = None
    if params_json.strip():
        try:
            parsed = json.loads(params_json)
            if not isinstance(parsed, dict):
                return ToolResult(ok=False, message="params_json должен быть JSON-объектом.")
            params_dict = {str(k): str(v) for k, v in parsed.items()}
        except json.JSONDecodeError:
            return ToolResult(ok=False, message="Некорректный JSON в params_json.")

    try:
        bound_steps = bind_workflow_steps(
            wf["steps"],
            wf["fields"],
            single_value=value,
            params=params_dict,
        )
    except ValueError as exc:
        return ToolResult(ok=False, message=str(exc))

    if ctx.router is None or ctx.plugins is None:
        return ToolResult(ok=False, message="Исполнитель сценариев не подключён к контексту.")

    completed: list[str] = []
    for idx, step in enumerate(bound_steps, start=1):
        m_wait = re.fullmatch(r"(?:wait|пауза|подожди)(?:\s+(\d{1,4}))?", step.strip(), re.IGNORECASE)
        if m_wait:
            ms = int(m_wait.group(1)) if m_wait.group(1) else 350
            await asyncio.sleep(max(0.05, min(5.0, ms / 1000.0)))
            completed.append(f"{idx}. пауза {ms} мс")
            continue

        decision = ctx.router.route(step)
        if decision.tier != "T0_INSTANT" or not decision.fast_tool:
            return ToolResult(
                ok=False,
                message=f"Шаг {idx} «{step}» не является локальной командой; выполнение остановлено.",
                data=completed,
            )
        # Prevent recursive self-invocation
        if decision.fast_tool == "run_workflow":
            return ToolResult(ok=False, message="Рекурсивный запуск сценария запрещён.")

        res, _ms = await ctx.plugins.execute(decision.fast_tool, decision.fast_args, ctx)
        if not res.ok:
            return ToolResult(
                ok=False,
                message=f"Сценарий «{wf['name']}» остановлен на шаге {idx} ({step}): {res.message}",
                data=completed,
            )
        completed.append(f"{idx}. {step}")

    return ToolResult(
        ok=True,
        message=f"Сценарий «{wf['name']}» выполнен ({len(completed)} шагов).",
        data=completed,
        spoken_hint=f"Сценарий {wf['name']} выполнен, сэр.",
    )
