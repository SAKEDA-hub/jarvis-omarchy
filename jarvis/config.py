"""Configuration loader and YAML persister for Omarchy Linux J.A.R.V.I.S."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent

_PLACEHOLDER_PREFIXES = (
    "твой_",
    "ваш_",
    "your_",
    "insert_",
    "replace_",
    "placeholder",
    "xxx",
)


def is_configured_secret(value: str | None) -> bool:
    if not value:
        return False
    cleaned = value.strip()
    if len(cleaned) < 8:
        return False
    lowered = cleaned.lower()
    return not any(lowered.startswith(prefix) for prefix in _PLACEHOLDER_PREFIXES)


def parse_optional_int(value: str | None) -> int | None:
    if not value:
        return None
    cleaned = value.strip()
    if cleaned.lstrip("-").isdigit():
        return int(cleaned)
    return None


class AssistantConfig(BaseModel):
    name: str = "Д.Ж.А.Р.В.И.С."
    language: str = "ru"
    use_sir: bool = True
    user_title: str = "сэр"
    wake_words: list[str] = Field(default_factory=lambda: ["джарвис", "jarvis"])
    require_wake_word: bool = True
    conversation_window_sec: int = 12
    wake_reply: str = "Слушаю, сэр."
    max_history_messages: int = 8
    max_tool_steps: int = 10


class UIConfig(BaseModel):
    theme: Literal["cyan", "gold", "crimson", "emerald", "ice"] = "cyan"
    opacity: int = 94
    always_on_top: bool = False
    target_fps: int = 30


class LLMConfig(BaseModel):
    tier1_provider: Literal["groq", "gemini"] = "groq"
    groq_fast_model: str = "openai/gpt-oss-120b"
    groq_router_model: str = "openai/gpt-oss-120b"
    gemini_fast_model: str = "gemini-3.5-flash-lite"
    tier2_model: str = "gemini-3.5-flash-lite"
    vision_model: str = "gemini-3.5-flash-lite"
    gemini_vertexai: Literal["auto", "true", "false"] = "false"
    temperature: float = 0.25


class STTConfig(BaseModel):
    backend: Literal["local", "groq"] = "local"
    model: str = "base"
    language: str = "ru"
    device: str = "auto"
    compute_type: str = "auto"
    post_speech_silence_sec: float = 0.42
    vad_threshold: float = 0.48
    barge_in: bool = True
    beam_size: int = 1


class EdgeTTSConfig(BaseModel):
    voice: str = "ru-RU-DmitryNeural"
    pitch: str = "-6Hz"
    rate: str = "+12%"
    volume: str = "+0%"


class PiperTTSConfig(BaseModel):
    model_name: str = "ru_RU-dmitri-medium"
    model_path: str = "models/piper/ru_RU-dmitri-medium.onnx"
    config_path: str = "models/piper/ru_RU-dmitri-medium.onnx.json"
    length_scale: float = 0.90
    noise_scale: float = 0.55
    noise_w: float = 0.70


class TTSConfig(BaseModel):
    engine: Literal["edge", "piper"] = "piper"
    edge: EdgeTTSConfig = Field(default_factory=EdgeTTSConfig)
    piper: PiperTTSConfig = Field(default_factory=PiperTTSConfig)


class BrowserConfig(BaseModel):
    headless: bool = False
    cdp_url: str = "http://127.0.0.1:9222"
    executable_path: str = ""
    default_timeout_ms: int = 12000


class SafetyConfig(BaseModel):
    confirmation_timeout_sec: int = 45
    confirm_words: list[str] = Field(
        default_factory=lambda: ["подтверждаю", "да", "разрешаю", "выполняй", "ок", "confirm"]
    )
    cancel_words: list[str] = Field(
        default_factory=lambda: ["отмена", "нет", "стой", "отбой", "cancel"]
    )


class MemoryConfig(BaseModel):
    db_path: str = "data/jarvis_memory.db"


class TelegramConfig(BaseModel):
    enabled: bool = True
    reply_with_voice_to_voice: bool = True
    send_typing_action: bool = True


class LoggingConfig(BaseModel):
    level: str = "INFO"
    file_path: str = "logs/jarvis.log"


class Settings(BaseModel):
    project_root: Path = PROJECT_ROOT
    assistant: AssistantConfig = Field(default_factory=AssistantConfig)
    ui: UIConfig = Field(default_factory=UIConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    stt: STTConfig = Field(default_factory=STTConfig)
    tts: TTSConfig = Field(default_factory=TTSConfig)
    browser: BrowserConfig = Field(default_factory=BrowserConfig)
    safety: SafetyConfig = Field(default_factory=SafetyConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    telegram: TelegramConfig = Field(default_factory=TelegramConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)

    gemini_api_key: str | None = None
    groq_api_key: str | None = None
    telegram_bot_token: str | None = None
    telegram_user_id: int | None = None

    @property
    def has_gemini(self) -> bool:
        return is_configured_secret(self.gemini_api_key)

    @property
    def has_groq(self) -> bool:
        return is_configured_secret(self.groq_api_key)

    @property
    def has_telegram(self) -> bool:
        return self.telegram.enabled and is_configured_secret(self.telegram_bot_token)

    @property
    def use_vertex_express(self) -> bool:
        if self.llm.gemini_vertexai == "true":
            return True
        if self.llm.gemini_vertexai == "false":
            return False
        return bool(self.gemini_api_key and self.gemini_api_key.startswith("AQ."))

    def resolve_path(self, relative_or_abs: str | Path) -> Path:
        p = Path(relative_or_abs)
        return p if p.is_absolute() else (self.project_root / p)

    def build_system_prompt(self, *, channel: str = "voice", memory_context: str = "") -> str:
        title_rule = (
            f'Обращайся к пользователю «{self.assistant.user_title}» — спокойно и естественно, с лёгкой британской сдержанностью.'
            if self.assistant.use_sir
            else "Обращайся вежливо и на «вы», лаконично."
        )
        format_rule = (
            "Ответ пойдёт в голосовой синтез (TTS): короткие естественные русские фразы, без markdown, таблиц, эмодзи и воды."
            if channel == "voice"
            else "Ответ пойдёт в чат: лаконично, структурированно и по делу."
        )
        mem_block = f"\n\n[ДОЛГАЯ ПАМЯТЬ]\n{memory_context}" if memory_context else ""

        return (
            f"Ты — {self.assistant.name}, сверхбыстрый персональный AI-ассистент с полным доступом к Omarchy Linux (Arch Linux + Hyprland / Wayland), "
            f"включая зрение экрана (Gemini Vision) и физическое управление мышью и клавиатурой (/dev/uinput).\n"
            f"Язык по умолчанию: естественный, грамотный русский.\n"
            f"{title_rule}\n"
            f"{format_rule}\n"
            "ПРАВИЛА:\n"
            "1. Для действий с ОС, Hyprland, приложениями, файлами, браузером, экраном, мышью, клавиатурой, звуком или пакетами — НЕМЕДЛЕННО вызывай инструменты.\n"
            "2. У тебя ЕСТЬ полный контроль над мышью и клавиатурой через инструменты `click_on_screen_visual`, `click_and_type`, `mouse_action`, `type_text`, `press_hotkey`, `focus_window`, `wait_seconds`, `analyze_screen`. НИКОГДА не отказывайся от задач в приложениях (например, написать сообщение в Telegram, Discord, WhatsApp, браузер, редактор) — выполняй их пошагово через интерфейс!\n"
            "3. Алгоритм отправки сообщения в мессенджере (Telegram / Discord / WhatsApp):\n"
            "   - Шаг 1: `focus_window(\"Telegram\")` (если не открыто — `open_application(\"Telegram\")`), затем `wait_seconds(1.2)`.\n"
            "   - Шаг 2: `click_and_type(\"поле поиска чатов (Search / Поиск) в левом верхнем углу\", \"<имя контакта>\", press_enter=True, clear_first=True)`.\n"
            "   - Шаг 3: `wait_seconds(0.8)`, затем `click_on_screen_visual(\"контакт или чат '<имя контакта>' в списке результатов поиска слева\")`.\n"
            "   - Шаг 4: `wait_seconds(0.5)`, затем `click_and_type(\"поле ввода сообщения (Write a message / Написать сообщение) внизу чата\", \"<текст сообщения>\", press_enter=True)`.\n"
            "4. Опасные действия (удаление, завершение процессов, пакеты, bash/sudo, выключение ПК) автоматически защищены подтверждением человека.\n"
            "5. На команды и приказы (открыть, нажать, написать, переключить, изменить громкость и т.п.) НЕ трать время на длинные объяснения — отвечай максимально коротко (1–2 слова: «Да, сэр.», «Есть.», «Выполнено.»). Подробно отвечай только на вопросы, где нужен разбор или информация.\n"
            "6. НИКОГДА не пиши и не произноси в ответе команды терминала, имена инструментов, JSON, вызовы функций или блоки кода (если пользователь прямо не попросил показать код)."
            f"{mem_block}"
        )


def load_settings(config_path: Path | None = None, env_path: Path | None = None) -> Settings:
    resolved_env = env_path or (PROJECT_ROOT / ".env")
    if resolved_env.exists():
        load_dotenv(resolved_env, override=False)

    resolved_cfg = config_path or (PROJECT_ROOT / "config.yaml")
    raw: dict = {}
    if resolved_cfg.exists():
        with resolved_cfg.open("r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}

    raw_gemini = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    raw_groq = os.getenv("GROQ_API_KEY")
    raw_tg_token = os.getenv("TELEGRAM_BOT_TOKEN")
    raw_tg_uid = os.getenv("TELEGRAM_USER_ID")

    return Settings(
        **raw,
        gemini_api_key=raw_gemini.strip() if raw_gemini else None,
        groq_api_key=raw_groq.strip() if raw_groq else None,
        telegram_bot_token=raw_tg_token.strip() if raw_tg_token else None,
        telegram_user_id=parse_optional_int(raw_tg_uid),
    )


def save_settings(settings: Settings, config_path: Path | None = None) -> Path:
    resolved_cfg = config_path or (settings.project_root / "config.yaml")
    data = settings.model_dump(
        exclude={
            "project_root",
            "gemini_api_key",
            "groq_api_key",
            "telegram_bot_token",
            "telegram_user_id",
        }
    )
    with resolved_cfg.open("w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False, default_flow_style=False)
    return resolved_cfg
