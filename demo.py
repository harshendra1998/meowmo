#!/usr/bin/env python3
"""Drive Meowmo through a scripted product demo, on a clean backdrop, for screen capture.

    set OPENROUTER_API_KEY=...   (the chat scene makes a real streaming call)
    python demo.py               run the storyboard
    python demo.py --record      run it while ffmpeg records dist/meowmo-demo.mp4

Nothing here touches your real notes: the app runs against a throwaway data file.
"""
import ctypes, json, os, subprocess, sys, tempfile, time
import tkinter as tk
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "dist" / "meowmo-demo.mp4"
FRAME = (1280, 720)                        # the video, in real (physical) pixels


def dpi_scale():
    """Windows scaling: Tk lays out in logical px, gdigrab captures physical ones."""
    hdc = ctypes.windll.user32.GetDC(0)
    phys = ctypes.windll.gdi32.GetDeviceCaps(hdc, 118)      # DESKTOPHORZRES
    logi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 8)        # HORZRES
    ctypes.windll.user32.ReleaseDC(0, hdc)
    return (phys / logi) if logi else 1.0

import cat                                                    # noqa: E402
cat.DATA = Path(tempfile.gettempdir()) / "meowmo_demo.json"
# seeded before the app starts, so the first-run welcome never fires mid-take
cat.DATA.write_text(json.dumps({"notes": [], "meetings": [], "chats": [],
                                "settings": {"startup": False, "theme": "light",
                                             "cat": "blocky"}}), "utf-8")


