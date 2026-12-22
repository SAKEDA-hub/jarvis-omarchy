"""Floating Cinema Status Pill (visible when HUD is minimized/hidden & working) + Live Tray Icon."""

from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QWidget

TOOL_LABELS_RU = {
    "open_application": "Запускаю приложение",
    "open_path": "Открываю папку",
    "find_files": "Ищу файлы",
    "send_file_to_phone": "Готовлю файл для Telegram",
    "set_volume": "Настраиваю звук",
    "media_control": "Управляю медиа",
    "system_status": "Проверяю систему",
    "list_processes": "Сканирую процессы",
    "kill_process": "Завершаю процесс",
    "close_active_window": "Закрываю окно",
    "browser_open_url": "Открываю сайт",
    "browser_search": "Ищу в браузере",
    "browser_click": "Кликаю на странице",
    "browser_fill": "Заполняю форму",
    "browser_tabs": "Управляю вкладками",
    "browser_media": "Управляю видео",
    "browser_read_page": "Читаю страницу",
    "take_screenshot": "Делаю скриншот",
    "analyze_screen": "Анализирую экран",
    "click_on_screen_visual": "Ищу элемент на экране",
    "click_and_type": "Кликаю и ввожу текст",
    "click_ui_element": "Нажимаю элемент окна",
    "mouse_action": "Управляю мышью",
    "type_text": "Ввожу текст",
    "press_hotkey": "Нажимаю клавиши",
    "wait_seconds": "Жду загрузку окна",
    "focus_window": "Переключаю окно",
    "remember_note": "Сохраняю заметку",
    "remember_fact": "Запоминаю факт",
    "search_memory": "Ищу в памяти",
    "list_notes": "Читаю заметки",
    "run_shell_command": "Выполняю команду bash",
    "manage_packages": "Обновляю пакеты Arch",
    "delete_file_or_folder": "Удаляю объект",
    "read_file": "Читаю файл",
    "hyprland_control": "Управляю Hyprland",
    "system_power": "Питание системы",
    "list_connected_devices": "Проверяю устройства Mesh",
    "run_command_on_device": "Отправляю команду на устройство",
    "sync_clipboard_to_device": "Передаю буфер обмена",
    "pull_clipboard_from_device": "Получаю буфер обмена",
    "discover_mesh_and_qwen": "Сканирую сеть и Qwen",
    "sync_note_to_devices": "Синхронизирую заметку",
    "inspect_screen_region": "Приближаю область экрана",
    "diagnose_computer": "Диагностирую систему",
    "save_workflow": "Сохраняю сценарий",
    "run_workflow": "Выполняю сценарий",
    "list_workflows": "Читаю сценарии",
    "delete_workflow": "Удаляю сценарий",
}


