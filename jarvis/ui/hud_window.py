"""Minimalist Stark Holographic Desktop HUD for J.A.R.V.I.S. — Unified with PhoneBox & Mesh."""

from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QColor,
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QSystemTrayIcon,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from jarvis.core.theme_manager import (
    DEFAULT_THEME,
    PRESETS,
    build_theme,
    derive_palette,
    hex_to_rgb_tuple,
)
from jarvis.ui.bridge import JarvisDesktopBridge
from jarvis.ui.orb_widget import JarvisOrbWidget
from jarvis.ui.status_pill import TOOL_LABELS_RU, StatusPillWidget, render_live_icon

_MONTHS_RU = (
    "", "ЯНВ", "ФЕВ", "МАР", "АПР", "МАЙ", "ИЮН", "ИЮЛ", "АВГ", "СЕН", "ОКТ", "НОЯ", "ДЕК"
)

_STATE_LABELS_RU = {
    "STANDBY": "ГОТОВ",
    "LISTENING": "СЛУШАЮ",
    "PROCESSING": "ДУМАЮ…",
    "SPEAKING": "ОТВЕЧАЮ",
    "CONFIRM": "ДОСТУП",
    "MUTED": "МИК ВЫКЛ",
}


def _build_stylesheet(accent_hex: str, r: int, g: int, b: int, pal: dict[str, str]) -> str:
    card_r, card_g, card_b = hex_to_rgb_tuple(pal["card_bg"])
    bg_r, bg_g, bg_b = hex_to_rgb_tuple(pal["bg"])
    ice_hex = pal["ice"]
    muted_hex = pal["muted"]
    return f"""
QWidget {{
    color: {ice_hex};
    font-family: "JetBrains Mono", "Inter", "Noto Sans", sans-serif;
}}
QLabel#BrandLabel {{
    color: {accent_hex};
    font-size: 15px;
    font-weight: 700;
    letter-spacing: 3px;
}}
QLabel#MetaPill {{
    color: {muted_hex};
    background: rgba({bg_r}, {bg_g}, {bg_b}, 190);
    border: 1px solid rgba({r}, {g}, {b}, 70);
    border-radius: 7px;
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 1px;
    padding: 3px 9px;
}}
QLabel#ClockLabel {{
    color: {ice_hex};
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 1.4px;
}}
QLabel#PanelTitle {{
    color: {accent_hex};
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 1.8px;
}}
QLabel#UserEchoLabel {{
    color: {muted_hex};
    font-size: 12px;
}}
QLabel#ReplyCaptionLabel {{
    color: {ice_hex};
    font-size: 15px;
    font-weight: 500;
}}
QLabel#SysStripLabel {{
    color: {muted_hex};
    font-size: 10.5px;
    letter-spacing: 0.7px;
}}
QLabel#CfgKey {{
    color: {muted_hex};
    font-size: 10.5px;
    font-weight: 600;
}}
QFrame#CardPanel {{
    background: rgba({card_r}, {card_g}, {card_b}, 215);
    border: 1px solid rgba({r}, {g}, {b}, 95);
    border-radius: 12px;
}}
QFrame#SysStrip {{
    background: rgba({bg_r}, {bg_g}, {bg_b}, 175);
    border: 1px solid rgba({r}, {g}, {b}, 60);
    border-radius: 8px;
}}
QFrame#SafetyFrame {{
    background: rgba(46, 20, 6, 238);
    border: 1px solid rgba(255, 166, 36, 225);
    border-radius: 10px;
}}
QScrollArea#CfgScroll {{
    background: transparent;
    border: none;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 5px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: rgba({r}, {g}, {b}, 115);
    border-radius: 3px;
    min-height: 22px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QPushButton#PlaqueBtn {{
    background: rgba({r}, {g}, {b}, 26);
    border: 1px solid rgba({r}, {g}, {b}, 115);
    border-radius: 8px;
    color: {ice_hex};
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.9px;
    padding: 6px 12px;
    min-height: 30px;
}}
QPushButton#PlaqueBtn:hover {{
    border: 1px solid {accent_hex};
    background: rgba({r}, {g}, {b}, 58);
    color: #FFFFFF;
}}
QPushButton#PlaqueBtn[active="true"] {{
    border: 1.5px solid {accent_hex};
    background: rgba({r}, {g}, {b}, 78);
    color: #FFFFFF;
}}
QPushButton#TopBtn {{
    background: rgba({bg_r}, {bg_g}, {bg_b}, 195);
    border: 1px solid rgba({r}, {g}, {b}, 75);
    border-radius: 7px;
    color: {muted_hex};
    font-size: 11px;
    font-weight: 600;
    padding: 4px 10px;
    min-height: 26px;
}}
QPushButton#TopBtn:hover {{
    border: 1px solid {accent_hex};
    color: #FFFFFF;
}}
QPushButton#ControlBtn {{
    background: rgba({bg_r}, {bg_g}, {bg_b}, 200);
    border: 1px solid rgba({r}, {g}, {b}, 68);
    border-radius: 8px;
    color: {muted_hex};
    font-size: 11px;
    font-weight: 600;
    padding: 5px 10px;
    min-height: 29px;
}}
QPushButton#ControlBtn:hover {{
    border: 1px solid {accent_hex};
    background: rgba({r}, {g}, {b}, 40);
    color: #FFFFFF;
}}
QPushButton#ControlBtn[active="true"] {{
    border: 1px solid {accent_hex};
    background: rgba({r}, {g}, {b}, 52);
    color: {ice_hex};
}}
QPushButton#SendBtn {{
    background: rgba({r}, {g}, {b}, 72);
    border: 1px solid {accent_hex};
    border-radius: 8px;
    color: #FFFFFF;
    font-size: 11px;
    font-weight: 700;
    padding: 6px 14px;
    min-height: 32px;
}}
QPushButton#SendBtn:hover {{
    background: rgba({r}, {g}, {b}, 122);
}}
QPushButton#StopBtn {{
    background: rgba(56, 16, 14, 195);
    border: 1px solid rgba(255, 102, 74, 165);
    border-radius: 8px;
    color: #FFC6BA;
    font-size: 11px;
    font-weight: 700;
    padding: 6px 12px;
    min-height: 32px;
}}
QPushButton#StopBtn:hover, QPushButton#StopBtn[busy="true"] {{
    background: rgba(235, 68, 48, 225);
    border: 1px solid #FF9280;
    color: #FFFFFF;
}}
QPushButton#ShutdownBtn {{
    background: rgba(74, 12, 24, 200);
    border: 1px solid rgba(255, 72, 98, 175);
    border-radius: 8px;
    color: #FFD0D8;
    font-size: 11px;
    font-weight: 700;
    padding: 5px 10px;
    min-height: 29px;
}}
QPushButton#ShutdownBtn:hover {{
    background: rgba(224, 36, 68, 240);
    color: #FFFFFF;
}}
QPushButton#SmallAction {{
    background: rgba({bg_r}, {bg_g}, {bg_b}, 185);
    border: 1px solid rgba({r}, {g}, {b}, 68);
    border-radius: 6px;
    color: {muted_hex};
    font-size: 10px;
    font-weight: 600;
    padding: 3px 8px;
}}
QPushButton#SmallAction:hover {{
    border: 1px solid {accent_hex};
    color: #FFFFFF;
}}
QPushButton#SafetyApprove {{
    background: rgba(34, 178, 112, 175);
    border: 1px solid #36F0A8;
    border-radius: 7px;
    color: #FFFFFF;
    font-size: 11px;
    font-weight: 700;
    padding: 5px 12px;
}}
QPushButton#SafetyDeny {{
    background: rgba(66, 16, 22, 215);
    border: 1px solid rgba(255, 92, 92, 190);
    border-radius: 7px;
    color: #FFD0D0;
    font-size: 11px;
    font-weight: 700;
    padding: 5px 12px;
}}
QLineEdit#CmdInput {{
    background: rgba({bg_r}, {bg_g}, {bg_b}, 225);
    border: 1px solid rgba({r}, {g}, {b}, 95);
    border-bottom: 2px solid rgba({r}, {g}, {b}, 175);
    border-radius: 8px;
    color: {ice_hex};
    font-size: 12.5px;
    padding: 5px 11px;
    min-height: 32px;
}}
QLineEdit#CmdInput:focus {{
    border: 1px solid {accent_hex};
    border-bottom: 2px solid {accent_hex};
}}
QLineEdit#CfgEdit {{
    background: rgba({bg_r}, {bg_g}, {bg_b}, 220);
    border: 1px solid rgba({r}, {g}, {b}, 88);
    border-radius: 6px;
    color: {ice_hex};
    font-size: 11px;
    padding: 4px 7px;
}}
QComboBox#CfgCombo, QSpinBox#CfgSpin {{
    background: rgba({bg_r}, {bg_g}, {bg_b}, 220);
    border: 1px solid rgba({r}, {g}, {b}, 88);
    border-radius: 6px;
    color: {ice_hex};
    font-size: 11px;
    padding: 3px 6px;
}}
QComboBox#CfgCombo QAbstractItemView {{
    background: {pal['bg']};
    color: {ice_hex};
    selection-background-color: rgba({r}, {g}, {b}, 105);
}}
QSlider::groove:horizontal {{
    height: 4px;
    border-radius: 2px;
    background: rgba({r}, {g}, {b}, 75);
}}
QSlider::handle:horizontal {{
    width: 13px;
    height: 13px;
    margin: -5px 0;
    border-radius: 7px;
    background: {accent_hex};
    border: 1.5px solid #FFFFFF;
}}
QTextEdit#LogFeed {{
    background: transparent;
    border: none;
    color: {ice_hex};
    font-size: 12px;
    padding: 2px;
}}
"""


