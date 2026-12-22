"""Playwright browser automation for Omarchy Linux (connects to Chromium/Brave CDP or system browser)."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
import urllib.parse
from typing import Any

from jarvis.core.uinput_ctl import input_ctl
from tools.base import ToolContext, ToolResult, tool

log = logging.getLogger("jarvis.tools.browser")

_BROWSER_CLASSES = (
    "chromium",
    "google-chrome",
    "chrome",
    "brave-browser",
    "brave",
    "firefox",
    "librewolf",
    "zen",
    "vivaldi",
    "opera",
    "microsoft-edge",
)

SITE_SHORTCUTS: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "ютуб": "https://www.youtube.com",
    "ютьюб": "https://www.youtube.com",
    "google": "https://www.google.com",
    "гугл": "https://www.google.com",
    "яндекс": "https://ya.ru",
    "yandex": "https://ya.ru",
    "github": "https://github.com",
    "гитхаб": "https://github.com",
    "wikipedia": "https://ru.wikipedia.org",
    "википедия": "https://ru.wikipedia.org",
    "chatgpt": "https://chatgpt.com",
    "gmail": "https://mail.google.com",
    "почта": "https://mail.google.com",
    "вк": "https://vk.com",
    "vk": "https://vk.com",
    "twitch": "https://www.twitch.tv",
    "твич": "https://www.twitch.tv",
    "archwiki": "https://wiki.archlinux.org",
    "omarchy": "https://omarchy.org",
}


class BrowserManager:
    def __init__(self) -> None:
        self._pw: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._is_cdp: bool = False

    @staticmethod
    def _detect_linux_browser(configured: str) -> str | None:
        if configured and shutil.which(configured):
            return configured
        for binary in ("chromium", "brave", "google-chrome-stable", "google-chrome"):
            found = shutil.which(binary)
            if found:
                return found
        return None

    async def ensure_page(self, ctx: ToolContext) -> Any:
        from playwright.async_api import async_playwright

        if self._page is not None and not self._page.is_closed():
            return self._page
        if self._pw is None:
            self._pw = await async_playwright().start()

        cfg = ctx.settings.browser
        if self._context is None:
            if cfg.cdp_url:
                try:
                    self._browser = await self._pw.chromium.connect_over_cdp(cfg.cdp_url, timeout=1500)
                    self._is_cdp = True
                    self._context = (
                        self._browser.contexts[0]
                        if self._browser.contexts
                        else await self._browser.new_context()
                    )
                    log.info("Attached to active Omarchy browser via CDP (%s)", cfg.cdp_url)
                except Exception:
                    self._is_cdp = False

            if self._context is None:
                profile_dir = ctx.settings.resolve_path("data/browser_profile")
                profile_dir.mkdir(parents=True, exist_ok=True)
                exe = self._detect_linux_browser(cfg.executable_path)
                launch_kwargs: dict[str, Any] = {
                    "user_data_dir": str(profile_dir),
                    "headless": cfg.headless,
                    "viewport": None,
                    "args": ["--disable-blink-features=AutomationControlled"],
                }
                if exe:
                    launch_kwargs["executable_path"] = exe
                self._context = await self._pw.chromium.launch_persistent_context(**launch_kwargs)
                log.info("Launched persistent Chromium profile (%s)", exe or "playwright")

        pages = self._context.pages
        self._page = pages[-1] if pages else await self._context.new_page()
        self._page.set_default_timeout(cfg.default_timeout_ms)
        return self._page

    def _find_reusable_page(self, target_url: str) -> Any | None:
        """Prefer an already-open tab on the same host, or a blank/newtab tab, to avoid tab clutter."""
        if self._context is None:
            return None
        pages = [p for p in self._context.pages if not p.is_closed()]
        if not pages:
            return None
        target_host = urllib.parse.urlparse(target_url).netloc.lower().removeprefix("www.")
        if target_host:
            for p in pages:
                p_host = urllib.parse.urlparse(p.url or "").netloc.lower().removeprefix("www.")
                if p_host == target_host:
                    return p
        for p in pages:
            u = (p.url or "").lower()
            if not u or u in ("about:blank", "chrome://newtab/", "brave://newtab/") or u.startswith("chrome://new-tab"):
                return p
        return None

    async def try_attach_cdp(self, ctx: ToolContext) -> bool:
        """Quickly check if user's browser exposes CDP without spawning a separate Chromium profile."""
        if self._is_cdp and self._context is not None:
            return True
        cfg = ctx.settings.browser
        if not cfg.cdp_url:
            return False
        try:
            from playwright.async_api import async_playwright

            if self._pw is None:
                self._pw = await async_playwright().start()
            self._browser = await self._pw.chromium.connect_over_cdp(cfg.cdp_url, timeout=600)
            self._is_cdp = True
            self._context = (
                self._browser.contexts[0]
                if self._browser.contexts
                else await self._browser.new_context()
            )
            pages = self._context.pages
            self._page = pages[-1] if pages else None
            log.info("Attached to active Omarchy browser via CDP (%s)", cfg.cdp_url)
            return True
        except Exception:
            self._is_cdp = False
            return False

    async def close(self) -> None:
        try:
            if self._context and not self._is_cdp:
                await self._context.close()
            if self._browser and self._is_cdp:
                await self._browser.close()
            if self._pw:
                await self._pw.stop()
        except Exception:
            pass
        finally:
            self._page = self._context = self._browser = self._pw = None


