"""Configuration loader, YAML persister, and safe .env secret updater for Omarchy Linux J.A.R.V.I.S."""

from __future__ import annotations

import os
import re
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

_ENV_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")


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


def parse_optional_bool(value: str | None) -> bool | None:
    if value is None:
        return None
    cleaned = value.strip().lower()
    if cleaned in ("1", "true", "yes", "on"):
        return True
    if cleaned in ("0", "false", "no", "off"):
        return False
    return None


def upsert_env_secret(var_name: str, value: str, env_path: Path | None = None) -> str:
    """Safely store an API key or mesh token in local .env (chmod 600, never in config.yaml or git)."""
    clean_var = re.sub(r"[^A-Z0-9_]", "_", var_name.strip().upper())
    if not _ENV_KEY_RE.match(clean_var):
        raise ValueError(f"Недопустимое имя переменной .env: {var_name!r}")
    clean_val = value.strip().replace("\n", "").replace("\r", "")
    resolved_env = env_path or (PROJECT_ROOT / ".env")
    lines: list[str] = []
    if resolved_env.exists():
        lines = resolved_env.read_text(encoding="utf-8").splitlines()

    replaced = False
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k = stripped.split("=", 1)[0].strip()
            if k == clean_var:
                new_lines.append(f"{clean_var}={clean_val}")
                replaced = True
                continue
        new_lines.append(line)
    if not replaced:
        new_lines.append(f"{clean_var}={clean_val}")

    resolved_env.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    try:
        os.chmod(resolved_env, 0o600)
    except OSError:
        pass
    os.environ[clean_var] = clean_val
    return clean_var


class AssistantConfig(BaseModel):
    name: str = "Д.Ж.А.Р.В.И.С."
    language: str = "ru"
    use_sir: bool = True
    user_title: str = "сэр"
    wake_words: list[str] = Field(default_factory=lambda: ["джарвис", "jarvis"])
    require_wake_word: bool = True
    conversation_window_sec: int = 8
    wake_reply: str = "Слушаю, сэр."
    max_history_messages: int = 8
    max_tool_steps: int = 10


class UIConfig(BaseModel):
    theme: str = "mark7"
    opacity: int = 94
    always_on_top: bool = False
    target_fps: int = 30
    chat_open_by_default: bool = False


class AIProviderConfig(BaseModel):
    """Universal AI API provider entry (Local Qwen 4, Ollama, llama.cpp, vLLM, DeepSeek, OpenRouter, Gemini, Groq)."""

    id: str
    name: str
    kind: Literal["openai_compatible", "gemini", "groq"] = "openai_compatible"
    base_url: str = ""
    model: str = ""
    vision_model: str = ""
    api_key_env: str = ""
    enabled: bool = True
    priority: int = 10
    disable_thinking: bool = True


class LocalLLMConfig(BaseModel):
    """Legacy/shorthand config for primary local Qwen 4 OpenAI-compatible API (synced with providers list)."""

    enabled: bool = False
    provider_name: str = "Qwen 4 Local"
    base_url: str = ""
    model: str = "qwen4"
    vision_model: str = ""
    timeout_sec: float = 45.0
    connect_timeout_sec: float = 2.0
    health_ttl_sec: float = 15.0
    fallback_to_cloud: bool = True
    disable_thinking: bool = True


class LLMConfig(BaseModel):
    tier1_provider: Literal["local", "groq", "gemini"] = "gemini"
    active_provider_id: str = "auto"  # "auto" = highest priority enabled & online provider, or explicit provider id
    groq_fast_model: str = "openai/gpt-oss-120b"
    groq_router_model: str = "openai/gpt-oss-120b"
    gemini_fast_model: str = "gemini-3.5-flash-lite"
    tier2_model: str = "gemini-3.5-flash-lite"
    vision_model: str = "gemini-3.5-flash-lite"
    gemini_vertexai: Literal["auto", "true", "false"] = "false"
    temperature: float = 0.25
    providers: list[AIProviderConfig] = Field(default_factory=list)


