"""Futuristic Holographic Desktop HUD for J.A.R.V.I.S. — responsive for 1200x714 (1920x1200@1.6x) Omarchy displays."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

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

from jarvis.ui.bridge import JarvisDesktopBridge
from jarvis.ui.orb_widget import THEME_COLORS, JarvisOrbWidget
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
    "MUTED": "МИКРОФОН ВЫКЛ",
}


def _build_stylesheet(accent_hex: str, r: int, g: int, b: int) -> str:
    return f"""
QWidget {{
    color: #E4F5FF;
    font-family: "Inter", "Noto Sans", "DejaVu Sans", sans-serif;
}}
QLabel#BrandLabel {{
    color: {accent_hex};
    font-family: "JetBrains Mono", "Inter", sans-serif;
    font-size: 17px;
    font-weight: 700;
    letter-spacing: 3px;
}}
QLabel#HudSubTag {{
    color: rgba(155, 212, 238, 150);
    font-family: "JetBrains Mono", monospace;
    font-size: 10px;
    letter-spacing: 1.5px;
}}
QLabel#ClockLabel {{
    color: #EBF9FF;
    font-family: "JetBrains Mono", monospace;
    font-size: 13px;
    font-weight: 600;
    letter-spacing: 1.4px;
}}
QLabel#PanelTitle {{
    color: {accent_hex};
    font-family: "JetBrains Mono", "Inter", sans-serif;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 1.8px;
}}
QLabel#UserEchoLabel {{
    color: rgba(168, 216, 240, 195);
    font-size: 13px;
}}
QLabel#ReplyCaptionLabel {{
    color: #FFFFFF;
    font-size: 17px;
    font-weight: 500;
}}
QLabel#SysStripLabel {{
    color: rgba(182, 224, 244, 200);
    font-family: "JetBrains Mono", monospace;
    font-size: 11px;
    letter-spacing: 0.6px;
}}
QLabel#CfgKey {{
    color: rgba(182, 222, 242, 200);
    font-size: 11px;
    font-weight: 600;
}}
QFrame#CardPanel {{
    background: rgba(7, 15, 26, 188);
    border: 1px solid rgba({r}, {g}, {b}, 72);
    border-radius: 14px;
}}
QFrame#SysStrip {{
    background: rgba(6, 14, 24, 180);
    border: 1px solid rgba({r}, {g}, {b}, 64);
    border-radius: 10px;
}}
QFrame#SafetyFrame {{
    background: rgba(46, 20, 6, 235);
    border: 1px solid rgba(255, 166, 36, 220);
    border-radius: 12px;
}}
QScrollArea#CfgScroll {{
    background: transparent;
    border: none;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 6px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: rgba({r}, {g}, {b}, 110);
    border-radius: 3px;
    min-height: 24px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QPushButton#TopBtn {{
    background: rgba(9, 20, 34, 195);
    border: 1px solid rgba({r}, {g}, {b}, 75);
    border-radius: 8px;
    color: #D8F0FC;
    font-size: 12px;
    font-weight: 600;
    padding: 5px 12px;
    min-height: 28px;
}}
QPushButton#TopBtn:hover {{
    border: 1px solid {accent_hex};
    background: rgba({r}, {g}, {b}, 48);
    color: #FFFFFF;
}}
QPushButton#TopBtn[active="true"] {{
    border: 1px solid {accent_hex};
    background: rgba({r}, {g}, {b}, 62);
    color: #FFFFFF;
}}
QPushButton#ControlBtn {{
    background: rgba(9, 20, 34, 200);
    border: 1px solid rgba({r}, {g}, {b}, 72);
    border-radius: 9px;
    color: #C8E6F5;
    font-size: 12px;
    font-weight: 600;
    padding: 5px 12px;
    min-height: 32px;
}}
QPushButton#ControlBtn:hover {{
    border: 1px solid {accent_hex};
    background: rgba({r}, {g}, {b}, 38);
    color: #FFFFFF;
}}
QPushButton#ControlBtn[active="true"] {{
    border: 1px solid {accent_hex};
    background: rgba({r}, {g}, {b}, 50);
    color: #FFFFFF;
}}
QPushButton#SendBtn {{
    background: rgba({r}, {g}, {b}, 68);
    border: 1px solid {accent_hex};
    border-radius: 9px;
    color: #FFFFFF;
    font-size: 12px;
    font-weight: 700;
    padding: 6px 16px;
    min-height: 34px;
}}
QPushButton#SendBtn:hover {{
    background: rgba({r}, {g}, {b}, 118);
}}
QPushButton#StopBtn {{
    background: rgba(56, 16, 14, 195);
    border: 1px solid rgba(255, 102, 74, 165);
    border-radius: 9px;
    color: #FFC6BA;
    font-size: 12px;
    font-weight: 700;
    padding: 6px 15px;
    min-height: 34px;
}}
QPushButton#StopBtn:hover {{
    background: rgba(235, 68, 48, 195);
    border: 1px solid #FF9280;
    color: #FFFFFF;
}}
QPushButton#StopBtn[busy="true"] {{
    background: rgba(238, 60, 40, 235);
    border: 1.5px solid #FFA594;
    color: #FFFFFF;
}}
QPushButton#ShutdownBtn {{
    background: rgba(74, 12, 24, 210);
    border: 1px solid rgba(255, 72, 98, 190);
    border-radius: 9px;
    color: #FFD0D8;
    font-size: 12px;
    font-weight: 700;
    padding: 5px 14px;
    min-height: 32px;
}}
QPushButton#ShutdownBtn:hover {{
    background: rgba(224, 36, 68, 240);
    border: 1px solid #FF98A8;
    color: #FFFFFF;
}}
QPushButton#SmallAction {{
    background: rgba(10, 22, 36, 175);
    border: 1px solid rgba({r}, {g}, {b}, 68);
    border-radius: 7px;
    color: #BCE0F2;
    font-size: 11px;
    font-weight: 600;
    padding: 3px 9px;
}}
QPushButton#SmallAction:hover {{
    border: 1px solid {accent_hex};
    color: #FFFFFF;
}}
QPushButton#SafetyApprove {{
    background: rgba(34, 178, 112, 165);
    border: 1px solid #36F0A8;
    border-radius: 8px;
    color: #FFFFFF;
    font-size: 12px;
    font-weight: 700;
    padding: 6px 14px;
}}
QPushButton#SafetyApprove:hover {{
    background: rgba(34, 200, 126, 225);
}}
QPushButton#SafetyDeny {{
    background: rgba(66, 16, 22, 215);
    border: 1px solid rgba(255, 92, 92, 190);
    border-radius: 8px;
    color: #FFD0D0;
    font-size: 12px;
    font-weight: 700;
    padding: 6px 14px;
}}
QPushButton#SafetyDeny:hover {{
    background: rgba(224, 52, 64, 225);
    color: #FFFFFF;
}}
QLineEdit#CmdInput {{
    background: rgba(6, 15, 26, 225);
    border: 1px solid rgba({r}, {g}, {b}, 95);
    border-bottom: 2px solid rgba({r}, {g}, {b}, 175);
    border-radius: 9px;
    color: #F4FBFF;
    font-size: 13px;
    padding: 6px 12px;
    min-height: 34px;
}}
QLineEdit#CmdInput:focus {{
    border: 1px solid {accent_hex};
    border-bottom: 2px solid {accent_hex};
}}
QLineEdit#CfgEdit {{
    background: rgba(6, 15, 26, 215);
    border: 1px solid rgba({r}, {g}, {b}, 90);
    border-radius: 7px;
    color: #F0FAFF;
    font-size: 12px;
    padding: 5px 8px;
}}
QComboBox#CfgCombo, QSpinBox#CfgSpin {{
    background: rgba(6, 15, 26, 215);
    border: 1px solid rgba({r}, {g}, {b}, 90);
    border-radius: 7px;
    color: #E8FAFF;
    font-size: 11px;
    padding: 4px 7px;
}}
QComboBox#CfgCombo QAbstractItemView {{
    background: #081322;
    color: #E8FAFF;
    selection-background-color: rgba({r}, {g}, {b}, 105);
}}
QSlider::groove:horizontal {{
    height: 4px;
    border-radius: 2px;
    background: rgba({r}, {g}, {b}, 75);
}}
QSlider::handle:horizontal {{
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
    background: {accent_hex};
    border: 1.5px solid #FFFFFF;
}}
QTextEdit#LogFeed {{
    background: transparent;
    border: none;
    color: #DDF2FC;
    font-size: 12.5px;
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
    """Futuristic Holographic Desktop HUD optimized to fit cleanly on 1200x714 (1920x1200@1.6x) monitors."""

    WINDOWED_W = 1040
    WINDOWED_H = 640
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
        self._has_dynamic_island = (
            Path.home() / ".config/omarchy/plugins/io.github.ofa14-prog.dynamic-island/Island.qml"
        ).exists()

        snap = bridge.get_settings_snapshot()
        self._theme = snap["theme"]
        self._glass_opacity = int(snap["opacity"])
        self._always_on_top = bool(snap["always_on_top"])
        self._state = "STANDBY"
        self._accent_color = QColor(*THEME_COLORS.get(self._theme, THEME_COLORS["cyan"])["primary"])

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
        self.setMinimumSize(520, 480)
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
        if self._always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        if icon_path and icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self._build_ui(snap)
        self._apply_theme_visuals(self._theme)
        self._setup_tray()
        self._connect_signals()
        self._apply_windowed_geometry()
        self._update_clock()
        self._clock_timer.start()
        if start_hidden:
            self.hide()

        QShortcut(QKeySequence("Escape"), self).activated.connect(self._on_escape)
        QShortcut(QKeySequence("F11"), self).activated.connect(self._toggle_fullscreen_windowed)
        QShortcut(QKeySequence("Ctrl+,"), self).activated.connect(self._toggle_settings)

    def _build_ui(self, snap: dict) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 16)
        root.setSpacing(10)

        # ── 1. FUTURISTIC TOP HUD HEADER ──────────────────────────────────
        self.top_bar = QWidget(self)
        top_lay = QHBoxLayout(self.top_bar)
        top_lay.setContentsMargins(2, 0, 2, 2)
        top_lay.setSpacing(8)

        self.brand_lbl = QLabel("J.A.R.V.I.S.")
        self.brand_lbl.setObjectName("BrandLabel")
        top_lay.addWidget(self.brand_lbl)

        self.state_tag_lbl = QLabel("ГОТОВ")
        top_lay.addWidget(self.state_tag_lbl)

        self.hud_sub_lbl = QLabel("NEURAL HUD")
        self.hud_sub_lbl.setObjectName("HudSubTag")
        top_lay.addWidget(self.hud_sub_lbl)

        top_lay.addStretch(1)

        self.clock_lbl = QLabel("00:00")
        self.clock_lbl.setObjectName("ClockLabel")
        top_lay.addWidget(self.clock_lbl)

        top_lay.addStretch(1)

        self.btn_cfg = QPushButton("Настройки")
        self.btn_cfg.setObjectName("TopBtn")
        self.btn_cfg.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cfg.setToolTip("Настройки интерфейса и голоса (Ctrl+,)")
        self.btn_cfg.clicked.connect(self._toggle_settings)
        top_lay.addWidget(self.btn_cfg)

        self.btn_full = QPushButton("Весь экран")
        self.btn_full.setObjectName("TopBtn")
        self.btn_full.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_full.setToolTip("Полноэкранный режим (F11)")
        self.btn_full.clicked.connect(self._toggle_fullscreen_windowed)
        top_lay.addWidget(self.btn_full)

        self.btn_hide = QPushButton("В чёлку")
        self.btn_hide.setObjectName("TopBtn")
        self.btn_hide.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_hide.setToolTip("Свернуть окно в Dynamic Island и трей (Джарвис продолжит слушать)")
        self.btn_hide.clicked.connect(self.hide)
        top_lay.addWidget(self.btn_hide)

        root.addWidget(self.top_bar)

        # ── 2. MAIN RESPONSIVE 2-COLUMN HOLOGRAPHIC DECK ──────────────────
        self.body_row = QHBoxLayout()
        self.body_row.setContentsMargins(0, 2, 0, 2)
        self.body_row.setSpacing(14)

        # 2A. LEFT/CENTER: HOLOGRAPHIC ARC REACTOR + LIVE CAPTION + TELEMETRY STRIP
        self.center_col = QWidget(self)
        self.center_col.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        c_lay = QVBoxLayout(self.center_col)
        c_lay.setContentsMargins(2, 0, 2, 0)
        c_lay.setSpacing(8)

        self.orb = JarvisOrbWidget(self.center_col)
        self.orb.setMinimumSize(210, 210)
        self.orb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.orb.set_theme(self._theme)
        self.orb.set_wake_active(bool(snap["require_wake_word"]))
        self.orb.clicked.connect(self.bridge.interrupt_or_toggle)
        c_lay.addWidget(self.orb, stretch=1)

        self.caption_box = QWidget(self.center_col)
        cap_lay = QVBoxLayout(self.caption_box)
        cap_lay.setContentsMargins(10, 0, 10, 2)
        cap_lay.setSpacing(4)

        self.user_echo_lbl = QLabel("")
        self.user_echo_lbl.setObjectName("UserEchoLabel")
        self.user_echo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.user_echo_lbl.setWordWrap(True)
        cap_lay.addWidget(self.user_echo_lbl)

        self.reply_lbl = QLabel("Скажите «Джарвис» или введите команду ниже.")
        self.reply_lbl.setObjectName("ReplyCaptionLabel")
        self.reply_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.reply_lbl.setWordWrap(True)
        self.reply_lbl.setMaximumHeight(74)
        self.reply_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        cap_lay.addWidget(self.reply_lbl)

        self.tool_badge_lbl = QLabel("")
        self.tool_badge_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tool_badge_lbl.setStyleSheet(
            "color: rgba(110, 232, 255, 235); font-size: 12px; font-weight: 600;"
        )
        self.tool_badge_lbl.setVisible(False)
        cap_lay.addWidget(self.tool_badge_lbl)

        c_lay.addWidget(self.caption_box)

        # Safety Confirmation Banner
        self.safety_frame = QFrame(self.center_col)
        self.safety_frame.setObjectName("SafetyFrame")
        self.safety_frame.setVisible(False)
        s_lay = QHBoxLayout(self.safety_frame)
        s_lay.setContentsMargins(12, 8, 12, 8)
        s_lay.setSpacing(8)

        self.safety_lbl = QLabel("")
        self.safety_lbl.setStyleSheet("color: #FFE0A3; font-size: 12px; font-weight: 500;")
        self.safety_lbl.setWordWrap(True)
        s_lay.addWidget(self.safety_lbl, stretch=1)

        self.btn_approve = QPushButton("Подтвердить")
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

        # Compact futuristic telemetry bar
        self.sys_strip = QFrame(self.center_col)
        self.sys_strip.setObjectName("SysStrip")
        strip_lay = QHBoxLayout(self.sys_strip)
        strip_lay.setContentsMargins(12, 6, 12, 6)
        self.sys_strip_lbl = QLabel("CPU —  ·  RAM —  ·  ОТКЛИК —")
        self.sys_strip_lbl.setObjectName("SysStripLabel")
        self.sys_strip_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        strip_lay.addWidget(self.sys_strip_lbl, stretch=1)
        c_lay.addWidget(self.sys_strip)

        self.body_row.addWidget(self.center_col, stretch=1)

        # 2B. RIGHT HOLOGRAPHIC PANEL: DIALOG HISTORY <-> SCROLLABLE SETTINGS
        self.right_wing = QFrame(self)
        self.right_wing.setObjectName("CardPanel")
        self.right_wing.setMinimumWidth(240)
        self.right_wing.setMaximumWidth(360)
        self.right_wing.setFixedWidth(320)
        rw_lay = QVBoxLayout(self.right_wing)
        rw_lay.setContentsMargins(14, 12, 14, 12)
        rw_lay.setSpacing(8)

        self.right_stack = QStackedWidget(self.right_wing)

        log_page = QWidget()
        lp_lay = QVBoxLayout(log_page)
        lp_lay.setContentsMargins(0, 0, 0, 0)
        lp_lay.setSpacing(8)

        log_hdr_row = QHBoxLayout()
        hdr_r = QLabel("ДИАЛОГ")
        hdr_r.setObjectName("PanelTitle")
        log_hdr_row.addWidget(hdr_r, stretch=1)

        btn_clear = QPushButton("Очистить")
        btn_clear.setObjectName("SmallAction")
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.clicked.connect(lambda: self.log_feed.clear())
        log_hdr_row.addWidget(btn_clear)
        lp_lay.addLayout(log_hdr_row)

        self.log_feed = QTextEdit(log_page)
        self.log_feed.setObjectName("LogFeed")
        self.log_feed.setReadOnly(True)
        lp_lay.addWidget(self.log_feed, stretch=1)
        self.right_stack.addWidget(log_page)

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

        # ── 3. BOTTOM 2-ROW CONTROL DECK (NEVER OVERFLOWS 1200PX!) ────────
        self.bottom_bar = QWidget(self)
        bot_root = QVBoxLayout(self.bottom_bar)
        bot_root.setContentsMargins(2, 2, 2, 0)
        bot_root.setSpacing(8)

        # Row 1: Command input + Send + Stop
        input_row = QHBoxLayout()
        input_row.setSpacing(8)

        self.cmd_input = CommandLineEdit(self)
        self.cmd_input.setObjectName("CmdInput")
        self.cmd_input.setPlaceholderText("Напишите команду, например: «Открой Телеграм» или скажите «Джарвис»...")
        self.cmd_input.returnPressed.connect(self._submit_input)
        input_row.addWidget(self.cmd_input, stretch=1)

        self.btn_send = QPushButton("Отправить")
        self.btn_send.setObjectName("SendBtn")
        self.btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_send.clicked.connect(self._submit_input)
        input_row.addWidget(self.btn_send)

        self.btn_stop = QPushButton("Стоп")
        self.btn_stop.setObjectName("StopBtn")
        self.btn_stop.setProperty("busy", "false")
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.setToolTip("Мгновенно остановить текущий ответ и озвучку (Esc)")
        self.btn_stop.clicked.connect(self.bridge.stop_response)
        input_row.addWidget(self.btn_stop)

        bot_root.addLayout(input_row)

        # Row 2: Compact toggles + Power Off AI button
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(8)

        self.btn_mic = QPushButton("Микрофон: Вкл")
        self.btn_mic.setObjectName("ControlBtn")
        self.btn_mic.setProperty("active", "true")
        self.btn_mic.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mic.clicked.connect(self.bridge.toggle_mic)
        ctrl_row.addWidget(self.btn_mic)

        wk_name = str(snap["wake_word"]).capitalize()
        self.btn_wake_quick = QPushButton(
            f"«{wk_name}»: Вкл" if snap["require_wake_word"] else f"«{wk_name}»: Выкл"
        )
        self.btn_wake_quick.setObjectName("ControlBtn")
        self.btn_wake_quick.setProperty("active", "true" if snap["require_wake_word"] else "false")
        self.btn_wake_quick.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_wake_quick.clicked.connect(self.bridge.toggle_wake_word)
        ctrl_row.addWidget(self.btn_wake_quick)

        self.btn_mute_tts = QPushButton("Озвучка: Вкл")
        self.btn_mute_tts.setObjectName("ControlBtn")
        self.btn_mute_tts.setProperty("active", "true")
        self.btn_mute_tts.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mute_tts.clicked.connect(self.bridge.toggle_tts_mute)
        ctrl_row.addWidget(self.btn_mute_tts)

        ctrl_row.addStretch(1)

        self.btn_power_off = QPushButton("Выключить ИИ")
        self.btn_power_off.setObjectName("ShutdownBtn")
        self.btn_power_off.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_power_off.setToolTip("Полностью остановить и выключить всю нейронку J.A.R.V.I.S.")
        self.btn_power_off.clicked.connect(self._quit_app)
        ctrl_row.addWidget(self.btn_power_off)

        bot_root.addLayout(ctrl_row)
        root.addWidget(self.bottom_bar)

    def _build_settings_panel(self, container: QWidget, snap: dict) -> None:
        lay = QVBoxLayout(container)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(10)

        hdr_row = QHBoxLayout()
        hdr = QLabel("НАСТРОЙКИ")
        hdr.setObjectName("PanelTitle")
        hdr_row.addWidget(hdr, stretch=1)
        btn_back = QPushButton("К диалогу")
        btn_back.setObjectName("SmallAction")
        btn_back.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_back.clicked.connect(self._toggle_settings)
        hdr_row.addWidget(btn_back)
        lay.addLayout(hdr_row)

        lbl_th = QLabel("Цвет голограммы")
        lbl_th.setObjectName("CfgKey")
        lay.addWidget(lbl_th)

        sw_grid = QGridLayout()
        sw_grid.setSpacing(5)
        themes = (
            ("cyan", "Неон"),
            ("gold", "Золото"),
            ("crimson", "Алый"),
            ("emerald", "Изумруд"),
            ("ice", "Лёд"),
        )
        for idx, (key, label) in enumerate(themes):
            hx = THEME_COLORS[key]["hex"]
            btn = QPushButton(label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                f"background: rgba(8,16,28,210); border: 1px solid {hx}; border-radius: 7px; "
                f"color: {hx}; font-size: 11px; font-weight: 600; padding: 4px 6px;"
            )
            btn.clicked.connect(lambda _checked=False, k=key: self._apply_theme_visuals(k))
            sw_grid.addWidget(btn, idx // 3, idx % 3)
        lay.addLayout(sw_grid)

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

        lbl_wk = QLabel("Активация по слову")
        lbl_wk.setObjectName("CfgKey")
        lay.addWidget(lbl_wk)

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
        act_row.setSpacing(8)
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

    def _apply_windowed_geometry(self) -> None:
        self._is_fullscreen_hud = False
        self.btn_full.setText("Весь экран")
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            # Strictly clamp within available display geometry (1200x714 on 1920x1200@1.6x)
            w = min(self.WINDOWED_W, max(760, geo.width() - 48))
            h = min(self.WINDOWED_H, max(520, geo.height() - 40))
            self.resize(w, h)
            self.move(geo.x() + (geo.width() - w) // 2, geo.y() + (geo.height() - h) // 2)
        else:
            self.resize(self.WINDOWED_W, self.WINDOWED_H)

    def _apply_fullscreen_geometry(self) -> None:
        self._is_fullscreen_hud = True
        self.btn_full.setText("Окно")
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
        self.clock_lbl.setText(f"{now:%H:%M:%S} · {now.day:02d} {_MONTHS_RU[now.month]}")

    def _apply_theme_visuals(self, theme_key: str) -> None:
        th = THEME_COLORS.get(theme_key, THEME_COLORS["cyan"])
        r, g, b = th["primary"]
        self._theme = theme_key
        col = QColor(r, g, b)
        if self._state not in ("LISTENING", "PROCESSING", "CONFIRM", "MUTED"):
            self._accent_color = col
            self.state_tag_lbl.setStyleSheet(
                f"color: {th['hex']}; font-family: 'JetBrains Mono', monospace; font-size: 10px; "
                f"font-weight: 700; letter-spacing: 1.4px; border: 1px solid rgba({r},{g},{b},145); "
                f"background: rgba({r},{g},{b},26); border-radius: 8px; padding: 3px 8px;"
            )
        self.orb.set_theme(theme_key)
        self.setStyleSheet(_build_stylesheet(th["hex"], r, g, b))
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
        self.right_stack.setCurrentIndex(0)
        self.btn_cfg.setProperty("active", "false")
        self.btn_cfg.style().unpolish(self.btn_cfg)
        self.btn_cfg.style().polish(self.btn_cfg)
        self.reply_lbl.setText(
            f"Настройки сохранены, {payload['user_title']}." if payload["user_title"] else "Настройки сохранены."
        )

    def _toggle_settings(self) -> None:
        if self._compact_mode:
            self.toggle_compact_mode()
        opening = self.right_stack.currentIndex() == 0
        self.right_stack.setCurrentIndex(1 if opening else 0)
        self.btn_cfg.setProperty("active", "true" if opening else "false")
        self.btn_cfg.style().unpolish(self.btn_cfg)
        self.btn_cfg.style().polish(self.btn_cfg)

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(self)
        if self._icon_path and self._icon_path.exists():
            self.tray.setIcon(QIcon(str(self._icon_path)))
        self.tray.setToolTip("J.A.R.V.I.S.")

        menu = QMenu()
        for label, cb in (
            ("Открыть окно J.A.R.V.I.S.", self._restore_from_tray),
            ("Настройки", self._open_settings_from_tray),
            ("Микрофон Вкл/Выкл", self.bridge.toggle_mic),
            ("Сменить голос (Офлайн / Облако)", self.bridge.toggle_tts_engine),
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
        self.bridge.show_hud_requested.connect(self._restore_from_tray)
        self.bridge.hide_hud_requested.connect(self._hide_for_gui_action)
        self.bridge.toggle_hud_requested.connect(self._toggle_hud_visibility)
        self.bridge.shutdown_requested.connect(self._quit_app)
        self.bridge.ready.connect(self._on_ready)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        alpha_scale = self._glass_opacity / 100.0
        ac = self._accent_color

        if self._compact_mode:
            r = min(w, h) * 0.46
            p.setPen(QPen(QColor(ac.red(), ac.green(), ac.blue(), 120), 1.6))
            p.setBrush(QColor(6, 12, 22, int(235 * alpha_scale)))
            p.drawEllipse(QPointF(w * 0.5, h * 0.5), r, r)
            p.end()
            return

        # Futuristic chamfered/beveled holographic chassis
        m = 3.0
        c = 0.0 if self._is_fullscreen_hud else 16.0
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

        bg_grad = QRadialGradient(QPointF(w * 0.34, h * 0.42), max(w, h) * 0.72)
        bg_grad.setColorAt(0.0, QColor(9, 24, 42, int(246 * alpha_scale)))
        bg_grad.setColorAt(0.50, QColor(5, 13, 24, int(250 * alpha_scale)))
        bg_grad.setColorAt(1.0, QColor(3, 7, 14, int(254 * alpha_scale)))
        p.fillPath(path, bg_grad)

        # Subtle holographic coordinate grid clipped to chassis
        p.save()
        p.setClipPath(path)
        p.setPen(QPen(QColor(ac.red(), ac.green(), ac.blue(), 11), 1.0))
        for x in range(48, w, 48):
            p.drawLine(x, 48, x, h - 88)
        for y in range(64, h - 88, 48):
            p.drawLine(18, y, w - 18, y)
        p.restore()

        # Luminous outer holographic border
        p.setPen(QPen(QColor(ac.red(), ac.green(), ac.blue(), 105), 1.2))
        p.drawPath(path)

        # Thin glowing top & bottom HUD hairline rails
        p.setPen(QPen(QColor(ac.red(), ac.green(), ac.blue(), 58), 1.0))
        p.drawLine(QPointF(20, 50), QPointF(w - 20, 50))
        p.drawLine(QPointF(20, h - 94), QPointF(w - 20, h - 94))

        # 4 Stark-style glowing corner HUD brackets
        p.setPen(QPen(QColor(ac.red(), ac.green(), ac.blue(), 230), 2.2))
        b = 24.0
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
        for w in (self.top_bar, self.right_wing, self.caption_box, self.sys_strip, self.bottom_bar):
            w.setVisible(show_full)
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
            self.setMinimumSize(760, 520)
            self.setMaximumSize(16777215, 16777215)
            self.orb.setMinimumSize(210, 210)
            self.orb.set_compact(False)
            self.layout().setContentsMargins(20, 14, 20, 16)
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

    def _open_settings_from_tray(self) -> None:
        self._restore_from_tray()
        self.right_stack.setCurrentIndex(1)

    def _on_ready(self, greeting: str) -> None:
        self.reply_lbl.setText(greeting)
        self._append_log("Джарвис", greeting)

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
            th = THEME_COLORS.get(self._theme, THEME_COLORS["cyan"])
            self._accent_color, hex_c, rgb = QColor(*th["primary"]), th["hex"], th["primary"]

        r, g, b = rgb
        self.state_tag_lbl.setStyleSheet(
            f"color: {hex_c}; font-family: 'JetBrains Mono', monospace; font-size: 10px; "
            f"font-weight: 700; letter-spacing: 1.4px; border: 1px solid rgba({r},{g},{b},145); "
            f"background: rgba({r},{g},{b},26); border-radius: 8px; padding: 3px 8px;"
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
        self.reply_lbl.setText("…")
        self._append_log("Вы", text)

    def _on_assistant_chunk(self, delta: str) -> None:
        self._stream_buf += delta
        d = self._stream_buf.strip()
        self.reply_lbl.setText(d if len(d) <= 190 else d[:187] + "…")

    def _on_assistant_done(self, full_text: str) -> None:
        cleaned = full_text.strip()
        self.reply_lbl.setText(cleaned if len(cleaned) <= 190 else cleaned[:187] + "…")
        self._append_log("Джарвис", cleaned)
        self._stream_buf = ""

    def _on_latency(self, ms: float, _tier: str) -> None:
        self._last_ping_text = f"{ms:.0f} мс"

    def _on_safety_requested(self, confirm_id: str, action: str, details: str) -> None:
        self._pending_confirm_id = confirm_id
        self.safety_lbl.setText(f"Подтвердите действие: {details}")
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
        self.btn_mute_tts.setText("Озвучка: Выкл" if muted else "Озвучка: Вкл")
        self.btn_mute_tts.style().unpolish(self.btn_mute_tts)
        self.btn_mute_tts.style().polish(self.btn_mute_tts)

    def _on_mic_changed(self, active: bool) -> None:
        self.btn_mic.setProperty("active", "true" if active else "false")
        self.btn_mic.setText("Микрофон: Вкл" if active else "Микрофон: Выкл")
        self.btn_mic.style().unpolish(self.btn_mic)
        self.btn_mic.style().polish(self.btn_mic)

    def _on_wake_mode_changed(self, required: bool) -> None:
        self._wake_required = bool(required)
        self.orb.set_wake_active(self._wake_required)
        wk = (self.ed_wake.text().strip() or "джарвис").capitalize()
        self.btn_wake_quick.setText(f"«{wk}»: Вкл" if self._wake_required else f"«{wk}»: Выкл")
        self.btn_wake_quick.setProperty("active", "true" if self._wake_required else "false")
        self.btn_wake_quick.style().unpolish(self.btn_wake_quick)
        self.btn_wake_quick.style().polish(self.btn_wake_quick)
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
        color = (
            THEME_COLORS.get(self._theme, THEME_COLORS["cyan"])["hex"]
            if who == "Джарвис"
            else ("#FFD066" if who == "Действие" else "#9DC8E0")
        )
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

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self._compact_mode and hasattr(self, "right_wing"):
            w = self.width()
            if w < 700:
                self.right_wing.setFixedWidth(max(220, int(w * 0.42)))
                self.hud_sub_lbl.setVisible(False)
            else:
                self.right_wing.setFixedWidth(min(340, max(280, int(w * 0.31))))
                self.hud_sub_lbl.setVisible(True)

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