def render_live_icon(state: str, accent: QColor, angle_deg: float) -> QIcon:
    """Render a crisp 64x64 dynamic icon for Windows System Tray & Taskbar."""
    size = 64
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    cx = cy = size * 0.5

    # Obsidian disc background
    p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 190), 2.5))
    p.setBrush(QColor(4, 10, 18, 245))
    p.drawEllipse(QPointF(cx, cy), 28.0, 28.0)

    if state == "PROCESSING":
        # High-visibility spinning progress arc
        rect = QRectF(cx - 21, cy - 21, 42, 42)
        pen = QPen(accent, 4.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(rect, int(angle_deg * 16), 130 * 16)
        p.drawArc(rect, int((angle_deg + 180) * 16), 95 * 16)
    elif state == "SPEAKING":
        rect = QRectF(cx - 20, cy - 20, 40, 40)
        p.setPen(QPen(QColor(255, 206, 82), 3.5))
        p.drawArc(rect, int(angle_deg * 16), 100 * 16)
        p.drawArc(rect, int((angle_deg + 180) * 16), 100 * 16)
    elif state == "CONFIRM":
        p.setPen(QPen(QColor(255, 148, 36), 4.0))
        p.drawEllipse(QPointF(cx, cy), 20.0, 20.0)
    elif state == "LISTENING":
        p.setPen(QPen(accent, 3.2))
        p.drawEllipse(QPointF(cx, cy), 21.0, 21.0)
    elif state == "MUTED":
        p.setPen(QPen(QColor(110, 130, 145), 2.5))
        p.drawEllipse(QPointF(cx, cy), 19.0, 19.0)
    else:
        rect = QRectF(cx - 19, cy - 19, 38, 38)
        p.setPen(QPen(accent, 2.5))
        p.drawArc(rect, 20 * 16, 140 * 16)
        p.drawArc(rect, 200 * 16, 140 * 16)

    # Bright reactor core dot
    core_col = QColor(255, 162, 36) if state == "CONFIRM" else (
        QColor(255, 214, 110) if state == "SPEAKING" else (
            QColor(110, 130, 145) if state == "MUTED" else accent
        )
    )
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(core_col)
    p.drawEllipse(QPointF(cx, cy), 7.0, 7.0)
    p.end()
    return QIcon(pm)


class _MiniSpinCore(QWidget):
    """24px animated holographic spinner inside the minimized status pill."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(26, 26)
        self._angle = 0.0
        self._state = "PROCESSING"
        self._accent = QColor(56, 226, 255)

    def update_visual(self, state: str, accent: QColor, angle: float) -> None:
        self._state = state
        self._accent = accent
        self._angle = angle
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx, cy = self.width() * 0.5, self.height() * 0.5

        col = self._accent
        p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 80), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, cy), 10.5, 10.5)

        rect = QRectF(cx - 10.5, cy - 10.5, 21, 21)
        pen = QPen(col, 2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        if self._state in ("PROCESSING", "SPEAKING", "CONFIRM"):
            p.drawArc(rect, int(self._angle * 16), 130 * 16)
            p.drawArc(rect, int((self._angle + 180) * 16), 95 * 16)
        else:
            p.drawEllipse(QPointF(cx, cy), 10.5, 10.5)

        # Pulsing center dot
        pulse = 3.2 + 0.8 * math.sin(math.radians(self._angle * 2.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawEllipse(QPointF(cx, cy), pulse, pulse)
        p.end()


class StatusPillWidget(QWidget):
    """Always-on-top compact status pill shown when HUD is minimized/hidden and Jarvis is working."""

    restore_requested = Signal()
    stop_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._state = "STANDBY"
        self._accent = QColor(56, 226, 255)
        self._drag_pos: QPoint | None = None
        self._custom_placed = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(296, 46)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 10, 6)
        lay.setSpacing(8)

        self.spinner = _MiniSpinCore(self)
        lay.addWidget(self.spinner)

        self.lbl_status = QLabel("J.A.R.V.I.S. · РАБОТАЮ")
        self.lbl_status.setStyleSheet(
            "color: #E6F8FF; font-family: Consolas, 'Segoe UI', sans-serif; "
            "font-size: 11px; font-weight: 600;"
        )
        lay.addWidget(self.lbl_status, stretch=1)

        self.btn_stop = QPushButton("■")
        self.btn_stop.setToolTip("Прервать")
        self.btn_stop.setFixedSize(24, 24)
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.setStyleSheet(
            "QPushButton { background: rgba(255,90,60,30); border: 1px solid rgba(255,110,80,150); "
            "color: #FFB4A2; font-size: 10px; } "
            "QPushButton:hover { background: rgba(255,90,60,90); color: #FFFFFF; }"
        )
        self.btn_stop.clicked.connect(self.stop_requested.emit)
        lay.addWidget(self.btn_stop)

        self.btn_expand = QPushButton("↗")
        self.btn_expand.setToolTip("Развернуть HUD")
        self.btn_expand.setFixedSize(24, 24)
        self.btn_expand.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_expand.setStyleSheet(
            "QPushButton { background: rgba(56,226,255,25); border: 1px solid rgba(56,226,255,140); "
            "color: #9CF6FF; font-size: 12px; } "
            "QPushButton:hover { background: rgba(56,226,255,75); color: #FFFFFF; }"
        )
        self.btn_expand.clicked.connect(self.restore_requested.emit)
        lay.addWidget(self.btn_expand)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    def dock_bottom_right(self) -> None:
        if self._custom_placed:
            return
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            self.move(geo.right() - self.width() - 20, geo.bottom() - self.height() - 18)

    def update_activity(self, state: str, accent: QColor, angle: float, text: str) -> None:
        self._state = state
        self._accent = accent
        self.spinner.update_visual(state, accent, angle)
        self.lbl_status.setText(text)
        self.btn_stop.setVisible(state in ("SPEAKING", "PROCESSING"))
        self.update()

    def show_active(self) -> None:
        self._hide_timer.stop()
        self.dock_bottom_right()
        if not self.isVisible():
            self.show()

    def schedule_hide(self, delay_ms: int = 1600) -> None:
        self._hide_timer.start(delay_ms)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        m, c = 2.0, 10.0

        path = QPainterPath()
        path.moveTo(m + c, m)
        path.lineTo(w - m - c, m)
        path.lineTo(w - m, m + c)
        path.lineTo(w - m, h - m - c)
        path.lineTo(w - m - c, h - m)
        path.lineTo(m + c, h - m)
        path.lineTo(m, h - m - c)
        path.lineTo(m, m + c)
        path.closeSubpath()

        p.fillPath(path, QColor(4, 10, 18, 236))
        ac = self._accent
        p.setPen(QPen(QColor(ac.red(), ac.green(), ac.blue(), 175), 1.3))
        p.drawPath(path)
        p.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._custom_placed = True
            self.move(event.globalPosition().toPoint() - self._drag_pos)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        self.restore_requested.emit()
        super().mouseDoubleClickEvent(event)
