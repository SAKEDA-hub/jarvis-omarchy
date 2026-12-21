"""Two-way full-palette theme sync between J.A.R.V.I.S. HUD, Stark Home, and entire PhoneBox app."""

from __future__ import annotations

import colorsys
import json
import re
import urllib.request
from pathlib import Path
from typing import Any

PHONEBOX_CONFIG = Path.home() / ".config" / "PhoneBox" / "config.json"
PHONEBOX_SETTINGS_URL = "http://127.0.0.1:8765/api/settings"

ALLOWED_ENVS = ("hex", "scan", "radar", "dots", "clean")
ALLOWED_PHONEBOX_THEMES = ("terminal", "depth", "neumorphism", "umber", "slate", "default")
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

PRESETS: dict[str, dict[str, str]] = {
    "mark7":      {"name": "Mark VII",   "pb_theme": "terminal",    "accent": "#29d3ff", "env": "hex"},
    "hulkbuster": {"name": "Hulkbuster", "pb_theme": "terminal",    "accent": "#ffb547", "env": "scan"},
    "violet":     {"name": "Arc Violet", "pb_theme": "depth",       "accent": "#b47aff", "env": "dots"},
    "stealth":    {"name": "Stealth",    "pb_theme": "slate",       "accent": "#34d399", "env": "radar"},
    "crimson":    {"name": "Crimson",    "pb_theme": "neumorphism", "accent": "#ff4d5e", "env": "radar"},
}