class Demo:
    def __init__(self):
        self.app = cat.Cat()
        self.scale = dpi_scale()
        sw, sh = self.app.winfo_screenwidth(), self.app.winfo_screenheight()
        self.rw, self.rh = int(FRAME[0] / self.scale), int(FRAME[1] / self.scale)
        self.box = ((sw - self.rw) // 2, (sh - self.rh) // 2)   # the framed area, in Tk units
        self.backdrop(sw, sh)
        self.app.x = self.box[0] + self.rw - 340               # cat right of centre…
        self.app.y = self.box[1] + int(self.rh * 0.46)         # …panel opens to its left
        self.app.geometry(f"+{self.app.x}+{self.app.y}")
        self.queue = []

    # ---------- staging ----------
    def backdrop(self, sw, sh):
        b = self.back = tk.Toplevel(self.app)
        b.overrideredirect(True)
        b.attributes("-topmost", True)
        b.geometry(f"{sw}x{sh}+0+0")
        c = tk.Canvas(b, width=sw, height=sh, highlightthickness=0, bg="#EDE9E3")
        c.pack()
        for i in range(sh):                        # a quiet vertical wash, no desktop showing
            t = i / sh
            c.create_line(0, i, sw, i, fill="#%02x%02x%02x" % (
                int(237 - 22 * t), int(233 - 21 * t), int(227 - 19 * t)))
        x, y = self.box
        self.cap = c.create_text(x + self.rw // 2, y + 62, text="", fill="#241E18",
                                 font=("Segoe UI", 24, "bold"), width=self.rw - 120,
                                 justify="center")
        self.sub = c.create_text(x + self.rw // 2, y + 104, text="", fill="#6B6055",
                                 font=("Segoe UI", 13), width=self.rw - 160,
                                 justify="center")
        self.canvas = c

    def caption(self, title="", sub=""):
        self.canvas.itemconfig(self.cap, text=title)
        self.canvas.itemconfig(self.sub, text=sub)

    # ---------- helpers ----------
    def widgets(self, parent=None):
        def walk(w):
            for ch in w.winfo_children():
                yield ch
                yield from walk(ch)
        return list(walk(parent or self.app.body))

    def find(self, text, kind=tk.Label):
        self.app.update()
        hits = [w for w in self.widgets() if isinstance(w, kind) and w.cget("text") == text]
        if not hits:
            raise SystemExit(f"demo: no {kind.__name__} labelled {text!r}")
        return hits[-1]

    def show(self):
        if not self.app.panel:
            self.app.toggle_panel()

    def hide(self):
        if self.app.panel:
            self.app.toggle_panel()

    def click(self, text):
        w = self.find(text)
        w.event_generate("<Button-1>")
        self.app.update()

    def entries(self):
        return [w for w in self.widgets() if isinstance(w, tk.Entry)]

    def texts(self):
        return [w for w in self.widgets() if isinstance(w, tk.Text)]

    # ---------- the storyboard runs as a list of (seconds, action) ----------
    def step(self, secs, fn):
        self.queue.append((secs, fn))

    def type_into(self, widget, text, done=None, i=0):
        if i < len(text):
            widget.insert("end", text[i])
            self.app.after(45, lambda: self.type_into(widget, text, done, i + 1))
        elif done:
            self.app.after(400, done)

    def keep_on_top(self):
        # every window here is topmost; whichever was raised last wins, and destroying the
        # panel hands that to the backdrop — so re-raise the cat a few times a second.
        try:
            self.app.lift()
            for w in (self.app.panel, self.app.bubble):
                if w:
                    w.lift()
        except tk.TclError:
            return
        self.app.after(200, self.keep_on_top)

    def run(self):
        def nxt():
            if not self.queue:
                self.app.after(1200, self.app.destroy)
                return
            secs, fn = self.queue.pop(0)
            fn()
            self.app.after(int(secs * 1000), nxt)
        self.app.after(600, nxt)
        self.app.after(300, self.keep_on_top)
        self.app.mainloop()


def storyboard(d):
    app = d.app

    d.step(2.6, lambda: d.caption("Meowmo", "a desk cat that keeps your notes, meetings and AI chat"))
    d.step(2.0, lambda: (d.caption("One click", "the whole app lives beside the cat"),
                         d.show()))

    # --- AI chat, a real streaming answer -------------------------------------------------
    def ask():
        d.caption("Ask anything", "free models through OpenRouter, or your own Anthropic key")
        d.click("+ new chat")
        box = d.entries()[0]
        d.type_into(box, "in one short paragraph: why do cats knead blankets?",
                    lambda: app.send_chat(box.get()))
    d.step(3.0, ask)

    def wait_reply(tries=[0]):
        if app.waiting and tries[0] < 60:
            tries[0] += 1
            app.after(500, wait_reply)
    d.step(14.0, wait_reply)
    d.step(3.0, lambda: d.caption("Replies stream in", "formatted, selectable, copyable"))

    # --- notes -----------------------------------------------------------------------------
    def note():
        d.caption("Notes", "a thought, one click away")
        app.switch("notes")
        d.click("+ new note")
        d.type_into(d.texts()[0], "wifi password is taped under the router",
                    lambda: d.click("save"))
    d.step(6.0, note)

    # --- schedule --------------------------------------------------------------------------
    def meeting():
        d.caption("Schedule", "the cat yells five minutes before")
        app.switch("schedule")
        d.click("+ new meeting")
        d.type_into(d.entries()[0], "standup", lambda: d.click("save"))
    d.step(5.0, meeting)

    def alert():
        d.caption("Five minutes before", "a bubble, a meow, ears up")
        app.data["meetings"][-1].update(
            at=(datetime.now() + timedelta(minutes=5)).isoformat(timespec="minutes"),
            alerted=False)
        d.hide()
        app.check()
    d.step(5.5, alert)

    # --- looks -----------------------------------------------------------------------------
    def looks():
        d.caption("Make it yours", "dark mode, five cats, all drawn in code")
        app.open_panel(app.view_settings)
        d.click("Dark")
    d.step(2.4, looks)
    d.step(2.4, lambda: d.click("Tabby"))
    d.step(2.4, lambda: d.click("Big head"))

    # --- edge peek --------------------------------------------------------------------------
    def peek(i=[0]):
        if i[0] == 0:
            d.caption("It stays out of the way", "drag it to an edge and it peeks back at you")
            d.hide()
        i[0] += 1
        if i[0] < 40:
            app.x = min(app.x + 14, d.box[0] + d.rw - cat.PEEK)
            app.geometry(f"+{int(app.x)}+{int(app.y)}")
            app.after(40, peek)
    d.step(5.0, peek)

    d.step(3.5, lambda: d.caption("Meowmo", "one file, no cloud, free to run"))


def record(seconds):
    OUT.parent.mkdir(exist_ok=True)
    d = Demo()
    x, y = int(d.box[0] * d.scale), int(d.box[1] * d.scale)     # Tk units -> real pixels
    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-f", "gdigrab", "-framerate", "25", "-draw_mouse", "0",
         "-offset_x", str(x), "-offset_y", str(y),
         "-video_size", f"{FRAME[0]}x{FRAME[1]}", "-i", "desktop",
         "-t", str(seconds), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
         "-pix_fmt", "yuv420p", str(OUT)],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)                                # let the capture settle before scene one
    storyboard(d)
    d.run()
    ff.communicate(b"q", timeout=90)
    print("wrote", OUT)


if __name__ == "__main__":
    if "--record" in sys.argv:
        record(float(sys.argv[sys.argv.index("--record") + 1])
               if len(sys.argv) > sys.argv.index("--record") + 1 else 75)
    else:
        d = Demo()
        storyboard(d)
        d.run()
