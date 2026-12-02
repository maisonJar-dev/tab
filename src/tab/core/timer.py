import math
import time
from collections.abc import Callable
from datetime import date
from enum import Enum

from pydantic import BaseModel, Field

from tab.core.config import PomodoroSettings
from tab.core.stopwatch import Stopwatch

WORK_SESSIONS_BEFORE_LONG_BREAK = 4
SECONDS_PER_DIAL_LAP = 3600  # the minutes hand goes round once an hour
SESSION_RATINGS = (1, 2, 3, 5, 8)  # Fibonacci: the gaps widen, so the top ratings mean more


class TimerPhase(Enum):
    """Values are stable identifiers written to disk; display labels live in the UI."""

    WORK = "work"
    SHORT_BREAK = "short_break"
    LONG_BREAK = "long_break"


class TimerProgressSnapshot(BaseModel):
    """Everything needed to restore the timer after a close or crash."""

    current_phase: TimerPhase = TimerPhase.WORK
    elapsed_seconds_in_phase: float = Field(default=0.0, ge=0)
    completed_work_sessions: int = Field(default=0, ge=0)
    focus_totaliser_seconds: float = Field(default=0.0, ge=0)
    # The local day the two "today" counters belong to; None in files saved before they existed.
    today_date: date | None = None
    focus_seconds_today: float = Field(default=0.0, ge=0)
    completed_work_sessions_today: int = Field(default=0, ge=0)
    # None in files saved before it existed; restored from the dial totaliser, a lower bound.
    focus_seconds_all_time: float | None = Field(default=None, ge=0)
    is_awaiting_session_rating: bool = False
    session_rating_sum: int = Field(default=0, ge=0)
    rated_work_sessions: int = Field(default=0, ge=0)
    # Drives the long break; unlike completed_work_sessions it survives an all-time reset.
    # None in files saved before it existed, when completed_work_sessions did this job.
    work_sessions_counted_for_break_cycle: int | None = Field(default=None, ge=0)
    # The day all-time stats began (or were last reset); None in files saved before it existed,
    # which then count from the day they're first loaded.
    all_time_stats_since_date: date | None = None
    # The open-ended duration session in progress (0 when none); restored paused.
    duration_elapsed_seconds: float = Field(default=0.0, ge=0)


