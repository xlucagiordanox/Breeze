#!/usr/bin/env python3
"""Test per il tempo del brano (position/duration) nella MusicBar."""
import sys
import os
import struct
import math
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from breeze import music

fails = 0


def check(name, cond, extra=""):
    global fails
    if cond:
        print(f"[OK] {name}")
    else:
        print(f"[FAIL] {name} {extra}")
        fails = 1


# 1. format_time
check("format_time(-1) == ''", music.format_time(-1) == "")
check("format_time(None) == ''", music.format_time(None) == "")
check("format_time(0) == '0:00'", music.format_time(0) == "0:00")
check("format_time(65s) == '1:05'", music.format_time(65_000_000_000) == "1:05")
check("format_time(222s) == '3:42'", music.format_time(222_000_000_000) == "3:42")
check("format_time(1h5s) == '1:00:05'",
      music.format_time(3_605_000_000_000) == "1:00:05")

# 2. Player time queries without a track
player = music.MusicPlayer()
check("no track: position_ns == -1", player.position_ns() == -1)
check("no track: duration_ns == -1", player.duration_ns() == -1)
check("no track: time_label == ''", player.time_label() == "")

# 3. Time queries with a real file (needs GStreamer)
if music._HAVE_GST:
    tone = "/tmp/breeze_test_time_label.wav"
    with wave.open(tone, "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        frames = b"".join(
            struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * t / 8000)))
            for t in range(8000 * 3)  # 3 seconds
        )
        w.writeframes(frames)

    check("load tone", player.load(tone))

    # Duration becomes known once the pipeline is PLAYING (or READY after load).
    player.play()

    import gi
    gi.require_version("Gtk", "4.0")
    from gi.repository import GLib

    loop = GLib.MainLoop()
    labels = []

    def sample():
        labels.append(player.time_label())
        return True

    def finish():
        player.stop()
        loop.quit()
        return False

    GLib.timeout_add(1000, sample)
    GLib.timeout_add(2000, sample)
    GLib.timeout_add(2200, finish)
    GLib.timeout_add(6000, loop.quit)
    loop.run()

    check("time_label non-empty during playback",
          any(lbl for lbl in labels), f"labels={labels}")
    check("time_label contains '/'",
          any("/" in lbl for lbl in labels), f"labels={labels}")
    check("position resets after stop", player.position_ns() == -1)
    check("time_label empty after stop", player.time_label() == "")
    os.unlink(tone)

# 4. MusicBar exposes the time label (GTK available)
if music._HAVE_GTK:
    bar = music.MusicBar()
    check("MusicBar has _time_label", hasattr(bar, "_time_label"))
    check("time label starts empty", bar._time_label.get_text() == "")

print("TEST COMPLETATO" if not fails else "TEST FALLITI")
sys.exit(fails)