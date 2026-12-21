"""Multi-device J.A.R.V.I.S. Mesh tools (Laptop <-> Desktop PC <-> PhoneBox)."""

from __future__ import annotations

from jarvis.core.local_llm_setup import discover_local_llm_servers, extract_host_from_url
from jarvis.core.mesh import MeshManager, read_local_clipboard
from tools.base import ToolContext, ToolResult, tool


def _get_mesh(ctx: ToolContext) -> MeshManager:
    return ctx.mesh if ctx.mesh is not None else MeshManager(ctx.settings)


@tool(
    name="list_connected_devices",
    description="Показать статус текущего устройства и всех подключённых устройств J.A.R.V.I.S. Mesh (ноутбук, основной ПК с Qwen 4, загрузка CPU/RAM).",
    category="mesh",
)
async def list_connected_devices(ctx: ToolContext) -> ToolResult:
    mesh = _get_mesh(ctx)
    llm_status = ctx.llm.get_status() if ctx.llm is not None else {}
    nodes = await mesh.list_nodes(force_refresh=True, llm_status=llm_status)
    lines: list[str] = []
    for n in nodes:
        state = "онлайн" if n.get("online") else "не в сети"
        tel = n.get("telemetry") or {}
        cpu = tel.get("cpu_pct")
        ram_u = tel.get("ram_used_gb")
        ram_t = tel.get("ram_total_gb")
        metrics = f"CPU {cpu}%, RAM {ram_u}/{ram_t} ГБ" if cpu is not None and ram_t else ""
        llm_badge = (n.get("llm") or {}).get("badge", "")
        extra = " · ".join(x for x in (state, metrics, llm_badge) if x)
        tag = " (текущее)" if n.get("is_local") else ""
        lines.append(f"{n['name']}{tag}: {extra}")
    summary = "; ".join(lines)
    return ToolResult(
        ok=True,
        message=summary,
        data=nodes,
        spoken_hint=summary,
    )


@tool(
    name="run_command_on_device",
    description="Отправить команду Джарвису на другое подключённое устройство в сети (например, на основной ПК, ноутбук или на все устройства).",
    parameters={
        "type": "object",
        "properties": {
            "device": {
                "type": "string",
                "description": "Имя, ID или алиас устройства (например: 'pc', 'комп', 'ноутбук', 'all').",
            },
            "command": {
                "type": "string",
                "description": "Команда на естественном языке, которую нужно выполнить на целевом устройстве.",
            },
        },
        "required": ["device", "command"],
    },
    category="mesh",
)
async def run_command_on_device(ctx: ToolContext, device: str, command: str) -> ToolResult:
    mesh = _get_mesh(ctx)
    res = await mesh.dispatch_command(device, command, source=ctx.source)
    if res.get("ok"):
        reply = res.get("reply") or "Команда выполнена, сэр."
        node_name = res.get("node_name") or device
        return ToolResult(
            ok=True,
            message=f"[{node_name}] {reply}",
            spoken_hint=reply,
        )
    return ToolResult(
        ok=False,
        message=res.get("error") or f"Не удалось выполнить команду на {device}.",
    )


@tool(
    name="sync_clipboard_to_device",
    description="Отправить текст (или текущий буфер обмена этого устройства) в буфер обмена другого подключённого устройства.",
    parameters={
        "type": "object",
        "properties": {
            "device": {
                "type": "string",
                "description": "Целевое устройство (например: 'pc', 'комп', 'ноутбук').",
            },
            "text": {
                "type": "string",
                "description": "Текст для передачи. Если пусто — берётся текущий буфер обмена.",
            },
        },
        "required": ["device"],
    },
    category="mesh",
)
async def sync_clipboard_to_device(ctx: ToolContext, device: str, text: str = "") -> ToolResult:
    payload = text.strip() or read_local_clipboard()
    if not payload:
        return ToolResult(ok=False, message="Буфер обмена пуст, передавать нечего.")
    mesh = _get_mesh(ctx)
    res = await mesh.push_clipboard(device, payload)
    if res.get("ok"):
        return ToolResult(
            ok=True,
            message=f"Буфер обмена отправлен на {res.get('node_name', device)}.",
            spoken_hint=f"Передал на {res.get('node_name', device)}, сэр.",
        )
    return ToolResult(ok=False, message=res.get("error") or "Не удалось передать буфер обмена.")


