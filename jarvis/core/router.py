"""Ultra-low-latency 2-stage router for Omarchy Linux (Hyprland workspaces, wpctl, grim, apps, T1/T2)."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from tools.browser_agent import SITE_SHORTCUTS
from tools.system_control import APP_ALIASES, _clean_app_query, _resolve_alias


@dataclass
class RouteDecision:
    tier: str  # "T0_INSTANT" | "T1_FAST" | "T2_SMART"
    reason: str
    fast_tool: str | None = None
    fast_args: dict[str, Any] = field(default_factory=dict)
    fast_reply: str | None = None
    direct_reply: str | None = None


_VISION_PATTERNS = re.compile(
    r"(что\s+(сейчас\s+)?на\s+экране|посмотри\s+на\s+экран|проанализируй\s+экран|"
    r"найди\s+на\s+экране|нажми\s+на|кликни\s+на|напиши\s+(в|контакт|сообщен|ей|ему|в\s+чат)|"
    r"отправь\s+(сообщен|в\s+телеграм|в\s+дискорд|в\s+ватсап|контакт)|"
    r"введи\s+в|перетащи|что\s+за\s+ошибка|прочитай\s+с\s+экрана|видишь\s+на\s+экране)",
    re.IGNORECASE,
)

_COMPLEX_PATTERNS = re.compile(
    r"(напиши\s+(код|скрипт|программу|функцию|класс|статью|письмо)|"
    r"исправь\s+(баг|ошибку|код)|отрефактори|спроектируй|архитектур|"
    r"проанализируй|сравни\s+подробно|объясни\s+(подробно|детально|как\s+работает)|"
    r"составь\s+(план|таблицу|отчёт|стратегию)|реши\s+задачу|переведи\s+текст)",
    re.IGNORECASE,
)

# Detects multi-step requests ("открой браузер и пропиши ...", "зайди в телеграм, напиши ...")
_MULTI_STEP_RE = re.compile(
    r"(\s+и\s+(?:пропиш|впиш|введ|вбей|напиш|напечат|найд|поищ|загугл|нажм|кликн|выбер|отправ|включ|открой|перейд|скач|прочита|посмотр|сохран|сделай|постав)|"
    r",\s*(?:а\s+)?(?:потом|затем|пропиш|впиш|введ|вбей|напиш|напечат|найд|поищ|нажм|кликн|отправ|включ|перейд)|"
    r"\b(?:потом|затем|после\s+этого|чтобы|и\s+там)\b)",
    re.IGNORECASE,
)

_VAGUE_QUERY_RE = re.compile(
    r"^(?:что[- ]?(?:то|нибудь)|чего[- ]?(?:то|нибудь)|там|туда|сюда|это|то|какой[- ]?(?:то|нибудь)|как[- ]?нибудь)(?:\s+там)?$",
    re.IGNORECASE,
)

_FILLER_PREFIX = re.compile(
    r"^(?:(?:сэр|эй|слушай|окей|ок|пожалуйста|можешь|давай|ну-ка|быстро|сейчас|быстренько)[,\s]+)+",
    re.IGNORECASE,
)
_FILLER_SUFFIX = re.compile(
    r"(?:[,\s]+(?:пожалуйста|сейчас|быстро|быстренько|мне|сэр))+$",
    re.IGNORECASE,
)

_KEY_MAP = {
    "энтер": "enter", "enter": "enter", "ввод": "enter",
    "эскейп": "escape", "escape": "escape", "отмена клавишей": "escape",
    "пробел": "space", "space": "space",
    "таб": "tab", "tab": "tab",
    "бэкспейс": "backspace", "backspace": "backspace", "удали символ": "backspace",
    "вниз": "down", "вверх": "up", "влево": "left", "вправо": "right",
    "скопируй": "ctrl+c", "копировать": "ctrl+c", "copy selection": "ctrl+c",
    "вырежи": "ctrl+x", "вырезать": "ctrl+x",
    "вставь": "ctrl+v", "вставить": "ctrl+v",
    "выдели всё": "ctrl+a", "выдели все": "ctrl+a", "выделить всё": "ctrl+a", "выделить все": "ctrl+a", "select all": "ctrl+a",
    "отмени действие": "ctrl+z", "отмени": "ctrl+z",
    "повтори действие": "ctrl+shift+z", "верни действие": "ctrl+shift+z",
    "сохрани": "ctrl+s", "сохранить": "ctrl+s",
    "жирный": "ctrl+b", "сделай жирным": "ctrl+b", "bold": "ctrl+b",
    "курсив": "ctrl+i", "сделай курсивом": "ctrl+i", "italic": "ctrl+i",
    "подчеркни": "ctrl+u", "underline": "ctrl+u",
    "в начало строки": "home", "start of line": "home",
    "в конец строки": "end", "end of line": "end",
    "в начало страницы": "ctrl+home", "в самый верх": "ctrl+home", "scroll to the top": "ctrl+home",
    "в конец страницы": "ctrl+end", "в самый низ": "ctrl+end", "scroll to the bottom": "ctrl+end",
    "страница вниз": "pagedown", "page down": "pagedown",
    "страница вверх": "pageup", "page up": "pageup",
    "закрой вкладку": "ctrl+w", "close tab": "ctrl+w",
    "новая вкладка": "ctrl+t", "открой новую вкладку": "ctrl+t", "new tab": "ctrl+t",
    "верни закрытую вкладку": "ctrl+shift+t", "открой закрытую вкладку": "ctrl+shift+t", "reopen closed tab": "ctrl+shift+t",
    "следующая вкладка": "ctrl+tab", "next tab": "ctrl+tab",
    "предыдущая вкладка": "ctrl+shift+tab", "previous tab": "ctrl+shift+tab",
    "назад": "alt+left", "страница назад": "alt+left", "go back": "alt+left",
    "вперёд": "alt+right", "вперед": "alt+right", "страница вперёд": "alt+right", "go forward": "alt+right",
    "адресная строка": "ctrl+l", "address bar": "ctrl+l",
    "найди на странице": "ctrl+f", "поиск на странице": "ctrl+f", "find on page": "ctrl+f",
    "увеличь масштаб": "ctrl+equal", "приблизь": "ctrl+equal", "zoom in": "ctrl+equal",
    "уменьши масштаб": "ctrl+minus", "отдали": "ctrl+minus", "zoom out": "ctrl+minus",
    "сбрось масштаб": "ctrl+0", "обычный масштаб": "ctrl+0", "reset zoom": "ctrl+0",
    "обнови страницу": "f5", "перезагрузи страницу": "f5",
    "переключи окно": "alt+tab", "следующее окно": "alt+tab", "switch apps": "alt+tab",
}

_MONTHS_RU = (
    "", "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)


class CommandRouter:
    def __init__(self, use_sir: bool = True, user_title: str = "сэр") -> None:
        self._last_scroll_dir: int = 0
        self._last_scroll_ts: float = 0.0
        self.update_persona(use_sir=use_sir, user_title=user_title)

    def update_persona(self, *, use_sir: bool, user_title: str) -> None:
        self.sir_suffix = f", {user_title}." if (use_sir and user_title) else "."

    def route(self, text: str) -> RouteDecision:
        cleaned = text.strip()
        lower = re.sub(r"[?!.,]+$", "", cleaned.lower()).strip()
        lower = _FILLER_PREFIX.sub("", lower).strip()
        lower = _FILLER_SUFFIX.sub("", lower).strip()

        # 0. Clock & Date (< 1 ms)
        if re.fullmatch(r"(который\s+час|сколько\s+(сейчас\s+)?времен[ия]|скажи\s+время)", lower):
            return RouteDecision(
                tier="T0_INSTANT",
                reason="fast_time",
                direct_reply=f"Сейчас {datetime.now():%H:%M}{self.sir_suffix}",
            )
        if re.fullmatch(r"(какое\s+сегодня\s+число|какая\s+сегодня\s+дата|сегодняшняя\s+дата)", lower):
            now = datetime.now()
            return RouteDecision(
                tier="T0_INSTANT",
                reason="fast_date",
                direct_reply=f"Сегодня {now.day} {_MONTHS_RU[now.month]} {now.year} года{self.sir_suffix}",
            )

        # 1. Hyprland workspaces & layout (< 1 ms)
        m_ws = re.fullmatch(r"(?:переключи(?:сь)?\s+на\s+)?(?:воркспейс|рабочий\s+стол|экран)\s+(\d{1,2})", lower)
        if m_ws:
            ws = int(m_ws.group(1))
            return RouteDecision(
                tier="T0_INSTANT",
                reason="fast_hypr_workspace",
                fast_tool="hyprland_control",
                fast_args={"action": "switch_workspace", "workspace": ws},
                fast_reply=f"Рабочее пространство {ws}{self.sir_suffix}",
            )
        if re.fullmatch(r"(сделай\s+окно\s+)?плавающим|плавающий\s+режим", lower):
            return RouteDecision(
                tier="T0_INSTANT",
                reason="fast_hypr_float",
                fast_tool="hyprland_control",
                fast_args={"action": "toggle_floating"},
                fast_reply=f"Плавающий режим переключён{self.sir_suffix}",
            )
        if re.fullmatch(r"(на\s+весь\s+экран|полный\s+экран)", lower):
            return RouteDecision(
                tier="T0_INSTANT",
                reason="fast_hypr_fullscreen",
                fast_tool="hyprland_control",
                fast_args={"action": "toggle_fullscreen"},
                fast_reply=f"Готово{self.sir_suffix}",
            )

        # 2. Screenshot
        if re.fullmatch(r"(сделай\s+)?(скриншот|скрин|снимок\s+экрана)", lower):
            return RouteDecision(
                tier="T0_INSTANT",
                reason="fast_screenshot",
                fast_tool="take_screenshot",
                fast_args={},
                fast_reply=f"Скриншот готов{self.sir_suffix}",
            )

        # 3. Volume (PipeWire wpctl)
        m_vol_up = re.fullmatch(r"(?:сделай\s+)?(?:погромче|громче|прибавь\s+(?:звук|громкость)|увеличь\s+громкость)(?:\s+на\s+(\d{1,3})\s*%?)?", lower)
        if m_vol_up:
            step = int(m_vol_up.group(1)) if m_vol_up.group(1) else 12
            return RouteDecision(tier="T0_INSTANT", reason="fast_vol_up", fast_tool="set_volume", fast_args={"action": "up", "level": step})
        m_vol_dn = re.fullmatch(r"(?:сделай\s+)?(?:потише|тише|убавь\s+(?:звук|громкость)|уменьши\s+громкость)(?:\s+на\s+(\d{1,3})\s*%?)?", lower)
        if m_vol_dn:
            step = int(m_vol_dn.group(1)) if m_vol_dn.group(1) else 12
            return RouteDecision(tier="T0_INSTANT", reason="fast_vol_down", fast_tool="set_volume", fast_args={"action": "down", "level": step})
        m_vol = re.fullmatch(r"(?:поставь\s+|установи\s+|сделай\s+)?(?:громкость|звук)\s+(?:на\s+)?(\d{1,3})\s*%?", lower)
        if m_vol:
            return RouteDecision(tier="T0_INSTANT", reason="fast_vol_set", fast_tool="set_volume", fast_args={"action": "set", "level": int(m_vol.group(1))})
        if re.fullmatch(r"(?:выключи|убери|отключи|заглуши)\s+звук|без\s+звука|mute|мьют", lower):
            return RouteDecision(tier="T0_INSTANT", reason="fast_mute", fast_tool="set_volume", fast_args={"action": "mute"})
        if re.fullmatch(r"(?:включи|верни|разглуши)\s+звук|unmute", lower):
            return RouteDecision(tier="T0_INSTANT", reason="fast_unmute", fast_tool="set_volume", fast_args={"action": "unmute"})

        # 4. Media (MPRIS playerctl)
        if re.fullmatch(r"(поставь\s+на\s+)?паузу?|продолжи(\s+воспроизведение)?|плей", lower):
            return RouteDecision(tier="T0_INSTANT", reason="fast_media_pp", fast_tool="media_control", fast_args={"action": "playpause"}, fast_reply=f"Готово{self.sir_suffix}")
        if re.fullmatch(r"(включи\s+)?следующий\s+трек|дальше", lower):
            return RouteDecision(tier="T0_INSTANT", reason="fast_media_next", fast_tool="media_control", fast_args={"action": "next"}, fast_reply=f"Следующий трек{self.sir_suffix}")
        if re.fullmatch(r"(включи\s+)?предыдущий\s+трек", lower):
            return RouteDecision(tier="T0_INSTANT", reason="fast_media_prev", fast_tool="media_control", fast_args={"action": "prev"}, fast_reply=f"Предыдущий трек{self.sir_suffix}")

        # 5. System status, diagnostics, workflows, tabs & directional scroll memory
        if re.fullmatch(r"(проверь\s+компьютер|проверь\s+систему|диагностика(\s+системы)?|check\s+my\s+computer)", lower):
            return RouteDecision(tier="T0_INSTANT", reason="fast_diagnose", fast_tool="diagnose_computer", fast_args={})
        if re.fullmatch(r"(список\s+сценариев|мои\s+сценарии|покажи\s+сценарии|list\s+workflows)", lower):
            return RouteDecision(tier="T0_INSTANT", reason="fast_list_workflows", fast_tool="list_workflows", fast_args={})
        m_del_wf = re.fullmatch(r"(?:удали\s+сценарий|delete\s+workflow)\s+(.+)", lower)
        if m_del_wf:
            return RouteDecision(tier="T0_INSTANT", reason="fast_delete_workflow", fast_tool="delete_workflow", fast_args={"name": m_del_wf.group(1).strip()})
        m_run_wf = re.match(r"^(?:запусти\s+сценарий|выполни\s+сценарий|run\s+workflow)\s+([^\s]+)(?:\s+(?:с|with)\s+(.+))?$", cleaned, re.IGNORECASE)
        if m_run_wf:
            wf_name = m_run_wf.group(1).strip()
            wf_val = (m_run_wf.group(2) or "").strip()
            return RouteDecision(
                tier="T0_INSTANT",
                reason="fast_run_workflow",
                fast_tool="run_workflow",
                fast_args={"name": wf_name, "value": wf_val},
            )
        m_tab = re.fullmatch(r"(?:переключи(?:сь)?\s+на\s+|открой\s+|switch\s+to\s+)?(?:вкладку|вкладка|tab)\s+([1-9])", lower)
        if m_tab:
            num = m_tab.group(1)
            return RouteDecision(tier="T0_INSTANT", reason="fast_browser_tab_n", fast_tool="press_hotkey", fast_args={"keys": f"ctrl+{num}"}, fast_reply=f"Вкладка {num}{self.sir_suffix}")
        if re.fullmatch(r"(покажи\s+)?(статус|состояние|загрузку?)\s+(системы|пк|компьютера)", lower):
            return RouteDecision(tier="T0_INSTANT", reason="fast_status", fast_tool="system_status", fast_args={})
        if re.fullmatch(r"(прокрути|листай|скролль?|scroll)\s+(вниз|down)\s+(чуть[- ]?чуть|немного|a\s+bit|a\s+little)", lower):
            self._last_scroll_dir = -1
            self._last_scroll_ts = time.monotonic()
            return RouteDecision(tier="T0_INSTANT", reason="fast_scroll_dn_small", fast_tool="mouse_action", fast_args={"action": "scroll", "scroll_amount": -2}, fast_reply=f"Чуть ниже{self.sir_suffix}")
        if re.fullmatch(r"(прокрути|листай|скролль?|scroll)\s+(вверх|up)\s+(чуть[- ]?чуть|немного|a\s+bit|a\s+little)", lower):
            self._last_scroll_dir = 1
            self._last_scroll_ts = time.monotonic()
            return RouteDecision(tier="T0_INSTANT", reason="fast_scroll_up_small", fast_tool="mouse_action", fast_args={"action": "scroll", "scroll_amount": 2}, fast_reply=f"Чуть выше{self.sir_suffix}")
        if re.fullmatch(r"(прокрути|листай|скролль?|scroll)\s+(вниз|down)", lower):
            self._last_scroll_dir = -1
            self._last_scroll_ts = time.monotonic()
            return RouteDecision(tier="T0_INSTANT", reason="fast_scroll_dn", fast_tool="mouse_action", fast_args={"action": "scroll", "scroll_amount": -5}, fast_reply=f"Прокрутил вниз{self.sir_suffix}")
        if re.fullmatch(r"(прокрути|листай|скролль?|scroll)\s+(вверх|up)", lower):
            self._last_scroll_dir = 1
            self._last_scroll_ts = time.monotonic()
            return RouteDecision(tier="T0_INSTANT", reason="fast_scroll_up", fast_tool="mouse_action", fast_args={"action": "scroll", "scroll_amount": 5}, fast_reply=f"Прокрутил вверх{self.sir_suffix}")
        if (
            self._last_scroll_dir != 0
            and (time.monotonic() - self._last_scroll_ts) <= 15.0
            and re.fullmatch(r"(ещё|еще)\s+(чуть[- ]?чуть|немного)|(прокрути|листай)\s+(ещё|еще)|a\s+(little|bit)\s+more", lower)
        ):
            self._last_scroll_ts = time.monotonic()
            amt = 2 * self._last_scroll_dir
            return RouteDecision(tier="T0_INSTANT", reason="fast_scroll_more", fast_tool="mouse_action", fast_args={"action": "scroll", "scroll_amount": amt}, fast_reply=f"Готово{self.sir_suffix}")

        # 5.5 Direct text typing & key press (skip LLM completely!)
        m_type = re.match(r"^(?:напечатай|введи|вбей)\s+(?:текст\s+)?(.+)$", cleaned, flags=re.IGNORECASE)
        if m_type and not re.match(r"^(?:в|на)\s+", m_type.group(1).strip(), flags=re.IGNORECASE):
            payload = m_type.group(1).strip().strip("«»\"'")
            press_enter = False
            if re.search(r"\s+(?:и\s+нажми\s+энтер|и\s+отправь|и\s+enter)[.!?]*$", payload, flags=re.IGNORECASE):
                payload = re.sub(r"\s+(?:и\s+нажми\s+энтер|и\s+отправь|и\s+enter)[.!?]*$", "", payload, flags=re.IGNORECASE).strip()
                press_enter = True
            if payload:
                return RouteDecision(
                    tier="T0_INSTANT",
                    reason="fast_type_text",
                    fast_tool="type_text",
                    fast_args={"text": payload, "press_enter": press_enter},
                    fast_reply=f"Готово{self.sir_suffix}",
                )

        m_press = re.fullmatch(r"(?:нажми|жми|кликни)\s+(?:клавишу\s+|кнопку\s+)?(.+)", lower)
        if m_press:
            key_name = m_press.group(1).strip()
            if key_name in _KEY_MAP:
                return RouteDecision(
                    tier="T0_INSTANT",
                    reason="fast_key_named",
                    fast_tool="press_hotkey",
                    fast_args={"keys": _KEY_MAP[key_name]},
                    fast_reply=f"Да{self.sir_suffix}",
                )

        # 6. Multi-step browser search ("зайди в браузер и пропиши/найди <конкретный запрос>")
        m_br_search = re.match(
            r"^(?:зайди|открой|запусти|перейди)\s+(?:в\s+|на\s+)?(?:браузер|хром|интернет|гугл|google|яндекс|yandex)\s*"
            r"(?:и|,)\s*(?:там\s+)?(?:пропиши|впиши|введи|вбей|напечатай|напиши|найди|поищи|загугли)\s+(?:там\s+)?(.+)$",
            lower,
        )
        if m_br_search:
            q = re.sub(r"^(?:в\s+поиске?\s+|запрос\s+)", "", m_br_search.group(1).strip()).strip("«»\"' ")
            if q and not _VAGUE_QUERY_RE.match(q) and not _MULTI_STEP_RE.search(q):
                eng = "yandex" if ("яндекс" in lower or "yandex" in lower) else "google"
                return RouteDecision(
                    tier="T0_INSTANT",
                    reason="fast_browser_open_and_search",
                    fast_tool="browser_search",
                    fast_args={"query": q, "engine": eng},
                    fast_reply=f"Ищу «{q}» в браузере{self.sir_suffix}",
                )
            # Vague or complex follow-up -> send to full agentic T2_SMART so he asks or runs all steps!
            return RouteDecision(tier="T2_SMART", reason="multi_step_or_vague_browser")

        # Never hijack multi-step commands with single-step T0_INSTANT app/site launchers!
        if _MULTI_STEP_RE.search(lower):
            return RouteDecision(tier="T2_SMART", reason="multi_step_task")

        # 6B. Focus window / save note / search / open site or app
        m_win = re.match(r"^(?:переключи(?:сь)?\s+на\s+окно|открой\s+окно|активируй\s+окно)\s+(.+)$", lower)
        if m_win:
            return RouteDecision(tier="T0_INSTANT", reason="fast_focus_win", fast_tool="focus_window", fast_args={"title": m_win.group(1).strip()})

        m_note = re.match(r"^(?:запомни|запиши)\s+заметку[:\s]+(.+)$", lower)
        if m_note:
            body = m_note.group(1).strip()
            return RouteDecision(tier="T0_INSTANT", reason="fast_note", fast_tool="remember_note", fast_args={"title": " ".join(body.split()[:4]), "content": body}, fast_reply=f"Заметка сохранена{self.sir_suffix}")

        m_yt = re.match(r"^(?:найди|поищи|включи)\s+(?:на|в)\s+(?:ютубе?|ютьюбе?|youtube)\s+(.+)$", lower)
        if m_yt:
            q = m_yt.group(1).strip()
            return RouteDecision(tier="T0_INSTANT", reason="fast_yt", fast_tool="browser_search", fast_args={"query": q, "engine": "youtube"}, fast_reply=f"Ищу на YouTube: {q}{self.sir_suffix}")

        m_gg = re.match(r"^(?:загугли|погугли|найди\s+в\s+(?:гугле|интернете|google))\s+(.+)$", lower)
        if m_gg:
            q = m_gg.group(1).strip()
            return RouteDecision(tier="T0_INSTANT", reason="fast_google", fast_tool="browser_search", fast_args={"query": q, "engine": "google"}, fast_reply=f"Ищу в Google: {q}{self.sir_suffix}")

        m_open = re.match(r"^(?:открой|запусти|включи|зайди\s+(?:на|в)|перейди\s+на|открыть|запустить)\s+(.+)$", lower)
        if m_open:
            raw_target = m_open.group(1).strip()
            target = _clean_app_query(raw_target)
            if target in {"рабочий стол", "загрузки", "документы", "изображения", "картинки", "видео", "музыка", "домашняя"}:
                return RouteDecision(tier="T0_INSTANT", reason="fast_folder", fast_tool="open_path", fast_args={"path": target}, fast_reply=f"Открываю папку «{target}»{self.sir_suffix}")
            resolved_app = _resolve_alias(target)
            if resolved_app is not None and len(target.split()) <= 3:
                return RouteDecision(tier="T0_INSTANT", reason="fast_app", fast_tool="open_application", fast_args={"app_name": resolved_app[0]}, fast_reply=f"Запускаю {resolved_app[0]}{self.sir_suffix}")
            if target in SITE_SHORTCUTS or ("." in target and " " not in target and not target.endswith((".py", ".sh", ".txt", ".pdf"))):
                return RouteDecision(tier="T0_INSTANT", reason="fast_site", fast_tool="browser_open_url", fast_args={"url": target}, fast_reply=f"Открываю {target}{self.sir_suffix}")
            if len(target.split()) <= 2 and " и " not in target and "," not in target:
                return RouteDecision(tier="T0_INSTANT", reason="fast_app", fast_tool="open_application", fast_args={"app_name": target}, fast_reply=f"Запускаю {target}{self.sir_suffix}")

        # Standalone app/site launch (e.g. user says/types just "телеграмм", "браузер", "ютуб", "дискорд")
        if len(lower.split()) <= 2:
            standalone = _clean_app_query(lower)
            resolved_standalone = _resolve_alias(standalone)
            if resolved_standalone is not None:
                return RouteDecision(
                    tier="T0_INSTANT",
                    reason="fast_app_standalone",
                    fast_tool="open_application",
                    fast_args={"app_name": resolved_standalone[0]},
                    fast_reply=f"Запускаю {resolved_standalone[0]}{self.sir_suffix}",
                )
            if standalone in SITE_SHORTCUTS:
                return RouteDecision(
                    tier="T0_INSTANT",
                    reason="fast_site_standalone",
                    fast_tool="browser_open_url",
                    fast_args={"url": standalone},
                    fast_reply=f"Открываю {standalone}{self.sir_suffix}",
                )

        if lower in _KEY_MAP:
            return RouteDecision(tier="T0_INSTANT", reason="fast_key", fast_tool="press_hotkey", fast_args={"keys": _KEY_MAP[lower]}, fast_reply=f"Выполнено{self.sir_suffix}")

        # Tier 2 / Tier 1
        if _VISION_PATTERNS.search(cleaned):
            return RouteDecision(tier="T2_SMART", reason="vision_screen_agent")
        if _COMPLEX_PATTERNS.search(cleaned) or len(cleaned) >= 160:
            return RouteDecision(tier="T2_SMART", reason="complex_reasoning")
        return RouteDecision(tier="T1_FAST", reason="fast_llm_general")
