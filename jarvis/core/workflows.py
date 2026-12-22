"""Parameterized reusable desktop workflows (inspired by OpenSky workflows.js, native to J.A.R.V.I.S.).

Allows saving short sequences of local commands with {{param}} placeholders,
persisted atomically in data/workflows.json (0o600), and replaying them by voice
or text with zero LLM overhead.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

MAX_WORKFLOW_STEPS = 10
MAX_PARAM_LEN = 2000
_NAME_RE = re.compile(r"^[a-zа-яё0-9][a-zа-яё0-9_-]{0,47}$", re.IGNORECASE)
_PLACEHOLDER_RE = re.compile(r"\{\{([a-zA-Zа-яА-ЯёЁ][a-zA-Zа-яА-ЯёЁ0-9_]{0,31})\}\}")


def normalize_workflow_name(raw: str) -> str:
    cleaned = re.sub(r"\s+", "-", raw.strip().lower())
    cleaned = re.sub(r"[^a-zа-яё0-9_-]", "", cleaned)
    if not cleaned or not _NAME_RE.match(cleaned):
        raise ValueError("Имя сценария должно начинаться с буквы/цифры и содержать до 48 символов.")
    return cleaned


def extract_placeholders(steps: list[str]) -> list[str]:
    seen: list[str] = []
    for step in steps:
        for m in _PLACEHOLDER_RE.finditer(step):
            key = m.group(1)
            if key not in seen:
                seen.append(key)
    return seen


def validate_steps(steps: list[str]) -> tuple[list[str], list[str]]:
    if not isinstance(steps, list) or not (1 <= len(steps) <= MAX_WORKFLOW_STEPS):
        raise ValueError(f"Сценарий должен содержать от 1 до {MAX_WORKFLOW_STEPS} шагов.")
    cleaned: list[str] = []
    for raw in steps:
        if not isinstance(raw, str) or not raw.strip() or len(raw) > MAX_PARAM_LEN:
            raise ValueError("Каждый шаг сценария должен быть непустой строкой.")
        cleaned.append(raw.strip())
    return cleaned, extract_placeholders(cleaned)


def bind_workflow_steps(
    steps: list[str],
    fields: list[str],
    *,
    single_value: str = "",
    params: dict[str, str] | None = None,
) -> list[str]:
    """Bind named {{param}} placeholders safely to literal runtime strings."""
    if not fields:
        return list(steps)

    values: dict[str, str] = {}
    if params:
        for k, v in params.items():
            values[str(k)] = str(v)
    elif single_value.strip():
        if len(fields) != 1:
            raise ValueError(f"Сценарию нужны параметры: {', '.join(fields)}.")
        values[fields[0]] = single_value.strip()

    missing = [f for f in fields if f not in values or not values[f].strip()]
    if missing:
        raise ValueError(f"Не указаны параметры сценария: {', '.join(missing)}.")

    bound: list[str] = []
    for step in steps:
        def _repl(match: re.Match[str]) -> str:
            val = values[match.group(1)]
            if len(val) > MAX_PARAM_LEN:
                raise ValueError("Слишком длинное значение параметра.")
            # Strip newlines so a literal value cannot break command framing
            return val.replace("\r", " ").replace("\n", " ").strip()

        bound.append(_PLACEHOLDER_RE.sub(_repl, step))
    return bound


class WorkflowStore:
    """Atomic JSON store for user-saved J.A.R.V.I.S. workflows."""

    def __init__(self, file_path: Path) -> None:
        self.file_path = file_path

    def _load_all(self) -> dict[str, dict[str, Any]]:
        if not self.file_path.exists():
            return {}
        try:
            data = json.loads(self.file_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_all(self, data: dict[str, dict[str, Any]]) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file_path.with_name(f"{self.file_path.name}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.chmod(tmp, 0o600)
            tmp.replace(self.file_path)
        finally:
            tmp.unlink(missing_ok=True)

    def list_workflows(self) -> list[dict[str, Any]]:
        all_wf = self._load_all()
        return [
            {
                "name": name,
                "steps": list(entry.get("steps") or []),
                "fields": list(entry.get("fields") or []),
                "description": str(entry.get("description") or ""),
            }
            for name, entry in sorted(all_wf.items())
        ]

    def get_workflow(self, name: str) -> dict[str, Any] | None:
        key = normalize_workflow_name(name)
        entry = self._load_all().get(key)
        if not isinstance(entry, dict):
            return None
        return {
            "name": key,
            "steps": list(entry.get("steps") or []),
            "fields": list(entry.get("fields") or []),
            "description": str(entry.get("description") or ""),
        }

    def save_workflow(self, name: str, steps: list[str], description: str = "") -> dict[str, Any]:
        key = normalize_workflow_name(name)
        clean_steps, fields = validate_steps(steps)
        data = self._load_all()
        entry = {
            "name": key,
            "steps": clean_steps,
            "fields": fields,
            "description": description.strip()[:200],
        }
        data[key] = entry
        self._save_all(data)
        return entry

    def delete_workflow(self, name: str) -> bool:
        key = normalize_workflow_name(name)
        data = self._load_all()
        if key not in data:
            return False
        del data[key]
        self._save_all(data)
        return True