_browser = BrowserManager()


def _normalize_url(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.lower() in SITE_SHORTCUTS:
        return SITE_SHORTCUTS[cleaned.lower()]
    if cleaned.startswith(("http://", "https://")):
        return cleaned
    if "." in cleaned and " " not in cleaned:
        return "https://" + cleaned
    return f"https://www.google.com/search?q={urllib.parse.quote_plus(cleaned)}"


def _find_open_browser_window() -> dict[str, Any] | None:
    """Return an already-open Hyprland browser window client dict, or None."""
    if not shutil.which("hyprctl"):
        return None
    try:
        proc = subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True, timeout=2.0)
        if proc.returncode != 0:
            return None
        clients = json.loads(proc.stdout or "[]")
        # Prefer focused browser window first, then most recently used
        focused = [c for c in clients if c.get("focusHistoryID", 99) == 0]
        ordered = focused + [c for c in clients if c not in focused]
        for c in ordered:
            cls = str(c.get("class") or "").lower()
            if any(b in cls for b in _BROWSER_CLASSES):
                return c
    except Exception:
        pass
    return None


def _focus_hyprland_client(client: dict[str, Any]) -> bool:
    addr = client.get("address")
    if not addr or not shutil.which("hyprctl"):
        return False
    ws_id = client.get("workspace", {}).get("id")
    if ws_id is not None:
        r_ws = subprocess.run(
            ["hyprctl", "dispatch", "workspace", str(int(ws_id))],
            capture_output=True,
            check=False,
        )
        if r_ws.returncode != 0:
            subprocess.run(
                ["hyprctl", "dispatch", f"hl.dsp.focus({{ workspace = {int(ws_id)} }})"],
                capture_output=True,
                check=False,
            )
    r = subprocess.run(["hyprctl", "dispatch", "focuswindow", f"address:{addr}"], capture_output=True, check=False)
    if r.returncode != 0:
        r = subprocess.run(
            ["hyprctl", "dispatch", f'hl.dsp.focus({{ window = "address:{addr}" }})'],
            capture_output=True,
            check=False,
        )
    return r.returncode == 0


def _navigate_in_open_browser(url: str, *, new_tab: bool = False) -> bool:
    """Reuse an already-open browser window via focus + Ctrl+L (or Ctrl+T only if requested). Zero extra windows."""
    client = _find_open_browser_window()
    if client is None:
        return False
    if not _focus_hyprland_client(client):
        return False
    time.sleep(0.08)
    try:
        if new_tab:
            input_ctl.press_keys(["ctrl", "t"])
            time.sleep(0.08)
        else:
            input_ctl.press_keys(["ctrl", "l"])
            time.sleep(0.05)
        ok, _ = input_ctl.paste_text(url, press_enter=True, clear_first=False)
        return ok
    except Exception as exc:
        log.debug("Direct open-browser navigation failed: %s", exc)
        return False


