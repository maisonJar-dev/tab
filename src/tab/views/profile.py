from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from tab.core.timer import SESSION_RATINGS, PomodoroTimer
from tab.widgets.callout_card import (
    create_callout_card,
    create_callout_card_row,
    create_callout_card_title,
)
from tab.widgets.duration_picker import EXPANDED_DRUM_HEIGHT_PIXELS, DurationPicker

PROFILE_REFRESH_INTERVAL_MILLISECONDS = 1000
ALL_TIME_RESET_CONFIRMATION_PHRASE = "hard work is the goal"
CONFIRMATION_DIALOG_TEXT_WIDTH_PIXELS = 352
DEFAULT_MINUTES_TO_REMOVE = 15


class ProfileView(QWidget):
    """Stacked callout cards (styled like Settings): today's focus time and sessions, with
    "Adjust Time" (removes time spent away) and "Reset today"; all-time focus, sessions and Impact
    Score (average session rating), with a reset behind a typed confirmation; then the dial's
    focus hours with its reset."""

    def __init__(self, pomodoro_timer: PomodoroTimer) -> None:
        super().__init__()
        self._pomodoro_timer = pomodoro_timer

        self._focus_today_label = _create_stat_value_label()
        self._completed_work_sessions_today_label = _create_stat_value_label()
        self._completed_work_sessions_label = _create_stat_value_label()
        self._focus_all_time_label = _create_stat_value_label()
        self._all_time_stats_since_label = QLabel()
        self._all_time_stats_since_label.setObjectName("callout_card_hint")
        self._average_session_rating_label = _create_stat_value_label()
        self._focus_totaliser_label = _create_stat_value_label()

        reset_focus_totaliser_button = QPushButton("Reset focus hours")
        reset_focus_totaliser_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        reset_focus_totaliser_button.clicked.connect(self._pomodoro_timer.reset_focus_totaliser)
        reset_focus_totaliser_button.clicked.connect(self._refresh_stats)

        self._remove_focus_time_button = QPushButton("Adjust Time")
        self._remove_focus_time_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._remove_focus_time_button.clicked.connect(self._ask_then_remove_focus_time_today)

        reset_today_button = QPushButton("Reset today")
        reset_today_button.setObjectName("destructive_button")
        reset_today_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        reset_today_button.clicked.connect(self._confirm_then_reset_today)

        reset_all_time_stats_button = QPushButton("Reset all-time stats")
        reset_all_time_stats_button.setObjectName("destructive_button")
        reset_all_time_stats_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        reset_all_time_stats_button.clicked.connect(self._confirm_then_reset_all_time_stats)

        today_card_layout = QVBoxLayout()
        today_card_layout.setSpacing(12)
        today_card_layout.addWidget(create_callout_card_title("Today"))
        today_card_layout.addLayout(
            create_callout_card_row(QLabel("Focus time"), self._focus_today_label)
        )
        today_card_layout.addLayout(
            create_callout_card_row(
                QLabel("Work sessions"), self._completed_work_sessions_today_label
            )
        )
        today_buttons_layout = QHBoxLayout()
        today_buttons_layout.addWidget(self._remove_focus_time_button)
        today_buttons_layout.addStretch()
        today_buttons_layout.addWidget(reset_today_button)
        today_card_layout.addLayout(today_buttons_layout)

        sessions_card_layout = QVBoxLayout()
        sessions_card_layout.setSpacing(12)
        sessions_card_layout.addWidget(create_callout_card_title("All time"))
        focus_all_time_with_since_layout = QVBoxLayout()
        focus_all_time_with_since_layout.setSpacing(2)  # the hint hugs its row
        focus_all_time_with_since_layout.addLayout(
            create_callout_card_row(QLabel("Focus time"), self._focus_all_time_label)
        )
        focus_all_time_with_since_layout.addWidget(self._all_time_stats_since_label)
        sessions_card_layout.addLayout(focus_all_time_with_since_layout)
        sessions_card_layout.addLayout(
            create_callout_card_row(
                QLabel("Completed work sessions"), self._completed_work_sessions_label
            )
        )
        sessions_card_layout.addLayout(
            create_callout_card_row(
                QLabel(f"Impact Score /{max(SESSION_RATINGS)}"), self._average_session_rating_label
            )
        )
        sessions_card_layout.addWidget(
            reset_all_time_stats_button, alignment=Qt.AlignmentFlag.AlignRight
        )

        focus_card_layout = QVBoxLayout()
        focus_card_layout.setSpacing(12)
        focus_card_layout.addWidget(create_callout_card_title("Focus"))
        focus_card_layout.addLayout(
            create_callout_card_row(QLabel("Hours on the dial"), self._focus_totaliser_label)
        )
        focus_card_layout.addWidget(
            reset_focus_totaliser_button, alignment=Qt.AlignmentFlag.AlignRight
        )

        page_layout = QVBoxLayout(self)
        page_layout.setContentsMargins(32, 32, 32, 32)
        page_layout.setSpacing(12)
        for card_layout in (today_card_layout, sessions_card_layout, focus_card_layout):
            page_layout.addWidget(
                create_callout_card(card_layout), alignment=Qt.AlignmentFlag.AlignLeft
            )
        page_layout.addStretch(1)  # stretch > 0 takes all spare height, so the cards don't grow

        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_stats)
        self._refresh_timer.start(PROFILE_REFRESH_INTERVAL_MILLISECONDS)
        self._refresh_stats()

    def _ask_then_remove_focus_time_today(self) -> None:
        remove_focus_time_dialog = RemoveFocusTimeDialog(
            self, self._pomodoro_timer.focus_seconds_today()
        )
        if remove_focus_time_dialog.exec() == QDialog.DialogCode.Accepted:
            self._pomodoro_timer.remove_focus_seconds_today(
                remove_focus_time_dialog.picked_duration_minutes * 60
            )
            self._refresh_stats()

    def _confirm_then_reset_today(self) -> None:
        reset_today_dialog = TodayResetConfirmationDialog(
            self,
            self._pomodoro_timer.focus_seconds_today(),
            self._pomodoro_timer.completed_work_sessions_today(),
        )
        if reset_today_dialog.exec() == QDialog.DialogCode.Accepted:
            self._pomodoro_timer.reset_today()
            self._refresh_stats()

    def _confirm_then_reset_all_time_stats(self) -> None:
        if AllTimeResetConfirmationDialog(self).exec() == QDialog.DialogCode.Accepted:
            self._pomodoro_timer.reset_all_time_stats()
            self._refresh_stats()

    def _refresh_stats(self) -> None:
        focus_seconds_today = self._pomodoro_timer.focus_seconds_today()
        completed_work_sessions_today = self._pomodoro_timer.completed_work_sessions_today()
        self._focus_today_label.setText(_format_hours_and_minutes(focus_seconds_today))
        self._completed_work_sessions_today_label.setText(str(completed_work_sessions_today))
        self._remove_focus_time_button.setEnabled(focus_seconds_today >= 60)  # whole minutes
        self._completed_work_sessions_label.setText(
            str(self._pomodoro_timer.completed_work_sessions)
        )
        self._focus_all_time_label.setText(
            _format_hours_and_minutes(self._pomodoro_timer.focus_seconds_all_time())
        )
        self._all_time_stats_since_label.setText(
            f"Since: {self._pomodoro_timer.all_time_stats_since_date:%Y-%m-%d}"
        )
        average_session_rating = self._pomodoro_timer.average_session_rating()
        self._average_session_rating_label.setText(
            "–" if average_session_rating is None else f"{average_session_rating:.1f}"
        )
        self._focus_totaliser_label.setText(
            _format_hours_and_minutes(self._pomodoro_timer.focus_totaliser_seconds())
        )


