import math
import time
import gi

gi.require_version("GLib", "2.0")
gi.require_version("Gio", "2.0")
from gi.repository import GLib, Gio
from deepdive.database import db


def set_gnome_dnd(enable, original_state=None):
    try:
        schema_source = Gio.SettingsSchemaSource.get_default()
        if not schema_source or not schema_source.lookup(
            "org.gnome.desktop.notifications", True
        ):
            return original_state

        settings = Gio.Settings.new("org.gnome.desktop.notifications")
        if enable:
            if original_state is None:
                original_state = settings.get_boolean("show-banners")
            if original_state:
                settings.set_boolean("show-banners", False)
        else:
            if original_state is not None:
                settings.set_boolean("show-banners", original_state)
                original_state = None
        Gio.Settings.sync()
    except Exception as e:
        print("Failed to toggle DND:", e)
    return original_state


class TimerState:
    FOCUS = "Focus"
    SHORT_BREAK = "Short Break"
    LONG_BREAK = "Long Break"


class TimerLogic:
    def __init__(self):
        self.state = TimerState.FOCUS
        self.is_running = False

        # Default durations (in minutes)
        self.durations = {
            TimerState.FOCUS: int(db.get_setting("duration_focus", 25)),
            TimerState.SHORT_BREAK: int(db.get_setting("duration_short_break", 5)),
            TimerState.LONG_BREAK: int(db.get_setting("duration_long_break", 15)),
        }

        self.time_left = self.durations[self.state] * 60
        self.current_total_time = self.time_left
        self.focus_sessions_completed = 0
        self.cycles = int(db.get_setting("cycles", 4))

        self.auto_start_breaks = db.get_setting("auto_start_breaks", "False") == "True"
        self.auto_start_pomodoros = (
            db.get_setting("auto_start_pomodoros", "False") == "True"
        )
        self.pause_on_lock = db.get_setting("pause_on_lock", "True") == "True"

        self.notify_running_out = db.get_setting("notify_running_out", "True") == "True"
        self.enable_screen_overlay = (
            db.get_setting("enable_screen_overlay", "False") == "True"
        )
        self.lock_delay = db.get_setting("lock_delay", "Never")
        self.reopen_delay = db.get_setting("reopen_delay", "30 seconds")
        self.show_overlay_quotes = (
            db.get_setting("show_overlay_quotes", "True") == "True"
        )

        # Callbacks that the UI can hook into
        self.on_tick_callback = None
        self.on_finish_callback = None
        self.on_state_change_callback = None
        self.on_warning_callback = None
        self.on_run_state_change_callback = None

        self.dnd_sync = db.get_setting("dnd_sync", "False") == "True"
        self._original_dnd_state = None

        self._timeout_id = None
        self._end_time = None
        self._warning_sent = False

    def _cleanup_dnd(self):
        if self.dnd_sync:
            self._set_gnome_dnd(False)

    def set_duration(self, state, duration_minutes, update_active=True):
        old_duration = self.durations.get(state, 0)
        self.durations[state] = duration_minutes

        if state == TimerState.FOCUS:
            db.set_setting("duration_focus", duration_minutes)
        elif state == TimerState.SHORT_BREAK:
            db.set_setting("duration_short_break", duration_minutes)
        elif state == TimerState.LONG_BREAK:
            db.set_setting("duration_long_break", duration_minutes)

        if self.state == state and update_active:
            delta_minutes = duration_minutes - old_duration
            self.time_left += delta_minutes * 60
            self.current_total_time = duration_minutes * 60
            if self.time_left < 0:
                self.time_left = 0
            if self.is_running and self._end_time is not None:
                self._end_time = time.monotonic() + self.time_left

            if self.on_tick_callback:
                self.on_tick_callback(self.time_left)

    def start(self):
        if not self.is_running:
            self.is_running = True
            self._end_time = time.monotonic() + self.time_left
            if self.time_left > 10:
                self._warning_sent = False
            if self.dnd_sync and self.state == TimerState.FOCUS:
                self._set_gnome_dnd(True)
            if self.on_run_state_change_callback:
                self.on_run_state_change_callback(True)
            self._timeout_id = GLib.timeout_add(250, self._on_tick)

    def pause(self):
        if self.is_running:
            if self._end_time is not None:
                self.time_left = max(0, int(math.ceil(self._end_time - time.monotonic())))
                self._end_time = None
            self.is_running = False
            if self.dnd_sync:
                self._set_gnome_dnd(False)
            if self.on_run_state_change_callback:
                self.on_run_state_change_callback(False)
            if self._timeout_id:
                GLib.source_remove(self._timeout_id)
                self._timeout_id = None

    def reset(self):
        self.pause()
        self.time_left = self.durations[self.state] * 60
        self.current_total_time = self.time_left
        self._end_time = None
        self._warning_sent = False
        if self.on_tick_callback:
            self.on_tick_callback(self.time_left)

    def next_state(self):
        """Automatically transitions to the next Pomodoro state."""
        if self.state == TimerState.FOCUS:
            self.focus_sessions_completed += 1
            if self.focus_sessions_completed % self.cycles == 0:
                self.state = TimerState.LONG_BREAK
            else:
                self.state = TimerState.SHORT_BREAK
        else:
            self.state = TimerState.FOCUS

        self.time_left = self.durations[self.state] * 60
        self.current_total_time = self.time_left
        self._end_time = None
        self._warning_sent = False

        if self.on_state_change_callback:
            self.on_state_change_callback(self.state)

    def _on_tick(self):
        if not self.is_running:
            return GLib.SOURCE_REMOVE

        if self._end_time is not None:
            remaining = max(0, int(math.ceil(self._end_time - time.monotonic())))
        else:
            remaining = self.time_left

        if remaining > 0:
            if remaining != self.time_left:
                self.time_left = remaining
                if (
                    self.time_left <= 10
                    and not self._warning_sent
                    and self.on_warning_callback
                    and self.notify_running_out
                ):
                    self._warning_sent = True
                    self.on_warning_callback()
                if self.on_tick_callback:
                    self.on_tick_callback(self.time_left)
            return GLib.SOURCE_CONTINUE

        # Timer hit 0
        self.time_left = 0
        completed_state = self.state
        completed_duration = self.durations[self.state]

        self.is_running = False
        self._end_time = None
        self._timeout_id = None

        if self.dnd_sync:
            self._set_gnome_dnd(False)

        self.next_state()  # Automatically prep the next state

        if self.state == TimerState.FOCUS and self.auto_start_pomodoros:
            self.start()
        elif self.state != TimerState.FOCUS and self.auto_start_breaks:
            self.start()

        if self.on_finish_callback:
            self.on_finish_callback(completed_state, completed_duration)

        return GLib.SOURCE_REMOVE

    def _set_gnome_dnd(self, enable):
        self._original_dnd_state = set_gnome_dnd(enable, self._original_dnd_state)