def _open_url_in_system_browser(url: str, *, new_tab: bool = False) -> bool:
    """Reuse existing browser window first; only call xdg-open if no browser is running at all."""
    if _navigate_in_open_browser(url, new_tab=new_tab):
        return True
    cmd = f"xdg-open '{url}'"
    if shutil.which("hyprctl") and os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        rc = subprocess.run(["hyprctl", "dispatch", "exec", cmd], capture_output=True, timeout=3.0).returncode
        if rc == 0:
            return True
    if shutil.which("xdg-open"):
        subprocess.Popen(
            ["xdg-open", url],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    return False


@tool(
    name="browser_open_url",
    description="Открыть сайт или URL прямо в уже открытом браузере (переиспользуя текущую или совпадающую вкладку, без лишних окон).",
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "URL или название сайта"},
            "new_tab": {"type": "boolean", "description": "Открыть в новой вкладке (только если пользователь явно попросил)"},
        },
        "required": ["url"],
    },
    category="browser",
)
async def browser_open_url(ctx: ToolContext, url: str, new_tab: bool = False) -> ToolResult:
    target = _normalize_url(url)

    # 1. If attached to user's browser via CDP (or can attach fast), reuse matching/blank tab
    if _browser._page is not None or await _browser.try_attach_cdp(ctx):
        existing = _browser._find_reusable_page(target) if not new_tab else None
        if existing is not None:
            page = existing
            _browser._page = page
        elif new_tab and _browser._context is not None:
            page = await _browser._context.new_page()
            _browser._page = page
        else:
            page = await _browser.ensure_page(ctx)
        await page.goto(target, wait_until="domcontentloaded")
        await page.bring_to_front()
        return ToolResult(ok=True, message=f"Открыто: {await page.title() or target}")

    # 2. No CDP: drive already-open Hyprland browser window directly via Ctrl+L (only launch xdg-open if none exists)
    if _open_url_in_system_browser(target, new_tab=new_tab):
        return ToolResult(ok=True, message=f"Открываю {url}.", spoken_hint=f"Открываю {url}.")

    # 3. Last resort: launch Playwright browser
    page = await _browser.ensure_page(ctx)
    await page.goto(target, wait_until="domcontentloaded")
    await page.bring_to_front()
    return ToolResult(ok=True, message=f"Открыто: {await page.title() or target}")


@tool(
    name="browser_search",
    description="Поиск в уже открытом браузере (Google, YouTube, Яндекс, Википедия или GitHub) без открытия лишних окон/вкладок.",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "engine": {"type": "string", "enum": ["google", "youtube", "yandex", "wikipedia", "github"]},
        },
        "required": ["query"],
    },
    category="browser",
)
async def browser_search(ctx: ToolContext, query: str, engine: str = "google") -> ToolResult:
    q = urllib.parse.quote_plus(query.strip())
    templates = {
        "google": f"https://www.google.com/search?q={q}",
        "youtube": f"https://www.youtube.com/results?search_query={q}",
        "yandex": f"https://ya.ru/search/?text={q}",
        "wikipedia": f"https://ru.wikipedia.org/w/index.php?search={q}",
        "github": f"https://github.com/search?q={q}",
    }
    target = templates.get(engine.lower(), templates["google"])

    if _browser._page is not None or await _browser.try_attach_cdp(ctx):
        page = _browser._find_reusable_page(target) or await _browser.ensure_page(ctx)
        _browser._page = page
        await page.goto(target, wait_until="domcontentloaded")
        await page.bring_to_front()
        return ToolResult(ok=True, message=f"Выполнен поиск «{query}» в {engine}.")

    if _open_url_in_system_browser(target, new_tab=False):
        return ToolResult(ok=True, message=f"Ищу «{query}» в {engine}.", spoken_hint=f"Ищу {query}.")

    page = await _browser.ensure_page(ctx)
    await page.goto(target, wait_until="domcontentloaded")
    await page.bring_to_front()
    return ToolResult(ok=True, message=f"Выполнен поиск «{query}» в {engine}.")