class PomodoroTimer:
    """Pure Pomodoro state machine, plus the open-ended duration session. Knows nothing about
    Qt; the UI polls it.

    Phase durations are read from the shared settings on every query, so edits apply
    immediately. Focus time only counts while the timer runs in the WORK phase, into three
    stopwatches: the dial's totaliser (reset by the user), focus today and focus all time.

    Each finished work session can be rated (SESSION_RATINGS) during the break after it;
    starting the next work session skips the rating.

    Resetting all-time stats zeroes completed sessions, all-time focus and ratings, but keeps
    today, the dial's totaliser and the position in the long-break cycle.

    "Today" (focus seconds and completed work sessions) starts over whenever the local date
    changes, checked each time today's numbers are read, updated or saved.

    The duration session is a count-up stopwatch that also counts as focus while it runs.
    Finishing it counts as a completed session (today and all time, not the long-break cycle)
    waiting for a rating. How it relates to the Pomodoro depends on the
    `is_work_linked_with_duration` setting:

    - Linked: during a WORK phase the two clocks move together; starting or pausing either
      starts or pauses both, so work minutes count down the phase and add to the duration.
      Starting the duration during a break ends the break and starts a fresh WORK phase with
      it. Completing a session from either side (the phase running out, `complete_work_session`
      or `finish_duration`) is one session: the phase moves on to its break and the duration
      goes back to zero. The duration never runs during a break: starting or switching to one
      pauses it.
    - Separate: only one runs at a time; starting either pauses the other, and the duration's
      Finish is its own session, leaving the Pomodoro alone.

    Focus counts once whichever is running, and pauses only when nothing counts any more.
    """

    def __init__(
        self,
        settings: PomodoroSettings,
        restored_progress: TimerProgressSnapshot | None = None,
        monotonic_clock_seconds: Callable[[], float] = time.monotonic,
        local_date: Callable[[], date] = date.today,
    ) -> None:
        restored_progress = restored_progress or TimerProgressSnapshot()
        self._settings = settings
        self._local_date = local_date
        self.current_phase = restored_progress.current_phase
        self.completed_work_sessions = restored_progress.completed_work_sessions
        self.all_time_stats_since_date = restored_progress.all_time_stats_since_date or local_date()
        self._work_sessions_counted_for_break_cycle = (
            restored_progress.completed_work_sessions
            if restored_progress.work_sessions_counted_for_break_cycle is None
            else restored_progress.work_sessions_counted_for_break_cycle
        )
        self._phase_stopwatch = Stopwatch(monotonic_clock_seconds)
        self._phase_stopwatch.reset(restored_progress.elapsed_seconds_in_phase)
        self._focus_totaliser_stopwatch = Stopwatch(monotonic_clock_seconds)
        self._focus_totaliser_stopwatch.reset(restored_progress.focus_totaliser_seconds)
        self._focus_today_stopwatch = Stopwatch(monotonic_clock_seconds)
        self._focus_all_time_stopwatch = Stopwatch(monotonic_clock_seconds)
        self._focus_all_time_stopwatch.reset(
            restored_progress.focus_totaliser_seconds
            if restored_progress.focus_seconds_all_time is None
            else restored_progress.focus_seconds_all_time
        )
        self._focus_stopwatches = (
            self._focus_totaliser_stopwatch,
            self._focus_today_stopwatch,
            self._focus_all_time_stopwatch,
        )
        self.is_awaiting_session_rating = restored_progress.is_awaiting_session_rating
        self._session_rating_sum = restored_progress.session_rating_sum
        self._rated_work_sessions = restored_progress.rated_work_sessions
        self._duration_stopwatch = Stopwatch(monotonic_clock_seconds)
        self._duration_stopwatch.reset(restored_progress.duration_elapsed_seconds)

        self._today_date = local_date()
        self._completed_work_sessions_today = 0
        if restored_progress.today_date == self._today_date:
            self._focus_today_stopwatch.reset(restored_progress.focus_seconds_today)
            self._completed_work_sessions_today = restored_progress.completed_work_sessions_today

    @property
    def is_running(self) -> bool:
        return self._phase_stopwatch.is_running

    @property
    def is_duration_running(self) -> bool:
        return self._duration_stopwatch.is_running

    def duration_elapsed_seconds(self) -> float:
        return self._duration_stopwatch.elapsed_seconds()

    def start_duration(self) -> None:
        if self._settings.is_work_linked_with_duration:
            if self.current_phase is not TimerPhase.WORK:
                self.switch_to_phase(TimerPhase.WORK)  # back to work: the break is over
            self.start()  # starts both
            return
        self.pause()
        self._start_new_day_if_date_changed()
        self.is_awaiting_session_rating = False  # moved on without rating the last one
        self._duration_stopwatch.start()
        for focus_stopwatch in self._focus_stopwatches:
            focus_stopwatch.start()

    def pause_duration(self) -> None:
        if not self.is_duration_running:
            return
        self._duration_stopwatch.pause()
        if self._is_work_phase_linked_with_duration():
            self._phase_stopwatch.pause()
        self._pause_focus_unless_something_still_counts()

    def reset_duration(self) -> None:
        """The duration's Reset: back to zero, stopped, no session counted (focus time spent is
        kept). Linked during a work phase, the phase restarts with it."""
        if self._is_work_phase_linked_with_duration():
            self.reset()
        self.pause_duration()
        self._duration_stopwatch.reset()

    def finish_duration(self) -> None:
        """End the duration session: it counts as a completed session waiting for a rating.
        Linked to a WORK phase, it completes that work session too (one session, not two)."""
        if self.duration_elapsed_seconds() <= 0:
            raise ValueError("There's no duration session to finish: it hasn't been started")
        if self._is_work_phase_linked_with_duration():
            self._complete_work_session()
            return
        self.pause_duration()
        self._start_new_day_if_date_changed()
        self.completed_work_sessions += 1
        self._completed_work_sessions_today += 1
        self.is_awaiting_session_rating = True
        self._duration_stopwatch.reset()

    def completed_work_sessions_in_current_cycle(self) -> int:
        """0 to WORK_SESSIONS_BEFORE_LONG_BREAK; stays full during the long break."""
        sessions_in_cycle = (
            self._work_sessions_counted_for_break_cycle % WORK_SESSIONS_BEFORE_LONG_BREAK
        )
        if sessions_in_cycle == 0 and self.current_phase is TimerPhase.LONG_BREAK:
            return WORK_SESSIONS_BEFORE_LONG_BREAK
        return sessions_in_cycle

    def current_phase_duration_seconds(self) -> float:
        minutes_by_phase = {
            TimerPhase.WORK: self._settings.work_duration_minutes,
            TimerPhase.SHORT_BREAK: self._settings.short_break_duration_minutes,
            TimerPhase.LONG_BREAK: self._settings.long_break_duration_minutes,
        }
        return minutes_by_phase[self.current_phase] * 60.0

    def elapsed_seconds_in_phase(self) -> float:
        return min(self._phase_stopwatch.elapsed_seconds(), self.current_phase_duration_seconds())

    def remaining_seconds_in_phase(self) -> float:
        return self.current_phase_duration_seconds() - self.elapsed_seconds_in_phase()

    def focus_totaliser_seconds(self) -> float:
        return self._focus_totaliser_stopwatch.elapsed_seconds()

    def focus_seconds_today(self) -> float:
        self._start_new_day_if_date_changed()
        return self._focus_today_stopwatch.elapsed_seconds()

    def completed_work_sessions_today(self) -> int:
        self._start_new_day_if_date_changed()
        return self._completed_work_sessions_today

    def focus_seconds_all_time(self) -> float:
        return self._focus_all_time_stopwatch.elapsed_seconds()

    def average_session_rating(self) -> float | None:
        """Mean of the rated work sessions; None until one has been rated."""
        if self._rated_work_sessions == 0:
            return None
        return self._session_rating_sum / self._rated_work_sessions

    def rate_last_work_session(self, rating: int) -> None:
        if not self.is_awaiting_session_rating:
            raise ValueError("There's no finished work session waiting for a rating")
        if rating not in SESSION_RATINGS:
            raise ValueError(f"Session rating must be one of {SESSION_RATINGS}, got {rating}")
        self._session_rating_sum += rating
        self._rated_work_sessions += 1
        self.is_awaiting_session_rating = False

    def skip_session_rating(self) -> None:
        """Decline to rate the last session: the prompt goes and the Impact Score is unchanged."""
        if not self.is_awaiting_session_rating:
            raise ValueError("There's no finished session waiting for a rating to skip")
        self.is_awaiting_session_rating = False

    def reset_all_time_stats(self) -> None:
        self.all_time_stats_since_date = self._local_date()
        self.completed_work_sessions = 0
        _restart_from_zero_keeping_run_state(self._focus_all_time_stopwatch)
        self._session_rating_sum = 0
        self._rated_work_sessions = 0
        self.is_awaiting_session_rating = False  # its session no longer counts

    def remove_focus_seconds_today(self, seconds_to_remove: float) -> None:
        """Take time that wasn't really focus (the user walked away) off today's focus, and
        off all-time focus and the dial's totaliser with it (each stops at zero). A running
        session keeps running; the phase and duration clocks are left alone."""
        focus_seconds_today = self.focus_seconds_today()  # checks the date first
        if not 0 < seconds_to_remove <= focus_seconds_today:
            raise ValueError(
                f"Can only remove between 0 and today's {focus_seconds_today:.0f} s of focus, "
                f"got {seconds_to_remove} s"
            )
        self._remove_seconds_from_focus_stopwatches(seconds_to_remove)

    def reset_today(self) -> None:
        """Undo today: its focus time comes off today, all time and the dial, and its completed
        sessions come off today and all time. Ratings and the long-break cycle are kept."""
        focus_seconds_today = self.focus_seconds_today()  # checks the date first
        if focus_seconds_today > 0:
            self._remove_seconds_from_focus_stopwatches(focus_seconds_today)
        # Lower after an all-time reset earlier today, so stop at zero.
        self.completed_work_sessions = max(
            0, self.completed_work_sessions - self._completed_work_sessions_today
        )
        self._completed_work_sessions_today = 0
        self.is_awaiting_session_rating = False  # its session no longer counts

    def start(self) -> None:
        if self._is_work_phase_linked_with_duration():
            self._duration_stopwatch.start()
        else:
            self.pause_duration()
        self._start_new_day_if_date_changed()
        self._phase_stopwatch.start()
        if self.current_phase is TimerPhase.WORK:
            self.is_awaiting_session_rating = False  # moved on without rating the last one
            for focus_stopwatch in self._focus_stopwatches:
                focus_stopwatch.start()

    def pause(self) -> None:
        if not self.is_running:
            return
        self._phase_stopwatch.pause()
        if self._is_work_phase_linked_with_duration():
            self._duration_stopwatch.pause()
        self._pause_focus_unless_something_still_counts()

    def reset(self) -> None:
        """Restart the current phase at full duration, stopped. Focus time spent is kept."""
        self.pause()
        self._phase_stopwatch.reset()

    def reset_phase(self) -> None:
        """The Timer's Reset: `reset`, and linked during a work phase the duration goes back to
        zero with it."""
        is_linked_now = self._is_work_phase_linked_with_duration()
        self.reset()
        if is_linked_now:
            self.pause_duration()
            self._duration_stopwatch.reset()

    def reset_focus_totaliser(self) -> None:
        """Zero the dial's totaliser only; focus today is kept."""
        _restart_from_zero_keeping_run_state(self._focus_totaliser_stopwatch)

    def switch_to_phase(self, phase: TimerPhase) -> None:
        """Jump to a phase at its full duration, stopped. Doesn't count as a completed session."""
        self.current_phase = phase
        self.reset()
        if self._settings.is_work_linked_with_duration and phase is not TimerPhase.WORK:
            self.pause_duration()  # linked, the duration rests during breaks

    def is_current_phase_finished(self) -> bool:
        return self.remaining_seconds_in_phase() <= 0

    def advance_phase_if_finished(self) -> bool:
        """Move to the next phase (stopped) once the current one ends. Returns True if it moved."""
        phase_overrun_seconds = (
            self._phase_stopwatch.elapsed_seconds() - self.current_phase_duration_seconds()
        )
        if phase_overrun_seconds < 0:
            return False
        if self.current_phase is TimerPhase.WORK:
            # The UI polls, so a phase is noticed slightly after it ends; don't count that gap.
            self._remove_seconds_from_focus_stopwatches(phase_overrun_seconds)
            self._complete_work_session()
        else:
            self.current_phase = self.upcoming_phase()
            self.reset()
        return True

    def complete_work_session(self) -> None:
        """End the WORK phase now, as if it had run out (the Timer's ✓): it counts as a
        completed session and the phase moves on to its break, stopped."""
        if self.current_phase is not TimerPhase.WORK:
            raise ValueError(f"Only a work phase can be completed, not {self.current_phase.value}")
        if self.elapsed_seconds_in_phase() <= 0:
            raise ValueError("There's no work session to complete: it hasn't been started")
        self._complete_work_session()

    def _complete_work_session(self) -> None:
        """One completed work session: counted once, rating requested, on to the break.
        Linked, the duration it ran alongside ends with it and goes back to zero."""
        self.pause()
        self.pause_duration()
        self._start_new_day_if_date_changed()
        upcoming_phase = self.upcoming_phase()  # read before the cycle counter moves
        self.completed_work_sessions += 1
        self._work_sessions_counted_for_break_cycle += 1
        self._completed_work_sessions_today += 1
        self.is_awaiting_session_rating = True
        if self._settings.is_work_linked_with_duration:
            self._duration_stopwatch.reset()
        self.current_phase = upcoming_phase
        self.reset()

    def upcoming_phase(self) -> TimerPhase:
        """The phase that follows the current one when it finishes."""
        if self.current_phase is not TimerPhase.WORK:
            return TimerPhase.WORK
        is_long_break_due = (
            self._work_sessions_counted_for_break_cycle + 1
        ) % WORK_SESSIONS_BEFORE_LONG_BREAK == 0
        return TimerPhase.LONG_BREAK if is_long_break_due else TimerPhase.SHORT_BREAK

    def snapshot(self) -> TimerProgressSnapshot:
        return TimerProgressSnapshot(
            current_phase=self.current_phase,
            elapsed_seconds_in_phase=self.elapsed_seconds_in_phase(),
            completed_work_sessions=self.completed_work_sessions,
            focus_totaliser_seconds=self.focus_totaliser_seconds(),
            focus_seconds_today=self.focus_seconds_today(),  # checks the date first
            today_date=self._today_date,
            completed_work_sessions_today=self._completed_work_sessions_today,
            focus_seconds_all_time=self.focus_seconds_all_time(),
            is_awaiting_session_rating=self.is_awaiting_session_rating,
            session_rating_sum=self._session_rating_sum,
            rated_work_sessions=self._rated_work_sessions,
            work_sessions_counted_for_break_cycle=self._work_sessions_counted_for_break_cycle,
            all_time_stats_since_date=self.all_time_stats_since_date,
            duration_elapsed_seconds=self.duration_elapsed_seconds(),
        )

    def set_work_linked_with_duration(self, is_linked: bool) -> None:
        """Change the linking setting. Both clocks pause first, so neither carries on under
        rules it wasn't started with; the user starts again under the new ones."""
        self.pause()
        self.pause_duration()
        self._settings.is_work_linked_with_duration = is_linked

    def _is_work_phase_linked_with_duration(self) -> bool:
        return self._settings.is_work_linked_with_duration and self.current_phase is TimerPhase.WORK

    def _pause_focus_unless_something_still_counts(self) -> None:
        """Focus runs while a work phase or the duration runs; this keeps it honest when the
        two were running together and only one stops (e.g. the setting changed mid-session)."""
        is_work_phase_running = self.is_running and self.current_phase is TimerPhase.WORK
        if is_work_phase_running or self.is_duration_running:
            return
        for focus_stopwatch in self._focus_stopwatches:
            focus_stopwatch.pause()

    def _start_new_day_if_date_changed(self) -> None:
        """Zero today's counters at the first check after midnight; a running session keeps
        counting into the new day. Focus between midnight and that check (one UI poll) is lost."""
        current_date = self._local_date()
        if current_date == self._today_date:
            return
        self._today_date = current_date
        self._completed_work_sessions_today = 0
        _restart_from_zero_keeping_run_state(self._focus_today_stopwatch)

    def _remove_seconds_from_focus_stopwatches(self, seconds_to_remove: float) -> None:
        """Take the same time off every focus stopwatch, each stopping at zero."""
        for focus_stopwatch in self._focus_stopwatches:
            # Keeps the run state: a running session (or a duration started during the
            # phase-end hold) keeps counting.
            was_running = focus_stopwatch.is_running
            focus_stopwatch.pause()
            trimmed_focus_seconds = max(0.0, focus_stopwatch.elapsed_seconds() - seconds_to_remove)
            focus_stopwatch.reset(trimmed_focus_seconds)
            if was_running:
                focus_stopwatch.start()


