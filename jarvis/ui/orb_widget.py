"""Futuristic Holographic Arc Reactor Orb for J.A.R.V.I.S. — 30 FPS smooth QPainter (0% CPU when hidden)."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from jarvis.core.theme_manager import HEX_COLOR_RE, PRESETS, hex_to_rgb_tuple, resolve_preset_key

THEME_COLORS: dict[str, dict] = {
    "mark7": {"primary": (41, 211, 255), "hex": "#29d3ff"},
    "hulkbuster": {"primary": (255, 181, 71), "hex": "#ffb547"},
    "stealth": {"primary": (52, 211, 153), "hex": "#34d399"},
    "violet": {"primary": (180, 122, 255), "hex": "#b47aff"},
    "crimson": {"primary": (255, 77, 94), "hex": "#ff4d5e"},
    "frost": {"primary": (139, 233, 255), "hex": "#8be9ff"},
    # Legacy aliases preserved for backward compatibility
    "cyan": {"primary": (41, 211, 255), "hex": "#29d3ff"},
    "gold": {"primary": (255, 181, 71), "hex": "#ffb547"},
    "emerald": {"primary": (52, 211, 153), "hex": "#34d399"},
    "ice": {"primary": (139, 233, 255), "hex": "#8be9ff"},
}

STATE_COLORS = {
    "LISTENING": (54, 240, 168),
    "PROCESSING": (255, 184, 56),
    "SPEAKING": (82, 234, 255),
    "CONFIRM": (255, 76, 94),
    "MUTED": (102, 124, 146),
}

STATE_TEXT_RU = {
    "STANDBY": "J.A.R.V.I.S.",
    "LISTENING": "СЛУШАЮ",
    "PROCESSING": "ДУМАЮ",
    "SPEAKING": "ГОВОРЮ",
    "CONFIRM": "ДОСТУП",
    "MUTED": "МИКРОФОН ВЫКЛ",
}


class JarvisOrbWidget(QWidget):
    """Futuristic holographic Arc Reactor orb with orbital telemetry ticks & reactive voice harmonics."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(190, 190)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._state = "STANDBY"
        self._theme = "mark7"
        self._custom_primary: tuple[int, int, int] = (41, 211, 255)
        self._wake_active = True
        self._compact = False
        self._phase = 0.0
        self._target_level = 0.0
        self._smooth_level = 0.0
        self._rgb = [41.0, 211.0, 255.0]

        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_state(self, state: str) -> None:
        self._state = state.upper()
        self._timer.setInterval(33 if self._state in ("LISTENING", "PROCESSING", "SPEAKING") else 50)

    def set_theme(self, theme: str) -> None:
        key = resolve_preset_key(theme)
        if key in PRESETS:
            self._theme = key
            self._custom_primary = hex_to_rgb_tuple(PRESETS[key]["accent"])
        elif theme in THEME_COLORS:
            self._theme = theme
            self._custom_primary = THEME_COLORS[theme]["primary"]

    def set_accent_hex(self, accent_hex: str) -> None:
        """Apply ANY unified hex accent color (synced live with PhoneBox & Mesh)."""
        if accent_hex and HEX_COLOR_RE.match(accent_hex):
            self._custom_primary = hex_to_rgb_tuple(accent_hex)

    def set_wake_active(self, active: bool) -> None:
        self._wake_active = bool(active)

    def set_audio_level(self, level: float) -> None:
        clamped = max(0.0, min(1.0, float(level)))
        if clamped > self._target_level:
            self._target_level = clamped
        else:
            self._target_level = self._target_level * 0.72 + clamped * 0.28

    def set_compact(self, compact: bool) -> None:
        self._compact = compact

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def _target_rgb(self) -> tuple[int, int, int]:
        if self._state in ("STANDBY", "SPEAKING"):
            return self._custom_primary
        return STATE_COLORS.get(self._state, self._custom_primary)

    def _tick(self) -> None:
        speed = (
            0.095 if self._state == "PROCESSING"
            else 0.078 if self._state == "SPEAKING"
            else 0.065 if self._state == "LISTENING"
            else 0.026
        )
        self._phase = (self._phase + speed) % (math.pi * 200.0)

        target = (
            0.36 + 0.28 * abs(math.sin(self._phase * 3.1))
            if self._state == "SPEAKING"
            else (0.24 + 0.15 * abs(math.sin(self._phase * 2.5)) if self._state == "PROCESSING" else self._target_level)
        )
        self._smooth_level = self._smooth_level * 0.72 + target * 0.28
        self._target_level *= 0.84

        tr, tg, tb = self._target_rgb()
        self._rgb[0] += (tr - self._rgb[0]) * 0.18
        self._rgb[1] += (tg - self._rgb[1]) * 0.18
        self._rgb[2] += (tb - self._rgb[2]) * 0.18
        self.update()

    def _col(self, alpha_f: float) -> QColor:
        return QColor(
            int(self._rgb[0]),
            int(self._rgb[1]),
            int(self._rgb[2]),
            max(0, min(255, int(alpha_f * 255))),
        )

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w, h = self.width(), self.height()
        cx, cy = w * 0.5, h * 0.5
        base_r = min(w, h) * 0.34
        sc = max(0.85, min(1.6, base_r / 88.0))
        pulse = 1.0 + self._smooth_level * 0.12 + math.sin(self._phase * 1.4) * 0.02

        # 1. Deep Atmospheric Holographic Halo
        halo_r = base_r * 1.46 * pulse
        halo = QRadialGradient(QPointF(cx, cy), halo_r)
        halo.setColorAt(0.0, self._col(0.36))
        halo.setColorAt(0.48, self._col(0.14))
        halo.setColorAt(0.80, self._col(0.04))
        halo.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(cx, cy), halo_r, halo_r)

        # 2. Outermost Precision Telemetry Tick Ring (36 ticks)
        r_ticks = base_r * 1.26
        tick_rot = self._phase * 0.18
        for t in range(36):
            ang = tick_rot + (t / 36.0) * math.pi * 2.0
            major = (t % 3 == 0)
            r_in = r_ticks - (6.0 if major else 3.0) * sc
            p.setPen(QPen(self._col(0.55 if major else 0.22), (1.5 if major else 1.0) * sc))
            ca, sa = math.cos(ang), math.sin(ang)
            p.drawLine(QPointF(cx + ca * r_in, cy + sa * r_in), QPointF(cx + ca * r_ticks, cy + sa * r_ticks))

        # 3. Outer 8-Segment Rotating Arc Ring + 2 Glowing Orbital Nodes
        r_outer = base_r * 1.12
        rect_outer = QRectF(cx - r_outer, cy - r_outer, r_outer * 2, r_outer * 2)
        p.setBrush(Qt.BrushStyle.NoBrush)
        rot_deg = math.degrees(self._phase * 0.48)
        for i in range(8):
            a0 = rot_deg + i * 45.0 + 5.0
            span = 31.0
            pen = QPen(self._col(0.88 if i % 2 == 0 else 0.32), (2.8 if i % 2 == 0 else 1.8) * sc)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(rect_outer, int(a0 * 16), int(span * 16))

        # Orbiting energy nodes
        for k in range(2):
            node_ang = -self._phase * 0.62 + k * math.pi
            nx = cx + math.cos(node_ang) * r_outer
            ny = cy + math.sin(node_ang) * r_outer
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self._col(0.40))
            p.drawEllipse(QPointF(nx, ny), 5.5 * sc, 5.5 * sc)
            p.setBrush(QColor(255, 255, 255, 240))
            p.drawEllipse(QPointF(nx, ny), 2.3 * sc, 2.3 * sc)

        # 4. Counter-Rotating 12-Segment Technical Inner Ring
        r_inner = base_r * 0.88
        rect_inner = QRectF(cx - r_inner, cy - r_inner, r_inner * 2, r_inner * 2)
        rot_in = -math.degrees(self._phase * 0.78)
        pen_in = QPen(self._col(0.56), 1.9 * sc)
        pen_in.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen_in)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for j in range(12):
            a0 = rot_in + j * 30.0 + 4.0
            p.drawArc(rect_inner, int(a0 * 16), int(17.0 * 16))

        # 5. 40 Smooth Reactive Voice Harmonic Bars around Core Perimeter
        r_bar_start = base_r * 0.64
        pen_bar = QPen(self._col(0.76), 2.0 * sc)
        pen_bar.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen_bar)
        listen_boost = 4.5 if self._state == "LISTENING" else 1.2
        for b in range(40):
            ang = (b / 40.0) * math.pi * 2.0
            wave = abs(math.sin(ang * 3.0 + self._phase * 2.5))
            extra = (3.5 + wave * 16.5 * self._smooth_level + listen_boost) * sc
            r2 = r_bar_start + extra
            ca, sa = math.cos(ang), math.sin(ang)
            p.drawLine(
                QPointF(cx + ca * r_bar_start, cy + sa * r_bar_start),
                QPointF(cx + ca * r2, cy + sa * r2),
            )

        # 6. Radiant Plasma Core Arc Reactor Disc
        core_r = base_r * 0.56 * pulse
        core_grad = QRadialGradient(QPointF(cx, cy), core_r)
        core_grad.setColorAt(0.0, QColor(255, 255, 255, 248))
        core_grad.setColorAt(0.26, self._col(0.92))
        core_grad.setColorAt(0.76, self._col(0.32))
        core_grad.setColorAt(1.0, self._col(0.08))
        p.setPen(QPen(self._col(0.95), 2.0 * sc))
        p.setBrush(core_grad)
        p.drawEllipse(QPointF(cx, cy), core_r, core_r)

        # Crisp inner holographic ring inside core
        p.setPen(QPen(QColor(255, 255, 255, 95), 1.0 * sc))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, cy), core_r * 0.78, core_r * 0.78)

        # 7. Clean Centered Core Label
        if not self._compact and base_r >= 60:
            title = STATE_TEXT_RU.get(self._state, "J.A.R.V.I.S.")
            sub = (
                "Говорите…"
                if self._state == "LISTENING"
                else "Нажмите, чтобы остановить"
                if self._state in ("SPEAKING", "PROCESSING")
                else "Скажите «Джарвис»"
                if self._wake_active
                else "Нажмите для микрофона"
            )
            f_title = QFont("Inter", max(9, int(base_r * 0.135)), QFont.Weight.Bold)
            f_title.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.8)
            p.setFont(f_title)
            title_rect = QRectF(cx - core_r * 0.95, cy - core_r * 0.27, core_r * 1.9, core_r * 0.34)
            p.setPen(QColor(4, 14, 24, 190))
            p.drawText(title_rect.translated(0, 1.4), Qt.AlignmentFlag.AlignCenter, title)
            p.setPen(QColor(255, 255, 255, 252))
            p.drawText(title_rect, Qt.AlignmentFlag.AlignCenter, title)

            f_sub = QFont("Inter", max(7, int(base_r * 0.078)))
            p.setFont(f_sub)
            sub_rect = QRectF(cx - core_r * 0.92, cy + core_r * 0.07, core_r * 1.84, core_r * 0.26)
            p.setPen(QColor(4, 14, 24, 175))
            p.drawText(sub_rect.translated(0, 1.0), Qt.AlignmentFlag.AlignCenter, sub)
            p.setPen(QColor(232, 248, 255, 238))
            p.drawText(sub_rect, Qt.AlignmentFlag.AlignCenter, sub)

        p.end()
