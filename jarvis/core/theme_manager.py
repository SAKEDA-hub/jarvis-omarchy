"""Single source of truth for unified Stark themes across Desktop HUD, PhoneBox, Dynamic Island & Mesh."""

from __future__ import annotations

import colorsys
import json
import os
import re
import time
from pathlib import Path
from typing import Any

THEME_DIR = Path.home() / ".config" / "jarvis-phonebox"
THEME_FILE = THEME_DIR / "theme.json"

ALLOWED_ENVS = ("hex", "scan", "radar", "dots", "clean")
ALLOWED_PHONEBOX_THEMES = ("depth", "amoled", "midnight", "slate", "graphite", "neumorphism", "default", "terminal")
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

PRESETS: dict[str, dict[str, str]] = {
    "mark7":      {"name": "Mark VII",   "pb_theme": "depth",    "accent": "#29d3ff", "env": "hex"},
    "hulkbuster": {"name": "Hulkbuster", "pb_theme": "amoled",   "accent": "#ffb547", "env": "scan"},
    "stealth":    {"name": "Stealth",    "pb_theme": "slate",    "accent": "#34d399", "env": "radar"},
    "violet":     {"name": "Arc Violet", "pb_theme": "depth",    "accent": "#b47aff", "env": "dots"},
    "crimson":    {"name": "Crimson",    "pb_theme": "amoled",   "accent": "#ff4d5e", "env": "radar"},
    "frost":      {"name": "Cryo Ice",   "pb_theme": "midnight", "accent": "#8be9ff", "env": "clean"},
}

# Backward-compatibility aliases for older Desktop HUD theme keys
LEGACY_THEME_MAP: dict[str, str] = {
    "cyan": "mark7",
    "gold": "hulkbuster",
    "emerald": "stealth",
    "crimson": "crimson",
    "ice": "frost",
}