def _restart_from_zero_keeping_run_state(stopwatch: Stopwatch) -> None:
    was_running = stopwatch.is_running
    stopwatch.reset()
    if was_running:
        stopwatch.start()


def format_clock_time(whole_seconds: int) -> str:
    """MM:SS under an hour, H:MM:SS from an hour up (2:00:00 rather than 120:00)."""
    if whole_seconds < 0:
        raise ValueError(f"Clock time can't be negative, got {whole_seconds} s")
    hours, seconds_within_hour = divmod(whole_seconds, 3600)
    minutes, seconds = divmod(seconds_within_hour, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def lap_fractions_from_current_lap(
    phase_duration_seconds: float, elapsed_seconds_in_phase: float
) -> list[float]:
    """How much of each dial lap the phase fills, from the lap the hand is on to the last.

    A phase longer than an hour laps the dial, so 1:45 is [1.0, 0.75]: a full lap, then three
    quarters. Finished laps drop off the front; at the phase end the last lap is still returned.
    """
    if phase_duration_seconds <= 0:
        raise ValueError(f"Phase duration must be positive, got {phase_duration_seconds} s")
    if elapsed_seconds_in_phase < 0:
        raise ValueError(f"Phase elapsed time can't be negative, got {elapsed_seconds_in_phase} s")
    lap_count = math.ceil(phase_duration_seconds / SECONDS_PER_DIAL_LAP)
    current_lap_index = min(int(elapsed_seconds_in_phase // SECONDS_PER_DIAL_LAP), lap_count - 1)
    return [
        min(1.0, (phase_duration_seconds - lap_index * SECONDS_PER_DIAL_LAP) / SECONDS_PER_DIAL_LAP)
        for lap_index in range(current_lap_index, lap_count)
    ]
