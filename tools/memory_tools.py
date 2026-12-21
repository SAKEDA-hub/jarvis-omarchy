"""Long-term memory tools backed by SQLite FTS5 (shared between PC & Telegram)."""

from __future__ import annotations

import asyncio

from tools.base import ToolContext, ToolResult, tool


@tool(
    name="remember_note",
    description="Сохранить заметку, идею или напоминание в долгую память (SQLite).",
    parameters={
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Короткий заголовок заметки"},
            "content": {"type": "string", "description": "Текст заметки"},
            "tags": {"type": "string", "description": "Теги через запятую (опционально)"},
        },
        "required": ["title", "content"],
    },
    category="memory",
)
async def remember_note(
    ctx: ToolContext, title: str, content: str, tags: str = ""
) -> ToolResult:
    note_id = await ctx.memory.save_note(title=title, content=content, tags=tags)
    if (
        ctx.mesh is not None
        and ctx.settings.node.sync_memory_to_peers
        and any(p.enabled for p in ctx.settings.node.peers)
    ):
        asyncio.create_task(ctx.mesh.sync_note_to_peers(title=title, content=content, tags=tags))
    return ToolResult(ok=True, message=f"Заметка #{note_id} «{title}» сохранена в памяти.")


@tool(
    name="remember_fact",
    description="Запомнить постоянный факт или предпочтение пользователя (например: любимый редактор, город, проект).",
    parameters={
        "type": "object",
        "properties": {
            "key": {"type": "string", "description": "Ключ факта (например: city, editor, project)"},
            "value": {"type": "string", "description": "Значение факта"},
        },
        "required": ["key", "value"],
    },
    category="memory",
)
async def remember_fact(ctx: ToolContext, key: str, value: str) -> ToolResult:
    await ctx.memory.set_fact(key, value)
    return ToolResult(ok=True, message=f"Факт сохранён: {key} = {value}.")


@tool(
    name="search_memory",
    description="Найти информацию в прошлых диалогах, заметках и сохранённых фактах.",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Что искать в памяти"},
        },
        "required": ["query"],
    },
    category="memory",
)
async def search_memory(ctx: ToolContext, query: str) -> ToolResult:
    notes = await ctx.memory.search_notes(query, limit=5)
    history = await ctx.memory.search_history(query, limit=5)
    facts = await ctx.memory.get_all_facts()

    sections: list[str] = []
    if notes:
        sections.append(
            "Заметки:\n" + "\n".join(f"- #{n['id']} [{n['title']}]: {n['content']}" for n in notes)
        )
    if history:
        sections.append(
            "Прошлые диалоги:\n"
            + "\n".join(f"- ({h['created_at']} {h['role']}): {h['content'][:160]}" for h in history)
        )
    matched_facts = {
        k: v for k, v in facts.items() if query.lower() in k.lower() or query.lower() in v.lower()
    }
    if matched_facts:
        sections.append("Факты:\n" + "\n".join(f"- {k}: {v}" for k, v in matched_facts.items()))

    if not sections:
        return ToolResult(ok=False, message=f"В памяти ничего не найдено по запросу «{query}».")
    return ToolResult(
        ok=True,
        message=f"Найдено записей: заметок {len(notes)}, реплик {len(history)}.",
        data="\n\n".join(sections),
    )


@tool(
    name="list_notes",
    description="Показать последние сохранённые заметки из долгой памяти.",
    parameters={
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "description": "Сколько заметок показать (по умолчанию 10)"},
        },
        "required": [],
    },
    category="memory",
)
async def list_notes(ctx: ToolContext, limit: int = 10) -> ToolResult:
    notes = await ctx.memory.list_notes(limit=limit)
    if not notes:
        return ToolResult(ok=True, message="Список заметок пока пуст.")
    lines = [f"#{n['id']} {n['title']}: {n['content']}" for n in notes]
    return ToolResult(ok=True, message=f"Всего показано заметок: {len(notes)}.", data="\n".join(lines))