class ProfileConfirmationDialog(QDialog):
    """The look shared by Profile's dialogs: a red title, wrapped paragraphs, any extra widgets,
    then Cancel and a red confirm button (`self._confirm_button`, which accepts)."""

    def __init__(
        self,
        parent: QWidget,
        dialog_title: str,
        paragraphs: list[str],
        extra_widgets: list[QWidget],
        confirm_button_text: str,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("confirmation_dialog")
        self.setWindowTitle(dialog_title)
        self.setModal(True)

        title_label = QLabel(f"{dialog_title}?")
        title_label.setObjectName("confirmation_dialog_title")

        cancel_button = QPushButton("Cancel")
        cancel_button.clicked.connect(self.reject)
        self._confirm_button = QPushButton(confirm_button_text)
        self._confirm_button.setObjectName("destructive_button")
        self._confirm_button.clicked.connect(self.accept)

        button_row_layout = QHBoxLayout()
        button_row_layout.addStretch()
        button_row_layout.addWidget(cancel_button)
        button_row_layout.addWidget(self._confirm_button)

        dialog_layout = QVBoxLayout(self)
        dialog_layout.setContentsMargins(24, 20, 24, 20)
        dialog_layout.setSpacing(12)
        dialog_layout.addWidget(title_label)
        for paragraph in paragraphs:
            paragraph_label = QLabel(paragraph)
            paragraph_label.setWordWrap(True)
            # A fixed width lets Qt work out the wrapped height before the dialog is sized.
            paragraph_label.setFixedWidth(CONFIRMATION_DIALOG_TEXT_WIDTH_PIXELS)
            dialog_layout.addWidget(paragraph_label)
        for extra_widget in extra_widgets:
            dialog_layout.addWidget(extra_widget)
        dialog_layout.addLayout(button_row_layout)
        dialog_layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)


