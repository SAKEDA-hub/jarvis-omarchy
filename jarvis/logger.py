"""Structured colored logging and millisecond latency profiling."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from logging.handlers import RotatingFileHandler
from pathlib import Path

from colorama import Fore, Style, init as colorama_init

colorama_init(autoreset=True)


class _ColorFormatter(logging.Formatter):
    COLORS = {
        logging.DEBUG: Fore.LIGHTBLACK_EX,
        logging.INFO: Fore.CYAN,
        logging.WARNING: Fore.YELLOW,
        logging.ERROR: Fore.RED,
        logging.CRITICAL: Fore.MAGENTA,
    }

    def format(self, record: logging.LogRecord) -> str:
        color = self.COLORS.get(record.levelno, "")
        timestamp = f"{self.formatTime(record, '%H:%M:%S')}.{int(record.msecs):03d}"
        return (
            f"{Fore.LIGHTBLACK_EX}{timestamp}{Style.RESET_ALL} "
            f"{color}[{record.levelname:<7}]{Style.RESET_ALL} "
            f"{Fore.LIGHTBLUE_EX}{record.name:<22}{Style.RESET_ALL} "
            f"{record.getMessage()}"
        )


def setup_logging(level: str = "INFO", log_file: Path | None = None) -> logging.Logger:
    root = logging.getLogger("jarvis")
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    root.handlers.clear()
    root.propagate = False

    console = logging.StreamHandler()
    console.setFormatter(_ColorFormatter())
    root.addHandler(console)

    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(
            log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        fh.setFormatter(
            logging.Formatter(
                "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        root.addHandler(fh)

    for noisy in ("httpx", "httpcore", "urllib3", "faster_whisper", "aiogram.event"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    return root


@dataclass
class LatencyMetrics:
    tier: str = "UNKNOWN"
    t0: float = field(default_factory=time.perf_counter)
    stt_ms: float | None = None
    route_ms: float | None = None
    llm_ttft_ms: float | None = None
    llm_total_ms: float | None = None
    tool_ms: float | None = None
    tts_ttfb_ms: float | None = None
    total_first_audio_ms: float | None = None

    def mark_elapsed_ms(self, start: float) -> float:
        return round((time.perf_counter() - start) * 1000.0, 1)

    def format_summary(self) -> str:
        parts = [f"tier={self.tier}"]
        if self.stt_ms is not None:
            parts.append(f"stt={self.stt_ms:.1f}ms")
        if self.route_ms is not None:
            parts.append(f"route={self.route_ms:.1f}ms")
        if self.llm_ttft_ms is not None:
            parts.append(f"llm_ttft={self.llm_ttft_ms:.1f}ms")
        if self.tool_ms is not None:
            parts.append(f"tool={self.tool_ms:.1f}ms")
        if self.tts_ttfb_ms is not None:
            parts.append(f"tts_ttfb={self.tts_ttfb_ms:.1f}ms")
        if self.total_first_audio_ms is not None:
            parts.append(f"first_audio={self.total_first_audio_ms:.1f}ms")
        elif self.llm_total_ms is not None:
            parts.append(f"total={self.llm_total_ms:.1f}ms")
        return "[LATENCY] " + " | ".join(parts)
