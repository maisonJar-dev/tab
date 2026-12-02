from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QMainWindow, QStackedWidget

from tab.core.config import PomodoroSettings
from tab.core.progress import load_timer_progress, save_timer_progress
from tab.core.timer import PomodoroTimer
from tab.screens.main import MainScreen
from tab.screens.splash import SplashScreen
from tab.widgets.minimized_knot_widget import MinimizedKnotWidget, can_float_over_desktop

THEME_STYLESHEET_PATH = Path(__file__).parent / "styles" / "theme.qss"
APP_ICON_PATH = Path(__file__).parent / "assets" / "tab_icon.svg"
APP_DISPLAY_NAME = "Tab"
INITIAL_WINDOW_WIDTH_PIXELS = 1040
INITIAL_WINDOW_HEIGHT_PIXELS = 680
PROGRESS_AUTOSAVE_INTERVAL_MILLISECONDS = 5000


def load_theme_stylesheet() -> str:
    return THEME_STYLESHEET_PATH.read_text(encoding="utf-8")


class TabApplicationWindow(QMainWindow):
    """Top-level window. Owns the screen stack (splash, then main) and timer persistence.

    Progress is autosaved every few seconds so a crash loses at most that much; the timer is
    always restored paused.

    Minimising it while the duration runs floats the knot over the desktop
    (`MinimizedKnotWidget`, only on platforms that allow it, and only while the
    "Minimised knot" setting is on); clicking the knot brings the
    window back.
    """

    def __init__(self, settings: PomodoroSettings) -> None:
        super().__init__()
        self.setWindowTitle(APP_DISPLAY_NAME)
        self.resize(INITIAL_WINDOW_WIDTH_PIXELS, INITIAL_WINDOW_HEIGHT_PIXELS)
        self._settings = settings

        self._pomodoro_timer = PomodoroTimer(settings, load_timer_progress())
        self._splash_screen = SplashScreen(settings)
        self._main_screen = MainScreen(settings, self._pomodoro_timer)

        self._screen_stack = QStackedWidget()
        self._screen_stack.addWidget(self._splash_screen)
        self._screen_stack.addWidget(self._main_screen)
        self.setCentralWidget(self._screen_stack)

        self._splash_screen.continue_requested.connect(self._show_main_screen)

        self._minimized_knot_widget: MinimizedKnotWidget | None = None  # None: platform can't
        if can_float_over_desktop():
            self._minimized_knot_widget = MinimizedKnotWidget(self._pomodoro_timer)
            self._minimized_knot_widget.restore_requested.connect(self.bring_forward)

        self._progress_autosave_timer = QTimer(self)
        self._progress_autosave_timer.timeout.connect(self._save_progress)
        self._progress_autosave_timer.start(PROGRESS_AUTOSAVE_INTERVAL_MILLISECONDS)

    def bring_forward(self) -> None:
        """Un-minimise (keeping maximised or full screen if it was), raise and focus."""
        self.setWindowState(
            (self.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive
        )
        self.show()
        self.raise_()
        self.activateWindow()

    def changeEvent(self, change_event: QEvent) -> None:
        super().changeEvent(change_event)
        if (
            change_event.type() != QEvent.Type.WindowStateChange
            or self._minimized_knot_widget is None
        ):
            return
        if not self.isMinimized():
            self._minimized_knot_widget.hide()
        elif self._settings.is_minimized_knot_enabled and self._pomodoro_timer.is_duration_running:
            self._minimized_knot_widget.show_on_screen(self.screen())

    def closeEvent(self, close_event: QCloseEvent) -> None:
        self._save_progress()
        if self._minimized_knot_widget is not None:
            self._minimized_knot_widget.close()  # closing from the taskbar while minimised
        super().closeEvent(close_event)

    def _show_main_screen(self) -> None:
        self._screen_stack.setCurrentWidget(self._main_screen)

    def _save_progress(self) -> None:
        save_timer_progress(self._pomodoro_timer.snapshot())