@tool(
    name="browser_click",
    description="Кликнуть по ссылке или кнопке на веб-странице по тексту или CSS-селектору (работает и в уже открытом браузере через Vision).",
    parameters={
        "type": "object",
        "properties": {"target": {"type": "string"}},
        "required": ["target"],
    },
    category="browser",
)
async def browser_click(ctx: ToolContext, target: str) -> ToolResult:
    # If no Playwright/CDP session is open, operate directly on the user's already-open browser via Vision!
    if _browser._page is None and not await _browser.try_attach_cdp(ctx):
        client = _find_open_browser_window()
        if client is not None and _focus_hyprland_client(client):
            time.sleep(0.10)
            from tools.screen_agent import click_on_screen_visual

            return await click_on_screen_visual(ctx, target_description=f"кнопка или ссылка «{target}» в браузере")

    page = await _browser.ensure_page(ctx)
    await page.bring_to_front()
    for strat in (
        lambda: page.get_by_role("link", name=target).first,
        lambda: page.get_by_role("button", name=target).first,
        lambda: page.get_by_text(target, exact=False).first,
        lambda: page.locator(target).first,
    ):
        try:
            loc = strat()
            if await loc.count() > 0:
                await loc.click(timeout=5000)
                return ToolResult(ok=True, message=f"Нажат элемент «{target}».")
        except Exception:
            continue
    return ToolResult(ok=False, message=f"Элемент «{target}» не найден.")


@tool(
    name="browser_fill",
    description="Заполнить текстовое поле (или адресную строку / поиск) в браузере и опционально нажать Enter.",
    parameters={
        "type": "object",
        "properties": {
            "field": {"type": "string"},
            "text": {"type": "string"},
            "submit": {"type": "boolean"},
        },
        "required": ["field", "text"],
    },
    category="browser",
)
async def browser_fill(ctx: ToolContext, field: str, text: str, submit: bool = False) -> ToolResult:
    # If no Playwright/CDP session is active, fill directly in the user's real open browser window!
    if _browser._page is None and not await _browser.try_attach_cdp(ctx):
        client = _find_open_browser_window()
        if client is not None and _focus_hyprland_client(client):
            time.sleep(0.10)
            low_f = field.lower()
            if any(k in low_f for k in ("адрес", "url", "address", "строк")):
                input_ctl.press_keys(["ctrl", "l"])
                time.sleep(0.06)
                ok, msg = input_ctl.paste_text(text, press_enter=submit, clear_first=False)
                return ToolResult(ok=ok, message=msg)
            from tools.screen_agent import click_and_type

            return await click_and_type(
                ctx,
                target_description=f"поле ввода «{field}» в окне браузера",
                text=text,
                press_enter=submit,
                clear_first=True,
            )

    page = await _browser.ensure_page(ctx)
    for strat in (
        lambda: page.get_by_placeholder(field).first,
        lambda: page.get_by_label(field).first,
        lambda: page.get_by_role("textbox", name=field).first,
        lambda: page.locator(field).first,
    ):
        try:
            loc = strat()
            if await loc.count() > 0:
                await loc.fill(text, timeout=5000)
                if submit:
                    await loc.press("Enter")
                return ToolResult(ok=True, message=f"Поле «{field}» заполнено.")
        except Exception:
            continue
    return ToolResult(ok=False, message=f"Поле «{field}» не найдено.")


