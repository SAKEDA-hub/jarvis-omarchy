"""Local LLM server auto-discovery and warmup helpers (Ollama, llama.cpp, vLLM, LM Studio)."""

from __future__ import annotations

import asyncio
import logging
import socket
import time
from typing import Any
from urllib.parse import urlparse

import httpx

log = logging.getLogger("jarvis.local_llm_setup")

# Standard OpenAI-compatible local inference server ports
COMMON_LOCAL_ENDPOINTS: tuple[tuple[int, str, str], ...] = (
    (11434, "/v1", "Ollama"),
    (8080, "/v1", "llama.cpp"),
    (8000, "/v1", "vLLM"),
    (1234, "/v1", "LM Studio"),
)


def get_lan_ip() -> str:
    """Return this machine's primary LAN IPv4 address (for PhoneBox & Mesh pairing)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("1.1.1.1", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except Exception:
        pass
    return "127.0.0.1"


def extract_host_from_url(url: str) -> str:
    raw = url.strip()
    if not raw:
        return ""
    if not raw.startswith(("http://", "https://")):
        raw = "http://" + raw
    try:
        return (urlparse(raw).hostname or "").strip()
    except Exception:
        return ""


def _score_qwen_model(model_id: str) -> int:
    low = model_id.lower()
    if "qwen4" in low or "qwen-4" in low or "qwen_4" in low:
        return 100
    if "qwen3" in low or "qwen-3" in low:
        return 90
    if "qwen" in low:
        return 80
    if "vl" in low or "vision" in low:
        return 40
    return 50


def pick_best_models(models: list[str]) -> tuple[str, str]:
    """Choose best (chat_model, vision_model) from a discovered /v1/models list."""
    if not models:
        return "qwen4", ""
    vision = next((m for m in models if any(tok in m.lower() for tok in ("vl", "vision", "llava"))), "")
    chat_candidates = [m for m in models if not any(tok in m.lower() for tok in ("embed", "bge", "rerank", "whisper"))]
    pool = chat_candidates or models
    best_chat = max(pool, key=_score_qwen_model)
    return best_chat, vision


async def probe_openai_server(host: str, port: int, suffix: str, engine: str) -> dict[str, Any] | None:
    base_url = f"http://{host}:{port}{suffix}"
    t0 = time.perf_counter()
    timeout = httpx.Timeout(connect=0.9, read=2.0, write=1.5, pool=1.5)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(f"{base_url}/models")
            if resp.status_code != 200:
                return None
            data = resp.json()
            raw_models = data.get("data") or []
            models = [str(m.get("id", "")) for m in raw_models if isinstance(m, dict) and m.get("id")]
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            best_model, vision_model = pick_best_models(models)
            return {
                "engine": engine,
                "host": host,
                "port": port,
                "base_url": base_url,
                "latency_ms": ms,
                "models": models[:25],
                "recommended_model": best_model,
                "recommended_vision_model": vision_model,
            }
    except Exception:
        return None


async def discover_local_llm_servers(extra_hosts: list[str] | None = None) -> list[dict[str, Any]]:
    """Concurrently probe localhost and known peer IPs for running Ollama / llama.cpp / vLLM / LM Studio."""
    hosts: list[str] = ["127.0.0.1"]
    for h in extra_hosts or []:
        clean = h.strip()
        if clean and clean not in hosts and clean != "localhost":
            hosts.append(clean)

    tasks = [
        probe_openai_server(host, port, suffix, engine)
        for host in hosts
        for port, suffix, engine in COMMON_LOCAL_ENDPOINTS
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    found = [r for r in results if isinstance(r, dict)]
    found.sort(key=lambda item: (item["host"] == "127.0.0.1", item["latency_ms"]))
    return found


async def warmup_local_model(base_url: str, model: str, api_key: str | None = None) -> tuple[bool, float, str]:
    """Send a tiny 1-token warmup request so the local GPU keeps Qwen weights hot in VRAM."""
    clean = base_url.strip().rstrip("/")
    if not clean:
        return False, 0.0, "base_url не задан"
    if not clean.startswith(("http://", "https://")):
        clean = "http://" + clean
    if not clean.endswith("/v1") and "/v1/" not in clean:
        clean += "/v1"

    headers = {"Content-Type": "application/json"}
    if api_key and api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"

    payload: dict[str, Any] = {
        "model": model or "qwen4",
        "messages": [{"role": "user", "content": "ok"}],
        "max_tokens": 1,
        "temperature": 0.0,
        "stream": False,
    }
    t0 = time.perf_counter()
    timeout = httpx.Timeout(connect=2.5, read=25.0, write=5.0, pool=5.0)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(f"{clean}/chat/completions", headers=headers, json=payload)
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            if 200 <= resp.status_code < 300:
                return True, ms, f"Модель {model} прогрета в VRAM ({ms:.0f} мс)"
            return False, ms, f"HTTP {resp.status_code}"
    except Exception as exc:
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return False, ms, str(exc)