def _hex_to_rgb_tuple(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgb_to_hex(r: float, g: float, b: float) -> str:
    return "#{:02x}{:02x}{:02x}".format(
        max(0, min(255, int(round(r * 255)))),
        max(0, min(255, int(round(g * 255)))),
        max(0, min(255, int(round(b * 255)))),
    )


def derive_palette(accent: str) -> dict[str, str]:
    """Derive cohesive bg / cardBg / ice / muted colors from ANY hex accent so every line matches."""
    r, g, b = _hex_to_rgb_tuple(accent)
    h, s, _v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    bg = _rgb_to_hex(*colorsys.hsv_to_rgb(h, min(0.82, max(0.35, s * 0.9)), 0.06))
    card_bg = _rgb_to_hex(*colorsys.hsv_to_rgb(h, min(0.75, max(0.28, s * 0.8)), 0.09))
    ice = _rgb_to_hex(*colorsys.hsv_to_rgb(h, min(0.18, s * 0.25), 0.99))
    muted = _rgb_to_hex(*colorsys.hsv_to_rgb(h, min(0.42, s * 0.52), 0.72))
    return {"bg": bg, "card_bg": card_bg, "ice": ice, "muted": muted}


DEFAULT_THEME: dict[str, str] = {
    "preset": "mark7",
    "pb_theme": "terminal",
    "accent": "#29d3ff",
    "env": "hex",
    **derive_palette("#29d3ff"),
}


def hex_to_rgb(hex_color: str) -> str:
    r, g, b = _hex_to_rgb_tuple(hex_color)
    return f"{r}, {g}, {b}"


def render_home_html(theme: dict[str, str]) -> str:
    accent = theme["accent"]
    pal = derive_palette(accent)
    rgb = hex_to_rgb(accent)
    bg = pal["bg"]
    card_bg = pal["card_bg"]
    ice = pal["ice"]
    muted = pal["muted"]
    bg_rgb = hex_to_rgb(bg)
    env = theme.get("env", "hex")

    env_css = {
        "hex": f"""opacity:.24;background-image:
          linear-gradient(30deg, rgba({rgb},.28) 12%, transparent 12.5%, transparent 87%, rgba({rgb},.28) 87.5%),
          linear-gradient(150deg, rgba({rgb},.28) 12%, transparent 12.5%, transparent 87%, rgba({rgb},.28) 87.5%),
          linear-gradient(30deg, rgba({rgb},.28) 12%, transparent 12.5%, transparent 87%, rgba({rgb},.28) 87.5%),
          linear-gradient(150deg, rgba({rgb},.28) 12%, transparent 12.5%, transparent 87%, rgba({rgb},.28) 87.5%);
          background-size:40px 70px;background-position:0 0,0 0,20px 35px,20px 35px;""",
        "scan": f"""opacity:1;background:repeating-linear-gradient(0deg, rgba({rgb},.065) 0 1px, transparent 1px 4px);""",
        "dots": f"""opacity:.40;background-image:radial-gradient(rgba({rgb},.55) 1.2px, transparent 1.2px);background-size:20px 20px;""",
        "radar": f"""opacity:.36;background:repeating-radial-gradient(circle at 50% 50%, transparent 0 46px, rgba({rgb},.28) 47px 48px);""",
        "clean": "opacity:0;",
    }.get(env, "opacity:0;")

    return f"""<style>
  :root {{
    --bg: {bg}; --card: {card_bg}; --ice: {ice}; --accent: {accent}; --rgb: {rgb};
    --faint: rgba({rgb},.16); --line: rgba({rgb},.42); --muted: {muted};
    --mono: "JetBrains Mono", ui-monospace, monospace;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 100%; height: 100%; overflow: hidden; color: var(--ice); font-family: var(--mono);
    background: radial-gradient(ellipse at 50% 45%, rgba({rgb},.20), transparent 62%), var(--bg);
  }}
  body::before {{ content: ""; position: fixed; inset: 0; pointer-events: none; {env_css} }}
  .grid {{
    position: relative; z-index: 1;
    display: grid; grid-template-columns: 1fr 1.22fr 1fr; gap: 2.2vh;
    width: 100%; height: 100%; padding: 2vh 2.2vw;
  }}
  .col {{ display: flex; flex-direction: column; gap: 2vh; min-height: 0; }}
  .p {{
    position: relative; padding: 1.6vh 1.6vw; min-width: 0; min-height: 0;
    background: linear-gradient(180deg, rgba({rgb},.11), rgba({bg_rgb},.62));
    border: 1px solid rgba({rgb},.30);
    clip-path: polygon(0 0, calc(100% - 12px) 0, 100% 12px, 100% 100%, 12px 100%, 0 calc(100% - 12px));
  }}
  .p::before, .p::after {{
    content: ""; position: absolute; width: 12px; height: 12px; border: 2px solid var(--accent);
    filter: drop-shadow(0 0 5px var(--accent)); pointer-events: none;
  }}
  .p::before {{ top: 0; left: 0; border-right: 0; border-bottom: 0; }}
  .p::after {{ bottom: 0; right: 0; border-left: 0; border-top: 0; }}
  .lbl {{ font-size: 2.1vh; letter-spacing: .2em; color: var(--muted); text-transform: uppercase; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .lbl b {{ color: var(--accent); font-weight: 700; }}
  .val {{ color: var(--ice); text-shadow: 0 0 11px rgba({rgb},.65); }}
  .glow {{ filter: drop-shadow(0 0 6px rgba({rgb},.70)); }}
  .metric {{ display: flex; align-items: center; gap: 1.5vw; flex: 1; }}
  .metric svg {{ height: 100%; max-height: 20vh; width: auto; flex-shrink: 0; }}
  .info {{ flex: 1; min-width: 0; }}
  .big {{ font-size: 6.2vh; font-weight: 700; line-height: 1.05; margin: .4vh 0; }}
  .sub {{ font-size: 2.1vh; color: var(--muted); letter-spacing: .1em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .bar {{ height: 3px; background: var(--faint); margin-top: 1vh; position: relative; }}
  .bar span {{ position: absolute; inset: 0 auto 0 0; background: var(--accent); box-shadow: 0 0 7px var(--accent); }}
  .bar.high span {{ background: var(--ice); box-shadow: 0 0 10px var(--accent); }}
  .reactor {{ display: flex; align-items: center; justify-content: center; }}
  .reactor svg {{ height: 84%; max-width: 92%; width: auto; }}
  @keyframes spin {{ to {{ transform: rotate(360deg); }} }}
  @keyframes spinr {{ to {{ transform: rotate(-360deg); }} }}
  .spin {{ transform-origin: center; animation: spin 26s linear infinite; }}
  .spin-r {{ transform-origin: center; animation: spinr 18s linear infinite; }}
  .spin-f {{ transform-origin: center; animation: spin 10s linear infinite; }}
  .clock {{
    position: absolute; text-align: center; padding: 1.5vh 2vw;
    background: radial-gradient(circle, rgba({bg_rgb},.86) 35%, transparent 78%);
  }}
  .clock .t {{ font-size: 13vh; font-weight: 700; letter-spacing: .04em; line-height: 1; }}
  .clock .d {{ font-size: 2.4vh; letter-spacing: .24em; color: var(--ice); margin-top: 1vh; text-transform: uppercase; }}
  .clock .w {{ font-size: 2.2vh; letter-spacing: .2em; color: var(--accent); margin-top: 1.2vh; text-transform: uppercase; }}
  .media-title {{ font-size: 3.1vh; color: var(--ice); margin-top: 1.2vh; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .media-art {{ font-size: 2.1vh; color: var(--muted); margin-top: .5vh; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .log {{ margin-top: 1.2vh; font-size: 2.25vh; color: var(--muted); line-height: 1.65; overflow: hidden; }}
  .log div {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .log em {{ color: var(--accent); font-style: normal; }}
  .log b {{ color: var(--ice); font-weight: 700; }}
</style>
<div class="grid">
  <div class="col">
    <div class="p metric">
      <svg viewBox="0 0 100 100" class="glow">
        <circle cx="50" cy="50" r="44" fill="none" stroke="rgba({rgb},.18)" stroke-width="6"/>
        <circle id="cRing" cx="50" cy="50" r="44" fill="none" stroke="{accent}" stroke-width="6" stroke-dasharray="276" stroke-dashoffset="276" transform="rotate(-90 50 50)"/>
        <circle cx="50" cy="50" r="34" fill="none" stroke="rgba({rgb},.42)" stroke-width="1" stroke-dasharray="2 4" class="spin-r"/>
        <text id="cTxt" x="50" y="57" text-anchor="middle" fill="{ice}" font-size="22" font-family="monospace" font-weight="700">–</text>
      </svg>
      <div class="info"><div class="lbl"><b>CPU</b> · ПРОЦЕССОР</div><div class="big val" id="cVal">–</div><div class="sub" id="cSub">ожидание данных</div></div>
    </div>
    <div class="p metric">
      <svg viewBox="0 0 100 100" class="glow">
        <circle cx="50" cy="50" r="44" fill="none" stroke="rgba({rgb},.18)" stroke-width="6"/>
        <circle id="rRing" cx="50" cy="50" r="44" fill="none" stroke="{accent}" stroke-width="6" stroke-dasharray="276" stroke-dashoffset="276" transform="rotate(-90 50 50)"/>
        <circle cx="50" cy="50" r="34" fill="none" stroke="rgba({rgb},.42)" stroke-width="1" stroke-dasharray="2 4" class="spin"/>
        <text id="rTxt" x="50" y="57" text-anchor="middle" fill="{ice}" font-size="22" font-family="monospace" font-weight="700">–</text>
      </svg>
      <div class="info"><div class="lbl"><b>RAM</b> · ПАМЯТЬ</div><div class="big val" id="rVal">–</div><div class="bar"><span id="rBar" style="width:0%"></span></div></div>
    </div>
    <div class="p metric">
      <svg viewBox="0 0 100 100" class="glow">
        <circle cx="50" cy="50" r="44" fill="none" stroke="rgba({rgb},.18)" stroke-width="6"/>
        <circle id="dRing" cx="50" cy="50" r="44" fill="none" stroke="{accent}" stroke-width="6" stroke-dasharray="276" stroke-dashoffset="276" transform="rotate(-90 50 50)"/>
        <text id="dTxt" x="50" y="57" text-anchor="middle" fill="{ice}" font-size="22" font-family="monospace" font-weight="700">–</text>
      </svg>
      <div class="info"><div class="lbl"><b>DISK</b> · СИСТЕМА</div><div class="big val" id="dVal">–</div><div class="bar" id="dBarWrap"><span id="dBar" style="width:0%"></span></div></div>
    </div>
  </div>

  <div class="p reactor">
    <svg viewBox="0 0 200 200" class="glow">
      <g class="spin">
        <circle cx="100" cy="100" r="96" fill="none" stroke="rgba({rgb},.5)" stroke-width="1"/>
        <circle cx="100" cy="100" r="92" fill="none" stroke="{accent}" stroke-width="3" stroke-dasharray="1 5.2"/>
      </g>
      <g class="spin-r">
        <circle cx="100" cy="100" r="84" fill="none" stroke="{accent}" stroke-width="5" stroke-dasharray="38 14" opacity=".75"/>
      </g>
      <circle cx="100" cy="100" r="74" fill="none" stroke="rgba({rgb},.18)" stroke-width="2"/>
      <circle id="secRing" cx="100" cy="100" r="74" fill="none" stroke="{ice}" stroke-width="2" stroke-dasharray="465" stroke-dashoffset="465" transform="rotate(-90 100 100)"/>
      <g class="spin-f">
        <path d="M100 30 A70 70 0 0 1 160 66" fill="none" stroke="{ice}" stroke-width="1" opacity=".78"/>
        <path d="M100 170 A70 70 0 0 1 40 134" fill="none" stroke="{ice}" stroke-width="1" opacity=".78"/>
      </g>
    </svg>
    <div class="clock">
      <div class="t val" id="clk">--:--</div>
      <div class="d" id="dat">---</div>
      <div class="w" id="wth">STARK INDUSTRIES</div>
    </div>
  </div>

  <div class="col">
    <div class="p" style="flex:0 0 auto">
      <div class="lbl"><b>NOW PLAYING</b> · МЕДИА</div>
      <div class="media-title" id="mTitle">Нет воспроизведения</div>
      <div class="media-art" id="mArt">Ожидание сигнала</div>
      <div class="bar"><span id="mBar" style="width:0%"></span></div>
    </div>
    <div class="p" style="flex:1">
      <div class="lbl"><b>SYSTEM LOG</b> · ОПЕРАЦИИ</div>
      <div class="log" id="sysLog"><div>▸ Инициализация телеметрии...</div></div>
    </div>
  </div>
</div>
<script>
  const ACCENT = '{accent}', ICE = '{ice}';
  const DAYS = ['ВОСКРЕСЕНЬЕ','ПОНЕДЕЛЬНИК','ВТОРНИК','СРЕДА','ЧЕТВЕРГ','ПЯТНИЦА','СУББОТА'];
  const MONS = ['ЯНВ','ФЕВ','МАР','АПР','МАЙ','ИЮН','ИЮЛ','АВГ','СЕН','ОКТ','НОЯ','ДЕК'];
  const fmtRate = (b) => (!b || b < 1024) ? Math.round(b || 0) + ' B/s' : (b < 1048576 ? (b / 1024).toFixed(0) + ' KB/s' : (b / 1048576).toFixed(1) + ' MB/s');
  const setRing = (id, pct, high) => {{
    const el = document.getElementById(id);
    const clamped = Math.max(0, Math.min(100, pct || 0));
    el.setAttribute('stroke-dashoffset', String(276 * (1 - clamped / 100)));
    el.setAttribute('stroke', high ? ICE : ACCENT);
  }};
  const tickClock = () => {{
    const d = new Date();
    document.getElementById('clk').textContent = String(d.getHours()).padStart(2,'0') + ':' + String(d.getMinutes()).padStart(2,'0');
    document.getElementById('dat').textContent = DAYS[d.getDay()] + ' · ' + d.getDate() + ' ' + MONS[d.getMonth()];
    document.getElementById('secRing').setAttribute('stroke-dashoffset', String(465 * (1 - d.getSeconds() / 60)));
  }};
  tickClock(); setInterval(tickClock, 1000);
  let lastState = null, lastWork = null;
  const renderLog = () => {{
    const lines = [];
    ((lastWork && (lastWork.sessions || lastWork.items)) || []).slice(0, 3).forEach(s => {{
      const name = s.tool || s.agent || s.provider || 'AI';
      const st = String(s.status || s.state || '').toLowerCase();
      if (st.includes('wait') || st.includes('pend')) lines.push(`<div>▸ ${{name}} · <b>ждёт ответа</b></div>`);
      else if (st.includes('work') || st.includes('run')) lines.push(`<div>▸ ${{name}} · <em>работает</em></div>`);
      else lines.push(`<div>▸ ${{name}} · готов</div>`);
    }});
    if (lastState && lastState.pc) {{
      const pc = lastState.pc;
      lines.push(`<div>▸ Сеть · ↓ ${{fmtRate(pc.netDownBps)}} ↑ ${{fmtRate(pc.netUpBps)}}</div>`);
      if (pc.gpu && pc.gpu.util != null) lines.push(`<div>▸ GPU · ${{Math.round(pc.gpu.util)}}%${{pc.gpu.clock ? ' · ' + pc.gpu.clock + ' MHz' : ''}}</div>`);
      if (pc.uptimeSec != null) lines.push(`<div>▸ Uptime · ${{Math.floor(pc.uptimeSec / 3600)}}ч ${{Math.floor((pc.uptimeSec % 3600) / 60)}}м</div>`);
    }}
    if (lastState && lastState.ping && lastState.ping.ms != null) lines.push(`<div>▸ Ping ${{lastState.ping.host || ''}} · <em>${{Math.round(lastState.ping.ms)}} ms</em></div>`);
    document.getElementById('sysLog').innerHTML = lines.join('') || '<div>▸ Все системы в норме</div>';
  }};
  phonebox.on('state', (s) => {{
    lastState = s;
    const pc = s && s.pc;
    if (pc) {{
      const cpu = pc.cpu != null ? Math.round(pc.cpu) : 0;
      setRing('cRing', cpu, cpu >= 80);
      document.getElementById('cTxt').textContent = cpu;
      document.getElementById('cVal').innerHTML = cpu + '<small style="font-size:2.8vh">%</small>';
      document.getElementById('cSub').textContent = (pc.cpuTemp != null ? pc.cpuTemp + '°C · ' : '') + (pc.gpu && pc.gpu.util != null ? 'GPU ' + Math.round(pc.gpu.util) + '%' : 'i5-13420H');
      if (pc.ramTotalGb) {{
        const rPct = Math.round((pc.ramUsedGb / pc.ramTotalGb) * 100);
        setRing('rRing', rPct, rPct >= 85);
        document.getElementById('rTxt').textContent = rPct;
        document.getElementById('rVal').innerHTML = pc.ramUsedGb.toFixed(1) + '<small style="font-size:2.4vh">/' + pc.ramTotalGb.toFixed(0) + 'ГБ</small>';
        document.getElementById('rBar').style.width = rPct + '%';
      }}
      const d = (pc.disks || [])[0];
      if (d && d.totalGb) {{
        const dPct = Math.round((d.usedGb / d.totalGb) * 100), free = (d.totalGb - d.usedGb).toFixed(1);
        setRing('dRing', dPct, dPct >= 75);
        document.getElementById('dTxt').textContent = dPct;
        document.getElementById('dVal').innerHTML = free + '<small style="font-size:2.4vh">ГБ своб</small>';
        document.getElementById('dBarWrap').className = 'bar' + (dPct >= 75 ? ' high' : '');
        document.getElementById('dBar').style.width = dPct + '%';
      }}
    }}
    const m = s && s.media;
    if (m && m.title) {{
      document.getElementById('mTitle').textContent = m.title;
      document.getElementById('mArt').textContent = (m.artist || '') + (m.playing ? ' · ▶' : ' · ⏸');
      const pct = (m.durationSec > 0 && m.positionSec != null) ? Math.min(100, Math.round((m.positionSec / m.durationSec) * 100)) : (m.playing ? 50 : 0);
      document.getElementById('mBar').style.width = pct + '%';
    }} else {{
      document.getElementById('mTitle').textContent = 'Нет воспроизведения';
      document.getElementById('mArt').textContent = 'Ожидание сигнала';
      document.getElementById('mBar').style.width = '0%';
    }}
    renderLog();
  }});
  phonebox.on('work', (w) => {{ lastWork = w; renderLog(); }});
  phonebox.on('weather', (w) => {{ if (w && w.temp != null) document.getElementById('wth').textContent = `${{Math.round(w.temp)}}°C · ${{w.city || w.condition || 'ОНЛАЙН'}}`; }});
</script>"""


def push_theme_to_phonebox(theme: dict[str, str]) -> bool:
    """Recolor ENTIRE PhoneBox app (global theme, accent, textColor, all shortcuts, Stark Home)."""
    if not PHONEBOX_CONFIG.exists():
        return False
    cfg: dict[str, Any] = json.loads(PHONEBOX_CONFIG.read_text(encoding="utf-8"))
    accent = theme["accent"]
    pal = derive_palette(accent)

    disp = cfg.setdefault("display", {})
    disp["theme"] = theme.get("pb_theme", "terminal")
    disp["accent"] = accent
    disp["fontStyle"] = "mono"
    disp["artTint"] = False
    disp["appearance"] = {
        "preset": "seamless" if disp["theme"] == "terminal" else "default",
        "font": "mono",
        "border": True,
        "textColor": pal["ice"],
    }

    # Recolor ALL shortcut tiles to match the chosen theme color
    for s in cfg.get("shortcuts", []):
        if isinstance(s, dict):
            s["color"] = accent

    new_html = render_home_html({**theme, **pal})
    for page in cfg.get("pages", []):
        if page.get("id") == "home":
            for w in page.get("widgets", []):
                if w.get("id") == "stark-home" and w.get("type") == "html":
                    w.setdefault("options", {})["html"] = new_html

    req = urllib.request.Request(
        PHONEBOX_SETTINGS_URL,
        data=json.dumps(cfg, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="PUT",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return 200 <= resp.status < 300


def read_phonebox_display() -> tuple[str, str] | None:
    """Read (display.theme, display.accent) from PhoneBox config.json."""
    try:
        cfg = json.loads(PHONEBOX_CONFIG.read_text(encoding="utf-8"))
        disp = cfg.get("display", {})
        pb_theme = str(disp.get("theme", "terminal"))
        accent = str(disp.get("accent", "#29d3ff"))
        if HEX_COLOR_RE.match(accent):
            return pb_theme, accent
    except Exception:
        pass
    return None