class CommandLineEdit(QLineEdit):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._history: list[str] = []
        self._hist_idx: int = 0

    def push_history(self, cmd: str) -> None:
        if cmd and (not self._history or self._history[-1] != cmd):
            self._history.append(cmd)
        self._hist_idx = len(self._history)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Up and self._history:
            self._hist_idx = max(0, self._hist_idx - 1)
            self.setText(self._history[self._hist_idx])
            return
        if event.key() == Qt.Key.Key_Down and self._history:
            self._hist_idx = min(len(self._history), self._hist_idx + 1)
            self.setText(self._history[self._hist_idx] if self._hist_idx < len(self._history) else "")
            return
        super().keyPressEvent(event)


class JarvisHudWindow(QWidget):
    """Minimalist Stark Holographic HUD with collapsible Chat / Style / Mesh drawers (Chat CLOSED by default)."""

    CORE_W = 660
    EXPANDED_W = 1010
    WINDOWED_H = 570
    MINI_SIZE = 204

    def __init__(
        self,
        bridge: JarvisDesktopBridge,
        icon_path: Path | None = None,
        *,
        start_hidden: bool = False,
    ) -> None:
        super().__init__()
        self.bridge = bridge
        self._icon_path = icon_path
        self._compact_mode = False
        self._is_fullscreen_hud = False
        self._drag_pos: QPoint | None = None
        self._stream_buf = ""
        self._pending_confirm_id: str | None = None
        self._active_tool_label: str = ""
        self._icon_angle: float = 0.0
        self._last_ping_text: str = "—"
        self._unread_chat = False
        self._has_dynamic_island = (
            Path.home() / ".config/omarchy/plugins/io.github.ofa14-prog.dynamic-island/Island.qml"
        ).exists()

        snap = bridge.get_settings_snapshot()
        self._unified_theme: dict[str, Any] = build_theme(snap.get("unified_theme") or DEFAULT_THEME)
        self._theme = str(self._unified_theme.get("preset", "mark7"))
        self._glass_opacity = int(snap["opacity"])
        self._always_on_top = bool(snap["always_on_top"])
        self._state = "STANDBY"
        self._accent_color = QColor(*hex_to_rgb_tuple(self._unified_theme["accent"]))
        self._drawer_mode: str | None = "chat" if snap.get("chat_open_by_default") else None
        self._nodes: list[dict[str, Any]] = []
        self._target_device: str = "local"
        self._node_name: str = str(snap.get("node_name", "Ноутбук"))
        self._llm_badge: str = "GEMINI"

        self.status_pill = StatusPillWidget()
        self.status_pill.restore_requested.connect(self._restore_from_tray)
        self.status_pill.stop_requested.connect(self.bridge.stop_response)

        self._live_timer = QTimer(self)
        self._live_timer.setInterval(85)
        self._live_timer.timeout.connect(self._tick_live_indicators)

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._update_clock)

        self.setWindowTitle("J.A.R.V.I.S.")
        self.setMinimumSize(520, 460)
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
        if self._always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        if icon_path and icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self._build_ui(snap)
        self._apply_unified_theme_visuals(self._unified_theme)
        self._sync_drawer_visibility(resize_window=False)
        self._setup_tray()
        self._connect_signals()
        self._apply_windowed_geometry()
        self._update_clock()
        self._clock_timer.start()
        if start_hidden:
            self.hide()

        QShortcut(QKeySequence("Escape"), self).activated.connect(self._on_escape)
        QShortcut(QKeySequence("F11"), self).activated.connect(self._toggle_fullscreen_windowed)
        QShortcut(QKeySequence("Ctrl+,"), self).activated.connect(lambda: self._toggle_drawer("settings"))
        QShortcut(QKeySequence("Ctrl+L"), self).activated.connect(lambda: self._toggle_drawer("chat"))

    def _build_ui(self, snap: dict) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 13, 18, 14)
        root.setSpacing(9)

        # ── 1. ULTRA-MINIMAL STARK TOP BAR ────────────────────────────────
        self.top_bar = QWidget(self)
        top_lay = QHBoxLayout(self.top_bar)
        top_lay.setContentsMargins(2, 0, 2, 0)
        top_lay.setSpacing(8)

        self.brand_lbl = QLabel("J.A.R.V.I.S.")
        self.brand_lbl.setObjectName("BrandLabel")
        top_lay.addWidget(self.brand_lbl)

        self.state_tag_lbl = QLabel("ГОТОВ")
        top_lay.addWidget(self.state_tag_lbl)

        self.meta_pill_lbl = QLabel(f"{self._node_name.upper()} · {self._llm_badge}")
        self.meta_pill_lbl.setObjectName("MetaPill")
        top_lay.addWidget(self.meta_pill_lbl)

        top_lay.addStretch(1)

        self.clock_lbl = QLabel("00:00")
        self.clock_lbl.setObjectName("ClockLabel")
        top_lay.addWidget(self.clock_lbl)

        self.btn_full = QPushButton("⛶")
        self.btn_full.setObjectName("TopBtn")
        self.btn_full.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_full.setToolTip("Полноэкранный режим (F11)")
        self.btn_full.clicked.connect(self._toggle_fullscreen_windowed)
        top_lay.addWidget(self.btn_full)

        self.btn_hide = QPushButton("В чёлку")
        self.btn_hide.setObjectName("TopBtn")
        self.btn_hide.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_hide.setToolTip("Свернуть в Dynamic Island и трей")
        self.btn_hide.clicked.connect(self.hide)
        top_lay.addWidget(self.btn_hide)

        root.addWidget(self.top_bar)

        # ── 2. MAIN DECK: MINIMALIST REACTOR CORE + COLLAPSIBLE DRAWER ────
        self.body_row = QHBoxLayout()
        self.body_row.setContentsMargins(0, 2, 0, 2)
        self.body_row.setSpacing(12)

        # 2A. CENTERPIECE: ARC REACTOR + CONCISE SUBTITLE + TELEMETRY HAIRLINE
        self.center_col = QWidget(self)
        self.center_col.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        c_lay = QVBoxLayout(self.center_col)
        c_lay.setContentsMargins(2, 0, 2, 0)
        c_lay.setSpacing(7)

        self.orb = JarvisOrbWidget(self.center_col)
        self.orb.setMinimumSize(210, 210)
        self.orb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.orb.set_accent_hex(self._unified_theme["accent"])
        self.orb.set_wake_active(bool(snap["require_wake_word"]))
        self.orb.clicked.connect(self.bridge.interrupt_or_toggle)
        c_lay.addWidget(self.orb, stretch=1)

        self.caption_box = QWidget(self.center_col)
        cap_lay = QVBoxLayout(self.caption_box)
        cap_lay.setContentsMargins(8, 0, 8, 2)
        cap_lay.setSpacing(3)

        self.user_echo_lbl = QLabel("")
        self.user_echo_lbl.setObjectName("UserEchoLabel")
        self.user_echo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.user_echo_lbl.setWordWrap(True)
        self.user_echo_lbl.setVisible(False)
        cap_lay.addWidget(self.user_echo_lbl)

        self.reply_lbl = QLabel("Скажите «Джарвис» или нажмите плашку «Чат».")
        self.reply_lbl.setObjectName("ReplyCaptionLabel")
        self.reply_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.reply_lbl.setWordWrap(True)
        self.reply_lbl.setMaximumHeight(64)
        self.reply_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        cap_lay.addWidget(self.reply_lbl)

        self.tool_badge_lbl = QLabel("")
        self.tool_badge_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tool_badge_lbl.setStyleSheet(
            "color: rgba(110, 232, 255, 235); font-size: 11px; font-weight: 600;"
        )
        self.tool_badge_lbl.setVisible(False)
        cap_lay.addWidget(self.tool_badge_lbl)
        c_lay.addWidget(self.caption_box)

        # Safety Confirmation Banner (pops up cleanly even when Chat drawer is closed)
        self.safety_frame = QFrame(self.center_col)
        self.safety_frame.setObjectName("SafetyFrame")
        self.safety_frame.setVisible(False)
        s_lay = QHBoxLayout(self.safety_frame)
        s_lay.setContentsMargins(10, 7, 10, 7)
        s_lay.setSpacing(8)

        self.safety_lbl = QLabel("")
        self.safety_lbl.setStyleSheet("color: #FFE0A3; font-size: 11.5px; font-weight: 500;")
        self.safety_lbl.setWordWrap(True)
        s_lay.addWidget(self.safety_lbl, stretch=1)

        self.btn_approve = QPushButton("Разрешить")
        self.btn_approve.setObjectName("SafetyApprove")
        self.btn_approve.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_approve.clicked.connect(self._approve_safety)
        s_lay.addWidget(self.btn_approve)

        self.btn_deny = QPushButton("Отмена")
        self.btn_deny.setObjectName("SafetyDeny")
        self.btn_deny.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_deny.clicked.connect(self._deny_safety)
        s_lay.addWidget(self.btn_deny)
        c_lay.addWidget(self.safety_frame)

        # Minimal Telemetry Hairline
        self.sys_strip = QFrame(self.center_col)
        self.sys_strip.setObjectName("SysStrip")
        strip_lay = QHBoxLayout(self.sys_strip)
        strip_lay.setContentsMargins(10, 5, 10, 5)
        self.sys_strip_lbl = QLabel("CPU —  ·  RAM —  ·  ОТКЛИК —")
        self.sys_strip_lbl.setObjectName("SysStripLabel")
        self.sys_strip_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        strip_lay.addWidget(self.sys_strip_lbl, stretch=1)
        c_lay.addWidget(self.sys_strip)

        self.body_row.addWidget(self.center_col, stretch=1)

        # 2B. COLLAPSIBLE STARK RIGHT DRAWER (Chat | Style | Devices/Qwen4 | Settings)
        # CLOSED BY DEFAULT! Opens ONLY when user clicks a plaque!
        self.right_wing = QFrame(self)
        self.right_wing.setObjectName("CardPanel")
        self.right_wing.setFixedWidth(335)
        rw_lay = QVBoxLayout(self.right_wing)
        rw_lay.setContentsMargins(12, 10, 12, 10)
        rw_lay.setSpacing(8)

        self.right_stack = QStackedWidget(self.right_wing)

        # Page 0: Chat / Dialog Drawer
        log_page = QWidget()
        lp_lay = QVBoxLayout(log_page)
        lp_lay.setContentsMargins(0, 0, 0, 0)
        lp_lay.setSpacing(7)

        log_hdr_row = QHBoxLayout()
        hdr_r = QLabel("ЧАТ · COMMS")
        hdr_r.setObjectName("PanelTitle")
        log_hdr_row.addWidget(hdr_r, stretch=1)

        btn_clear = QPushButton("Очистить")
        btn_clear.setObjectName("SmallAction")
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.clicked.connect(lambda: self.log_feed.clear())
        log_hdr_row.addWidget(btn_clear)

        btn_close_chat = QPushButton("✕")
        btn_close_chat.setObjectName("SmallAction")
        btn_close_chat.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close_chat.clicked.connect(lambda: self._set_drawer(None))
        log_hdr_row.addWidget(btn_close_chat)
        lp_lay.addLayout(log_hdr_row)

        self.log_feed = QTextEdit(log_page)
        self.log_feed.setObjectName("LogFeed")
        self.log_feed.setReadOnly(True)
        lp_lay.addWidget(self.log_feed, stretch=1)

        # Command composer lives neatly inside the Chat drawer (keeps main shell super clean!)
        input_row = QHBoxLayout()
        input_row.setSpacing(6)
        self.cmd_input = CommandLineEdit(log_page)
        self.cmd_input.setObjectName("CmdInput")
        self.cmd_input.setPlaceholderText("Команда для Джарвиса...")
        self.cmd_input.returnPressed.connect(self._submit_input)
        input_row.addWidget(self.cmd_input, stretch=1)

        self.btn_send = QPushButton("→")
        self.btn_send.setObjectName("SendBtn")
        self.btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_send.clicked.connect(self._submit_input)
        input_row.addWidget(self.btn_send)
        lp_lay.addLayout(input_row)
        self.right_stack.addWidget(log_page)

        # Page 1: Unified Stark Style Drawer
        style_scroll = QScrollArea()
        style_scroll.setObjectName("CfgScroll")
        style_scroll.setWidgetResizable(True)
        style_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        style_page = QWidget()
        style_page.setStyleSheet("background: transparent;")
        self._build_style_panel(style_page)
        style_scroll.setWidget(style_page)
        self.right_stack.addWidget(style_scroll)

        # Page 2: Mesh Devices & Local Qwen 4 Drawer
        mesh_scroll = QScrollArea()
        mesh_scroll.setObjectName("CfgScroll")
        mesh_scroll.setWidgetResizable(True)
        mesh_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        mesh_page = QWidget()
        mesh_page.setStyleSheet("background: transparent;")
        self._build_mesh_panel(mesh_page, snap)
        mesh_scroll.setWidget(mesh_page)
        self.right_stack.addWidget(mesh_scroll)

        # Page 3: Voice & System Settings Drawer
        cfg_scroll = QScrollArea()
        cfg_scroll.setObjectName("CfgScroll")
        cfg_scroll.setWidgetResizable(True)
        cfg_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        cfg_page = QWidget()
        cfg_page.setStyleSheet("background: transparent;")
        self._build_settings_panel(cfg_page, snap)
        cfg_scroll.setWidget(cfg_page)
        self.right_stack.addWidget(cfg_scroll)

        rw_lay.addWidget(self.right_stack, stretch=1)
        self.body_row.addWidget(self.right_wing)
        root.addLayout(self.body_row, stretch=1)

        # ── 3. MINIMALIST BOTTOM PLAQUE DOCK ──────────────────────────────
        self.bottom_bar = QWidget(self)
        bot_lay = QHBoxLayout(self.bottom_bar)
        bot_lay.setContentsMargins(2, 2, 2, 0)
        bot_lay.setSpacing(7)

        self.btn_chat_plaque = QPushButton("💬 Чат")
        self.btn_chat_plaque.setObjectName("PlaqueBtn")
        self.btn_chat_plaque.setProperty("active", "false")
        self.btn_chat_plaque.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_chat_plaque.setToolTip("Открыть / скрыть чат с Джарвисом (Ctrl+L)")
        self.btn_chat_plaque.clicked.connect(lambda: self._toggle_drawer("chat"))
        bot_lay.addWidget(self.btn_chat_plaque)

        self.btn_style_plaque = QPushButton("🎨 Стиль")
        self.btn_style_plaque.setObjectName("PlaqueBtn")
        self.btn_style_plaque.setProperty("active", "false")
        self.btn_style_plaque.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_style_plaque.setToolTip("Единый стиль для PhoneBox, Desktop HUD, Dynamic Island и всех ПК")
        self.btn_style_plaque.clicked.connect(lambda: self._toggle_drawer("style"))
        bot_lay.addWidget(self.btn_style_plaque)

        self.btn_mesh_plaque = QPushButton("🖥 Узлы")
        self.btn_mesh_plaque.setObjectName("PlaqueBtn")
        self.btn_mesh_plaque.setProperty("active", "false")
        self.btn_mesh_plaque.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mesh_plaque.setToolTip("Подключённые устройства и локальный Qwen 4")
        self.btn_mesh_plaque.clicked.connect(lambda: self._toggle_drawer("mesh"))
        bot_lay.addWidget(self.btn_mesh_plaque)

        self.btn_cfg_plaque = QPushButton("⚙")
        self.btn_cfg_plaque.setObjectName("PlaqueBtn")
        self.btn_cfg_plaque.setProperty("active", "false")
        self.btn_cfg_plaque.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cfg_plaque.setToolTip("Настройки голоса и окна (Ctrl+,)")
        self.btn_cfg_plaque.clicked.connect(lambda: self._toggle_drawer("settings"))
        bot_lay.addWidget(self.btn_cfg_plaque)

        bot_lay.addStretch(1)

        self.btn_mic = QPushButton("Мик: Вкл")
        self.btn_mic.setObjectName("ControlBtn")
        self.btn_mic.setProperty("active", "true")
        self.btn_mic.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mic.clicked.connect(self.bridge.toggle_mic)
        bot_lay.addWidget(self.btn_mic)

        self.btn_mute_tts = QPushButton("Звук: Вкл")
        self.btn_mute_tts.setObjectName("ControlBtn")
        self.btn_mute_tts.setProperty("active", "true")
        self.btn_mute_tts.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mute_tts.clicked.connect(self.bridge.toggle_tts_mute)
        bot_lay.addWidget(self.btn_mute_tts)

        self.btn_stop = QPushButton("Стоп")
        self.btn_stop.setObjectName("StopBtn")
        self.btn_stop.setProperty("busy", "false")
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.setToolTip("Мгновенно остановить ответ и озвучку (Esc)")
        self.btn_stop.clicked.connect(self.bridge.stop_response)
        bot_lay.addWidget(self.btn_stop)

        self.btn_power_off = QPushButton("Выкл")
        self.btn_power_off.setObjectName("ShutdownBtn")
        self.btn_power_off.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_power_off.setToolTip("Полностью выключить нейросеть J.A.R.V.I.S.")
        self.btn_power_off.clicked.connect(self._quit_app)
        bot_lay.addWidget(self.btn_power_off)

        root.addWidget(self.bottom_bar)

    def _build_style_panel(self, container: QWidget) -> None:
        lay = QVBoxLayout(container)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(10)

        hdr_row = QHBoxLayout()
        hdr = QLabel("ЕДИНЫЙ СТИЛЬ STARK")
        hdr.setObjectName("PanelTitle")
        hdr_row.addWidget(hdr, stretch=1)
        btn_close = QPushButton("✕")
        btn_close.setObjectName("SmallAction")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(lambda: self._set_drawer(None))
        hdr_row.addWidget(btn_close)
        lay.addLayout(hdr_row)

        info = QLabel("Меняет стиль сразу везде: Desktop HUD, PhoneBox, Dynamic Island и на всех подключённых ПК.")
        info.setObjectName("CfgKey")
        info.setWordWrap(True)
        lay.addWidget(info)

        lbl_pr = QLabel("Пресеты")
        lbl_pr.setObjectName("CfgKey")
        lay.addWidget(lbl_pr)

        sw_grid = QGridLayout()
        sw_grid.setSpacing(6)
        for idx, (key, pr) in enumerate(PRESETS.items()):
            hx = pr["accent"]
            btn = QPushButton(pr["name"])
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                f"background: rgba(8,16,28,210); border: 1px solid {hx}; border-radius: 7px; "
                f"color: {hx}; font-size: 11px; font-weight: 700; padding: 6px 8px;"
            )
            btn.clicked.connect(lambda _c=False, k=key: self.bridge.set_unified_theme({"preset": k}))
            sw_grid.addWidget(btn, idx // 2, idx % 2)
        lay.addLayout(sw_grid)

        lbl_env = QLabel("Фон голограммы")
        lbl_env.setObjectName("CfgKey")
        lay.addWidget(lbl_env)

        env_grid = QGridLayout()
        env_grid.setSpacing(5)
        envs = (
            ("hex", "Гекс-сетка"),
            ("scan", "Сканлайны"),
            ("radar", "Радар"),
            ("dots", "Точки"),
            ("clean", "Чистый"),
        )
        for idx, (ek, label) in enumerate(envs):
            btn = QPushButton(label)
            btn.setObjectName("ControlBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, e=ek: self.bridge.set_unified_theme({"preset": "custom", "env": e}))
            env_grid.addWidget(btn, idx // 2, idx % 2)
        lay.addLayout(env_grid)

        lbl_pb = QLabel("Оболочка PhoneBox")
        lbl_pb.setObjectName("CfgKey")
        lay.addWidget(lbl_pb)

        pb_grid = QGridLayout()
        pb_grid.setSpacing(5)
        for idx, (pk, label) in enumerate(
            (("terminal", "Terminal"), ("depth", "Depth"), ("neumorphism", "Neo"), ("slate", "Slate"))
        ):
            btn = QPushButton(label)
            btn.setObjectName("ControlBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(
                lambda _c=False, p=pk: self.bridge.set_unified_theme({"preset": "custom", "pb_theme": p})
            )
            pb_grid.addWidget(btn, idx // 2, idx % 2)
        lay.addLayout(pb_grid)
        lay.addStretch(1)

    def _build_mesh_panel(self, container: QWidget, snap: dict) -> None:
        lay = QVBoxLayout(container)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(9)

        hdr_row = QHBoxLayout()
        hdr = QLabel("УСТРОЙСТВА & QWEN 4")
        hdr.setObjectName("PanelTitle")
        hdr_row.addWidget(hdr, stretch=1)
        btn_ref = QPushButton("↻")
        btn_ref.setObjectName("SmallAction")
        btn_ref.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ref.clicked.connect(self.bridge.refresh_mesh_nodes)
        hdr_row.addWidget(btn_ref)
        btn_close = QPushButton("✕")
        btn_close.setObjectName("SmallAction")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(lambda: self._set_drawer(None))
        hdr_row.addWidget(btn_close)
        lay.addLayout(hdr_row)

        lbl_tgt = QLabel("Куда отправлять команды")
        lbl_tgt.setObjectName("CfgKey")
        lay.addWidget(lbl_tgt)

        self.cb_target_node = QComboBox()
        self.cb_target_node.setObjectName("CfgCombo")
        self.cb_target_node.addItem(f"{self._node_name} (текущее)", "local")
        self.cb_target_node.currentIndexChanged.connect(self._on_target_combo_changed)
        lay.addWidget(self.cb_target_node)

        self.lbl_nodes_summary = QLabel(f"● {self._node_name} — онлайн")
        self.lbl_nodes_summary.setObjectName("CfgKey")
        self.lbl_nodes_summary.setWordWrap(True)
        lay.addWidget(self.lbl_nodes_summary)

        # Local Qwen 4 section
        lbl_q = QLabel("Локальный Qwen 4 API (Omarchy PC)")
        lbl_q.setObjectName("PanelTitle")
        lay.addWidget(lbl_q)

        self._qwen_enabled = bool(snap.get("local_llm_enabled", False))
        self.btn_qwen_toggle = QPushButton(
            "Qwen 4: Включён (основной)" if self._qwen_enabled else "Qwen 4: Выключен (Gemini/Groq)"
        )
        self.btn_qwen_toggle.setObjectName("ControlBtn")
        self.btn_qwen_toggle.setProperty("active", "true" if self._qwen_enabled else "false")
        self.btn_qwen_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_qwen_toggle.clicked.connect(self._toggle_qwen_enabled)
        lay.addWidget(self.btn_qwen_toggle)

        self.ed_qwen_url = QLineEdit(str(snap.get("local_llm_base_url", "")))
        self.ed_qwen_url.setObjectName("CfgEdit")
        self.ed_qwen_url.setPlaceholderText("http://192.168.1.50:11434/v1")
        lay.addWidget(self.ed_qwen_url)

        self.ed_qwen_model = QLineEdit(str(snap.get("local_llm_model", "qwen4")))
        self.ed_qwen_model.setObjectName("CfgEdit")
        self.ed_qwen_model.setPlaceholderText("qwen4")
        lay.addWidget(self.ed_qwen_model)

        q_row = QHBoxLayout()
        q_row.setSpacing(6)
        btn_q_test = QPushButton("Тест API")
        btn_q_test.setObjectName("ControlBtn")
        btn_q_test.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_q_test.clicked.connect(self._test_qwen_api)
        q_row.addWidget(btn_q_test)

        btn_q_save = QPushButton("Применить")
        btn_q_save.setObjectName("SendBtn")
        btn_q_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_q_save.clicked.connect(self._save_qwen_api)
        q_row.addWidget(btn_q_save)
        lay.addLayout(q_row)

        self.lbl_qwen_status = QLabel("Если ПК выключен — автоматически работает резерв Gemini/Groq.")
        self.lbl_qwen_status.setObjectName("CfgKey")
        self.lbl_qwen_status.setWordWrap(True)
        lay.addWidget(self.lbl_qwen_status)

        # Add remote Omarchy PC peer
        lbl_p = QLabel("Добавить устройство Mesh (ПК / Ноут)")
        lbl_p.setObjectName("PanelTitle")
        lay.addWidget(lbl_p)

        self.ed_peer_name = QLineEdit()
        self.ed_peer_name.setObjectName("CfgEdit")
        self.ed_peer_name.setPlaceholderText("Название (напр. Основной ПК)")
        lay.addWidget(self.ed_peer_name)

        self.ed_peer_url = QLineEdit()
        self.ed_peer_url.setObjectName("CfgEdit")
        self.ed_peer_url.setPlaceholderText("http://192.168.1.50:8777")
        lay.addWidget(self.ed_peer_url)

        btn_add_peer = QPushButton("+ Подключить узел")
        btn_add_peer.setObjectName("ControlBtn")
        btn_add_peer.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_peer.clicked.connect(self._add_peer_clicked)
        lay.addWidget(btn_add_peer)
        lay.addStretch(1)

    def _build_settings_panel(self, container: QWidget, snap: dict) -> None:
        lay = QVBoxLayout(container)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(9)

        hdr_row = QHBoxLayout()
        hdr = QLabel("НАСТРОЙКИ ГОЛОСА И ОКНА")
        hdr.setObjectName("PanelTitle")
        hdr_row.addWidget(hdr, stretch=1)
        btn_close = QPushButton("✕")
        btn_close.setObjectName("SmallAction")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(lambda: self._set_drawer(None))
        hdr_row.addWidget(btn_close)
        lay.addLayout(hdr_row)

        lbl_op = QLabel("Прозрачность окна")
        lbl_op.setObjectName("CfgKey")
        lay.addWidget(lbl_op)

        self.sl_opacity = QSlider(Qt.Orientation.Horizontal)
        self.sl_opacity.setRange(68, 100)
        self.sl_opacity.setValue(int(snap["opacity"]))
        self.sl_opacity.valueChanged.connect(self._on_opacity_changed)
        lay.addWidget(self.sl_opacity)

        self.btn_ontop = QPushButton("Поверх окон: Вкл" if self._always_on_top else "Поверх окон: Выкл")
        self.btn_ontop.setObjectName("ControlBtn")
        self.btn_ontop.setProperty("active", "true" if self._always_on_top else "false")
        self.btn_ontop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ontop.clicked.connect(self._toggle_always_on_top)
        lay.addWidget(self.btn_ontop)

        self._wake_required = bool(snap["require_wake_word"])
        self.btn_wake_mode = QPushButton("По слову «Джарвис»" if self._wake_required else "Свободный режим")
        self.btn_wake_mode.setObjectName("ControlBtn")
        self.btn_wake_mode.setProperty("active", "true" if self._wake_required else "false")
        self.btn_wake_mode.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_wake_mode.clicked.connect(self._toggle_wake_required)
        lay.addWidget(self.btn_wake_mode)

        wk_row = QHBoxLayout()
        wk_row.setSpacing(6)
        self.ed_wake = QLineEdit(str(snap["wake_word"]))
        self.ed_wake.setObjectName("CfgEdit")
        wk_row.addWidget(self.ed_wake, stretch=1)

        self.sp_window = QSpinBox()
        self.sp_window.setObjectName("CfgSpin")
        self.sp_window.setRange(0, 60)
        self.sp_window.setSuffix(" с")
        self.sp_window.setValue(int(snap["conversation_window_sec"]))
        wk_row.addWidget(self.sp_window)
        lay.addLayout(wk_row)

        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(4)
        for col_i, txt in enumerate(("Обращение", "STT", "Модель")):
            l = QLabel(txt)
            l.setObjectName("CfgKey")
            grid.addWidget(l, 0, col_i)

        self.ed_title = QLineEdit(str(snap["user_title"]))
        self.ed_title.setObjectName("CfgEdit")
        grid.addWidget(self.ed_title, 1, 0)

        self.cb_stt_backend = QComboBox()
        self.cb_stt_backend.setObjectName("CfgCombo")
        self.cb_stt_backend.addItems(["local", "groq"])
        self.cb_stt_backend.setCurrentText(str(snap["stt_backend"]))
        grid.addWidget(self.cb_stt_backend, 1, 1)

        self.cb_stt = QComboBox()
        self.cb_stt.setObjectName("CfgCombo")
        self.cb_stt.addItems(["tiny", "base", "small"])
        self.cb_stt.setCurrentText(str(snap["stt_model"]))
        grid.addWidget(self.cb_stt, 1, 2)
        lay.addLayout(grid)

        self.btn_tts = QPushButton(
            "Голос: Офлайн (Piper)" if snap["tts_engine"] == "piper" else "Голос: Облако (Edge)"
        )
        self.btn_tts.setObjectName("ControlBtn")
        self.btn_tts.setProperty("active", "true")
        self.btn_tts.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tts.clicked.connect(self.bridge.toggle_tts_engine)
        lay.addWidget(self.btn_tts)

        sp_hdr = QHBoxLayout()
        lbl_sp = QLabel("Скорость речи")
        lbl_sp.setObjectName("CfgKey")
        sp_hdr.addWidget(lbl_sp)
        sp_hdr.addStretch(1)
        self.sl_speed = QSlider(Qt.Orientation.Horizontal)
        self.sl_speed.setRange(80, 135)
        self.sl_speed.setValue(int(round(float(snap["speech_speed"]) * 100)))
        self.lbl_speed_val = QLabel(f"{self.sl_speed.value() / 100:.2f}x")
        self.lbl_speed_val.setObjectName("CfgKey")
        self.sl_speed.valueChanged.connect(lambda v: self.lbl_speed_val.setText(f"{v / 100:.2f}x"))
        sp_hdr.addWidget(self.lbl_speed_val)
        lay.addLayout(sp_hdr)
        lay.addWidget(self.sl_speed)

        act_row = QHBoxLayout()
        act_row.setSpacing(6)
        btn_test = QPushButton("Тест голоса")
        btn_test.setObjectName("ControlBtn")
        btn_test.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_test.clicked.connect(self._test_voice_settings)
        act_row.addWidget(btn_test)

        btn_save = QPushButton("Сохранить")
        btn_save.setObjectName("SendBtn")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.clicked.connect(self._save_settings)
        act_row.addWidget(btn_save)
        lay.addLayout(act_row)
        lay.addStretch(1)

    # ── Collapsible Drawer Management ─────────────────────────────────────

    def _toggle_drawer(self, mode: str) -> None:
        if self._compact_mode:
            self.toggle_compact_mode()
        self._set_drawer(None if self._drawer_mode == mode else mode)

    def _set_drawer(self, mode: str | None) -> None:
        self._drawer_mode = mode
        if mode == "chat":
            self._unread_chat = False
            self.btn_chat_plaque.setText("💬 Чат")
            self.right_stack.setCurrentIndex(0)
        elif mode == "style":
            self.right_stack.setCurrentIndex(1)
        elif mode == "mesh":
            self.right_stack.setCurrentIndex(2)
            self.bridge.refresh_mesh_nodes()
        elif mode == "settings":
            self.right_stack.setCurrentIndex(3)
        self._sync_drawer_visibility(resize_window=True)
        if mode == "chat":
            self.cmd_input.setFocus()

    def _sync_drawer_visibility(self, *, resize_window: bool) -> None:
        is_open = self._drawer_mode is not None and not self._compact_mode
        self.right_wing.setVisible(is_open)
        for btn, key in (
            (self.btn_chat_plaque, "chat"),
            (self.btn_style_plaque, "style"),
            (self.btn_mesh_plaque, "mesh"),
            (self.btn_cfg_plaque, "settings"),
        ):
            btn.setProperty("active", "true" if self._drawer_mode == key else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if resize_window and not self._compact_mode and not self._is_fullscreen_hud:
            self._apply_windowed_geometry()

    def _apply_windowed_geometry(self) -> None:
        self._is_fullscreen_hud = False
        self.btn_full.setText("⛶")
        target_w = self.EXPANDED_W if self._drawer_mode is not None else self.CORE_W
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            w = min(target_w, max(540, geo.width() - 48))
            h = min(self.WINDOWED_H, max(480, geo.height() - 44))
            self.resize(w, h)
            self.move(geo.x() + (geo.width() - w) // 2, geo.y() + (geo.height() - h) // 2)
        else:
            self.resize(target_w, self.WINDOWED_H)

    def _apply_fullscreen_geometry(self) -> None:
        self._is_fullscreen_hud = True
        self.btn_full.setText("❐")
        screen = QApplication.primaryScreen()
        if screen:
            self.setGeometry(screen.availableGeometry())
        else:
            self.resize(1200, 714)

    def _toggle_fullscreen_windowed(self) -> None:
        if self._compact_mode:
            self.toggle_compact_mode()
            return
        if self._is_fullscreen_hud:
            self._apply_windowed_geometry()
        else:
            self._apply_fullscreen_geometry()
        self.update()

    def _update_clock(self) -> None:
        now = datetime.now()
        self.clock_lbl.setText(f"{now:%H:%M} · {now.day:02d} {_MONTHS_RU[now.month]}")

    def _apply_unified_theme_visuals(self, theme: dict[str, Any]) -> None:
        self._unified_theme = build_theme(theme)
        self._theme = str(self._unified_theme.get("preset", "mark7"))
        accent_hex = str(self._unified_theme["accent"])
        r, g, b = hex_to_rgb_tuple(accent_hex)
        pal = derive_palette(accent_hex)
        if self._state not in ("LISTENING", "PROCESSING", "CONFIRM", "MUTED"):
            self._accent_color = QColor(r, g, b)
            self.state_tag_lbl.setStyleSheet(
                f"color: {accent_hex}; font-size: 10px; font-weight: 700; letter-spacing: 1.4px; "
                f"border: 1px solid rgba({r},{g},{b},145); background: rgba({r},{g},{b},26); "
                f"border-radius: 7px; padding: 2px 7px;"
            )
        self.orb.set_accent_hex(accent_hex)
        self.setStyleSheet(_build_stylesheet(accent_hex, r, g, b, pal))
        self.update()

    def _on_opacity_changed(self, value: int) -> None:
        self._glass_opacity = int(value)
        self.update()

    def _toggle_always_on_top(self) -> None:
        self._always_on_top = not self._always_on_top
        self.btn_ontop.setText("Поверх окон: Вкл" if self._always_on_top else "Поверх окон: Выкл")
        self.btn_ontop.setProperty("active", "true" if self._always_on_top else "false")
        self.btn_ontop.style().unpolish(self.btn_ontop)
        self.btn_ontop.style().polish(self.btn_ontop)
        if not self._compact_mode:
            flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
            if self._always_on_top:
                flags |= Qt.WindowType.WindowStaysOnTopHint
            self.setWindowFlags(flags)
            self.show()

    def _toggle_wake_required(self) -> None:
        self._wake_required = not self._wake_required
        self.orb.set_wake_active(self._wake_required)
        self.btn_wake_mode.setText("По слову «Джарвис»" if self._wake_required else "Свободный режим")
        self.btn_wake_mode.setProperty("active", "true" if self._wake_required else "false")
        self.btn_wake_mode.style().unpolish(self.btn_wake_mode)
        self.btn_wake_mode.style().polish(self.btn_wake_mode)

    def _toggle_qwen_enabled(self) -> None:
        self._qwen_enabled = not self._qwen_enabled
        self.btn_qwen_toggle.setText(
            "Qwen 4: Включён (основной)" if self._qwen_enabled else "Qwen 4: Выключен (Gemini/Groq)"
        )
        self.btn_qwen_toggle.setProperty("active", "true" if self._qwen_enabled else "false")
        self.btn_qwen_toggle.style().unpolish(self.btn_qwen_toggle)
        self.btn_qwen_toggle.style().polish(self.btn_qwen_toggle)

    def _test_qwen_api(self) -> None:
        self.lbl_qwen_status.setText("Проверяю связь с Qwen 4 API…")
        self.bridge.test_local_llm(self.ed_qwen_url.text().strip())

    def _save_qwen_api(self) -> None:
        self.bridge.update_local_llm(
            enabled=self._qwen_enabled,
            base_url=self.ed_qwen_url.text().strip(),
            model=self.ed_qwen_model.text().strip() or "qwen4",
        )
        self.lbl_qwen_status.setText("Настройки Qwen 4 сохранены. При недоступности ПК работает Gemini/Groq.")

    def _add_peer_clicked(self) -> None:
        url = self.ed_peer_url.text().strip()
        if not url:
            self.lbl_nodes_summary.setText("Укажите URL узла (например http://192.168.1.50:8777).")
            return
        name = self.ed_peer_name.text().strip() or "Основной ПК"
        pid = "pc" if "пк" in name.lower() or "pc" in name.lower() else name.lower().replace(" ", "_")[:16]
        self.bridge.add_mesh_peer(pid, name, url)
        self.ed_peer_url.clear()
        self.ed_peer_name.clear()

    def _on_target_combo_changed(self, _idx: int) -> None:
        data = self.cb_target_node.currentData()
        if data:
            self._target_device = str(data)
            self.bridge.set_target_device(self._target_device)
            self._refresh_meta_pill()

    def _refresh_meta_pill(self) -> None:
        tgt_label = self._node_name
        if self._target_device == "all":
            tgt_label = "ВСЕ УСТРОЙСТВА"
        else:
            for n in self._nodes:
                if n.get("id") == self._target_device:
                    tgt_label = str(n.get("name", tgt_label))
                    break
        self.meta_pill_lbl.setText(f"{tgt_label.upper()} · {self._llm_badge.upper()}")

    def _collect_settings_payload(self) -> dict:
        return {
            "theme": self._theme,
            "opacity": self._glass_opacity,
            "always_on_top": self._always_on_top,
            "require_wake_word": self._wake_required,
            "wake_word": self.ed_wake.text().strip() or "джарвис",
            "conversation_window_sec": self.sp_window.value(),
            "user_title": self.ed_title.text().strip(),
            "speech_speed": self.sl_speed.value() / 100.0,
            "stt_backend": self.cb_stt_backend.currentText(),
            "stt_model": self.cb_stt.currentText(),
        }

    def _test_voice_settings(self) -> None:
        self.bridge.apply_customization(self._collect_settings_payload())
        self.bridge.speak_test_phrase()

    def _save_settings(self) -> None:
        payload = self._collect_settings_payload()
        self.bridge.apply_customization(payload)
        self._set_drawer(None)
        self.reply_lbl.setText(
            f"Настройки сохранены, {payload['user_title']}." if payload["user_title"] else "Настройки сохранены."
        )

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(self)
        if self._icon_path and self._icon_path.exists():
            self.tray.setIcon(QIcon(str(self._icon_path)))
        self.tray.setToolTip("J.A.R.V.I.S.")

        menu = QMenu()
        for label, cb in (
            ("Открыть окно J.A.R.V.I.S.", self._restore_from_tray),
            ("Открыть чат", lambda: (self._restore_from_tray(), self._set_drawer("chat"))),
            ("Сменить стиль Stark", lambda: (self._restore_from_tray(), self._set_drawer("style"))),
            ("Устройства и Qwen 4", lambda: (self._restore_from_tray(), self._set_drawer("mesh"))),
            ("Микрофон Вкл/Выкл", self.bridge.toggle_mic),
        ):
            act = QAction(label, self)
            act.triggered.connect(cb)
            menu.addAction(act)
        menu.addSeparator()
        act_stop = QAction("Стоп (остановить ответ)", self)
        act_stop.triggered.connect(self.bridge.stop_response)
        menu.addAction(act_stop)
        act_quit = QAction("Выключить всю нейронку", self)
        act_quit.triggered.connect(self._quit_app)
        menu.addAction(act_quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _connect_signals(self) -> None:
        self.bridge.state_changed.connect(self._on_state)
        self.bridge.audio_level.connect(self.orb.set_audio_level)
        self.bridge.user_text.connect(self._on_user_text)
        self.bridge.assistant_chunk.connect(self._on_assistant_chunk)
        self.bridge.assistant_done.connect(self._on_assistant_done)
        self.bridge.latency_updated.connect(self._on_latency)
        self.bridge.telemetry_data.connect(self._on_telemetry_data)
        self.bridge.safety_requested.connect(self._on_safety_requested)
        self.bridge.safety_cleared.connect(self._on_safety_cleared)
        self.bridge.tool_status.connect(self._on_tool_status)
        self.bridge.tts_engine_changed.connect(self._on_tts_engine_changed)
        self.bridge.tts_muted_changed.connect(self._on_tts_muted_changed)
        self.bridge.mic_changed.connect(self._on_mic_changed)
        self.bridge.wake_mode_changed.connect(self._on_wake_mode_changed)
        self.bridge.theme_changed.connect(self._apply_unified_theme_visuals)
        self.bridge.llm_status_changed.connect(self._on_llm_status_changed)
        self.bridge.mesh_nodes_changed.connect(self._on_mesh_nodes_changed)
        self.bridge.qwen_test_result.connect(self._on_qwen_test_result)
        self.bridge.show_hud_requested.connect(self._restore_from_tray)
        self.bridge.hide_hud_requested.connect(self._hide_for_gui_action)
        self.bridge.toggle_hud_requested.connect(self._toggle_hud_visibility)
        self.bridge.shutdown_requested.connect(self._quit_app)
        self.bridge.ready.connect(self._on_ready)

    def _draw_environment(self, p: QPainter, w: int, h: int, ac: QColor) -> None:
        """Render the EXACT same Stark background pattern selected in PhoneBox/HUD."""
        env = str(self._unified_theme.get("env", "hex"))
        if env == "clean":
            return
        if env == "scan":
            p.setPen(QPen(QColor(ac.red(), ac.green(), ac.blue(), 16), 1.0))
            for y in range(4, h, 4):
                p.drawLine(0, y, w, y)
        elif env == "dots":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(ac.red(), ac.green(), ac.blue(), 34))
            for x in range(18, w, 22):
                for y in range(18, h, 22):
                    p.drawEllipse(QPointF(x, y), 1.2, 1.2)
        elif env == "radar":
            cx, cy = w * 0.5, h * 0.46
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(ac.red(), ac.green(), ac.blue(), 24), 1.0))
            for r in range(60, max(w, h), 58):
                p.drawEllipse(QPointF(cx, cy), r, r)
        else:
            # Default Stark hex-grid
            p.setPen(QPen(QColor(ac.red(), ac.green(), ac.blue(), 18), 1.0))
            size = 26.0
            dx = size * 1.5
            dy = size * math.sqrt(3.0)
            cols = int(w / dx) + 2
            rows = int(h / dy) + 2
            for col in range(cols):
                for row in range(rows):
                    cx = col * dx
                    cy = row * dy + (dy * 0.5 if col % 2 else 0.0)
                    pts = [
                        QPointF(cx + size * math.cos(math.radians(60 * k)), cy + size * math.sin(math.radians(60 * k)))
                        for k in range(6)
                    ]
                    for k in range(3):
                        p.drawLine(pts[k], pts[k + 1])

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        alpha_scale = self._glass_opacity / 100.0
        ac = self._accent_color
        pal = derive_palette(self._unified_theme["accent"])
        bg_r, bg_g, bg_b = hex_to_rgb_tuple(pal["bg"])

        if self._compact_mode:
            r = min(w, h) * 0.46
            p.setPen(QPen(QColor(ac.red(), ac.green(), ac.blue(), 130), 1.6))
            p.setBrush(QColor(bg_r, bg_g, bg_b, int(238 * alpha_scale)))
            p.drawEllipse(QPointF(w * 0.5, h * 0.5), r, r)
            p.end()
            return

        m = 3.0
        c = 0.0 if self._is_fullscreen_hud else 15.0
        path = QPainterPath()
        if c > 0:
            path.moveTo(m + c, m)
            path.lineTo(w - m - c, m)
            path.lineTo(w - m, m + c)
            path.lineTo(w - m, h - m - c)
            path.lineTo(w - m - c, h - m)
            path.lineTo(m + c, h - m)
            path.lineTo(m, h - m - c)
            path.lineTo(m, m + c)
            path.closeSubpath()
        else:
            path.addRect(QRectF(0, 0, w, h))

        bg_grad = QRadialGradient(QPointF(w * 0.42, h * 0.44), max(w, h) * 0.72)
        bg_grad.setColorAt(0.0, QColor(min(255, bg_r + ac.red() // 10), min(255, bg_g + ac.green() // 10), min(255, bg_b + ac.blue() // 10), int(244 * alpha_scale)))
        bg_grad.setColorAt(0.58, QColor(bg_r, bg_g, bg_b, int(248 * alpha_scale)))
        bg_grad.setColorAt(1.0, QColor(max(0, bg_r - 2), max(0, bg_g - 2), max(0, bg_b - 2), int(252 * alpha_scale)))
        p.fillPath(path, bg_grad)

        p.save()
        p.setClipPath(path)
        self._draw_environment(p, w, h, ac)
        p.restore()

        p.setPen(QPen(QColor(ac.red(), ac.green(), ac.blue(), 110), 1.2))
        p.drawPath(path)

        # Glowing Stark corner brackets
        p.setPen(QPen(QColor(ac.red(), ac.green(), ac.blue(), 230), 2.2))
        b = 22.0
        p.drawLine(QPointF(m + c, m), QPointF(m + c + b, m))
        p.drawLine(QPointF(m, m + c), QPointF(m + c, m))
        p.drawLine(QPointF(m, m + c), QPointF(m, m + c + b))

        p.drawLine(QPointF(w - m - c - b, m), QPointF(w - m - c, m))
        p.drawLine(QPointF(w - m - c, m), QPointF(w - m, m + c))
        p.drawLine(QPointF(w - m, m + c), QPointF(w - m, m + c + b))

        p.drawLine(QPointF(m, h - m - c - b), QPointF(m, h - m - c))
        p.drawLine(QPointF(m, h - m - c), QPointF(m + c, h - m))
        p.drawLine(QPointF(m + c, h - m), QPointF(m + c + b, h - m))

        p.drawLine(QPointF(w - m, h - m - c - b), QPointF(w - m, h - m - c))
        p.drawLine(QPointF(w - m, h - m - c), QPointF(w - m - c, h - m))
        p.drawLine(QPointF(w - m - c - b, h - m), QPointF(w - m - c, h - m))
        p.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and (self._compact_mode or not self._is_fullscreen_hud):
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if self._compact_mode:
            self.toggle_compact_mode()
        super().mouseDoubleClickEvent(event)

    def toggle_compact_mode(self) -> None:
        self._compact_mode = not self._compact_mode
        show_full = not self._compact_mode
        for w in (self.top_bar, self.caption_box, self.sys_strip, self.bottom_bar):
            w.setVisible(show_full)
        self.right_wing.setVisible(show_full and self._drawer_mode is not None)
        if not show_full:
            self.safety_frame.setVisible(False)
            self.orb.setMinimumSize(180, 180)
            self.orb.set_compact(True)
            self.layout().setContentsMargins(6, 6, 6, 6)
            self.setWindowFlags(
                Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
            )
            self.setFixedSize(self.MINI_SIZE, self.MINI_SIZE)
        else:
            self.setMinimumSize(520, 460)
            self.setMaximumSize(16777215, 16777215)
            self.orb.setMinimumSize(210, 210)
            self.orb.set_compact(False)
            self.layout().setContentsMargins(18, 13, 18, 14)
            flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
            if self._always_on_top:
                flags |= Qt.WindowType.WindowStaysOnTopHint
            self.setWindowFlags(flags)
            if self._is_fullscreen_hud:
                self._apply_fullscreen_geometry()
            else:
                self._apply_windowed_geometry()
        self.show()
        self.activateWindow()
        self.update()

    def _on_ready(self, greeting: str) -> None:
        self.reply_lbl.setText(greeting)
        self._append_log("Джарвис", greeting)

    def _on_llm_status_changed(self, st: dict) -> None:
        self._llm_badge = str(st.get("badge", "GEMINI"))
        self._refresh_meta_pill()
        if st.get("local_enabled") and st.get("local_cooldown"):
            self.lbl_qwen_status.setText(f"Локальный Qwen 4 недоступен — работает резерв {st.get('cloud_provider', 'Gemini')}.")
        elif st.get("mode") == "local":
            self.lbl_qwen_status.setText(f"Активен локальный {st.get('local_model', 'qwen4')}.")

    def _on_mesh_nodes_changed(self, nodes: list) -> None:
        self._nodes = list(nodes or [])
        self.cb_target_node.blockSignals(True)
        self.cb_target_node.clear()
        lines = []
        for n in self._nodes:
            tag = " (текущее)" if n.get("is_local") else ""
            dot = "●" if n.get("online") else "○"
            val = "local" if n.get("is_local") else str(n.get("id", "local"))
            self.cb_target_node.addItem(f"{dot} {n.get('name', val)}{tag}", val)
            tel = n.get("telemetry") or {}
            cpu = tel.get("cpu_pct")
            st_txt = f"онлайн · CPU {cpu:.0f}%" if (n.get("online") and cpu is not None) else ("онлайн" if n.get("online") else "не в сети")
            lines.append(f"{dot} {n.get('name', val)}: {st_txt}")
        if len(self._nodes) > 1:
            self.cb_target_node.addItem("◎ Все устройства", "all")
        idx = self.cb_target_node.findData(self._target_device)
        if idx >= 0:
            self.cb_target_node.setCurrentIndex(idx)
        self.cb_target_node.blockSignals(False)
        self.lbl_nodes_summary.setText("\n".join(lines) if lines else f"● {self._node_name}: онлайн")
        self._refresh_meta_pill()

    def _on_qwen_test_result(self, ok: bool, ms: float, detail: str) -> None:
        if ok:
            self.lbl_qwen_status.setText(f"✓ Qwen 4 онлайн: {detail} ({ms:.0f} мс)")
        else:
            self.lbl_qwen_status.setText(f"✕ Недоступен ({detail}) — работает резерв Gemini/Groq.")

    def _on_telemetry_data(self, d: dict) -> None:
        cpu = float(d.get("cpu_pct", 0.0))
        ram_used = float(d.get("ram_used_gb", 0.0))
        ram_tot = float(d.get("ram_total_gb", 16.0))
        batt = d.get("battery_pct")
        parts = [f"CPU {cpu:.0f}%", f"RAM {ram_used:.1f}/{ram_tot:.0f} ГБ"]
        if batt is not None:
            parts.append(f"ЗАРЯД {batt}%")
        parts.append(f"ОТКЛИК {self._last_ping_text}")
        self.sys_strip_lbl.setText("   ·   ".join(parts))

    def _on_state(self, state: str) -> None:
        self._state = state
        self.orb.set_state(state)
        self.state_tag_lbl.setText(_STATE_LABELS_RU.get(state, "ГОТОВ"))
        if state == "CONFIRM":
            self._accent_color, hex_c, rgb = QColor(255, 76, 94), "#FF4C5E", (255, 76, 94)
        elif state == "PROCESSING":
            self._accent_color, hex_c, rgb = QColor(255, 184, 56), "#FFB838", (255, 184, 56)
        elif state == "LISTENING":
            self._accent_color, hex_c, rgb = QColor(54, 240, 168), "#36F0A8", (54, 240, 168)
        elif state == "MUTED":
            self._accent_color, hex_c, rgb = QColor(115, 138, 156), "#8CA6B8", (115, 138, 156)
        else:
            hex_c = str(self._unified_theme["accent"])
            rgb = hex_to_rgb_tuple(hex_c)
            self._accent_color = QColor(*rgb)

        r, g, b = rgb
        self.state_tag_lbl.setStyleSheet(
            f"color: {hex_c}; font-size: 10px; font-weight: 700; letter-spacing: 1.4px; "
            f"border: 1px solid rgba({r},{g},{b},145); background: rgba({r},{g},{b},26); "
            f"border-radius: 7px; padding: 2px 7px;"
        )
        is_answering = state in ("PROCESSING", "SPEAKING")
        self.btn_stop.setProperty("busy", "true" if is_answering else "false")
        self.btn_stop.style().unpolish(self.btn_stop)
        self.btn_stop.style().polish(self.btn_stop)
        self._sync_background_indicators()
        self.update()

    def _on_tool_status(self, phase: str, tool_name: str) -> None:
        if phase == "start":
            label = TOOL_LABELS_RU.get(tool_name, tool_name)
            self._active_tool_label = label
            self.tool_badge_lbl.setText(f"{label}…")
            self.tool_badge_lbl.setVisible(True)
            self._append_log("Действие", label)
        else:
            self._active_tool_label = ""
            self.tool_badge_lbl.setVisible(False)
        self._sync_background_indicators()

    def _is_backgrounded(self) -> bool:
        return (not self.isVisible()) or self.isMinimized()

    def _current_activity_text(self) -> str:
        if self._active_tool_label:
            return self._active_tool_label
        return {
            "PROCESSING": "Обрабатываю запрос…",
            "LISTENING": "Слушаю вас, сэр…",
            "SPEAKING": "Отвечаю…",
            "CONFIRM": "Требуется подтверждение",
            "MUTED": "Микрофон выключен",
            "STANDBY": "Готов к работе",
        }.get(self._state, "Готов")

    def _sync_background_indicators(self) -> None:
        is_working = self._state in ("PROCESSING", "LISTENING", "SPEAKING", "CONFIRM") or bool(self._active_tool_label)
        self.tray.setToolTip(f"J.A.R.V.I.S. — {self._current_activity_text()}")

        if is_working:
            if not self._live_timer.isActive():
                self._live_timer.start()
            if self._is_backgrounded() and not self._compact_mode and not self._has_dynamic_island:
                self.status_pill.update_activity(
                    self._state, self._accent_color, self._icon_angle, self._current_activity_text()
                )
                self.status_pill.show_active()
            else:
                self.status_pill.hide()
        else:
            self._live_timer.stop()
            self._update_icons_once()
            if self.status_pill.isVisible():
                self.status_pill.update_activity(
                    self._state, self._accent_color, self._icon_angle, self._current_activity_text()
                )
                self.status_pill.schedule_hide(1400)

    def _tick_live_indicators(self) -> None:
        self._icon_angle = (self._icon_angle + 18.0) % 360.0
        self._update_icons_once()
        if self._is_backgrounded() and not self._compact_mode and not self._has_dynamic_island:
            self.status_pill.update_activity(
                self._state, self._accent_color, self._icon_angle, self._current_activity_text()
            )

    def _update_icons_once(self) -> None:
        icon = render_live_icon(self._state, self._accent_color, self._icon_angle)
        self.tray.setIcon(icon)
        self.setWindowIcon(icon)

    def _on_user_text(self, text: str) -> None:
        self._stream_buf = ""
        self.user_echo_lbl.setText(f"Вы: {text}")
        self.user_echo_lbl.setVisible(True)
        self.reply_lbl.setText("…")
        self._append_log("Вы", text)

    def _on_assistant_chunk(self, delta: str) -> None:
        self._stream_buf += delta
        d = self._stream_buf.strip()
        self.reply_lbl.setText(d if len(d) <= 170 else d[:167] + "…")

    def _on_assistant_done(self, full_text: str) -> None:
        cleaned = full_text.strip()
        self.reply_lbl.setText(cleaned if len(cleaned) <= 170 else cleaned[:167] + "…")
        self._append_log("Джарвис", cleaned)
        self._stream_buf = ""
        if self._drawer_mode != "chat":
            self._unread_chat = True
            self.btn_chat_plaque.setText("💬 Чат •")

    def _on_latency(self, ms: float, _tier: str) -> None:
        self._last_ping_text = f"{ms:.0f} мс"

    def _on_safety_requested(self, confirm_id: str, action: str, details: str) -> None:
        self._pending_confirm_id = confirm_id
        self.safety_lbl.setText(f"Подтвердите: {details}")
        if self._compact_mode:
            self.toggle_compact_mode()
        self.safety_frame.setVisible(True)
        self._restore_from_tray()

    def _on_safety_cleared(self) -> None:
        self._pending_confirm_id = None
        self.safety_frame.setVisible(False)

    def _approve_safety(self) -> None:
        if self._pending_confirm_id:
            self.bridge.resolve_safety(self._pending_confirm_id, True)

    def _deny_safety(self) -> None:
        if self._pending_confirm_id:
            self.bridge.resolve_safety(self._pending_confirm_id, False)

    def _on_tts_engine_changed(self, name: str) -> None:
        self.btn_tts.setText("Голос: Офлайн (Piper)" if name == "piper" else "Голос: Облако (Edge)")

    def _on_tts_muted_changed(self, muted: bool) -> None:
        self.btn_mute_tts.setProperty("active", "false" if muted else "true")
        self.btn_mute_tts.setText("Звук: Выкл" if muted else "Звук: Вкл")
        self.btn_mute_tts.style().unpolish(self.btn_mute_tts)
        self.btn_mute_tts.style().polish(self.btn_mute_tts)

    def _on_mic_changed(self, active: bool) -> None:
        self.btn_mic.setProperty("active", "true" if active else "false")
        self.btn_mic.setText("Мик: Вкл" if active else "Мик: Выкл")
        self.btn_mic.style().unpolish(self.btn_mic)
        self.btn_mic.style().polish(self.btn_mic)

    def _on_wake_mode_changed(self, required: bool) -> None:
        self._wake_required = bool(required)
        self.orb.set_wake_active(self._wake_required)
        self.btn_wake_mode.setText("По слову «Джарвис»" if self._wake_required else "Свободный режим")
        self.btn_wake_mode.setProperty("active", "true" if self._wake_required else "false")
        self.btn_wake_mode.style().unpolish(self.btn_wake_mode)
        self.btn_wake_mode.style().polish(self.btn_wake_mode)

    def _toggle_hud_visibility(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self._restore_from_tray()

    def _hide_for_gui_action(self) -> None:
        if self.isVisible():
            self.hide()

    def _append_log(self, who: str, text: str) -> None:
        accent = str(self._unified_theme.get("accent", "#29d3ff"))
        color = accent if who == "Джарвис" else ("#FFD066" if who == "Действие" else "#9DC8E0")
        safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.log_feed.append(f'<p style="margin:4px 0;"><span style="color:{color}"><b>{who}:</b></span> {safe}</p>')

    def _submit_input(self) -> None:
        txt = self.cmd_input.text().strip()
        if not txt:
            return
        self.cmd_input.push_history(txt)
        self.cmd_input.clear()
        self.bridge.send_text(txt)

    def _on_escape(self) -> None:
        if self._drawer_mode is not None:
            self._set_drawer(None)
            return
        self.bridge.stop_response()
        self.cmd_input.clear()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._toggle_hud_visibility()

    def _restore_from_tray(self) -> None:
        self.status_pill.hide()
        self.showNormal()
        if self._is_fullscreen_hud and not self._compact_mode:
            self._apply_fullscreen_geometry()
        elif not self._compact_mode:
            self._apply_windowed_geometry()
        self.show()
        self.raise_()
        self.activateWindow()

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            self._sync_background_indicators()
        super().changeEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self.isMinimized():
            self.status_pill.hide()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._sync_background_indicators()

    def _quit_app(self) -> None:
        self._live_timer.stop()
        self._clock_timer.stop()
        self.status_pill.hide()
        self.tray.hide()
        self.bridge.shutdown()
        QApplication.quit()

    def closeEvent(self, event) -> None:
        event.ignore()
        self.hide()
