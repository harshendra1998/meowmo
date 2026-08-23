#!/usr/bin/env python3
"""Capture product screenshots of Meowmo, staged like the demo video.

    python shots.py          writes dist/shots/*.png

Uses the demo's backdrop and framing, so nothing of your desktop is captured, and a
throwaway data file, so your own notes are untouched.
"""
import subprocess, sys, time
from datetime import datetime, timedelta
from pathlib import Path

import demo                                                   # staging: backdrop + framing
import cat

OUT = Path(__file__).resolve().parent / "dist" / "shots"
SEED = {
    "chats": [
        {"at": datetime.now().isoformat(timespec="minutes"),
         "msgs": [{"role": "user", "text": "why do cats knead blankets?"},
                  {"role": "assistant",
                   "text": "**Kneading is a kitten reflex that never switches off.**\n\n"
                           "- nursing kittens knead to start the milk\n"
                           "- adults keep it as a *contentment* signal\n"
                           "- the paws leave scent, so the blanket becomes theirs\n\n"
                           "Try `a folded towel` if the claws catch."}]},
        {"at": (datetime.now() - timedelta(days=1)).isoformat(timespec="minutes"),
         "msgs": [{"role": "user", "text": "explain tkinter grid vs pack"}]},
        {"at": (datetime.now() - timedelta(days=3)).isoformat(timespec="minutes"),
         "msgs": [{"role": "user", "text": "is 40 too old to learn rust"}]},
    ],
    "notes": [
        {"at": (datetime.now() - timedelta(days=4)).isoformat(timespec="minutes"),
         "text": "book: the mushroom at the end of the world"},
        {"at": (datetime.now() - timedelta(days=1)).isoformat(timespec="minutes"),
         "text": "groceries — oat milk, chili oil, limes"},
        {"at": datetime.now().isoformat(timespec="minutes"),
         "text": "wifi password is taped under the router"},
    ],
    "meetings": [
        {"at": (datetime.now() + timedelta(minutes=1)).isoformat(timespec="minutes"),
         "title": "standup", "alerted": True},
        {"at": (datetime.now() + timedelta(hours=2, minutes=15)).isoformat(timespec="minutes"),
         "title": "1:1 with priya", "alerted": False},
        {"at": (datetime.now() + timedelta(days=1)).isoformat(timespec="minutes"),
         "title": "dentist", "alerted": False},
    ],
    "settings": {"startup": False, "theme": "light", "cat": "blocky",
                 "keys": {"openrouter": "sk-or-demo"}},
}


def grab(d, name, ox=None):
    d.app.update()
    d.app.update_idletasks()
    time.sleep(0.35)                                          # let Windows paint
    path = OUT / f"{name}.png"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "gdigrab", "-draw_mouse", "0",
                    "-offset_x", str(ox if ox is not None else int(d.box[0] * d.scale)),
                    "-offset_y", str(int(d.box[1] * d.scale)),
                    "-video_size", f"{demo.FRAME[0]}x{demo.FRAME[1]}",
                    "-i", "desktop", "-frames:v", "1", str(path)], check=True)
    print("  ", path.name)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    import json
    cat.DATA.write_text(json.dumps(SEED), "utf-8")
    d = demo.Demo()
    app = d.app
    app.data = cat.load()
    cat.set_theme("light")
    d.caption("", "")
    app.after(300, d.keep_on_top)

    def shot(name, setup, caption=("", ""), ox=None):
        d.caption(*caption)
        setup()
        grab(d, name, ox)

    print("writing screenshots:")
    shot("01-hero", lambda: (d.hide(), app.switch("ai")),
         ("Meowmo", "a desk cat that keeps your notes, meetings and AI chat"))
    shot("02-chats", lambda: app.open_panel(app.view_chats))
    shot("03-chat", lambda: app.open_chat(app.data["chats"][0]))
    shot("04-notes", lambda: app.switch("notes"))
    shot("05-note-editor", lambda: app.open_panel(lambda: app.view_note(app.data["notes"][-1])))
    shot("06-schedule", lambda: app.switch("schedule"))
    shot("07-meeting-editor", lambda: app.open_panel(app.view_meeting))
    shot("08-settings", lambda: app.open_panel(app.view_settings))

    def dark():
        app.data["settings"]["theme"] = "dark"
        cat.set_theme("dark")
        app.open_chat(app.data["chats"][0])
    shot("09-dark", dark)

    def alerting():
        app.data["settings"]["theme"] = "light"
        cat.set_theme("light")
        d.hide()
        app.say("⏰ standup in 5 min!", 60)
        app.draw()
    shot("10-alert", alerting, ("Five minutes before", "a bubble, a meow, ears up"))

    def wear(who):
        if app.bubble:                            # the alert bubble must not linger
            app.bubble.destroy()
            app.bubble = None
        app.mood, app.mood_off = "idle", 0
        app.data["settings"]["cat"] = who
        app.draw()
    for who in ("loaf", "chibi", "slim", "classic"):
        shot(f"11-cat-{who}", lambda w=who: wear(w))

    def peek():
        d.hide()
        wear("blocky")
        app.x = app.winfo_screenwidth() - cat.PEEK     # the real screen edge: that is what
        app.geometry(f"+{int(app.x)}+{int(app.y)}")    # makes the head lean back in
        for _ in range(10):
            app.draw()
            app.update()
    # framed against the screen's right edge, since that is where the cat now sits
    shot("12-peek", peek, ox=int(app.winfo_screenwidth() * d.scale) - demo.FRAME[0])

    app.destroy()
    print("done ->", OUT)


if __name__ == "__main__":
    main()
