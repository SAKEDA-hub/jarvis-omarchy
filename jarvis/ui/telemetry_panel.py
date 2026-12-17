"""Cinema Iron Man HUD telemetry widgets: segmented Stark bars and live oscilloscope sparkline."""

from __future__ import annotations

from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget


class SegmentedHudBar(QWidget):
    """Crisp Stark-style segmented tactical bar gauge (zero rounded SaaS look)."""

    def __init__(self, segments: int = 24, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._segments = segments
        self._value = 0.0  # 0.0 .. 1.0
        self._accent = QColor(56, 226, 255)
        self.setFixedHeight(12)

    def set_value(self, fraction: float) -> None:
        self._value = max(0.0, min(1.0, float(fraction)))
        self.update()

    def set_accent(self, color: QColor) -> None:
        self._accent = color
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        w, h = self.width(), self.height()
        gap = 3.0
        seg_w = max(2.0, (w - gap * (self._segments - 1)) / self._segments)
        lit = int(round(self._value * self._segments))

        ac = self._accent
        for i in range(self._segments):
            x = i * (seg_w + gap)
            rect = QRectF(x, 1.0, seg_w, h - 2.0)
            if i < lit:
                # Warm warning tint on top 15% of bar
                if i >= int(self._segments * 0.85):
                    col = QColor(255, 168, 48, 235)
                else:
                    col = QColor(ac.red(), ac.green(), ac.blue(), 220)
            else:
                col = QColor(ac.red(), ac.green(), ac.blue(), 34)
            p.fillRect(rect, col)
        p.end()


class TelemetrySparkline(QWidget):
    """Live scrolling aerospace oscilloscope line graph for CPU/GPU load."""

    def __init__(self, capacity: int = 48, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._samples: deque[float] = deque([0.0] * capacity, maxlen=capacity)
        self._accent = QColor(56, 226, 255)
        self.setFixedHeight(52)

    def push_sample(self, pct: float) -> None:
        self._samples.append(max(0.0, min(100.0, float(pct))))
        self.update()

    def set_accent(self, color: QColor) -> None:
        self._accent = color
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        ac = self._accent

        # Subtle tactical reference gridlines
        p.setPen(QPen(QColor(ac.red(), ac.green(), ac.blue(), 32), 1.0))
        p.drawLine(QPointF(0, h * 0.25), QPointF(w, h * 0.25))
        p.drawLine(QPointF(0, h * 0.50), QPointF(w, h * 0.50))
        p.drawLine(QPointF(0, h * 0.75), QPointF(w, h * 0.75))
        p.drawLine(QPointF(0, h - 1), QPointF(w, h - 1))

        n = len(self._samples)
        if n < 2:
            p.end()
            return

        step = w / (n - 1)
        path = QPainterPath()
        fill_path = QPainterPath()

        for idx, val in enumerate(self._samples):
            x = idx * step
            y = h - 3.0 - (val / 100.0) * (h - 6.0)
            if idx == 0:
                path.moveTo(x, y)
                fill_path.moveTo(x, h - 1)
                fill_path.lineTo(x, y)
            else:
                path.lineTo(x, y)
                fill_path.lineTo(x, y)

        fill_path.lineTo(w, h - 1)
        fill_path.closeSubpath()

        p.fillPath(fill_path, QColor(ac.red(), ac.green(), ac.blue(), 26))
        p.setPen(QPen(QColor(ac.red(), ac.green(), ac.blue(), 220), 1.5))
        p.drawPath(path)

        # Glowing live endpoint dot
        last_y = h - 3.0 - (self._samples[-1] / 100.0) * (h - 6.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ac.red(), ac.green(), ac.blue(), 255))
        p.drawEllipse(QPointF(w - 2.0, last_y), 2.8, 2.8)
        p.end()


class HudTelemetryBlock(QWidget):
    """Single clean telemetry unit: title + big metric readout + segmented bar."""

    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        self.lbl_title = QLabel(title)
        self.lbl_title.setObjectName("WingTitle")
        top.addWidget(self.lbl_title)
        top.addStretch(1)
        self.lbl_value = QLabel("--")
        self.lbl_value.setObjectName("WingMetric")
        top.addWidget(self.lbl_value)
        lay.addLayout(top)

        self.bar = SegmentedHudBar(segments=24, parent=self)
        lay.addWidget(self.bar)

        self.lbl_sub = QLabel(subtitle)
        self.lbl_sub.setObjectName("WingSub")
        lay.addWidget(self.lbl_sub)

    def update_block(self, value_text: str, fraction: float, subtitle: str) -> None:
        self.lbl_value.setText(value_text)
        self.bar.set_value(fraction)
        self.lbl_sub.setText(subtitle)

    def set_accent(self, color: QColor) -> None:
        self.bar.set_accent(color)
