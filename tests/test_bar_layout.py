#!/usr/bin/env python3
"""Verify bar layout: no duration label left of seek bar; time label left of vol."""
import os, sys, struct, math, wave
sys.path.insert(0, "/home/luke/Github/breeze")
os.environ["DISPLAY"] = ":0"
os.environ["XDG_RUNTIME_DIR"] = "/run/user/1000"

from breeze import music
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib

tone = "/tmp/breeze_layout_tone.wav"
with wave.open(tone, "w") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(8000)
    frames = b"".join(
        struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * t / 8000)))
        for t in range(8000 * 30)
    )
    w.writeframes(frames)

bar = music.MusicBar()
bar.load_file(tone)
bar.play()

results = []

def check(name, cond, extra=""):
    results.append((name, bool(cond), extra))

def sample():
    check("slider moves during playback",
          bar._seek_scale.get_value() > 0.0,
          f"value={bar._seek_scale.get_value():.3f}")
    check("time label shows 'pos / dur'",
          "/" in bar._time_label.get_text() and bar._time_label.get_text() != "",
          f"got {bar._time_label.get_text()!r}")
    check("vol label present", bar._volume_label.get_text() == "vol.")
    check("no separate duration label attr",
          not hasattr(bar, "_duration_label"),
          "")
    # widget order: time label BEFORE seek scale, vol label BEFORE volume scale
    # (GTK4 Box: walk children via get_first_child / get_next_sibling)
    kids = []
    c = bar.get_first_child()
    while c is not None:
        kids.append(c)
        c = c.get_next_sibling()
    idx_time = kids.index(bar._time_label)
    idx_seek = kids.index(bar._seek_scale)
    idx_vollabel = kids.index(bar._volume_label)
    idx_vol = kids.index(bar._volume_scale)
    check("time label before seek bar", idx_time < idx_seek,
          f"time@{idx_time} seek@{idx_seek}")
    check("vol label before volume slider", idx_vollabel < idx_vol,
          f"vollabel@{idx_vollabel} vol@{idx_vol}")
    return True

def finish():
    bar.stop()
    loop.quit()
    return False

loop = GLib.MainLoop()
GLib.timeout_add(2000, sample)
GLib.timeout_add(2100, finish)
GLib.timeout_add(6000, loop.quit)
loop.run()

for name, ok, extra in results:
    print(("PASS " if ok else "FAIL ") + name + ("  " + extra if extra else ""))
sys.exit(0 if all(ok for _, ok, _ in results) else 1)