class StopwatchLogic:
    def __init__(self):
        self.elapsed_seconds = 0
        self.is_running = False
        self.on_tick_callback = None
        self._timeout_id = None
        self._start_time = None
        self.dnd_sync = db.get_setting("dnd_sync", "False") == "True"
        self._original_dnd_state = None

    def start(self):
        if not self.is_running:
            self.is_running = True
            self._start_time = time.monotonic() - self.elapsed_seconds
            if self.dnd_sync:
                self._set_gnome_dnd(True)
            self._timeout_id = GLib.timeout_add(250, self._on_tick)

    def pause(self):
        if self.is_running:
            if self._start_time is not None:
                self.elapsed_seconds = max(0, int(time.monotonic() - self._start_time))
                self._start_time = None
            self.is_running = False
            if self.dnd_sync:
                self._set_gnome_dnd(False)
            if self._timeout_id:
                GLib.source_remove(self._timeout_id)
                self._timeout_id = None

    def reset(self):
        self.pause()
        self.elapsed_seconds = 0
        self._start_time = None
        if self.on_tick_callback:
            self.on_tick_callback(self.elapsed_seconds)

    def _on_tick(self):
        if not self.is_running:
            return GLib.SOURCE_REMOVE

        if self._start_time is not None:
            new_elapsed = max(0, int(time.monotonic() - self._start_time))
        else:
            new_elapsed = self.elapsed_seconds + 1

        if new_elapsed != self.elapsed_seconds:
            self.elapsed_seconds = new_elapsed
            if self.on_tick_callback:
                self.on_tick_callback(self.elapsed_seconds)
        return GLib.SOURCE_CONTINUE

    def _set_gnome_dnd(self, enable):
        self._original_dnd_state = set_gnome_dnd(enable, self._original_dnd_state)
