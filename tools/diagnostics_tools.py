"""Non-destructive Omarchy Linux + J.A.R.V.I.S. + PhoneBox self-diagnostics (inspired by OpenSky)."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import urllib.request
from pathlib import Path
from typing import Any

from tools.base import ToolContext, ToolResult, tool


def _check_http_ok(url: str, timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return 200 <= resp.status < 400
    except Exception:
        return False


def _run_diagnostics_sync(ctx: ToolContext) -> dict[str, Any]:
    checks: dict[str, str] = {}

    # 1. Hyprland display & scale
    if shutil.which("hyprctl"):
        try:
            out = subprocess.check_output(["hyprctl", "monitors", "-j"], text=True, timeout=1.5)
            mons = json.loads(out)
            focused = next((m for m in mons if m.get("focused")), mons[0] if mons else None)
            if focused:
                checks["display"] = (
                    f"OK ({focused.get('name')} {focused.get('width')}x{focused.get('height')} "
                    f"@ {focused.get('scale', 1)}x)"
                )
            else:
                checks["display"] = "WARN (нет активных мониторов)"
        except Exception as exc:
            checks["display"] = f"ERR ({exc})"
    else:
        checks["display"] = "WARN (hyprctl не найден)"

    # 2. Screen capture
    if shutil.which("grim"):
        checks["capture"] = "OK (grim)"
    elif shutil.which("scrot"):
        checks["capture"] = "OK (scrot)"
    else:
        checks["capture"] = "MISSING (установите grim)"

    # 3. Physical input (/dev/uinput + wl-clipboard)
    uinput_ok = Path("/dev/uinput").exists() and os.access("/dev/uinput", os.W_OK)
    wl_ok = bool(shutil.which("wl-copy") and shutil.which("wl-paste"))
    checks["input"] = (
        f"{'OK' if uinput_ok else 'WARN'} (/dev/uinput={'доступен' if uinput_ok else 'нет прав'}, "
        f"wl-clipboard={'да' if wl_ok else 'нет'})"
    )

    # 4. Audio & media (PipeWire wpctl + playerctl)
    wp_ok = bool(shutil.which("wpctl"))
    pl_ok = bool(shutil.which("playerctl"))
    checks["audio"] = f"{'OK' if wp_ok else 'WARN'} (wpctl={'да' if wp_ok else 'нет'}, playerctl={'да' if pl_ok else 'нет'})"

    # 5. Voice models (Piper ONNX + STT)
    piper_path = ctx.settings.resolve_path(ctx.settings.tts.piper.model_path)
    checks["voice"] = (
        f"OK (TTS={ctx.settings.tts.engine}, Piper={'найден' if piper_path.exists() else 'не скачан'}, "
        f"STT={ctx.settings.stt.backend}/{ctx.settings.stt.model})"
    )

    # 6. AI Engine
    if ctx.llm is not None:
        st = ctx.llm.get_status()
        checks["ai"] = (
            f"OK (активен: {st.get('badge')}, режим: {st.get('mode')}, "
            f"vision={'да' if ctx.llm.has_vision else 'нет'})"
        )
    else:
        checks["ai"] = "WARN (LLM не инициализирован)"

    # 7. PhoneBox Bridge & Agent + Mesh
    bridge_ok = _check_http_ok(f"http://127.0.0.1:{ctx.settings.node.port}/health")
    pb_ok = _check_http_ok("http://127.0.0.1:8765/api/settings")
    peers_n = len([p for p in ctx.settings.node.peers if p.enabled])
    checks["phonebox_mesh"] = (
        f"{'OK' if bridge_ok else 'OFFLINE'} (мост :{ctx.settings.node.port}={'онлайн' if bridge_ok else 'офлайн'}, "
        f"PhoneBox :8765={'онлайн' if pb_ok else 'офлайн'}, узлов Mesh={peers_n})"
    )
    return checks


@tool(
    name="diagnose_computer",
    description="Провести быструю безопасную самодиагностику компьютера и J.A.R.V.I.S.: экран Hyprland, скриншоты grim, /dev/uinput, звук PipeWire, голос Piper/Whisper, нейросеть Qwen/Gemini и PhoneBox/Mesh.",
    category="system",
)
async def diagnose_computer(ctx: ToolContext) -> ToolResult:
    checks = await asyncio.to_thread(_run_diagnostics_sync, ctx)
    issues = [k for k, v in checks.items() if v.startswith(("ERR", "MISSING", "OFFLINE"))]
    lines = [f"- {k}: {v}" for k, v in checks.items()]
    summary = (
        "Все подсистемы в норме, сэр."
        if not issues
        else f"Обнаружены замечания в подсистемах: {', '.join(issues)}."
    )
    return ToolResult(
        ok=len(issues) == 0,
        message=summary + "\n" + "\n".join(lines),
        data=checks,
        spoken_hint=summary,
    )
