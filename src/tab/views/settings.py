from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from tab.core.config import PomodoroSettings, save_settings
from tab.core.timer import PomodoroTimer
from tab.widgets.callout_card import (
    CALLOUT_CARD_WIDTH_PIXELS,
    create_callout_card,
    create_callout_card_row,
    create_callout_card_title,
)
from tab.widgets.duration_picker import DurationPicker
from tab.widgets.themed_icon_button import ThemedIconButton
from tab.widgets.view_icons import paint_shortcuts_icon

MAXIMUM_PHASE_DURATION_HOURS = 3
SHORTCUTS_BUTTON_ICON_SIZE_PIXELS = 24  # same as the Profile button
SHORTCUTS_CARD_GAP_PIXELS = 12  # the gap between stacked cards


class SettingsView(QWidget):
    """Stacked callout cards: one per phase duration, then General, then Shortcuts. Saves on
    every change.

    Toggling "Link work and duration" goes through the timer, which pauses both clocks.
    The square ⌘ button beside the Shortcuts title card emits
    `shortcuts_page_requested`; the main screen opens the page.
    """

    shortcuts_page_requested = Signal()

    def __init__(self, settings: PomodoroSettings, pomodoro_timer: PomodoroTimer) -> None:
        super().__init__()
        self._settings = settings
        self._pomodoro_timer = pomodoro_timer

        page_layout = QVBoxLayout(self)
        page_layout.setContentsMargins(32, 32, 32, 32)
        page_layout.setSpacing(12)

        for callout_title, settings_field_name in (
            ("Pomodoro", "work_duration_minutes"),
            ("Short break", "short_break_duration_minutes"),
            ("Long break", "long_break_duration_minutes"),
        ):
            duration_card_layout = create_callout_card_row(
                create_callout_card_title(callout_title),
                self._create_duration_picker(settings_field_name),
            )
            page_layout.addWidget(
                create_callout_card(duration_card_layout), alignment=Qt.AlignmentFlag.AlignLeft
            )

        abbreviate_phase_labels_checkbox = QCheckBox("W / S / L")
        abbreviate_phase_labels_checkbox.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        abbreviate_phase_labels_checkbox.setChecked(self._settings.use_abbreviated_phase_labels)
        abbreviate_phase_labels_checkbox.toggled.connect(
            lambda is_checked: self._update_and_save_setting(
                "use_abbreviated_phase_labels", is_checked
            )
        )
        intro_sound_checkbox = QCheckBox("On")
        intro_sound_checkbox.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        intro_sound_checkbox.setChecked(self._settings.is_intro_sound_enabled)
        intro_sound_checkbox.toggled.connect(
            lambda is_checked: self._update_and_save_setting("is_intro_sound_enabled", is_checked)
        )
        phase_end_notification_checkbox = QCheckBox("On")
        phase_end_notification_checkbox.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        phase_end_notification_checkbox.setChecked(self._settings.is_phase_end_notification_enabled)
        phase_end_notification_checkbox.toggled.connect(
            lambda is_checked: self._update_and_save_setting(
                "is_phase_end_notification_enabled", is_checked
            )
        )
        link_work_with_duration_checkbox = QCheckBox("On")
        link_work_with_duration_checkbox.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        link_work_with_duration_checkbox.setChecked(self._settings.is_work_linked_with_duration)
        link_work_with_duration_checkbox.toggled.connect(self._change_work_duration_linking)
        minimized_knot_checkbox = QCheckBox("On")
        minimized_knot_checkbox.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        minimized_knot_checkbox.setChecked(self._settings.is_minimized_knot_enabled)
        minimized_knot_checkbox.toggled.connect(
            lambda is_checked: self._update_and_save_setting(
                "is_minimized_knot_enabled", is_checked
            )
        )
        general_card_layout = QVBoxLayout()
        general_card_layout.setSpacing(12)
        general_card_layout.addWidget(create_callout_card_title("General"))
        general_card_layout.addLayout(
            create_callout_card_row(QLabel("Phase labels"), abbreviate_phase_labels_checkbox)
        )
        general_card_layout.addLayout(
            create_callout_card_row(QLabel("Intro sound"), intro_sound_checkbox)
        )
        general_card_layout.addLayout(
            create_callout_card_row(QLabel("Notifications"), phase_end_notification_checkbox)
        )
        general_card_layout.addLayout(
            create_callout_card_row(
                QLabel("Link work and duration"), link_work_with_duration_checkbox
            )
        )
        general_card_layout.addLayout(
            create_callout_card_row(QLabel("Minimised knot"), minimized_knot_checkbox)
        )
        page_layout.addWidget(
            create_callout_card(general_card_layout), alignment=Qt.AlignmentFlag.AlignLeft
        )

        shortcuts_button = ThemedIconButton(
            "Shortcuts (Ctrl+S)",
            paint_shortcuts_icon,
            SHORTCUTS_BUTTON_ICON_SIZE_PIXELS,
            is_checkable=False,
        )
        shortcuts_button.setObjectName("settings_shortcuts_button")
        shortcuts_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        shortcuts_button.clicked.connect(self.shortcuts_page_requested.emit)
        shortcuts_title_card_layout = QVBoxLayout()
        shortcuts_title_card_layout.addWidget(create_callout_card_title("Shortcuts"))
        shortcuts_title_card = create_callout_card(shortcuts_title_card_layout)
        # A square as tall as the title card; together they span one card's width, so the
        # button's right edge lines up with the cards above.
        shortcuts_title_card.ensurePolished()  # theme.qss font sizes feed the height
        # Rounded up to even: the 24 px icon then has equal space on each side (on an odd side
        # Qt splits the leftover unevenly and the icon sits half a pixel off centre).
        title_card_height_pixels = shortcuts_title_card.sizeHint().height()
        shortcuts_button_side_pixels = title_card_height_pixels + title_card_height_pixels % 2
        shortcuts_title_card.setFixedHeight(shortcuts_button_side_pixels)
        shortcuts_button.setFixedSize(shortcuts_button_side_pixels, shortcuts_button_side_pixels)
        shortcuts_title_card.setFixedWidth(
            CALLOUT_CARD_WIDTH_PIXELS - SHORTCUTS_CARD_GAP_PIXELS - shortcuts_button_side_pixels
        )
        shortcuts_row_layout = QHBoxLayout()
        shortcuts_row_layout.setSpacing(SHORTCUTS_CARD_GAP_PIXELS)
        shortcuts_row_layout.addWidget(shortcuts_title_card)
        shortcuts_row_layout.addWidget(shortcuts_button)
        shortcuts_row_layout.addStretch(1)
        page_layout.addLayout(shortcuts_row_layout)
        page_layout.addStretch(1)  # stretch > 0 takes all spare height, so the cards don't grow

    def _create_duration_picker(self, settings_field_name: str) -> DurationPicker:
        duration_picker = DurationPicker(
            getattr(self._settings, settings_field_name), MAXIMUM_PHASE_DURATION_HOURS
        )
        duration_picker.duration_minutes_changed_by_user.connect(
            lambda new_minutes: self._update_and_save_setting(settings_field_name, new_minutes)
        )
        return duration_picker

    def _change_work_duration_linking(self, is_linked: bool) -> None:
        self._pomodoro_timer.set_work_linked_with_duration(is_linked)
        save_settings(self._settings)

    def _update_and_save_setting(self, settings_field_name: str, new_value: int | bool) -> None:
        setattr(self._settings, settings_field_name, new_value)
        save_settings(self._settings)
