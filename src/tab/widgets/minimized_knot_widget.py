from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QMouseEvent, QPainter, QPaintEvent, QScreen
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from tab.core.timer import PomodoroTimer
from tab.widgets.duration_knot import DurationKnot
from tab.widgets.theme_colors import raise_if_theme_colors_missing, theme_color_property

WIDGET_SIZE_PIXELS = 132
KNOT_INSET_PIXELS = 8
CORNER_RADIUS_PIXELS = 20
SCREEN_EDGE_MARGIN_PIXELS = 24
DURATION_RUNNING_CHECK_INTERVAL_MILLISECONDS = 500
THEME_COLOR_PROPERTY_NAMES = ["backgroundColor", "borderColor"]


def can_float_over_desktop() -> bool:
    """Whether this Qt platform lets an app place its own windows and keep one on top.
    Native Wayland doesn't; X11 (including XWayland), Windows and macOS do. Call after the
    QApplication exists."""
    return QGuiApplication.platformName() != "wayland"


class MinimizedKnotWidget(QWidget):
    """The Duration knot floating over the desktop while the window is minimised and the
    duration runs.

    A frameless, always-on-top tool window (no taskbar entry, never takes focus). First shown
    in the bottom-right corner of the window's screen; drag it anywhere (kept on screen) and it
    reappears there for the rest of the session. A click without a drag emits
    `restore_requested`. Hides itself once the duration stops running.
    """

    restore_requested = Signal()

    backgroundColor = theme_color_property("_background_color")
    borderColor = theme_color_property("_border_color")

    def __init__(self, pomodoro_timer: PomodoroTimer) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setObjectName("minimized_knot_widget")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(WIDGET_SIZE_PIXELS, WIDGET_SIZE_PIXELS)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Back to Tab")
        self._pomodoro_timer = pomodoro_timer
        self._background_color = QColor()
        self._border_color = QColor()

        duration_knot = DurationKnot()
        duration_knot.setMinimumSize(0, 0)
        duration_knot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        duration_knot.set_is_timer_running(True)  # only ever shown while the duration runs
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*[KNOT_INSET_PIXELS] * 4)
        layout.addWidget(duration_knot)

        self._dragged_to_position: QPoint | None = None  # None until the user moves it
        self._pointer_offset_from_widget: QPoint | None = None  # None while not pressed
        self._press_global_position = QPoint()
        self._has_dragged_since_press = False

        self._duration_running_check_timer = QTimer(self)
        self._duration_running_check_timer.setInterval(DURATION_RUNNING_CHECK_INTERVAL_MILLISECONDS)
        self._duration_running_check_timer.timeout.connect(self._hide_if_duration_stopped)

    def show_on_screen(self, screen: QScreen) -> None:
        if self._dragged_to_position is None:
            available_area = screen.availableGeometry()
            top_left = QPoint(
                available_area.right() + 1 - SCREEN_EDGE_MARGIN_PIXELS - self.width(),
                available_area.bottom() + 1 - SCREEN_EDGE_MARGIN_PIXELS - self.height(),
            )
        else:
            top_left = self._dragged_to_position
        self.move(self._kept_on_screen(top_left, screen))
        self.show()
        self._duration_running_check_timer.start()

    def hide(self) -> None:
        self._duration_running_check_timer.stop()
        self._pointer_offset_from_widget = None
        super().hide()

    def mousePressEvent(self, mouse_event: QMouseEvent) -> None:
        if mouse_event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(mouse_event)
            return
        self._press_global_position = mouse_event.globalPosition().toPoint()
        self._pointer_offset_from_widget = self._press_global_position - self.pos()
        self._has_dragged_since_press = False

    def mouseMoveEvent(self, mouse_event: QMouseEvent) -> None:
        if self._pointer_offset_from_widget is None:
            super().mouseMoveEvent(mouse_event)
            return
        pointer_global_position = mouse_event.globalPosition().toPoint()
        if not self._has_dragged_since_press:
            pointer_travel_pixels = (
                pointer_global_position - self._press_global_position
            ).manhattanLength()
            if pointer_travel_pixels < QApplication.startDragDistance():
                return  # a shaky click is still a click
            self._has_dragged_since_press = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        screen_under_pointer = QGuiApplication.screenAt(pointer_global_position) or self.screen()
        self.move(
            self._kept_on_screen(
                pointer_global_position - self._pointer_offset_from_widget, screen_under_pointer
            )
        )

    def mouseReleaseEvent(self, mouse_event: QMouseEvent) -> None:
        if (
            self._pointer_offset_from_widget is None
            or mouse_event.button() != Qt.MouseButton.LeftButton
        ):
            super().mouseReleaseEvent(mouse_event)
            return
        self._pointer_offset_from_widget = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if self._has_dragged_since_press:
            self._dragged_to_position = self.pos()
        else:
            self.restore_requested.emit()

    def _kept_on_screen(self, top_left: QPoint, screen: QScreen) -> QPoint:
        available_area = screen.availableGeometry()
        return QPoint(
            min(
                max(top_left.x(), available_area.left()), available_area.right() + 1 - self.width()
            ),
            min(
                max(top_left.y(), available_area.top()), available_area.bottom() + 1 - self.height()
            ),
        )

    def _hide_if_duration_stopped(self) -> None:
        if not self._pomodoro_timer.is_duration_running:
            self.hide()

    def paintEvent(self, paint_event: QPaintEvent) -> None:
        raise_if_theme_colors_missing(self, THEME_COLOR_PROPERTY_NAMES)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(self._border_color)
            painter.setBrush(self._background_color)
            half_pen_pixels = 0.5  # keeps the 1 px border crisp and inside the widget
            painter.drawRoundedRect(
                QRectF(self.rect()).adjusted(
                    half_pen_pixels, half_pen_pixels, -half_pen_pixels, -half_pen_pixels
                ),
                CORNER_RADIUS_PIXELS,
                CORNER_RADIUS_PIXELS,
            )
        finally:
            painter.end()
