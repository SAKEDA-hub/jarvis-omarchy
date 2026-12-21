"""Iron Man J.A.R.V.I.S. Russian movie sound pack matcher and WAV loader."""

from __future__ import annotations

import random
import re
from pathlib import Path

PACK_DIR = (
    Path(__file__).resolve().parents[2]
    / "assets"
    / "jarvis_voice_pack"
    / "Jarvis Sound Pack от Jarvis Desktop"
)

_RETURN_RE = re.compile(
    r"\b(?:папочка\s+вернул(?:ся|ась)|папа\s+вернул(?:ся|ась)|я\s+вернул(?:ся|ась)|я\s+дома|я\s+приш[её]л)\b",
    re.IGNORECASE,
)
_MORNING_RE = re.compile(r"\bдоброе\s+утро\b", re.IGNORECASE)
_GREETING_RE = re.compile(
    r"^(?:привет|здравствуй|ты\s+тут|ты\s+здесь|на\s+связи|слушай|эй)[\s!.,?]*$",
    re.IGNORECASE,
)

CLIPS = {
    "welcome_back": ["Джарвис - приветствие.wav"],
    "good_morning": ["Доброе утро.wav"],
    "wake": [
        "К вашим услугам сэр.wav",
        "Всегда к вашим услугам сэр.wav",
        "Мы подключены и готовы.wav",
    ],
    "open": [
        "Загружаю сэр.wav",
        "Да сэр.wav",
        "Да сэр(второй).wav",
        "Как пожелаете .wav",
        "Есть.wav",
        "Запрос выполнен сэр.wav",
    ],
    "action": [
        "Да сэр.wav",
        "Да сэр(второй).wav",
        "Есть.wav",
        "Как пожелаете .wav",
        "Запрос выполнен сэр.wav",
    ],
    "confirm": [
        "Да сэр.wav",
        "Да сэр(второй).wav",
        "Есть.wav",
        "Как пожелаете .wav",
    ],
    "screenshot": [
        "Образ создан.wav",
        "Образ создан (второй).wav",
        "Запрос выполнен сэр.wav",
    ],
    "power": [
        "Отключаю питание.wav",
    ],
}

CLIP_TEXT: dict[str, str] = {
    "Джарвис - приветствие.wav": "С возвращением, сэр.",
    "Доброе утро.wav": "Доброе утро, сэр.",
    "К вашим услугам сэр.wav": "К вашим услугам, сэр.",
    "Всегда к вашим услугам сэр.wav": "Всегда к вашим услугам, сэр.",
    "Мы подключены и готовы.wav": "Мы подключены и готовы.",
    "Загружаю сэр.wav": "Загружаю, сэр.",
    "Да сэр.wav": "Да, сэр.",
    "Да сэр(второй).wav": "Да, сэр.",
    "Как пожелаете .wav": "Как пожелаете, сэр.",
    "Есть.wav": "Есть.",
    "Запрос выполнен сэр.wav": "Запрос выполнен, сэр.",
    "Образ создан.wav": "Образ создан, сэр.",
    "Образ создан (второй).wav": "Образ создан, сэр.",
    "Отключаю питание.wav": "Отключаю питание.",
}

OPEN_TOOLS = {"open_application", "open_path", "browser_open_url", "browser_search"}
SCREENSHOT_TOOLS = {"take_screenshot"}
ACTION_TOOLS = {
    "hyprland_control",
    "set_volume",
    "media_control",
    "browser_click",
    "browser_fill",
    "browser_media",
    "mouse_action",
    "type_text",
    "press_hotkey",
    "focus_window",
    "remember_note",
    "remember_fact",
    "click_ui_element",
    "click_on_screen_visual",
    "click_and_type",
    "wait_seconds",
}

# Tools whose results carry information the user actually wants read/spoken aloud
INFO_TOOLS = {
    "analyze_screen",
    "find_files",
    "system_status",
    "list_processes",
    "search_memory",
    "recall_facts",
    "list_notes",
    "run_shell",
    "run_bash",
}


class JarvisSoundPack:
    """Resolves authentic movie voice WAV clips for phrases and tool actions."""

    def __init__(self, pack_dir: Path = PACK_DIR) -> None:
        self.pack_dir = pack_dir
        self._last_picked: dict[str, str] = {}
        self._existing_cache: dict[str, list[Path]] = {}

    def _pick(self, category: str) -> Path | None:
        existing = self._existing_cache.get(category)
        if existing is None:
            names = CLIPS.get(category, [])
            existing = [self.pack_dir / n for n in names if (self.pack_dir / n).is_file()]
            self._existing_cache[category] = existing
        if not existing:
            return None
        if len(existing) == 1:
            return existing[0]
        last = self._last_picked.get(category)
        pool = [p for p in existing if p.name != last] or existing
        chosen = random.choice(pool)
        self._last_picked[category] = chosen.name
        return chosen

    def text_for_clip(self, clip: Path | None) -> str:
        if clip is None:
            return "Да, сэр."
        return CLIP_TEXT.get(clip.name, "Да, сэр.")

    def pick_confirm(self) -> tuple[str, Path | None]:
        clip = self._pick("confirm")
        return self.text_for_clip(clip), clip

    def match_phrase(self, text: str) -> tuple[str, Path] | None:
        """Return (display_reply_text, wav_path) for dedicated movie phrase triggers."""
        cleaned = text.strip()
        if not cleaned:
            return None
        if _RETURN_RE.search(cleaned):
            clip = self._pick("welcome_back")
            if clip:
                return "С возвращением, сэр.", clip
        if _MORNING_RE.search(cleaned):
            clip = self._pick("good_morning")
            if clip:
                return "Доброе утро, сэр.", clip
        if _GREETING_RE.match(cleaned):
            clip = self._pick("wake")
            if clip:
                return "К вашим услугам, сэр.", clip
        return None

    def pick_for_wake(self) -> Path | None:
        return self._pick("wake")

    def is_action_only(self, tools_used: list[str]) -> bool:
        """True when all executed tools were command/action tools that don't need verbose spoken output."""
        if not tools_used:
            return False
        tool_set = set(tools_used)
        if tool_set & INFO_TOOLS:
            return False
        return bool(tool_set & (OPEN_TOOLS | SCREENSHOT_TOOLS | ACTION_TOOLS))

    def pick_for_tools(self, tools_used: list[str], user_text: str = "") -> Path | None:
        """Pick an authentic movie voice clip for action commands (open app, screenshot, media, etc.)."""
        if not tools_used:
            return None
        lower = user_text.lower()
        if any(w in lower for w in ("выключ", "перезагруз", "заблокир", "спящ")):
            clip = self._pick("power")
            if clip:
                return clip
        tool_set = set(tools_used)
        if tool_set & SCREENSHOT_TOOLS:
            return self._pick("screenshot")
        if tool_set & OPEN_TOOLS:
            return self._pick("open")
        if tool_set & ACTION_TOOLS:
            return self._pick("action")
        return None

    def reply_for_tools(self, tools_used: list[str], user_text: str = "") -> tuple[str, Path] | None:
        clip = self.pick_for_tools(tools_used, user_text)
        if clip is None:
            return None
        return self.text_for_clip(clip), clip