class PeerNodeConfig(BaseModel):
    """Remote J.A.R.V.I.S. node (e.g. desktop Omarchy PC or secondary laptop)."""

    id: str
    name: str
    url: str
    token_env: str = ""
    aliases: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    enabled: bool = True


class NodeMeshConfig(BaseModel):
    """Multi-device J.A.R.V.I.S. mesh identity and peer registry."""

    id: str = "laptop"
    name: str = "Ноутбук"
    role: Literal["hub", "node"] = "hub"
    port: int = 8777
    default_target: str = "local"
    sync_theme_to_peers: bool = True
    sync_memory_to_peers: bool = True
    peers: list[PeerNodeConfig] = Field(default_factory=list)


class STTConfig(BaseModel):
    backend: Literal["local", "groq"] = "local"
    model: str = "base"
    language: str = "ru"
    device: str = "auto"
    compute_type: str = "auto"
    post_speech_silence_sec: float = 0.32
    vad_threshold: float = 0.5
    barge_in: bool = False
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
    local_llm: LocalLLMConfig = Field(default_factory=LocalLLMConfig)
    node: NodeMeshConfig = Field(default_factory=NodeMeshConfig)
    stt: STTConfig = Field(default_factory=STTConfig)
    tts: TTSConfig = Field(default_factory=TTSConfig)
    browser: BrowserConfig = Field(default_factory=BrowserConfig)
    safety: SafetyConfig = Field(default_factory=SafetyConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    telegram: TelegramConfig = Field(default_factory=TelegramConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)

    gemini_api_key: str | None = None
    groq_api_key: str | None = None
    local_llm_api_key: str | None = None
    mesh_token: str | None = None
    telegram_bot_token: str | None = None
    telegram_user_id: int | None = None

    @property
    def effective_local_llm_url(self) -> str:
        if self.local_llm.base_url.strip():
            return self.local_llm.base_url.strip()
        for p in self.llm.providers:
            if p.id == "qwen4_local" and p.base_url.strip():
                return p.base_url.strip()
        return ""

    @property
    def effective_local_llm_model(self) -> str:
        if self.local_llm.model.strip():
            return self.local_llm.model.strip()
        for p in self.llm.providers:
            if p.id == "qwen4_local" and p.model.strip():
                return p.model.strip()
        return "qwen4"

    @property
    def has_local_llm(self) -> bool:
        return bool(self.local_llm.enabled and self.effective_local_llm_url)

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

    def resolve_provider_key(self, provider: AIProviderConfig) -> str | None:
        if provider.api_key_env:
            val = os.getenv(provider.api_key_env, "").strip()
            if val:
                return val
        if provider.kind == "gemini":
            return self.gemini_api_key
        if provider.kind == "groq":
            return self.groq_api_key
        if provider.id == "qwen4_local":
            return self.local_llm_api_key
        return None

    def effective_providers(self) -> list[AIProviderConfig]:
        """Return ordered list of all configured providers (custom providers + built-in Qwen4/Gemini/Groq)."""
        by_id: dict[str, AIProviderConfig] = {}

        # Always expose built-in Qwen 4 slot (mirrors local_llm when not customized in providers)
        by_id["qwen4_local"] = AIProviderConfig(
            id="qwen4_local",
            name=self.local_llm.provider_name or "Qwen 4 (Локальный ПК)",
            kind="openai_compatible",
            base_url=self.local_llm.base_url,
            model=self.local_llm.model or "qwen4",
            vision_model=self.local_llm.vision_model,
            api_key_env="LOCAL_LLM_API_KEY",
            enabled=self.local_llm.enabled,
            priority=1,
            disable_thinking=self.local_llm.disable_thinking,
        )
        by_id["gemini_cloud"] = AIProviderConfig(
            id="gemini_cloud",
            name="Gemini Cloud",
            kind="gemini",
            base_url="",
            model=self.llm.gemini_fast_model,
            vision_model=self.llm.vision_model,
            api_key_env="GEMINI_API_KEY",
            enabled=self.has_gemini,
            priority=20,
            disable_thinking=False,
        )
        by_id["groq_cloud"] = AIProviderConfig(
            id="groq_cloud",
            name="Groq Cloud",
            kind="groq",
            base_url="",
            model=self.llm.groq_fast_model,
            vision_model="",
            api_key_env="GROQ_API_KEY",
            enabled=self.has_groq,
            priority=30,
            disable_thinking=True,
        )

        # User-defined / overridden providers from config.yaml
        for p in self.llm.providers:
            by_id[p.id] = p

        return sorted(by_id.values(), key=lambda x: (x.priority, x.id))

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
        peer_names = [f"{p.name} (id={p.id})" for p in self.node.peers if p.enabled]
        mesh_block = (
            f"\nТекущее устройство: {self.node.name} (id={self.node.id})."
            + (
                f" Подключённые устройства в сети Jarvis Mesh: {', '.join(peer_names)}. "
                "Если пользователь просит выполнить действие на другом устройстве или передать туда буфер/заметку — используй инструменты `run_command_on_device`, `list_connected_devices`, `sync_clipboard_to_device`, `sync_note_to_devices`."
                if peer_names
                else ""
            )
        )
        mem_block = f"\n\n[ДОЛГАЯ ПАМЯТЬ]\n{memory_context}" if memory_context else ""

        return (
            f"Ты — {self.assistant.name}, сверхбыстрый персональный AI-ассистент с полным доступом к Omarchy Linux (Arch Linux + Hyprland / Wayland), "
            f"включая зрение экрана и физическое управление мышью и клавиатурой (/dev/uinput).{mesh_block}\n"
            f"Язык по умолчанию: естественный, грамотный русский.\n"
            f"{title_rule}\n"
            f"{format_rule}\n"
            "ПРАВИЛА:\n"
            "1. ЗАПРЕТ НА ПУСТЫЕ ОБЕЩАНИЯ: НИКОГДА не отвечай «принято», «выполняю», «перехожу к выполнению», «открываю» или «готово», если ты НЕ вызвал реальный инструмент и НЕ получил от него [OK]. Сначала делай дело через инструменты, и только ПОСЛЕ выполнения коротко сообщай результат.\n"
            "2. УТОЧНЯЮЩИЕ ВОПРОСЫ: Если запрос пользователя неполный, двусмысленный или не хватает конкретики (например, «зайди в браузер и пропиши что-то там», «напиши ему», «найди тот файл» без указания текста/сайта/контакта) — НЕ угадывай и НЕ бросай задачу. Задай ОДИН короткий конкретный уточняющий вопрос (обязательно со знаком «?» в конце), например: «Что именно мне найти или ввести в браузере, сэр?».\n"
            "3. ДОВОДИ МНОГОШАГОВЫЕ ЗАДАЧИ ДО КОНЦА: Если пользователь просит несколько действий («зайди в браузер и введи X», «открой сайт и нажми Y», «открой Telegram и напиши Z») — выполняй ВСЕ шаги подряд до финального результата. НЕ останавливайся после одного лишь открытия окна! Если инструмент вернул ошибку — попробуй альтернативный способ (например, `analyze_screen` + `click_and_type` / `click_on_screen_visual`) или честно объясни, что помешало, и спроси, как поступить.\n"
            "4. АЛГОРИТМ ДЛЯ БРАУЗЕРА:\n"
            "   - Найти / прописать запрос в поиске -> сразу `browser_search(query=\"...\", engine=\"google|youtube|yandex\")` (откроет и выполнит поиск в уже открытом браузере за 1 шаг).\n"
            "   - Открыть конкретный сайт и ввести текст / нажать кнопку -> `browser_open_url(url=\"...\")` -> `wait_seconds(1.5)` -> `browser_fill(...)` / `click_and_type(...)` / `click_on_screen_visual(...)`.\n"
            "   - Ввести текст в уже открытом браузере -> `browser_fill(field=\"...\", text=\"...\", submit=True)` или `click_and_type(...)`.\n"
            "5. АЛГОРИТМ ДЛЯ МЕССЕНДЖЕРОВ (Telegram / Discord / WhatsApp):\n"
            "   - Шаг 1: `focus_window(\"Telegram\")` (если не открыто — `open_application(\"Telegram\")`), затем `wait_seconds(1.2)`.\n"
            "   - Шаг 2: `click_and_type(\"поле поиска чатов (Search / Поиск) в левом верхнем углу\", \"<имя контакта>\", press_enter=True, clear_first=True)`.\n"
            "   - Шаг 3: `wait_seconds(0.8)`, затем `click_on_screen_visual(\"контакт или чат '<имя контакта>' в списке результатов поиска слева\")`.\n"
            "   - Шаг 4: `wait_seconds(0.5)`, затем `click_and_type(\"поле ввода сообщения (Write a message / Написать сообщение) внизу чата\", \"<текст сообщения>\", press_enter=True)`.\n"
            "6. Опасные действия (удаление, завершение процессов, пакеты, bash/sudo, выключение ПК) автоматически защищены подтверждением человека.\n"
            "7. После успешного выполнения приказа отвечай коротко и по делу (1–2 слова или краткий итог). Подробно отвечай только на вопросы, где нужен разбор.\n"
            "8. НИКОГДА не пиши и не произноси в ответе команды терминала, имена инструментов, JSON, вызовы функций или блоки кода (если пользователь прямо не попросил показать код)."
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
    raw_local_key = os.getenv("LOCAL_LLM_API_KEY") or os.getenv("CUSTOM_LLM_API_KEY")
    raw_mesh_tok = os.getenv("JARVIS_MESH_TOKEN")
    raw_tg_token = os.getenv("TELEGRAM_BOT_TOKEN")
    raw_tg_uid = os.getenv("TELEGRAM_USER_ID")

    settings = Settings(
        **raw,
        gemini_api_key=raw_gemini.strip() if raw_gemini else None,
        groq_api_key=raw_groq.strip() if raw_groq else None,
        local_llm_api_key=raw_local_key.strip() if raw_local_key else None,
        mesh_token=raw_mesh_tok.strip() if raw_mesh_tok else None,
        telegram_bot_token=raw_tg_token.strip() if raw_tg_token else None,
        telegram_user_id=parse_optional_int(raw_tg_uid),
    )

    env_local_url = (os.getenv("LOCAL_LLM_BASE_URL") or os.getenv("CUSTOM_LLM_BASE_URL") or "").strip()
    if env_local_url and not settings.local_llm.base_url.strip():
        settings.local_llm.base_url = env_local_url
    env_local_model = (os.getenv("LOCAL_LLM_MODEL") or "").strip()
    if env_local_model and settings.local_llm.model == "qwen4":
        settings.local_llm.model = env_local_model
    env_local_vision = (os.getenv("LOCAL_LLM_VISION_MODEL") or "").strip()
    if env_local_vision and not settings.local_llm.vision_model:
        settings.local_llm.vision_model = env_local_vision
    env_local_enabled = parse_optional_bool(os.getenv("LOCAL_LLM_ENABLED"))
    if env_local_enabled is not None and "local_llm" not in raw:
        settings.local_llm.enabled = env_local_enabled

    return settings


def save_settings(settings: Settings, config_path: Path | None = None) -> Path:
    resolved_cfg = config_path or (settings.project_root / "config.yaml")
    data = settings.model_dump(
        exclude={
            "project_root",
            "gemini_api_key",
            "groq_api_key",
            "local_llm_api_key",
            "mesh_token",
            "telegram_bot_token",
            "telegram_user_id",
        }
    )
    with resolved_cfg.open("w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False, default_flow_style=False)
    return resolved_cfg