@tool(
    name="pull_clipboard_from_device",
    description="Забрать текущий текст из буфера обмена другого подключённого устройства и скопировать его в буфер этого устройства.",
    parameters={
        "type": "object",
        "properties": {
            "device": {
                "type": "string",
                "description": "Устройство-источник (например: 'pc', 'комп', 'ноутбук').",
            },
        },
        "required": ["device"],
    },
    category="mesh",
)
async def pull_clipboard_from_device(ctx: ToolContext, device: str) -> ToolResult:
    mesh = _get_mesh(ctx)
    res = await mesh.pull_clipboard(device, write_local=True)
    if res.get("ok"):
        node_name = res.get("node_name", device)
        preview = str(res.get("text") or "")[:120]
        return ToolResult(
            ok=True,
            message=f"Буфер обмена получен с {node_name} ({res.get('length', 0)} симв.): {preview}",
            spoken_hint=f"Скопировал буфер обмена с {node_name}, сэр.",
        )
    return ToolResult(ok=False, message=res.get("error") or "Не удалось получить буфер обмена.")


@tool(
    name="discover_mesh_and_qwen",
    description="Просканировать локальную сеть на наличие других узлов J.A.R.V.I.S. и локальных серверов Qwen / Ollama / llama.cpp / vLLM.",
    category="mesh",
)
async def discover_mesh_and_qwen(ctx: ToolContext) -> ToolResult:
    mesh = _get_mesh(ctx)
    nodes = await mesh.discover_lan_nodes(timeout_sec=1.3)
    extra_hosts = [extract_host_from_url(p.url) for p in ctx.settings.node.peers if p.url]
    extra_hosts.extend(n.get("ip", "") for n in nodes if n.get("ip"))
    servers = await discover_local_llm_servers(extra_hosts=extra_hosts)

    parts: list[str] = []
    if nodes:
        parts.append(
            "Узлы в сети: "
            + ", ".join(f"{n['name']} ({n['url']})" for n in nodes)
        )
    else:
        parts.append("Новых узлов J.A.R.V.I.S. в LAN не найдено")

    if servers:
        parts.append(
            "Локальные LLM-серверы: "
            + ", ".join(
                f"{s['engine']} {s['base_url']} ({s.get('recommended_model') or 'нет моделей'})"
                for s in servers
            )
        )
    else:
        parts.append("Локальных серверов Qwen/Ollama не найдено")

    summary = "; ".join(parts) + "."
    return ToolResult(
        ok=True,
        message=summary,
        data={"nodes": nodes, "llm_servers": servers},
        spoken_hint=summary,
    )


@tool(
    name="sync_note_to_devices",
    description="Сохранить заметку локально и синхронизировать её на все подключённые устройства J.A.R.V.I.S.",
    parameters={
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Заголовок заметки"},
            "content": {"type": "string", "description": "Содержимое заметки"},
            "tags": {"type": "string", "description": "Теги через запятую"},
        },
        "required": ["title", "content"],
    },
    category="mesh",
)
async def sync_note_to_devices(ctx: ToolContext, title: str, content: str, tags: str = "") -> ToolResult:
    note_id = await ctx.memory.save_note(title=title, content=content, tags=tags)
    mesh = _get_mesh(ctx)
    synced = await mesh.sync_note_to_peers(title=title, content=content, tags=tags)
    if synced:
        msg = f"Заметка #{note_id} сохранена и синхронизирована с устройствами: {', '.join(synced)}."
    else:
        msg = f"Заметка #{note_id} сохранена локально (удалённые устройства сейчас не подключены)."
    return ToolResult(ok=True, message=msg, spoken_hint=msg)
