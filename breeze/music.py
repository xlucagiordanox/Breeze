"""Breeze music support: a pure-GStreamer player backend and its GTK4 UI bar.

Public contract:

    class MusicPlayer -- pure GStreamer pipeline wrapper, NO GTK widgets.
        - Uses a Gst.ElementFactory.make('playbin') pipeline; the audio sink
          is auto-selected by playbin (pulsesink / pipewiresink / autosink).
        - Methods:
              load(path) -> bool      # False on failure, never raises
              play(), pause(), resume(), stop()
              next_track(), previous_track()
              set_volume(float 0..1)
        - Properties:
              tracks: list[str]            # absolute file paths (the queue)
              current_index: int | None
              is_playing: bool
              title: str                   # current track basename, no extension
        - Time queries (nanoseconds, -1 when unknown):
              position_ns(), duration_ns()
              time_label() -> str          # 'm:ss / m:ss', '' when unknown
        Module-level helper:
              format_time(ns) -> str       # 'm:ss' or 'h:mm:ss'; '' for <0
        - Signals via callback:
              player.on_state_change = callable(state: str)
                  state in {'stopped', 'playing', 'paused'}
              player.on_track_change = callable(index: int | None)
        - The GStreamer bus is watched with bus.add_watch() bound to the
          default GLib main context, so it is compatible with the GTK4 main
          loop. Handled messages: EOS (auto-advance and keep playing, or
          stop on the last track), ERROR (log and stop), STATE_CHANGED
          (state sync, only for the top-level playbin's own transitions).
        - stop() resets to start-of-current-track and sets state 'stopped'
          WITHOUT advancing the queue.
        - Loop: when queue playback reaches the end of the last track (EOS or
          next_track), playback wraps around to the first track and keeps
          playing when a queue with more than one track is loaded (single
          tracks and single-track queues behave as before: stop at end).
        - If GStreamer is unavailable (import error) the module still imports
          and MusicPlayer.play() returns False.

    class MusicBar(Gtk.Box) -- UI widget embedded under the terminal notebook.
        - Horizontal Gtk.Box with CSS class 'breeze-musicbar'.
        - Left-to-right: open-file button (icon
          'document-open-symbolic', falling back to 'media-optical' when the
          former is missing from the icon theme; tooltip 'Open audio file'),
          previous-track button ('media-skip-backward-symbolic'), play/pause
          toggle button ('media-playback-start-symbolic' /
          'media-playback-pause-symbolic', swaps icon on state change), stop
          button ('media-playback-stop-symbolic'), next-track button
          ('media-skip-forward-symbolic'), an ellipsized track label
          showing the current track title or 'No track loaded', a time label
          showing 'position / duration' (refreshed every second while the
          bar exists; empty when unknown), a 'vol.' label, and the volume
          slider. A draggable seek slider sits right of the time label;
          the seek handle follows playback every second.
        - All buttons use add_css_class('flat').
        - Methods:
              load_folder(path) -> int  # scan folder for audio files whose
                                        # extension is in AUDIO_EXTENSIONS
                                        # (case insensitive -- the extension
                                        # whitelist is the supported-format
                                        # contract: GStreamer may decode more,
                                        # but files with unlisted extensions
                                        # are deliberately not queued), sort
                                        # by basename, populate the player
                                        # queue, update label to '0/N tracks'
                                        # or keep the current selection;
                                        # return number of tracks found;
                                        # tolerate a nonexistent folder
                                        # (return 0, no crash)
              load_file(path) -> bool  # queue EVERY audio file in *path*'s
                                       # parent directory (AUDIO_EXTENSIONS
                                       # whitelist, case-insensitive, sorted
                                       # by basename) with *path* as the
                                       # current track, then start playback;
                                       # False on bad path. This is the
                                       # primary queue-population path.
              play(), pause(), stop(), next_track(), previous_track()
              set_folder_path(path), folder_path() -> str
              buttons() -> list          # [open-file, prev, playpause,
                                        #  stop, next]
              current_title() -> str
        - The open-file button opens a Gtk.FileDialog filtered with a
          Gtk.FileFilter carrying one pattern per AUDIO_EXTENSIONS entry;
          on file chosen -> load_file (which queues the file's whole parent
          directory, so next-track works across all audio files there).
        - Safe to construct headless (no display) as long as it is not
          presented; display-dependent calls are guarded with try/except.
        - on_state_change updates the play/pause icon; on_track_change updates
          the track label.

    Persistence helpers (module level, no GTK):
        default_folder() -> str
            Folder to auto-load on startup: $BREEZE_MUSIC_DIR if set and a
            directory, else ~/Music if it is a directory, else ''.
        A module-level logger writes warnings to
        /home/luke/.config/breeze/music_errors.log (dir created, append
        mode; never crashes if unwritable).

Only gi/GStreamer and the stdlib are used. No external dependencies.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Callable, List, Optional, Tuple


def format_time(ns: int) -> str:
    """Format a nanosecond duration as 'm:ss' (or 'h:mm:ss' for >= 1 hour).

    Negative or unknown values (Gst.CLOCK_TIME_NONE) yield ''.
    """
    if ns is None or ns < 0:
        return ""
    total = int(ns) // 1_000_000_000  # ns -> seconds
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return "%d:%02d:%02d" % (h, m, s)
    return "%d:%02d" % (m, s)

# ---------------------------------------------------------------------------
# Optional GI imports. The module MUST stay importable even when GTK or
# GStreamer typelibs are missing, so everything is guarded.
# ---------------------------------------------------------------------------

_HAVE_GTK = False
_HAVE_GST = False

try:  # pragma: no cover - depends on the runtime environment
    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import GLib, Gtk
    try:
        from gi.repository import Gdk
    except Exception:
        Gdk = None  # type: ignore[assignment]

    _HAVE_GTK = True
except Exception:  # gi or the Gtk 4.0 typelib is unavailable
    Gtk = None  # type: ignore[assignment]
    GLib = None  # type: ignore[assignment]
    Gdk = None  # type: ignore[assignment]

try:  # pragma: no cover - depends on the runtime environment
    import gi

    gi.require_version("Gst", "1.0")
    from gi.repository import Gst

    _HAVE_GST = True
except Exception:
    Gst = None  # type: ignore[assignment]

try:  # Pango is needed only for label ellipsization
    import gi

    gi.require_version("Pango", "1.0")
    from gi.repository import Pango

    _HAVE_PANGO = True
except Exception:
    Pango = None  # type: ignore[assignment]
    _HAVE_PANGO = False


# ---------------------------------------------------------------------------
# Logging: warnings go to ~/.config/breeze/music_errors.log, append mode.
# Never crashes when the file/directory is unwritable.
# ---------------------------------------------------------------------------

_LOG_PATH = os.path.join(os.path.expanduser("~"), ".config", "breeze",
                         "music_errors.log")

log = logging.getLogger("breeze.music")
log.setLevel(logging.WARNING)
if not log.handlers:
    try:
        os.makedirs(os.path.dirname(_LOG_PATH), exist_ok=True)
        _handler = logging.FileHandler(_LOG_PATH, mode="a", encoding="utf-8")
        _handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s"))
        log.addHandler(_handler)
    except Exception:
        # Unwritable config dir: keep the logger silent rather than crash.
        log.addHandler(logging.NullHandler())

# Audio file extensions accepted by MusicBar.load_folder / load_file and by
# the open-file dialog filter (case-insensitive). This whitelist is the
# documented supported-format contract: GStreamer may decode additional
# formats, but files with extensions outside this set are deliberately not
# queued by load_folder.
AUDIO_EXTENSIONS = frozenset({
    ".mp3", ".ogg", ".oga", ".flac", ".wav", ".m4a", ".aac", ".opus",
    ".weba", ".wma", ".mka", ".m4b", ".m4p", ".3gp", ".amr", ".ac3",
    ".eac3", ".ape", ".wv", ".tta", ".shn", ".mpc", ".ofr", ".ofs",
})


def _open_file_icon_name() -> str:
    """Return 'document-open-symbolic' if present, else 'media-optical'.

    Checks the default Gtk.IconTheme; falls back to 'document-open-symbolic'
    when the icon theme cannot be queried (e.g. fully headless).
    """
    preferred = "document-open-symbolic"
    if not _HAVE_GTK or Gdk is None:
        return preferred
    try:
        icon_theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        if icon_theme.has_icon(preferred):
            return preferred
    except Exception:
        pass
    return "media-optical"


# ---------------------------------------------------------------------------
# Persistence helpers (no GTK)
# ---------------------------------------------------------------------------

def default_folder() -> str:
    """Return the folder to auto-load on startup.

    $BREEZE_MUSIC_DIR if set and an existing directory, else ~/Music when it
    is an existing directory, else ''.
    """
    env = os.environ.get("BREEZE_MUSIC_DIR", "")
    if env and os.path.isdir(env):
        return env
    music_dir = os.path.join(os.path.expanduser("~"), "Music")
    if os.path.isdir(music_dir):
        return music_dir
    return ""


# ---------------------------------------------------------------------------
# MusicPlayer: pure GStreamer backend
# ---------------------------------------------------------------------------

class MusicPlayer:
    """Playbin-based audio player with a queue, no GTK widgets.

    See the module docstring for the exact public contract. When GStreamer is
    unavailable every playback method degrades to a no-op and play() returns
    False.
    """

    #: Possible state strings reported through on_state_change.
    STATES = ("stopped", "playing", "paused")

    def __init__(self) -> None:
        self.tracks: List[str] = []
        self.current_index: Optional[int] = None
        self.on_state_change: Optional[Callable[[str], None]] = None
        self.on_track_change: Optional[Callable[[Optional[int]], None]] = None

        self._state = "stopped"
        self._volume = 1.0
        self._pipeline: Any = None
        self._bus_watch_id: Optional[int] = None

        if not _HAVE_GST:
            log.warning("GStreamer unavailable; MusicPlayer runs inert")
            return
        try:
            Gst.init(None)
            self._pipeline = Gst.ElementFactory.make("playbin", "breeze-music")
        except Exception as exc:  # defensive: never raise from the backend
            log.warning("could not build playbin pipeline: %s", exc)
            self._pipeline = None
        if self._pipeline is None:
            log.warning("playbin element missing; playback disabled")
            return

        try:
            bus = self._pipeline.get_bus()
            self._bus_watch_id = bus.add_watch(GLib.PRIORITY_DEFAULT, self._on_bus_message)
        except Exception as exc:
            log.warning("could not watch GStreamer bus: %s", exc)
            self._bus_watch_id = None

        # playbin's own bus carries STATE_CHANGED from child elements too; we
        # only trust transitions of the top-level pipeline object.
        self._pipeline.connect("notify::state", self._on_pipeline_state)

    # -- public API ----------------------------------------------------

    def load(self, path: str) -> bool:
        """Load *path* as the current track. Returns False on failure.

        Never raises. The path is added to the queue when unknown and becomes
        the current track (state 'stopped'); nothing starts playing.
        """
        try:
            path = os.path.abspath(path)
            if not os.path.isfile(path):
                return False
            if path not in self.tracks:
                self.tracks.append(path)
            self.current_index = self.tracks.index(path)
            self._set_uri(path)
            self._set_state("stopped")
            self._emit_track_change()
            return True
        except Exception as exc:
            log.warning("load(%r) failed: %s", path, exc)
            return False

    def play(self) -> bool:
        """Start or resume playback of the current track. False if inert.

        Resume-after-pause keeps the position: we only re-arm the pipeline
        (NULL -> READY -> PLAYING with the uri) when nothing is loaded or
        the previous play stopped at the track start. A plain pause() sets
        the pipeline to PAUSED, and resuming from there must NOT restart
        the track from the beginning.
        """
        if self._pipeline is None:
            return False
        try:
            if self.current_index is None:
                if not self.tracks:
                    return False
                self._select(0)
            # Resuming a paused pipeline: keep the playback position.
            if self._state == "paused":
                self._pipeline.set_state(Gst.State.PLAYING)
                return True
            # playbin in this GStreamer build silently drops a newly set
            # 'uri' when driven NULL -> PLAYING in one go: reaching PLAYING
            # resets the property to its previous value, so the pipeline
            # keeps playing the PREVIOUS track (the "next-track button
            # plays the same audio" bug). Park in NULL, re-arm the uri
            # while READY, and only then go PLAYING.
            if self.current_index is not None:
                self._set_uri(self.tracks[self.current_index])
            self._pipeline.set_state(Gst.State.NULL)
            self._set_uri(self.tracks[self.current_index] if self.current_index is not None else "")
            self._pipeline.set_state(Gst.State.PLAYING)
            return True
        except Exception as exc:
            log.warning("play() failed: %s", exc)
            return False

    def pause(self) -> None:
        """Pause playback (state 'paused')."""
        if self._pipeline is None:
            return
        try:
            self._pipeline.set_state(Gst.State.PAUSED)
        except Exception as exc:
            log.warning("pause() failed: %s", exc)

    def resume(self) -> None:
        """Resume playback after pause()."""
        self.play()

    def stop(self) -> None:
        """Reset to start-of-current-track, state 'stopped', queue untouched."""
        if self._pipeline is None:
            self._set_state("stopped")
            return
        try:
            # NULL releases the pipeline; READY re-arms it at track start.
            self._pipeline.set_state(Gst.State.NULL)
            self._pipeline.set_state(Gst.State.READY)
        except Exception as exc:
            log.warning("stop() failed: %s", exc)
        self._set_state("stopped")

    def next_track(self) -> bool:
        """Advance the queue by one, wrapping to the start at the end.

        The current track stops immediately and the new one starts playing
        from the beginning, even when nothing was playing before.
        """
        if not self.tracks:
            return False
        if len(self.tracks) == 1:
            return True
        self._advance_locked(+1)
        return True

    def previous_track(self) -> bool:
        """Move the queue back by one, wrapping to the end at the start.

        The current track stops immediately and the new one starts playing
        from the beginning.
        """
        if not self.tracks:
            return False
        if len(self.tracks) == 1:
            return True
        self._advance_locked(-1)
        return True

    def _advance_locked(self, delta: int) -> None:
        """Shared wrap-around advance for next/previous buttons."""
        if not self.tracks:
            return
        if self.current_index is None:
            self.current_index = 0
        else:
            self.current_index = (self.current_index + delta) % len(self.tracks)
        self._select(self.current_index, autostart=True)

    def set_volume(self, value: float) -> None:
        """Set playback volume, clamped to [0.0, 1.0]."""
        self._volume = max(0.0, min(1.0, float(value)))
        if self._pipeline is None:
            return
        try:
            self._pipeline.set_property("volume", self._volume)
        except Exception as exc:
            log.warning("set_volume(%r) failed: %s", value, exc)

    def get_volume(self) -> float:
        """Current playback volume in [0.0, 1.0]."""
        return self._volume

    def position_ns(self) -> int:
        """Playback position in nanoseconds; -1 when unknown."""
        if self._pipeline is None:
            return -1
        try:
            ok, pos = self._pipeline.query_position(Gst.Format.TIME)
            return int(pos) if ok and pos >= 0 else -1
        except Exception:
            return -1

    def duration_ns(self) -> int:
        """Total duration of the current track in nanoseconds; -1 when unknown."""
        if self._pipeline is None:
            return -1
        try:
            ok, dur = self._pipeline.query_duration(Gst.Format.TIME)
            return int(dur) if ok and dur >= 0 else -1
        except Exception:
            return -1

    def seek(self, position_ns: int) -> bool:
        """Seek the current track to *position_ns* (clamped to [0, duration]).

        Works while playing, paused or stopped. Returns False when the
        position/duration is unknown or the seek fails (e.g. live stream).
        """
        if self._pipeline is None or position_ns < 0:
            return False
        dur = self.duration_ns()
        target = int(position_ns)
        if dur >= 0:
            target = max(0, min(target, dur - 1))
        try:
            if self._pipeline.get_state(0)[1] == Gst.State.NULL:
                # Parked pipeline: a seek would be dropped, so bring it to
                # READY first (seeking in READY is valid and arms the new
                # position for the next play).
                self._pipeline.set_state(Gst.State.READY)
            ok = self._pipeline.seek(1.0, Gst.Format.TIME,
                                     Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT,
                                     Gst.SeekType.SET, target,
                                     Gst.SeekType.NONE, -1)
            return bool(ok)
        except Exception as exc:
            log.warning("seek(%r) failed: %s", position_ns, exc)
            return False

    def time_label(self) -> str:
        """'position / duration' string for the current track, e.g. '1:05 / 3:42'.

        Returns '' when the position or duration is unknown (no track loaded,
        live stream, or GStreamer unavailable).
        """
        pos = self.position_ns()
        dur = self.duration_ns()
        if pos < 0 and dur < 0:
            return ""
        pos_s = format_time(pos) if pos >= 0 else "--:--"
        dur_s = format_time(dur) if dur >= 0 else "--:--"
        return "%s / %s" % (pos_s, dur_s)

    # -- properties ----------------------------------------------------

    @property
    def is_playing(self) -> bool:
        """True while the pipeline reports the 'playing' state."""
        return self._state == "playing"

    @property
    def title(self) -> str:
        """Basename (without extension) of the current track, or ''."""
        if self.current_index is None:
            return ""
        try:
            return os.path.splitext(os.path.basename(self.tracks[self.current_index]))[0]
        except (IndexError, TypeError):
            return ""

    # -- internals -----------------------------------------------------

    def _select(self, index: int, autostart: bool = False) -> bool:
        """Point current_index at *index* (clamped) and load that track.

        The previous track stops immediately. Playback starts again when we
        were already playing, or when *autostart* is True (used by the
        next/previous buttons so selecting a track always starts it).

        Setting the same URI on a PLAYING pipeline does NOT restart it, so
        we always drop to NULL first and re-arm from READY before PLAYING.
        """
        if not self.tracks:
            self.current_index = None
            self._emit_track_change()
            return False
        index = max(0, min(index, len(self.tracks) - 1))
        was_playing = self._state == "playing"
        self.current_index = index
        self._set_uri(self.tracks[index])
        self._emit_track_change()
        if was_playing or autostart:
            try:
                if self._pipeline is not None:
                    self._pipeline.set_state(Gst.State.NULL)
                    self._pipeline.set_state(Gst.State.READY)
            except Exception:
                pass
            self.play()
        else:
            self._set_state("stopped")
        return True

    def _set_uri(self, path: str) -> None:
        if self._pipeline is None:
            return
        self._pipeline.set_property("uri", Gst.filename_to_uri(path))

    def _uri_is_loaded(self) -> bool:
        """Cheap check that the pipeline still holds a URI."""
        if self._pipeline is None or self.current_index is None:
            return False
        try:
            return bool(self._pipeline.get_property("uri"))
        except Exception:
            return False

    def _set_state(self, state: str) -> None:
        if state == self._state:
            return
        self._state = state
        if self.on_state_change is not None:
            try:
                self.on_state_change(state)
            except Exception as exc:
                log.warning("on_state_change callback raised: %s", exc)

    def _emit_track_change(self) -> None:
        if self.on_track_change is not None:
            try:
                self.on_track_change(self.current_index)
            except Exception as exc:
                log.warning("on_track_change callback raised: %s", exc)

    def _on_bus_message(self, bus: Any, message: Any) -> bool:
        """GStreamer bus watch callback; keep watching (return True)."""
        try:
            mtype = message.type
            if mtype == Gst.MessageType.EOS:
                self._on_eos()
            elif mtype == Gst.MessageType.ERROR:
                err, debug = message.parse_error()
                log.warning("GStreamer error: %s (%s)", err.message, debug or "")
                self.stop()
            elif mtype == Gst.MessageType.STATE_CHANGED:
                # playbin's bus also carries STATE_CHANGED from child elements
                # (decoders, sinks); their NULL transitions must not be
                # mistaken for a stop of the whole pipeline. Only trust the
                # top-level playbin's own transitions.
                src = self._message_src(message)
                if src is None or src is self._pipeline:
                    _old, new, _pending = message.parse_state_changed()
                    if new == Gst.State.PLAYING:
                        self._set_state("playing")
                    elif new == Gst.State.PAUSED:
                        self._set_state("paused")
                    else:
                        self._set_state("stopped")
        except Exception as exc:
            log.warning("bus message handling failed: %s", exc)
        return True

    @staticmethod
    def _message_src(message: Any) -> Any:
        """Return the source element of a bus message, or None.

        The GI binding exposes this differently across builds: attribute
        `src`, method `get_src()`, or property 'src'. Guard all three so
        the callback never dies with AttributeError (which would silently
        break EOS auto-advance and state tracking).
        """
        try:
            return message.src
        except AttributeError:
            pass
        try:
            fn = getattr(message, "get_src", None)
            if callable(fn):
                return fn()
        except Exception:
            pass
        try:
            return message.get_property("src")
        except Exception:
            pass
        return None

    def _on_pipeline_state(self, pipeline: Any, _param: Any) -> None:
        """notify::state handler: mirror the top-level pipeline state.

        The GStreamer bus also reports STATE_CHANGED for child elements
        (decoders, sinks), whose NULL transitions must not be mistaken for
        a stop of the whole pipeline. Only the pipeline's own 'state'
        property drives our state string.
        """
        try:
            new = pipeline.get_state(0)[1]
        except Exception:
            return
        if new == Gst.State.PLAYING:
            self._set_state("playing")
        elif new == Gst.State.PAUSED:
            self._set_state("paused")
        else:
            self._set_state("stopped")

    def _on_eos(self) -> None:
        """End of stream: advance the queue, wrapping cyclically.

        With more than one track the queue loops forever (last track ->
        first). A single-track queue stops at the end, as before.
        """
        if not self.tracks or self.current_index is None:
            self.stop()
            return
        if len(self.tracks) > 1:
            self._select((self.current_index + 1) % len(self.tracks))
        else:
            # Single track finished: reset the pipeline so the state stays
            # 'stopped' (a parked-at-EOS pipeline still reports PLAYING).
            self.stop()


# ---------------------------------------------------------------------------
# MusicBar: GTK4 UI widget
# ---------------------------------------------------------------------------

if _HAVE_GTK:

    class MusicBar(Gtk.Box):
        """Horizontal control bar for MusicPlayer, embedded in Breeze.

        See the module docstring for the exact public contract.
        """

        def __init__(self) -> None:
            super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            self.add_css_class("breeze-musicbar")

            self._player = MusicPlayer()
            self._folder_path = ""

            self._file_btn = Gtk.Button.new_from_icon_name(_open_file_icon_name())
            self._file_btn.set_tooltip_text("Open audio file")
            self._prev_btn = Gtk.Button.new_from_icon_name("media-skip-backward-symbolic")
            self._playpause_btn = Gtk.Button.new_from_icon_name("media-playback-start-symbolic")
            self._stop_btn = Gtk.Button.new_from_icon_name("media-playback-stop-symbolic")
            self._next_btn = Gtk.Button.new_from_icon_name("media-skip-forward-symbolic")

            for btn in self.buttons():
                btn.add_css_class("flat")

            self._label = Gtk.Label(label="No track loaded")
            self._label.set_hexpand(True)
            self._label.set_halign(Gtk.Align.START)
            if _HAVE_PANGO:
                self._label.set_ellipsize(Pango.EllipsizeMode.END)

            # Track time label: 'position / duration' moved to the LEFT of
            # the volume slider (next to the 'vol.' label).
            self._time_label = Gtk.Label(label="")
            self._time_label.set_halign(Gtk.Align.END)

            # Seek bar: draggable position slider over the current track.
            self._seek_scale = Gtk.Scale.new(
                Gtk.Orientation.HORIZONTAL,
                Gtk.Adjustment.new(0.0, 0.0, 1.0, 0.0, 0.0, 0.0))
            self._seek_scale.set_draw_value(False)
            self._seek_scale.set_hexpand(True)  # share leftover bar width
            self._seek_scale.set_size_request(140, -1)
            self._seek_scale.set_tooltip_text("Seek")
            # Keep the handler id so the periodic refresh can block the
            # echo while moving the handle. NOTE: block it on the WIDGET
            # (handler_block by id); the adjustment's handler_block_by_func
            # does not see value-changed handlers on this binding and
            # raises TypeError, which used to kill every timer tick and
            # freeze the handle at 0 (the 'progress bar stuck' bug).
            self._seek_value_handler_id = self._seek_scale.connect(
                "value-changed", self._on_seek_moved)
            # Pointer input on GTK4 Scale must be handled through a
            # gesture, NOT through the 'button-press-event' signal: in
            # GTK4 that legacy signal fires AFTER the internal GtkRange
            # drag handling has already run, so the drag fights the live
            # seek updates of the timer (the 'slider tilts/jumps while
            # dragging' bug). With a press/release gesture we set
            # _seek_dragging BEFORE the range moves the handle, so every
            # value-changed echo is suppressed until the press is
            # released. This GTK4 build lacks GtkGestureMultiPress/Gtk-
            # GestureSingle; GtkGestureClick provides the same press/
            # release semantics (set_button(1) = left button only).
            press_gesture = Gtk.GestureClick.new()
            press_gesture.set_button(1)
            press_gesture.connect("pressed", self._on_seek_press_gesture)
            press_gesture.connect("released", self._on_seek_release_gesture)
            self._seek_scale.add_controller(press_gesture)
            self._seek_press_gesture = press_gesture
            self._seek_dragging = False
            self._seek_debounce_id: Optional[int] = None
            self._seek_duration_ns = 0  # cached per track, for seek mapping

            # Duration label (full track 'm:ss') is now shown as part of
            # the 'position / duration' time label, so remove the separate
            # duration label.

            # Volume slider (Gtk.Scale with horizontal orientation)
            self._volume_scale = Gtk.Scale.new(Gtk.Orientation.HORIZONTAL, Gtk.Adjustment.new(1.0, 0.0, 1.0, 0.01, 0.1, 0.0))
            self._volume_scale.set_draw_value(False)
            self._volume_scale.set_size_request(120, -1)
            self._volume_scale.add_css_class("volume")
            self._volume_scale.connect("value-changed", self._on_volume_changed)
            try:
                from breeze import locales as _locales
                self._volume_scale.set_tooltip_text(_locales.t("volume"))
            except Exception:
                self._volume_scale.set_tooltip_text("Volume")

            # "Vol." label to the LEFT of the volume slider.
            self._volume_label = Gtk.Label(label="vol.")
            self._volume_label.set_halign(Gtk.Align.END)

            self.append(self._file_btn)
            self.append(self._prev_btn)
            self.append(self._playpause_btn)
            self.append(self._stop_btn)
            self.append(self._next_btn)
            self.append(self._time_label)
            self.append(self._seek_scale)
            self.append(self._label)
            self.append(self._volume_label)
            self.append(self._volume_scale)

            self._file_btn.connect("clicked", self._on_file_clicked)
            self._prev_btn.connect("clicked", lambda *_: self.previous_track())
            self._playpause_btn.connect("clicked", self._on_playpause_clicked)
            self._stop_btn.connect("clicked", lambda *_: self.stop())
            self._next_btn.connect("clicked", lambda *_: self.next_track())

            self._player.on_state_change = self._on_state_change
            self._player.on_track_change = self._on_track_change

            # Timer to update the time label every second while playing.
            self._time_timer_id: Optional[int] = None
            self._start_time_timer()

        # -- public API ------------------------------------------------

        @property
        def player(self) -> MusicPlayer:
            """The underlying MusicPlayer instance."""
            return self._player

        def load_folder(self, path: str) -> int:
            """Scan *path* for audio files, queue them, update the label.

            Extensions are matched case-insensitively; files are sorted by
            basename. Returns the number of tracks found; a nonexistent or
            unreadable folder yields 0 without raising.
            """
            files = self._scan_audio_files(path)
            n = self._set_queue(files)
            if n:
                self._set_label_text("0/%d tracks" % n)
            return n

        def load_file(self, path: str) -> bool:
            """Queue every audio file of *path*'s parent directory, play *path*.

            The queue is replaced by all audio files found in the parent
            directory of *path* (AUDIO_EXTENSIONS whitelist, case-insensitive,
            sorted by basename) with *path* as the current track, then
            playback starts. This makes the next/previous-track buttons work
            across all audio files in that folder. Returns True when playback
            started; never raises.
            """
            if not path:
                return False
            full = os.path.abspath(path)
            if not os.path.isfile(full):
                log.warning("load_file: not a file: %r", path)
                return False
            files = self._scan_audio_files(os.path.dirname(full)) or [full]
            self._set_queue(files)
            self._player.current_index = self._player.tracks.index(full)
            self._player.on_track_change(self._player.current_index)
            if self._player.load(full):
                self.play()
                return True
            # Playback inert (no GStreamer): keep the queue/label consistent.
            self._player.current_index = self._player.tracks.index(full)
            self._player.on_track_change(self._player.current_index)
            return False

        def _scan_audio_files(self, folder: str) -> List[str]:
            """Absolute paths of *folder*'s audio files, sorted by basename.

            Extension matching is case-insensitive against AUDIO_EXTENSIONS.
            An empty list is returned for a missing/unreadable folder.
            """
            if not folder:
                return []
            try:
                entries = list(os.scandir(folder))
            except OSError:
                return []
            files: List[str] = []
            for entry in entries:
                try:
                    if not entry.is_file():
                        continue
                    ext = os.path.splitext(entry.name)[1].lower()
                    if ext in AUDIO_EXTENSIONS:
                        files.append(os.path.abspath(entry.path))
                except OSError:
                    continue
            files.sort(key=lambda p: os.path.basename(p).lower())
            return files

        def _set_queue(self, files: List[str]) -> int:
            """Replace the player queue with *files* and update the label.

            Returns the number of tracks queued. No track is selected
            (current_index is None) until the user starts playback.
            """
            self._player.tracks = list(files)
            self._player.current_index = None
            self._player.on_track_change = self._on_track_change
            n = len(files)
            if n:
                self._set_label_text("0/%d tracks" % n)
            else:
                self._set_label_text("No track loaded")
            return n

        def play(self) -> bool:
            """Start/resume playback. Returns False when playback is inert."""
            return self._player.play()

        def pause(self) -> None:
            """Pause playback."""
            self._player.pause()

        def stop(self) -> None:
            """Stop playback without advancing the queue."""
            self._player.stop()

        def next_track(self) -> bool:
            """Advance the queue by one (delegates to the player)."""
            return self._player.next_track()

        def previous_track(self) -> bool:
            """Move the queue back by one (delegates to the player)."""
            return self._player.previous_track()

        def set_folder_path(self, path: str) -> None:
            """Remember the folder path (used as FileDialog initial folder)."""
            self._folder_path = path or ""

        def folder_path(self) -> str:
            """The remembered folder path ('' when unset)."""
            return self._folder_path

        def buttons(self) -> List[Any]:
            """The control buttons, in order.

            [open-file, prev, playpause, stop, next]
            """
            return [self._file_btn, self._prev_btn,
                    self._playpause_btn, self._stop_btn, self._next_btn]

        def current_title(self) -> str:
            """Current track title, or 'No track loaded' when empty."""
            title = self._player.title
            return title if title else "No track loaded"

        # -- internals ---------------------------------------------------

        def _set_label_text(self, text: str) -> None:
            self._label.set_text(text)

        def _on_playpause_clicked(self, *_: Any) -> None:
            if self._player.is_playing:
                self.pause()
            else:
                # 'paused' must resume in place; anything else (stopped)
                # starts the current track from the beginning.
                if self._player._state == "paused":
                    self._player.resume()
                else:
                    self.play()

        # -- seek bar ----------------------------------------------------

        def _on_seek_press_gesture(self, *_args) -> bool:
            """Left button pressed on the seek slider: freeze timer updates.

            Signature is *_args on purpose: the exact argument list this
            PyGObject binding passes to gesture signals varies per build,
            and a fixed signature raises TypeError inside the signal
            emission (swallowed by GObject, so the flag never gets set and
            seeking silently stops working).
            """
            self._note_seek_user_input()
            return False  # let the Scale handle the click/drag normally

        def _on_seek_release_gesture(self, *_args) -> bool:
            """Left button released: seek to the picked position."""
            self._cancel_seek_debounce()
            self._seek_dragging = False
            self._seek_to_value()
            return False

        def _on_seek_moved(self, *_args) -> None:
            """value-changed handler: real user input moved the slider.

            The timer's own updates are handler-blocked, so this fires ONLY
            for genuine user interaction. Debounce it: while the user keeps
            moving the handle, keep pushing the seek back; 250 ms after the
            last change, seek once to the final position. This is the
            robust path that works even if the gesture's pressed/released
            signals never fire on this binding.
            """
            self._note_seek_user_input()

        def _note_seek_user_input(self) -> None:
            """Mark the drag active and (re)schedule the debounced seek."""
            self._seek_dragging = True
            self._cancel_seek_debounce()
            self._seek_debounce_id = GLib.timeout_add(250, self._seek_debounce_fire)

        def _cancel_seek_debounce(self) -> None:
            if self._seek_debounce_id is not None:
                GLib.source_remove(self._seek_debounce_id)
                self._seek_debounce_id = None

        def _seek_debounce_fire(self) -> bool:
            """250 ms after the last user input: seek once, unfreeze timer."""
            self._seek_debounce_id = None
            self._seek_dragging = False
            self._seek_to_value()
            return False

        def _seek_to_value(self) -> None:
            """Map the slider value (0..1) to a position and seek."""
            dur_ns = self._seek_duration_ns
            if dur_ns <= 0:
                return
            frac = self._seek_scale.get_value()
            pos_ns = int(frac * dur_ns)
            self._player.seek(pos_ns)
            self._update_time_label()

        def _on_state_change(self, state: str) -> None:
            icon = ("media-playback-pause-symbolic" if state == "playing"
                    else "media-playback-start-symbolic")
            try:
                self._playpause_btn.set_icon_name(icon)
            except Exception:
                pass
            self._update_time_label()

        def _on_track_change(self, index: Optional[int]) -> None:
            title = self._player.title
            if title:
                self._set_label_text(title)
            elif self._player.tracks:
                self._set_label_text("0/%d tracks" % len(self._player.tracks))
            else:
                self._set_label_text("No track loaded")
            self._update_time_label()

        def _start_time_timer(self) -> None:
            """Start a GLib timer that refreshes the time label every second."""
            if self._time_timer_id is not None:
                return
            self._time_timer_id = GLib.timeout_add_seconds(1, self._tick_time_label)

        def _tick_time_label(self) -> bool:
            """Timer callback: refresh the time label; keep running."""
            self._update_time_label()
            return True  # keep the timer alive

        def _update_time_label(self) -> None:
            """Refresh the time label and seek slider from the player."""
            try:
                text = self._player.time_label()
            except Exception:
                text = ""
            try:
                self._time_label.set_text(text)
            except Exception:
                pass
            self._update_seek_scale()

        def _update_duration_label(self) -> None:
            """No-op: the duration is now part of the 'position / duration'
            time label, shown left of the volume slider."""
            pass

        def _update_seek_scale(self) -> None:
            """Sync the seek slider with the current playback position.

            The slider range is 0..1 (fraction of the track). While the user
            is dragging it we leave it alone; otherwise we move the handle
            to the live position.
            """
            if self._seek_dragging:
                return
            dur_ns = self._player.duration_ns()
            self._seek_duration_ns = dur_ns if dur_ns > 0 else 0
            if dur_ns <= 0:
                # Unknown duration (no track / live stream): flatten the bar.
                adj = self._seek_scale.get_adjustment()
                if adj.get_upper() != 1.0:
                    adj.configure(0.0, 1.0, 1.0, 0.0, 0.0, 0.0)
                self._seek_scale.set_sensitive(False)
                return
            self._seek_scale.set_sensitive(True)
            pos_ns = self._player.position_ns()
            frac = 0.0 if pos_ns < 0 else max(0.0, min(1.0, pos_ns / dur_ns))
            # Block the value-changed signal so our own update doesn't echo
            # back into a seek (the slider is only authoritative on release).
            # Block on the widget by handler id: the adjustment-level
            # handler_block_by_func does not see this handler on this
            # binding and raises TypeError (frozen-handle bug).
            self._seek_scale.handler_block(self._seek_value_handler_id)
            try:
                self._seek_scale.set_value(frac)
            finally:
                self._seek_scale.handler_unblock(self._seek_value_handler_id)

        def _on_volume_changed(self, scale: Any) -> None:
            """Scale slider moved: update player volume."""
            vol = scale.get_value()
            self._player.set_volume(vol)

        def _on_file_clicked(self, *_: Any) -> None:
            """Open a single-audio-file chooser (GTK4 FileDialog, native fallback).

            On file chosen -> load_file, which queues the file's parent
            directory (all AUDIO_EXTENSIONS files, sorted by basename) with
            the chosen file current, so next-track works across the folder.
            """
            try:
                dialog = Gtk.FileDialog.new()
                dialog.set_title("Open audio file")
                dialog.set_filters(self._audio_file_filters())
                parent = self._transient_window()
                dialog.open(parent, None, self._file_chosen, None)
                return
            except Exception as exc:
                log.warning("Gtk.FileDialog unavailable: %s", exc)
            self._fallback_file_chooser()

        def _transient_window(self) -> Any:
            """Best-effort Gtk.Window ancestor of this bar (None when headless)."""
            try:
                return self.get_ancestor(Gtk.Window)
            except Exception:
                return None

        def _audio_file_filters(self) -> Any:
            """GLib.ListModel of Gtk.FileFilter (one pattern per extension)."""
            try:
                gfilter = Gtk.FileFilter()
                gfilter.set_name("Audio files")
                for ext in sorted(AUDIO_EXTENSIONS):
                    gfilter.add_pattern("*" + ext)
                from gi.repository import Gio
                store = Gio.ListStore.new(Gtk.FileFilter)
                store.append(gfilter)
                return store
            except Exception as exc:
                log.warning("could not build file filter: %s", exc)
                return None

        def _file_chosen(self, dialog: Any, result: Any, _user_data: Any = None) -> None:
            """Gtk.FileDialog open_file callback."""
            try:
                file = dialog.open_finish(result)
            except Exception as exc:
                log.warning("file selection failed: %s", exc)
                return
            if file is None:
                return
            try:
                path = file.get_path()
            except Exception:
                path = None
            if path:
                self.set_folder_path(os.path.dirname(path))
                self.load_file(path)

        def _fallback_file_chooser(self) -> None:
            """Gtk.FileChooserNative fallback for old GTK builds."""
            try:
                parent = self._transient_window()
                chooser = Gtk.FileChooserNative.new(
                    "Open audio file", parent,
                    Gtk.FileChooserAction.OPEN, None, None)
                try:
                    chooser.select_multiple_files(False)
                except Exception:
                    pass
                chooser.connect("response", self._native_file_response)
                chooser.show()
            except Exception as exc:
                log.warning("file chooser fallback failed: %s", exc)

        def _native_file_response(self, chooser: Any, response: Any) -> None:
            try:
                if response == Gtk.ResponseType.ACCEPT:
                    file = chooser.get_file()
                    if file is not None:
                        path = file.get_path()
                        if path:
                            self.set_folder_path(os.path.dirname(path))
                            self.load_file(path)
            except Exception as exc:
                log.warning("native file response failed: %s", exc)
            finally:
                try:
                    chooser.destroy()
                except Exception:
                    pass

else:  # GTK unavailable: keep the module importable with a minimal stub.

    class MusicBar:  # type: ignore[no-redef]
        """Headless stub mirroring the MusicBar contract (no GTK available)."""

        def __init__(self) -> None:
            self._player = MusicPlayer()
            self._folder_path = ""
            self._label_text = "No track loaded"

        @property
        def player(self) -> MusicPlayer:
            return self._player

        def load_folder(self, path: str) -> int:
            files: List[str] = []
            try:
                for name in sorted(os.listdir(path), key=str.lower):
                    full = os.path.join(path, name)
                    if (os.path.isfile(full)
                            and os.path.splitext(name)[1].lower() in AUDIO_EXTENSIONS):
                        files.append(os.path.abspath(full))
            except OSError:
                return 0
            self._player.tracks = files
            self._player.current_index = None
            self._label_text = ("0/%d tracks" % len(files)) if files else "No track loaded"
            return len(files)

        def load_file(self, path: str) -> bool:
            """Queue the file's parent directory (headless, no playback).

            Mirrors the GTK contract for queue population: all AUDIO_EXTENSIONS
            files of the parent folder are queued (sorted by basename) with
            *path* as the current track. Returns False since playback is inert
            headless.
            """
            if not path:
                return False
            full = os.path.abspath(path)
            if not os.path.isfile(full):
                return False
            files = self._scan_audio_files(os.path.dirname(full)) or [full]
            self._player.tracks = files
            self._player.current_index = files.index(full) if full in files else None
            self._label_text = (
                ("0/%d tracks" % len(files)) if files else "No track loaded")
            return False

        def _scan_audio_files(self, folder: str) -> List[str]:
            if not folder:
                return []
            files: List[str] = []
            try:
                for name in os.listdir(folder):
                    full_path = os.path.join(folder, name)
                    if (os.path.isfile(full_path)
                            and os.path.splitext(name)[1].lower() in AUDIO_EXTENSIONS):
                        files.append(os.path.abspath(full_path))
            except OSError:
                return []
            files.sort(key=lambda p: os.path.basename(p).lower())
            return files

        def play(self) -> bool:
            return self._player.play()

        def pause(self) -> None:
            self._player.pause()

        def stop(self) -> None:
            self._player.stop()

        def next_track(self) -> bool:
            return self._player.next_track()

        def previous_track(self) -> bool:
            return self._player.previous_track()

        def set_folder_path(self, path: str) -> None:
            self._folder_path = path or ""

        def folder_path(self) -> str:
            return self._folder_path

        def buttons(self) -> List[Any]:
            return []

        def current_title(self) -> str:
            return self._player.title or self._label_text

        def _on_folder_clicked(self, *_: Any) -> None:
            """Headless stub: no-op."""
            pass

        def _start_time_timer(self) -> None:
            """Headless stub: no timer."""
            pass

        def _update_time_label(self) -> None:
            """Headless stub: no label."""
            pass