def hex_to_rgb_tuple(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return (41, 211, 255)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def hex_to_rgb(hex_color: str) -> str:
    r, g, b = hex_to_rgb_tuple(hex_color)
    return f"{r}, {g}, {b}"


def _rgb_to_hex(r: float, g: float, b: float) -> str:
    return "#{:02x}{:02x}{:02x}".format(
        max(0, min(255, int(round(r * 255)))),
        max(0, min(255, int(round(g * 255)))),
        max(0, min(255, int(round(b * 255)))),
    )


def derive_palette(accent: str) -> dict[str, str]:
    """Derive cohesive bg / card_bg / ice / muted colors from ANY hex accent."""
    r, g, b = hex_to_rgb_tuple(accent)
    h, s, _v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    bg = _rgb_to_hex(*colorsys.hsv_to_rgb(h, min(0.82, max(0.35, s * 0.9)), 0.06))
    card_bg = _rgb_to_hex(*colorsys.hsv_to_rgb(h, min(0.75, max(0.28, s * 0.8)), 0.09))
    ice = _rgb_to_hex(*colorsys.hsv_to_rgb(h, min(0.18, s * 0.25), 0.99))
    muted = _rgb_to_hex(*colorsys.hsv_to_rgb(h, min(0.42, s * 0.52), 0.72))
    return {"bg": bg, "card_bg": card_bg, "ice": ice, "muted": muted}


DEFAULT_THEME: dict[str, Any] = {
    "preset": "mark7",
    "name": "Mark VII",
    "pb_theme": "depth",
    "accent": "#29d3ff",
    "env": "hex",
    **derive_palette("#29d3ff"),
    "updated_at": 0,
    "source": "default",
}


def resolve_preset_key(key: str | None) -> str:
    if not key:
        return "mark7"
    low = key.strip().lower()
    if low in PRESETS:
        return low
    if low in LEGACY_THEME_MAP:
        return LEGACY_THEME_MAP[low]
    return "custom"


def build_theme(
    patch: dict[str, Any] | None = None,
    *,
    base: dict[str, Any] | None = None,
    source: str = "jarvis",
) -> dict[str, Any]:
    """Merge a partial theme update onto base (or DEFAULT_THEME) with full palette derivation."""
    cur = dict(base or DEFAULT_THEME)
    p = dict(patch or {})

    raw_preset = p.get("preset")
    if isinstance(raw_preset, str):
        resolved = resolve_preset_key(raw_preset)
        if resolved in PRESETS:
            pr = PRESETS[resolved]
            cur.update(
                {
                    "preset": resolved,
                    "name": pr["name"],
                    "pb_theme": pr["pb_theme"],
                    "accent": pr["accent"],
                    "env": pr["env"],
                }
            )
        else:
            cur["preset"] = "custom"
            cur["name"] = "Custom"

    if "pb_theme" in p and str(p["pb_theme"]) in ALLOWED_PHONEBOX_THEMES:
        cur["pb_theme"] = str(p["pb_theme"])
    if "accent" in p and HEX_COLOR_RE.match(str(p["accent"])):
        cur["accent"] = str(p["accent"]).lower()
    if "env" in p and str(p["env"]) in ALLOWED_ENVS:
        cur["env"] = str(p["env"])

    # If accent/env/pb_theme exactly match a known preset, normalize preset name nicely
    if cur.get("preset") == "custom":
        for k, pr in PRESETS.items():
            if (
                pr["accent"].lower() == str(cur.get("accent", "")).lower()
                and pr["env"] == cur.get("env")
                and pr["pb_theme"] == cur.get("pb_theme")
            ):
                cur["preset"] = k
                cur["name"] = pr["name"]
                break

    if cur.get("preset") in PRESETS:
        cur["name"] = PRESETS[cur["preset"]]["name"]
    else:
        cur["name"] = str(cur.get("name") or "Custom")

    if not HEX_COLOR_RE.match(str(cur.get("accent", ""))):
        cur["accent"] = DEFAULT_THEME["accent"]
    if cur.get("env") not in ALLOWED_ENVS:
        cur["env"] = DEFAULT_THEME["env"]
    if cur.get("pb_theme") not in ALLOWED_PHONEBOX_THEMES:
        cur["pb_theme"] = DEFAULT_THEME["pb_theme"]

    cur.update(derive_palette(cur["accent"]))
    cur["updated_at"] = int(p.get("updated_at") or time.time() * 1000)
    cur["source"] = str(p.get("source") or source)
    return cur


def load_theme() -> dict[str, Any]:
    """Load the active unified theme from ~/.config/jarvis-phonebox/theme.json."""
    try:
        if THEME_FILE.exists():
            raw = json.loads(THEME_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return build_theme(raw, base=DEFAULT_THEME, source=str(raw.get("source", "disk")))
    except Exception:
        pass
    return dict(DEFAULT_THEME)


def save_theme(theme: dict[str, Any]) -> dict[str, Any]:
    """Atomically persist the unified theme JSON so Desktop HUD, PhoneBox & Island stay in sync."""
    normalized = build_theme(theme, base=DEFAULT_THEME, source=str(theme.get("source", "jarvis")))
    THEME_DIR.mkdir(parents=True, exist_ok=True)
    tmp = THEME_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, THEME_FILE)
    return normalized


def theme_mtime() -> float:
    try:
        return THEME_FILE.stat().st_mtime if THEME_FILE.exists() else 0.0
    except OSError:
        return 0.0


def apply_unified_theme(
    patch: dict[str, Any],
    *,
    sync_phonebox: bool = True,
    source: str = "jarvis",
) -> tuple[dict[str, Any], bool]:
    """Save unified theme to shared file and push to local PhoneBox app (if installed)."""
    current = load_theme()
    next_theme = build_theme(patch, base=current, source=source)
    saved = save_theme(next_theme)
    pb_synced = False
    if sync_phonebox:
        try:
            from jarvis.phonebox_bridge.theme_sync import push_theme_to_phonebox

            pb_synced = push_theme_to_phonebox(saved)
        except Exception:
            pb_synced = False
    return saved, pb_synced