class RemoveFocusTimeDialog(ProfileConfirmationDialog):
    """Picks how much focus time to take off today (hours:minutes, whole minutes, at most
    today's focus so far). Remove is disabled while the pick is more than today has."""

    def __init__(self, parent: QWidget, focus_seconds_today: float) -> None:
        self._maximum_removable_minutes = int(focus_seconds_today // 60)
        if self._maximum_removable_minutes < 1:
            raise ValueError(
                f"Today has {focus_seconds_today:.0f} s of focus, less than a minute to remove"
            )
        self._duration_picker = DurationPicker(
            min(DEFAULT_MINUTES_TO_REMOVE, self._maximum_removable_minutes),
            maximum_duration_hours=self._maximum_removable_minutes // 60,
        )
        self._duration_picker.duration_minutes_changed_by_user.connect(
            self._enable_remove_if_pick_fits_today
        )
        # Room for the expanded drums, so hovering them doesn't resize the dialog.
        duration_picker_row = QWidget()
        duration_picker_row.setFixedHeight(EXPANDED_DRUM_HEIGHT_PIXELS)
        duration_picker_row_layout = QHBoxLayout(duration_picker_row)
        duration_picker_row_layout.setContentsMargins(0, 0, 0, 0)
        duration_picker_row_layout.addWidget(
            self._duration_picker, alignment=Qt.AlignmentFlag.AlignCenter
        )
        super().__init__(
            parent,
            "Adjust focus time",
            [
                "Walked away mid-session? Take that time off today's focus. It comes off "
                "all-time focus and the dial's focus hours too; sessions are kept.",
                f"Today so far: {_format_hours_and_minutes(focus_seconds_today)}",
            ],
            [duration_picker_row],
            "Remove",
        )

    @property
    def picked_duration_minutes(self) -> int:
        return self._duration_picker.picked_duration_minutes

    def _enable_remove_if_pick_fits_today(self, picked_duration_minutes: int) -> None:
        self._confirm_button.setEnabled(picked_duration_minutes <= self._maximum_removable_minutes)


class TodayResetConfirmationDialog(ProfileConfirmationDialog):
    """Confirms undoing today: its focus time and work sessions come off everywhere."""

    def __init__(
        self, parent: QWidget, focus_seconds_today: float, completed_work_sessions_today: int
    ) -> None:
        work_sessions_today_text = (
            "today's 1 work session comes"
            if completed_work_sessions_today == 1
            else f"today's {completed_work_sessions_today} work sessions come"
        )
        super().__init__(
            parent,
            "Reset today",
            [
                f"Today's {_format_hours_and_minutes(focus_seconds_today)} of focus comes off "
                f"today, all time and the dial's focus hours, and {work_sessions_today_text} "
                "off today and all time. "
                "Your Impact Score and break cycle are kept.",
                "This can't be undone.",
            ],
            [],
            "Reset",
        )


class AllTimeResetConfirmationDialog(ProfileConfirmationDialog):
    """Asks for ALL_TIME_RESET_CONFIRMATION_PHRASE to be typed (case and spacing don't matter)
    before the all-time reset, which can't be undone. Reset stays disabled until it matches."""

    def __init__(self, parent: QWidget) -> None:
        self._confirmation_phrase_input = QLineEdit()
        super().__init__(
            parent,
            "Reset all-time stats",
            [
                "All-time focus time, completed work sessions and your Impact Score go back to "
                "zero. Your daily stats, the dial's focus hours and your break cycle are kept.",
                "This can't be undone.",
                f"Type “{ALL_TIME_RESET_CONFIRMATION_PHRASE}” to confirm:",
            ],
            [self._confirmation_phrase_input],
            "Reset",
        )
        self._confirm_button.setEnabled(False)
        self._confirmation_phrase_input.textChanged.connect(self._enable_reset_if_phrase_matches)
        self._confirmation_phrase_input.setFocus()

    def _enable_reset_if_phrase_matches(self, typed_text: str) -> None:
        normalised_typed_text = " ".join(typed_text.split()).casefold()
        is_phrase_matching = normalised_typed_text == ALL_TIME_RESET_CONFIRMATION_PHRASE
        self._confirm_button.setEnabled(is_phrase_matching)
        self._confirm_button.setDefault(is_phrase_matching)  # Enter confirms once it matches


def _create_stat_value_label() -> QLabel:
    stat_value_label = QLabel()
    stat_value_label.setObjectName("profile_stat_value")
    return stat_value_label


def _format_hours_and_minutes(total_seconds: float) -> str:
    """Whole minutes, as "1h 05m"."""
    hours, minutes = divmod(int(total_seconds // 60), 60)
    return f"{hours}h {minutes:02d}m"