@tool(
    name="browser_tabs",
    description="Управление вкладками браузера: list, new, switch, close, back, forward, reload.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["list", "new", "switch", "close", "back", "forward", "reload"]},
            "index": {"type": "integer"},
        },
        "required": ["action"],
    },
    category="browser",
)
async def browser_tabs(ctx: ToolContext, action: str, index: int | None = None) -> ToolResult:
    page = await _browser.ensure_page(ctx)
    pages = _browser._context.pages
    if action == "list":
        lines = [f"{'*' if p == page else ' '} {i}. {await p.title()} — {p.url}" for i, p in enumerate(pages, 1)]
        return ToolResult(ok=True, message=f"Вкладок: {len(pages)}.", data="\n".join(lines))
    if action == "new":
        _browser._page = await _browser._context.new_page()
        return ToolResult(ok=True, message="Открыта новая вкладка.")
    if action == "switch":
        idx = (index or 1) - 1
        if 0 <= idx < len(pages):
            _browser._page = pages[idx]
            await _browser._page.bring_to_front()
            return ToolResult(ok=True, message=f"Переключено на вкладку {index}.")
        return ToolResult(ok=False, message=f"Вкладка #{index} не найдена.")
    if action == "close":
        target = pages[index - 1] if index and 1 <= index <= len(pages) else page
        await target.close()
        rem = _browser._context.pages
        _browser._page = rem[-1] if rem else None
        return ToolResult(ok=True, message="Вкладка закрыта.")
    if action == "back":
        await page.go_back()
        return ToolResult(ok=True, message="Переход назад.")
    if action == "forward":
        await page.go_forward()
        return ToolResult(ok=True, message="Переход вперёд.")
    if action == "reload":
        await page.reload()
        return ToolResult(ok=True, message="Страница обновлена.")
    return ToolResult(ok=False, message=f"Неизвестное действие: {action}")


@tool(
    name="browser_media",
    description="Управление видео в браузере (YouTube и др.): play_pause, mute, fullscreen, skip_forward, skip_back, play_first_video.",
    parameters={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["play_pause", "mute", "fullscreen", "skip_forward", "skip_back", "play_first_video"],
            }
        },
        "required": ["action"],
    },
    category="browser",
)
async def browser_media(ctx: ToolContext, action: str) -> ToolResult:
    # If no Playwright/CDP tab is attached, control the already-open browser via hotkeys (don't spawn a new Chromium!)
    if _browser._page is None and not await _browser.try_attach_cdp(ctx):
        hotkey_map = {
            "play_pause": ["k"],
            "mute": ["m"],
            "fullscreen": ["f"],
            "skip_forward": ["l"],
            "skip_back": ["j"],
        }
        client = _find_open_browser_window()
        if client is not None and action in hotkey_map and _focus_hyprland_client(client):
            time.sleep(0.06)
            input_ctl.press_keys(hotkey_map[action])
            return ToolResult(ok=True, message="Выполнено.")

    page = await _browser.ensure_page(ctx)
    await page.bring_to_front()
    if action == "play_first_video":
        loc = page.locator("ytd-video-renderer a#video-title, a#video-title-link").first
        if await loc.count() > 0:
            title = (await loc.inner_text()).strip()
            await loc.click()
            return ToolResult(ok=True, message=f"Включаю видео: {title}")
        return ToolResult(ok=False, message="Видео не найдено.")
    if action == "fullscreen":
        await page.keyboard.press("f")
        return ToolResult(ok=True, message="Полноэкранный режим переключён.")
    js_map = {
        "play_pause": "const v = document.querySelector('video,audio'); if(v){v.paused?v.play():v.pause(); return v.paused?'paused':'playing';} return 'none';",
        "mute": "const v = document.querySelector('video,audio'); if(v){v.muted=!v.muted; return v.muted?'muted':'unmuted';} return 'none';",
        "skip_forward": "const v = document.querySelector('video,audio'); if(v){v.currentTime+=10; return 'ok';} return 'none';",
        "skip_back": "const v = document.querySelector('video,audio'); if(v){v.currentTime=Math.max(0,v.currentTime-10); return 'ok';} return 'none';",
    }
    res = await page.evaluate(f"() => {{ {js_map[action]} }}")
    return ToolResult(ok=True, message=f"Медиа: {res}.")


@tool(
    name="browser_read_page",
    description="Прочитать текст текущей открытой вкладки браузера.",
    parameters={
        "type": "object",
        "properties": {"max_chars": {"type": "integer"}},
        "required": [],
    },
    category="browser",
)
async def browser_read_page(ctx: ToolContext, max_chars: int = 2500) -> ToolResult:
    page = await _browser.ensure_page(ctx)
    text = await page.evaluate("() => document.body ? document.body.innerText : ''")
    return ToolResult(ok=True, message=f"Страница: {await page.title()}", data=" ".join(text.split())[:max_chars])
