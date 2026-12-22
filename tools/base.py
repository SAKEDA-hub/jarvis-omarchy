"""Base abstractions and @tool decorator for Jarvis modular plugins."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis.config import Settings
    from jarvis.core.llm import LLMClient
    from jarvis.core.memory import MemoryStore
    from jarvis.core.mesh import MeshManager
    from jarvis.core.plugin_loader import PluginRegistry
    from jarvis.core.router import CommandRouter
    from jarvis.core.safety import SafetyGate


@dataclass
class ToolResult:
    """Standardized result returned by every Jarvis tool."""

    ok: bool
    message: str
    data: Any = None
    attachments: list[Path] = field(default_factory=list)
    spoken_hint: str | None = None

    def to_llm_text(self) -> str:
        status = "OK" if self.ok else "ERROR"
        parts = [f"[{status}] {self.message}"]
        if self.data is not None:
            text_data = str(self.data)
            if len(text_data) > 2500:
                text_data = text_data[:2500] + "\n...[truncated]"
            parts.append(text_data)
        if self.attachments:
            parts.append("Attachments: " + ", ".join(str(p) for p in self.attachments))
        return "\n".join(parts)


@dataclass
class ToolContext:
    """Shared runtime services injected into every tool call."""

    settings: "Settings"
    memory: "MemoryStore"
    safety: "SafetyGate"
    llm: "LLMClient | None" = None
    mesh: "MeshManager | None" = None
    plugins: "PluginRegistry | None" = None
    router: "CommandRouter | None" = None
    source: str = "pc_voice"
    on_before_gui_action: Callable[[], None] | None = None


ToolFunc = Callable[..., Awaitable[ToolResult]]


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    func: ToolFunc
    dangerous: bool = False
    category: str = "general"

    def to_openai_schema(self) -> dict[str, Any]:
        """Return OpenAI/Groq-compatible function calling schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def tool(
    *,
    name: str,
    description: str,
    parameters: dict[str, Any] | None = None,
    dangerous: bool = False,
    category: str = "general",
) -> Callable[[ToolFunc], ToolFunc]:
    """Decorator marking an async function as an auto-discovered Jarvis plugin tool."""
    schema = parameters or {"type": "object", "properties": {}, "required": []}

    def decorator(func: ToolFunc) -> ToolFunc:
        spec = ToolSpec(
            name=name,
            description=description,
            parameters=schema,
            func=func,
            dangerous=dangerous,
            category=category,
        )
        setattr(func, "__jarvis_tool__", spec)
        return func

    return decorator
