#!/usr/bin/env python3
"""Meowmo — a desktop cat that keeps your notes, meeting alerts and an AI chat.

Visual system follows the "Cat Floater Redesign" design doc: flat rectangles, 1px hairlines,
Segoe UI, text glyphs. Accent means "press this" or "this is me" — nothing else.
"""
import ctypes, json, math, os, queue, random, re, sys, threading
import urllib.error, urllib.request
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime, timedelta
from pathlib import Path

try:
    import winreg, winsound
except ImportError:
    winreg = winsound = None
    winreg = winsound = None

APP = "Meowmo"
FROZEN = getattr(sys, "frozen", False)
BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))   # bundled assets
# A one-file exe unpacks to a temp dir that is wiped on exit, so notes live beside the user.
STORE = Path(os.environ.get("APPDATA", Path.home())) / APP if FROZEN else BASE
STORE.mkdir(parents=True, exist_ok=True)
DATA = STORE / "catdata.json"
MEOW = BASE / "cat-meow.mp3"
CHROMA = "#010203"                   # transparent color key (Windows)
SIZE = 180
PEEK = 70                            # px of the cat window that stays on screen at an edge
SNAP = 40                            # drag within this of an edge -> stick to it
GAP = -25                              # panel snaps flush to the cat: they read as one object
LEAD = timedelta(minutes=5)          # alert this long before a meeting
PROVIDERS = [("openrouter", "OpenRouter (Free)"), ("anthropic", "Anthropic")]
MODELS = {"anthropic": "claude-opus-5",
          "openrouter": "liquid/lfm-2.5-2.6b:free"}
ENV_KEYS = {"anthropic": "ANTHROPIC_API_KEY", "openrouter": "OPENROUTER_API_KEY"}
OR_URL = "https://openrouter.ai/api/v1/chat/completions"
DATE_FMT = "%d %b %Y"

UI = "Segoe UI"
TITLE, BODY, SMALL, META = (UI, 11, "bold"), (UI, 10), (UI, 9), (UI, 8)
BODY_B, META_B = (UI, 10, "bold"), (UI, 8, "bold")

GUT, HEAD_H, ROW_H, ROW_H_FULL, FOOT_H = 12, 34, 40, 44, 36
RAIL_W, READ_W = 220, 760            # full-screen rail and reading-column cap

THEMES = {
    "light": dict(s1="#FAF7F2", s2="#EFE9E0", s3="#FFFFFF", sel="#F6E7D2", border="#CFC5B8",
                  hair="#E6E0D6", t1="#241E18", t2="#6B6055", t3="#948A7E", accent="#E08A2E",
                  press="#C9762B", on="#FFFFFF", danger="#B23A2E", live="#1E7A5F",
                  off="#C3BAAE", catline="#B9661F", bubble="#FFF1DC"),
    "dark": dict(s1="#1E1B19", s2="#2A2522", s3="#151211", sel="#3A2C1C", border="#3A3330",
                 hair="#2E2825", t1="#F2EBE2", t2="#A79C90", t3="#7E7369", accent="#F0A24E",
                 press="#D98B33", on="#241A0E", danger="#E0705F", live="#4FB79A",
                 off="#5C544E", catline="#8C4A12", bubble="#2A2522"),
}
T = dict(THEMES["light"])            # live palette, mutated in place by set_theme()
FUR, CREAM, PINK, DARK = "#E8973C", "#FFF1DC", "#FF9DB0", "#33231A"   # the cat, both themes


def set_theme(name):
    T.update(THEMES.get(name, THEMES["light"]))


def load():
    d = {"notes": [], "meetings": [], "chats": [], "settings": {}}
    try:
        d.update(json.loads(DATA.read_text("utf-8")))
    except Exception:
        pass
    st = d["settings"]                               # single-provider format -> per-provider
    if "key" in st or "model" in st:
        st.setdefault("keys", {})["anthropic"] = st.pop("key", "")
        st.setdefault("models", {})["anthropic"] = st.pop("model", MODELS["anthropic"])
        st.setdefault("provider", "anthropic")       # they were already on Anthropic
    old = d.pop("chat", None)                        # older single-conversation format
    if old:
        d["chats"].insert(0, {"at": datetime.now().isoformat(timespec="minutes"), "msgs": old})
    return d


def save(d):
    DATA.write_text(json.dumps(d, indent=1), "utf-8")


RUN_KEY = r"Software\\Microsoft\\Windows\\CurrentVersion\\Run"
RUN_NAME = APP


def startup_cmd():
    """How Windows should relaunch us: the frozen exe, or pythonw + this script."""
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):
        return f'"{exe}"'
    win = exe.with_name("pythonw.exe")
    return f'"{win if win.exists() else exe}" "{Path(__file__).resolve()}"'


def adopt_old_name(old="CatFloater"):
    """An install from before the rename: move its data and its startup entry across."""
    src = Path(os.environ.get("APPDATA", Path.home())) / old / "catdata.json"
    if FROZEN and src.exists() and not DATA.exists():
        DATA.write_bytes(src.read_bytes())
    if not winreg:
        return
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_READ | winreg.KEY_WRITE) as k:
            winreg.QueryValueEx(k, old)
            winreg.DeleteValue(k, old)
    except OSError:
        return
    set_startup(True)


def get_startup():
    if not winreg:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return bool(winreg.QueryValueEx(k, RUN_NAME)[0])
    except OSError:
        return False


def set_startup(on):
    """Add or drop the HKCU Run entry. No admin rights, no scheduled task."""
    if not winreg:
        return False
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, startup_cmd())
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except OSError:
                pass
    return on


def meow():
    """Play the meow through MCI (winsound is WAV-only); beep if that fails."""
    mci = getattr(getattr(ctypes, "windll", None), "winmm", None)
    if mci and MEOW.exists():
        mci.mciSendStringW("close meow", None, 0, 0)
        if not mci.mciSendStringW(f'open "{MEOW}" type mpegvideo alias meow', None, 0, 0):
            if not mci.mciSendStringW("play meow", None, 0, 0):
                return
    if winsound:
        winsound.MessageBeep(winsound.MB_ICONASTERISK)


def clamp(x, y, sw, sh):
    """Keep the cat on screen; near an edge it sticks there, peeking."""
    lo, hi, bot = -(SIZE - PEEK), sw - PEEK, sh - PEEK
    x = min(max(x, lo), hi)
    y = min(max(y, 0), bot)
    if x - lo < SNAP:
        x = lo
    elif hi - x < SNAP:
        x = hi
    if y < SNAP:
        y = 0
    elif bot - y < SNAP:
        y = bot
    return x, y


def round_up(now, step=30):
    """Next :00 / :30 after now — the default meeting time."""
    base = now.replace(minute=0, second=0, microsecond=0)
    return base + timedelta(minutes=(now.minute // step + 1) * step)


def parse_date(s):
    """'22 Aug 2026' -> date, or None."""
    try:
        return datetime.strptime(s.strip(), DATE_FMT)
    except ValueError:
        return None


def shift_day(s, n):
    """'22 Aug 2026' -> the day n steps away, or unchanged if it isn't a date."""
    d = parse_date(s)
    return (d + timedelta(days=n)).strftime(DATE_FMT) if d else s


def human(td):
    """Time left until a meeting, short."""
    m = int(td.total_seconds() // 60)
    if m < 0:
        return "done"
    if m == 0:
        return "now"
    if m < 60:
        return f"in {m}m"
    h, m = divmod(m, 60)
    if h < 24:
        return f"in {h}h {m}m" if m else f"in {h}h"
    return f"in {h // 24}d"


def stamp(at, now):
    """Row metadata: today -> 14:02, yesterday -> yest., older -> 20 Aug."""
    d = datetime.fromisoformat(at)
    days = (now.date() - d.date()).days
    return f"{d:%H:%M}" if days == 0 else "yest." if days == 1 else f"{d:%d %b}"


def due(mt, now):
    """Meeting dict is ripe for its one alert?"""
    return not mt.get("alerted") and now >= datetime.fromisoformat(mt["at"]) - LEAD


def reply_text(content):
    """Pull the text out of a Messages API response's content blocks."""
    return "\n".join(b.text for b in content if getattr(b, "type", None) == "text").strip()


def chat_system(now):
    """Plain chatbot — it knows nothing about the notes or the schedule."""
    return (f"You are a friendly assistant in a small desktop chat window. "
            f"Today is {now:%A %d %B %Y}. Answer in a couple of short sentences "
            "unless the user asks for more.")


# emphasis needs a non-space right inside the markers, so "2 * 3 * 4" stays arithmetic
INLINE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__"
                    r"|(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*])"
                    r"|(?<![\w_])_(?!\s)([^_\n]+?)(?<!\s)_(?![\w_])|`([^`\n]+?)`")


def _inline(line):
    out, i = [], 0
    for m in INLINE.finditer(line):
        if m.start() > i:
            out.append((line[i:m.start()], ""))
        bold, bold2, it, it2, code = m.groups()
        out.append((bold or bold2, "b") if bold or bold2 else
                   (it or it2, "i") if it or it2 else (code, "code"))
        i = m.end()
    if i < len(line):
        out.append((line[i:], ""))
    return out


def md_spans(text):
    """Markdown-ish text -> [(chunk, tag)] with the markers stripped. Tags: b i code h bullet."""
    spans, fence = [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fence = not fence
            continue
        if fence:
            spans += [(line or " ", "code"), ("\n", "")]
            continue
        head = re.match(r"\s*(#{1,6})\s+(.*)", line)
        item = re.match(r"\s*[-*+]\s+(.*)", line)
        num = re.match(r"\s*(\d+[.)])\s+(.*)", line)
        if head:
            spans += [(seg, "h") for seg, _ in _inline(head.group(2))]
        elif item:
            spans += [("  •  ", "bullet")] + _inline(item.group(1))
        elif num:
            spans += [(f"  {num.group(1)}  ", "bullet")] + _inline(num.group(2))
        else:
            spans += _inline(line)
        spans.append(("\n", ""))
    while spans and spans[-1][0] == "\n":
        spans.pop()
    return [(t, tag) for t, tag in spans if t]


def chat_title(chat):
    first = next((m["text"] for m in chat["msgs"] if m["role"] == "user"), "")
    return first.splitlines()[0][:40] if first else "empty chat"


def short(s, n=22):
    s = s.splitlines()[0]
    return s if len(s) <= n else s[:n - 1] + "…"


def sse_text(line):
    """One SSE line from OpenRouter -> its text delta, or None for keep-alives and [DONE]."""
    if not line.startswith("data:"):
        return None
    payload = line[5:].strip()
    if not payload or payload == "[DONE]":
        return None
    try:
        choice = (json.loads(payload).get("choices") or [{}])[0]
    except ValueError:
        return None
    return (choice.get("delta") or {}).get("content") or None


def ask_openrouter(key, model, history, system, on_text):
    """OpenRouter is OpenAI-shaped: plain HTTP + SSE, no SDK needed."""
    body = json.dumps({
        "model": model, "stream": True,
        "messages": [{"role": "system", "content": system}] +
                    [{"role": m["role"], "content": m["text"]} for m in history],
    }).encode()
    req = urllib.request.Request(OR_URL, body, {
        "Authorization": f"Bearer {key}", "Content-Type": "application/json",
        "X-Title": APP})
    parts = []
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            for raw in r:
                chunk = sse_text(raw.decode("utf-8", "replace").strip())
                if chunk:
                    parts.append(chunk)
                    on_text(chunk)
    except urllib.error.HTTPError as e:               # the body says what actually went wrong
        detail = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"OpenRouter {e.code}: {detail}") from None
    return "".join(parts).strip() or "(no reply)"


def ask_claude(key, model, history, system, on_text):
    """Stream a reply, handing each new chunk to on_text. Returns the whole thing."""
    import anthropic                                 # imported late: only chat needs it
    client = anthropic.Anthropic(api_key=key)
    with client.messages.stream(
        model=model, max_tokens=4000,                # no output_config: works on old 0.x SDKs too
        system=system,
        messages=[{"role": m["role"], "content": m["text"]} for m in history],
    ) as stream:
        for chunk in stream.text_stream:
            on_text(chunk)
        return reply_text(stream.get_final_message().content) or "(no reply)"


# ---------------------------------------------------------------- the cats
# Ported from the design doc: ovals, polygons, lines, rectangles, arcs, one text glyph.
# An emote is one row in EMOTES plus a branch in the eye code — no new assets.

EMOTES = {
    "idle":    {},
    "happy":   {"eyes": "arcUp", "cheeks": 1, "glyph": "♪"},      # note saved
    "sleep":   {"eyes": "closed", "mouth": "flat", "glyph": "z"},  # idle > 10 min
    "alert":   {"eyes": "wide", "ears": 1, "glyph": "!"},          # meeting in 5 min
    "curious": {"eyes": "side", "glyph": "?", "tilt": -10},        # empty state / peeking
    "love":    {"eyes": "arcUp", "cheeks": 1, "glyph": "♥"},       # double-click the cat
    "working": {"eyes": "half", "glyph": "…"},                     # reply streaming
    "done":    {"eyes": "arcUp", "glyph": "✓"},                    # settings saved
    "sulk":    {"eyes": "arcDown", "mouth": "flat"},               # no key / error
}

# Tk has no widget transform, so the head group is recomputed per frame: rotation about the
# neck pivot for the edge-peek lean, plus a whole-cat mirror and rise.
_XF = {"rot": None, "dy": 0, "mirror": False}


def place(dy=0, mirror=False):
    _XF["rot"], _XF["dy"], _XF["mirror"] = None, dy, mirror


def head_group(tilt):
    """Everything drawn until head_group(0) leans by `tilt` degrees about (90, 118)."""
    r = math.radians(tilt)
    _XF["rot"] = (90, 118, math.cos(r), math.sin(r)) if tilt else None


def _pt(x, y):
    rot = _XF["rot"]
    if rot:
        cx, cy, co, si = rot
        dx, dy = x - cx, y - cy
        x, y = cx + dx * co - dy * si, cy + dx * si + dy * co
    return (180 - x if _XF["mirror"] else x), y + _XF["dy"]


def _flat(pts):
    return [v for p in pts for v in _pt(*p)]


def _ring(cx, cy, rx, ry, n=28):
    return [(cx + rx * math.cos(math.tau * i / n), cy + ry * math.sin(math.tau * i / n))
            for i in range(n)]


def _oval(c, cx, cy, rx, ry, fill, outline="", w=2):
    if _XF["rot"]:                                # a rotated ellipse has to become a polygon
        c.create_polygon(_flat(_ring(cx, cy, rx, ry)), fill=fill, outline=outline, width=w,
                         smooth=True)
        return
    x, y = _pt(cx, cy)
    c.create_oval(x - rx, y - ry, x + rx, y + ry, fill=fill, outline=outline, width=w)


def _poly(c, pts, fill, outline="", w=2):
    c.create_polygon(_flat(list(zip(pts[::2], pts[1::2]))), fill=fill, outline=outline, width=w)


def _line(c, x1, y1, x2, y2, color, w=2):
    c.create_line(*_pt(x1, y1), *_pt(x2, y2), fill=color, width=w, capstyle="round")


def _rect(c, x, y, w_, h, fill, outline="", w=2):
    if _XF["rot"]:
        c.create_polygon(_flat([(x, y), (x + w_, y), (x + w_, y + h), (x, y + h)]),
                         fill=fill, outline=outline, width=w)
        return
    (x1, y1), (x2, y2) = _pt(x, y), _pt(x + w_, y + h)
    c.create_rectangle(min(x1, x2), y1, max(x1, x2), y2, fill=fill, outline=outline, width=w)


def _arc(c, cx, cy, r, start, extent, color, w=2, style="arc", fill=""):
    x, y = _pt(cx, cy)
    if _XF["mirror"]:
        start = 180 - start - extent
    c.create_arc(x - r, y - r, x + r, y + r, start=start, extent=extent, style=style,
                 outline=color, width=w, fill=fill)


def _tail(c, pts, line, thick):
    flat = _flat(list(zip(pts[::2], pts[1::2])))
    c.create_line(*flat, fill=line, width=thick + 4, smooth=True, capstyle="round")
    c.create_line(*flat, fill=FUR, width=thick, smooth=True, capstyle="round")


def _eyes(c, x1, x2, cy, rx, ry, em):
    """Eye shapes from the doc: open · closed · arcUp · arcDown · half · wide · side."""
    style = em.get("eyes", "open")
    for x in (x1, x2):
        if style == "closed":
            _line(c, x - rx - 1, cy, x + rx + 1, cy, DARK, 3)
        elif style == "arcUp":                    # ^ ^
            _arc(c, x, cy + 4, rx + 1, 153, -126, DARK, 3)
        elif style == "arcDown":
            _arc(c, x, cy - 4, rx + 1, 333, -126, DARK, 3)
        elif style == "half":                     # heavy lids
            _arc(c, x, cy, rx, 0, -180, DARK, 0, "chord", DARK)
            _line(c, x - rx - 1, cy - 1, x + rx + 1, cy - 1, DARK, 2)
        else:
            wide = style == "wide"
            _oval(c, x, cy, rx, ry * 1.25 if wide else ry, DARK)
            off = (3, -4) if style == "side" else (rx * 0.35, -ry * 0.35)
            _oval(c, x + off[0], cy + off[1], rx * 0.38, rx * 0.38, "white")


def _mouth(c, cx, cy, line, em):
    if em.get("mouth") == "flat":
        _line(c, cx - 6, cy + 2, cx + 6, cy + 2, line, 1)
        return
    for dx, start in ((-5, 0), (5, -18)):        # two arcs meeting under the nose
        _arc(c, cx + dx, cy + 1, 5, start, -162, line, 2)


def _whiskers(c, x, span, ys, line, spread=5):
    for i, wy in enumerate(ys):
        _line(c, x, wy, x - span, wy - 6 + i * spread, line, 1)
        _line(c, 180 - x, wy, 180 - x + span, wy - 6 + i * spread, line, 1)


def _glyph(c, g, t, color):
    """The one text mark, bobbing beside the ear. BMP only — Tk 8.6 can't render astral chars."""
    if not g:
        return
    bob = round(math.sin(t / 9) * 2)
    if g == "z":                                  # two, so it reads as snoring
        c.create_text(*_pt(132, 42 + bob), text="z", fill=color, font=(UI, 11, "bold italic"))
        c.create_text(*_pt(146, 28 - bob), text="z", fill=color, font=(UI, 8, "bold italic"))
    else:
        c.create_text(*_pt(136, 40 + bob), text=g, fill=color, font=(UI, 16, "bold"))


def cat_classic(c, b, s, em, line):
    """The house cat: sitting, facing you."""
    ear = 6 if em.get("ears") else 0
    _tail(c, (116, 142, 160, 140 + s, 150, 92 + s * 0.6), line, 12)
    _oval(c, 90, 126 - b * 0.5, 38, 32 + b * 0.5, FUR, line)
    _oval(c, 75, 150, 11, 8, CREAM, line)
    _oval(c, 105, 150, 11, 8, CREAM, line)
    head_group(em.get("tilt", 0))
    _poly(c, (58, 64 + b, 48, 28 + b - ear, 84, 48 + b), FUR, line)
    _poly(c, (122, 64 + b, 132, 28 + b - ear, 96, 48 + b), FUR, line)
    _poly(c, (61, 60 + b, 55, 39 + b - ear, 76, 51 + b), PINK)
    _poly(c, (119, 60 + b, 125, 39 + b - ear, 104, 51 + b), PINK)
    _oval(c, 90, 80 + b, 44, 34, FUR, line)
    _oval(c, 90, 99 + b, 16, 11, CREAM)
    _eyes(c, 74, 106, 82 + b, 6, 8, em)
    if em.get("cheeks"):
        _oval(c, 56, 94 + b, 7, 4, PINK)
        _oval(c, 124, 94 + b, 7, 4, PINK)
    _poly(c, (85, 93 + b, 95, 93 + b, 90, 99 + b), PINK)
    _mouth(c, 90, 99 + b, line, em)
    _whiskers(c, 74, 34, (88 + b, 96 + b, 104 + b), line)
    head_group(0)


def cat_loaf(c, b, s, em, line):
    """A cat folded into a bread loaf: no legs, paws tucked as one cream shelf."""
    ear = 6 if em.get("ears") else 0
    _tail(c, (140, 152, 172, 150 + s, 158, 116 + s * 0.6), line, 11)
    _oval(c, 90, 136 - b * 0.4, 58, 24 + b * 0.4, FUR, line)
    _oval(c, 90, 152, 20, 7, CREAM, line)
    _line(c, 90, 148, 90, 158, line, 1)
    head_group(em.get("tilt", 0))
    _poly(c, (62, 76 + b, 54, 44 + b - ear, 86, 62 + b), FUR, line)
    _poly(c, (118, 76 + b, 126, 44 + b - ear, 94, 62 + b), FUR, line)
    _poly(c, (65, 72 + b, 59, 53 + b - ear, 79, 64 + b), PINK)
    _poly(c, (115, 72 + b, 121, 53 + b - ear, 101, 64 + b), PINK)
    _oval(c, 90, 94 + b, 36, 30, FUR, line)
    _oval(c, 90, 106 + b, 15, 10, CREAM)
    _eyes(c, 76, 104, 94 + b, 5.5, 7, em)
    if em.get("cheeks"):
        _oval(c, 62, 104 + b, 6, 4, PINK)
        _oval(c, 118, 104 + b, 6, 4, PINK)
    _poly(c, (85, 101 + b, 95, 101 + b, 90, 106 + b), PINK)
    _mouth(c, 90, 106 + b, line, em)
    _whiskers(c, 76, 30, (100 + b, 107 + b), line, 6)
    head_group(0)


def cat_chibi(c, b, s, em, line):
    """Big head: 60% of the box is face, so the blink carries the expression."""
    ear = 6 if em.get("ears") else 0
    _tail(c, (112, 142, 150, 146 + s, 142, 116 + s * 0.6), line, 9)
    _oval(c, 90, 136 - b * 0.4, 28, 20 + b * 0.4, FUR, line)
    _oval(c, 78, 152, 10, 6, CREAM, line)
    _oval(c, 102, 152, 10, 6, CREAM, line)
    head_group(em.get("tilt", 0))
    _poly(c, (54, 54 + b, 42, 16 + b - ear, 88, 44 + b), FUR, line)
    _poly(c, (126, 54 + b, 138, 16 + b - ear, 92, 44 + b), FUR, line)
    _poly(c, (58, 50 + b, 48, 25 + b - ear, 80, 45 + b), PINK)
    _poly(c, (122, 50 + b, 132, 25 + b - ear, 100, 45 + b), PINK)
    _oval(c, 90, 80 + b, 52, 42, FUR, line)
    _oval(c, 56, 98 + b, 7, 4, PINK)
    _oval(c, 124, 98 + b, 7, 4, PINK)
    _oval(c, 90, 100 + b, 17, 12, CREAM)
    _eyes(c, 68, 112, 82 + b, 9, 11, em)
    _poly(c, (84, 95 + b, 96, 95 + b, 90, 101 + b), PINK)
    _mouth(c, 90, 101 + b, line, em)
    _whiskers(c, 72, 38, (98 + b, 106 + b), line, 7)
    head_group(0)


def cat_slim(c, b, s, em, line):
    """Tall tabby: upright, cream chest, forehead and tail stripes, S-curve tail."""
    ear = 6 if em.get("ears") else 0
    _tail(c, (110, 150, 158, 154 + s, 166, 110 + s, 138, 84 + s), line, 9)
    for i in range(3):
        yy = 132 - i * 20 + s * (0.4 + i * 0.2)
        _line(c, 134 + i * 4, yy, 148 + i * 2, yy - 4, line, 2)
    _oval(c, 88, 126, 25, 34 + b * 0.4, FUR, line)
    _oval(c, 88, 132, 13, 24, CREAM)
    _line(c, 76, 124, 75, 152, FUR, 11)
    _line(c, 100, 124, 101, 152, FUR, 11)
    _oval(c, 75, 155, 9, 5, CREAM, line)
    _oval(c, 101, 155, 9, 5, CREAM, line)
    head_group(em.get("tilt", 0))
    _poly(c, (64, 54 + b, 56, 14 + b - ear, 88, 42 + b), FUR, line)
    _poly(c, (112, 54 + b, 120, 14 + b - ear, 88, 42 + b), FUR, line)
    _poly(c, (67, 50 + b, 61, 26 + b - ear, 82, 44 + b), PINK)
    _poly(c, (109, 50 + b, 115, 26 + b - ear, 94, 44 + b), PINK)
    _oval(c, 88, 68 + b, 30, 26, FUR, line)
    for x in (76, 88, 100):
        _line(c, x, 48 + b, x, 56 + b, line, 2)
    _oval(c, 88, 80 + b, 14, 9, CREAM)
    _eyes(c, 76, 100, 68 + b, 6, 7.5, em)
    if em.get("cheeks"):
        _oval(c, 64, 78 + b, 6, 3.5, PINK)
        _oval(c, 112, 78 + b, 6, 3.5, PINK)
    _poly(c, (84, 76 + b, 92, 76 + b, 88, 81 + b), PINK)
    _mouth(c, 88, 81 + b, line, em)
    _whiskers(c, 76, 32, (78 + b, 85 + b), line, 6)
    head_group(0)


def cat_blocky(c, b, s, em, line):
    """Rectangles only - the panel's own flat language, and it never antialiases badly."""
    style, ear = em.get("eyes", "open"), 4 if em.get("ears") else 0
    for i in range(3):
        _rect(c, 122 + i * 10, 140 - i * 16 + s * 0.5, 14, 16, FUR, line)
    _rect(c, 58, 108 - b, 64, 50 + b, FUR, line)
    _rect(c, 64, 146, 20, 12, CREAM, line)
    _rect(c, 96, 146, 20, 12, CREAM, line)
    head_group(em.get("tilt", 0))
    _rect(c, 54, 38 + b - ear, 14, 14 + ear, FUR, line)
    _rect(c, 112, 38 + b - ear, 14, 14 + ear, FUR, line)
    _rect(c, 58, 42 + b - ear, 6, 8, PINK)
    _rect(c, 116, 42 + b - ear, 6, 8, PINK)
    _rect(c, 54, 50 + b, 72, 62, FUR, line)
    _rect(c, 74, 84 + b, 32, 20, CREAM)
    for x in (66, 104):                           # square parts, same emote names
        if style == "arcUp":
            _line(c, x, 78 + b, x + 5, 72 + b, DARK, 3)
            _line(c, x + 5, 72 + b, x + 10, 78 + b, DARK, 3)
        elif style == "arcDown":
            _line(c, x, 72 + b, x + 5, 78 + b, DARK, 3)
            _line(c, x + 5, 78 + b, x + 10, 72 + b, DARK, 3)
        elif style == "half":
            _rect(c, x, 76 + b, 10, 6, DARK)
        elif style == "closed":
            _rect(c, x, 76 + b, 10, 3, DARK)
        elif style == "wide":
            _rect(c, x - 1, 64 + b, 12, 18, DARK)
            _rect(c, x + 6, 66 + b, 3, 3, "white")
        else:
            _rect(c, x, 68 + b, 10, 14, DARK)
            _rect(c, x + (7 if style == "side" else 6), 70 + b, 3, 3, "white")
    if em.get("cheeks"):
        _rect(c, 56, 92 + b, 8, 4, PINK)
        _rect(c, 116, 92 + b, 8, 4, PINK)
    _rect(c, 85, 88 + b, 10, 5, PINK)
    if em.get("mouth") == "flat":
        _line(c, 84, 97 + b, 96, 97 + b, line, 1)
    else:
        _line(c, 90, 93 + b, 90, 97 + b, line, 1)
        _line(c, 84, 97 + b, 96, 97 + b, line, 1)
    for wy in (90 + b, 98 + b):
        _line(c, 74, wy, 46, wy, line, 1)
        _line(c, 106, wy, 134, wy, line, 1)
    head_group(0)


CATS = {"classic": cat_classic, "loaf": cat_loaf, "chibi": cat_chibi,
        "slim": cat_slim, "blocky": cat_blocky}
CAT_NAMES = [("classic", "Classic"), ("loaf", "Loaf"), ("chibi", "Big head"),
             ("slim", "Tabby"), ("blocky", "Blocky")]
DEFAULT_CAT = "blocky"


def peek_pose(x, y, sw, sh):
    """Where the clamp put the cat -> (head tilt, rise, mirrored)."""
    if x <= -(SIZE - PEEK) + 1:
        return -16, 0, True                       # left edge: one code path, drawn mirrored
    if x >= sw - PEEK - 1:
        return -16, 0, False
    if y >= sh - PEEK - 1:
        return 0, 26, False                       # bottom: rise so ears and eyes clear it
    return 0, 0, False


class Cat(tk.Tk):
    def __init__(self):
        super().__init__()
        adopt_old_name()
        self.data = load()
        set_theme(self.data["settings"].get("theme", "light"))
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-transparentcolor", CHROMA)
        self.config(bg=CHROMA)
        self.x, self.y = clamp(self.winfo_screenwidth() - SIZE - 40,
                               self.winfo_screenheight() - SIZE - 80,
                               self.winfo_screenwidth(), self.winfo_screenheight())
        self.geometry(f"{SIZE}x{SIZE}+{int(self.x)}+{int(self.y)}")
        self.cv = tk.Canvas(self, width=SIZE, height=SIZE, bg=CHROMA, highlightthickness=0)
        self.cv.pack()

        self.t = 0
        self.blink = 0
        self.next_blink = 40
        self.drag = None
        self.moved = 0
        self.panel = None
        self.full = False
        self.tab = "ai"
        self.sel = None
        self.pending = None                       # item awaiting delete confirmation
        self.waiting = False                      # a chat reply is in flight
        self.stream = ""                          # text of the reply so far
        self.stream_label = None
        self.inbox = queue.Queue()                # worker thread -> Tk, drained in tick()
        self.chat = self.data["chats"][0] if self.data["chats"] else \
            {"at": datetime.now().isoformat(timespec="minutes"), "msgs": []}
        self.mood = "idle"                        # emote name, resolved every frame
        self.mood_off = 0                         # frame the timed emote lapses
        self.woke = 0                             # last interaction, for the sleep emote
        self.tilt = 0.0                           # eased head lean while edge-peeking
        self.rise = 0.0
        self.bubble = None
        self.bubble_text = ""
        self.bubble_off = 0
        self.shrink = 0                           # bubble exit: 4 frames, no fade in Tk

        self.cv.bind("<Button-1>", self.press)
        self.cv.bind("<B1-Motion>", self.motion)
        self.cv.bind("<ButtonRelease-1>", self.release)
        self.cv.bind("<Button-3>", self.menu)
        self.cv.bind("<Double-Button-1>", lambda _: self.feel("love"))
        self.cv.bind("<Motion>", lambda _: self.wake())

        self.tick()
        self.check()
        if "startup" not in self.data["settings"]:        # first run: ask once
            self.after(900, lambda: self.open_panel(self.view_welcome))

    # ---------- emotes ----------
    def feel(self, name, secs=2.5):
        """Show an emote, then fall back to idle."""
        self.woke = self.t                        # not wake(): that one cancels sleep
        self.mood, self.mood_off = name, self.t + int(secs * 20)

    def wake(self):
        self.woke = self.t
        if self.mood == "sleep":                  # sleep holds until you come near
            self.mood, self.mood_off = "idle", 0

    def emote(self, peeking):
        """Priority: alert > streaming > a timed emote > sleep > peeking > idle."""
        if self.bubble:
            return "alert"
        if self.waiting:
            return "working"
        if self.t < self.mood_off:
            return self.mood
        if self.t - self.woke > 10 * 60 * 20:     # ten quiet minutes
            self.mood = "sleep"
            return "sleep"
        return "curious" if peeking else "idle"

    # ---------- drag / click ----------
    def press(self, e):
        self.drag = (e.x_root - self.x, e.y_root - self.y)
        self.moved = 0
        self.wake()

    def motion(self, e):
        if not self.drag:
            return
        nx, ny = clamp(e.x_root - self.drag[0], e.y_root - self.drag[1],
                       self.winfo_screenwidth(), self.winfo_screenheight())
        self.moved += abs(nx - self.x) + abs(ny - self.y)
        self.x, self.y = nx, ny
        self.geometry(f"+{int(self.x)}+{int(self.y)}")

    def release(self, e):
        self.drag = None
        if self.moved < 6:
            self.toggle_panel()

    def menu(self, e):
        m = tk.Menu(self, tearoff=0)
        m.add_command(label="Ask the cat", command=lambda: self.switch("ai"))
        m.add_command(label="New note", command=lambda: self.open_panel(self.view_note))
        m.add_command(label="New meeting", command=lambda: self.open_panel(self.view_meeting))
        m.add_command(label="Settings", command=lambda: self.open_panel(self.view_settings))
        m.add_separator()
        m.add_command(label="Quit", command=self.destroy)
        m.tk_popup(e.x_root, e.y_root)

    # ---------- speech bubble ----------
    def say(self, text, secs=7):
        if self.bubble:
            self.bubble.destroy()
        b = tk.Toplevel(self)
        b.overrideredirect(True)
        b.attributes("-topmost", True)
        b.attributes("-transparentcolor", CHROMA)
        b.config(bg=CHROMA)
        self.bubble, self.bubble_text = b, text
        self.bubble_off, self.shrink = self.t + secs * 20, 0
        self.draw_bubble(1.0)

    def draw_bubble(self, scale):
        """Rect + tail as one Canvas polygon; the tail points at the cat's head."""
        b = self.bubble
        for w in b.winfo_children():
            w.destroy()
        w = max(int(260 * scale), 20)
        h = max(int((26 + 17 * (len(self.bubble_text) // 34 + 1)) * scale), 14)
        c = tk.Canvas(b, width=w, height=h + 12, bg=CHROMA, highlightthickness=0)
        c.pack()
        tail = 34 * scale
        c.create_polygon(1, 1, w - 1, 1, w - 1, h, tail + 18 * scale, h, tail + 9 * scale, h + 11,
                         tail, h, 1, h, fill=T["bubble"], outline=T["catline"], width=2)
        if scale == 1.0:
            c.create_text(w // 2, h // 2, text=self.bubble_text, width=w - 28, font=SMALL,
                          fill=T["t1"], justify="center")
        b.geometry(f"{w}x{h + 12}+{int(self.x + 90 - tail - 9)}+{int(self.y + 20 - h - 12)}")

    # ---------- panel shell ----------
    def toggle_panel(self):
        if self.panel:
            self.panel.destroy()
            self.panel = None
        else:
            self.switch(self.tab)

    def open_panel(self, view):
        self.wake()
        if not self.panel:
            p = self.panel = tk.Toplevel(self)
            p.overrideredirect(True)
            p.attributes("-topmost", True)
            self.body = tk.Frame(p, bg=T["s1"])
            self.body.pack(fill="both", expand=True, padx=1, pady=1)
        self.panel.config(bg=T["border"])
        self.body.config(bg=T["s1"])
        self.view = view
        view()
        self.mid.pack(side="top", fill="both", expand=True)
        self.place_panel()

    def place_panel(self):
        if not self.panel:
            return
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        if self.full:
            self.panel.geometry(f"{sw}x{sh - 40}+0+0")
            return
        w, h = 380, 340
        x = self.x - w - GAP if self.x > sw / 2 else self.x + SIZE + GAP
        x = min(max(x, 4), sw - w - 4)
        y = min(max(self.y + SIZE // 2 - h // 2, 4), sh - h - 40)
        self.panel.geometry(f"{w}x{h}+{int(x)}+{int(y)}")

    def toggle_full(self):
        self.full = not self.full
        self.open_panel(self.view)

    # ---------- chrome ----------
    def fixed(self, parent, h, bg=None):
        f = tk.Frame(parent, height=h, bg=bg or T["s1"])
        f.pack_propagate(False)
        return f

    def hairline(self, parent):
        tk.Frame(parent, height=1, bg=T["hair"]).pack(fill="x")

    def glyph(self, parent, text, cmd):
        g = tk.Label(parent, text=text, bg=T["s1"], fg=T["t2"], font=SMALL,
                     width=2, cursor="hand2")
        g.bind("<Button-1>", lambda _: cmd())
        g.bind("<Enter>", lambda _: g.config(bg=T["s2"]))
        g.bind("<Leave>", lambda _: g.config(bg=T["s1"]))
        return g

    def chrome(self, title, back=None, tabs=False, gear=False, extra=()):
        """Header (+ hairline, + tabs). Sets self.content for the view to fill."""
        for w in self.body.winfo_children():
            w.destroy()
        hd = self.fixed(self.body, HEAD_H)
        hd.pack(fill="x")
        glyphs = [("✕", self.toggle_panel), ("⛶", self.toggle_full)]
        glyphs += list(extra)
        if gear:
            glyphs.append(("⚙", lambda: self.open_panel(self.view_settings)))
        for text, cmd in glyphs:
            self.glyph(hd, text, cmd).pack(side="right", padx=(0, 4), pady=6)
        if back:
            label, cmd = back
            b = tk.Label(hd, text="‹ " + label, bg=T["s1"], fg=T["t2"], font=SMALL, cursor="hand2")
            b.pack(side="left", padx=(GUT, 8))
            b.bind("<Button-1>", lambda _: cmd())
            b.bind("<Enter>", lambda _: b.config(fg=T["t1"]))
            b.bind("<Leave>", lambda _: b.config(fg=T["t2"]))
        else:                                     # the cat's mark: the one ginger bit of chrome
            tk.Frame(hd, width=8, height=8, bg=FUR).pack(side="left", padx=(GUT, 8), pady=13)
        tk.Label(hd, text=title, bg=T["s1"], fg=T["t1"], font=TITLE).pack(side="left")
        self.hairline(self.body)

        mid = self.mid = tk.Frame(self.body, bg=T["s1"])   # packed last, in open_panel:
        if tabs and self.full:                        # the footer must claim its 36px first                    # full screen: the tabs become a left rail
            rail = tk.Frame(mid, width=RAIL_W, bg=T["s1"])
            rail.pack_propagate(False)
            rail.pack(side="left", fill="y")
            self.tabs(rail, vertical=True)
            tk.Frame(mid, width=1, bg=T["hair"]).pack(side="left", fill="y")
        elif tabs:
            self.tabs(mid)
        self.content = tk.Frame(mid, bg=T["s1"])
        self.content.pack(side="top", fill="both", expand=True)

    def tabs(self, parent, vertical=False):
        track = tk.Frame(parent, bg=T["s2"])
        track.pack(fill="both" if vertical else "x", expand=vertical,
                   padx=GUT, pady=(GUT, 0) if vertical else (10, 0))
        for name in ("ai", "notes", "schedule"):
            on = name == self.tab
            t = tk.Label(track, text="AI" if name == "ai" else name.capitalize(),
                         bg=T["accent"] if on else T["s2"], fg=T["on"] if on else T["t2"],
                         font=(UI, 9, "bold") if on else SMALL, cursor="hand2",
                         anchor="w" if vertical else "center", padx=10)
            if vertical:
                t.pack(side="top", fill="x", padx=2, pady=2, ipady=6)
            else:
                t.pack(side="left", expand=True, fill="both", padx=2, pady=2, ipady=4)
            t.bind("<Button-1>", lambda _, n=name: self.switch(n))
            if not on:
                t.bind("<Enter>", lambda _, w=t: w.config(bg=T["hair"]))
                t.bind("<Leave>", lambda _, w=t: w.config(bg=T["s2"]))
        if vertical:
            tk.Frame(track, bg=T["s2"]).pack(fill="both", expand=True)

    def switch(self, name):
        self.tab, self.sel, self.pending = name, None, None
        self.open_panel(self.view_chats if name == "ai" else self.view_list)

    def button(self, parent, text, cmd, kind="secondary"):
        fill = {"primary": T["accent"], "danger": T["danger"]}.get(kind, T["s2"])
        ink = T["on"] if kind == "primary" else "#FFFFFF" if kind == "danger" else T["t2"]
        hot = T["hair"] if kind == "secondary" else T["press"]
        b = tk.Label(parent, text=text, bg=fill, fg=ink, font=(UI, 9, "bold"),
                     padx=GUT, pady=5, cursor="hand2")
        b.bind("<Button-1>", lambda _: cmd())
        b.bind("<Enter>", lambda _: b.config(bg=hot))
        b.bind("<Leave>", lambda _: b.config(bg=fill))
        return b

    def footer(self, *buttons, note=""):
        """Packed before the content widget so a tall Text can't squeeze it off screen."""
        self.hairline(self.body)
        bar = self.fixed(self.body, FOOT_H)
        bar.pack(side="bottom", fill="x")
        if note:
            tk.Label(bar, text=note, bg=T["s1"], fg=T["t1"],
                     font=BODY).pack(side="left", padx=(GUT, 8))
        for text, cmd, side, kind in buttons:
            pad = (GUT, 4) if side == "left" else (4, GUT)
            self.button(bar, text, cmd, kind).pack(side=side, padx=pad, pady=5)
        return bar

    def column(self, cap=READ_W):
        """Reading column: full width in the popover, capped and centred in full screen."""
        if not self.full:
            return self.content
        holder = tk.Frame(self.content, bg=T["s1"])
        holder.pack(fill="both", expand=True)
        col = tk.Frame(holder, width=cap, bg=T["s1"])
        col.pack_propagate(False)
        col.pack(fill="y", expand=True)
        return col

    def scroller(self, parent=None, bottom=False):
        """Scrollable column of row widgets."""
        wrap = tk.Frame(parent or self.content, bg=T["s1"])
        wrap.pack(fill="both", expand=True)
        cv = tk.Canvas(wrap, bg=T["s1"], highlightthickness=0)
        sb = tk.Scrollbar(wrap, orient="vertical", command=cv.yview)
        inner = tk.Frame(cv, bg=T["s1"])
        win = cv.create_window((0, 0), window=inner, anchor="nw")
        stick = [bottom]                              # follow the newest message until you scroll

        def grew(_):
            cv.configure(scrollregion=cv.bbox("all"))
            if stick[0]:
                cv.yview_moveto(1.0)

        def dragged(*args):
            stick[0] = False
            cv.yview(*args)

        inner.bind("<Configure>", grew)
        cv.bind("<Configure>", lambda e: cv.itemconfig(win, width=e.width))
        sb.config(command=dragged)
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        def wheel(e):
            # Windows sends MouseWheel to the focused widget, so this has to be app-wide;
            # the last scroller built owns it, and dies quietly when its view is replaced.
            if not cv.winfo_exists():
                self.unbind_all("<MouseWheel>")
                return
            stick[0] = False
            cv.yview_scroll(-3 * (e.delta // 120), "units")   # 3 lines a notch

        self.bind_all("<MouseWheel>", wheel)
        return inner

    def row(self, parent, segments, meta, item, meta_fg=None, glyph="", on_click=None):
        """List row: optional glyph, text segments, muted metadata, hover-only ✕."""
        on = self.sel is not None and self.sel[1] is item[1]
        bg = T["sel"] if on else T["s1"]
        f = self.fixed(parent, ROW_H_FULL if self.full else ROW_H, bg)
        f.pack(fill="x")
        kids, glyph_lab = [f], None
        if glyph:
            g = glyph_lab = tk.Label(f, text=glyph, bg=bg, fg=T["accent"] if on else T["t3"],
                                     font=BODY, padx=8, cursor="hand2")
            g.pack(side="left")
            g.bind("<Button-1>", lambda _, i=item: self.edit(i))
            kids.append(g)
        else:
            spacer = tk.Frame(f, width=GUT, bg=bg)
            spacer.pack(side="left")
            kids.append(spacer)
        cross = tk.Label(f, text="", bg=bg, fg=T["t3"], width=2, font=SMALL, cursor="hand2")
        cross.pack(side="right", padx=(0, 6))
        meta_lab = tk.Label(f, text=meta, bg=bg, fg=meta_fg or T["t3"], font=META)
        meta_lab.pack(side="right", padx=6)
        kids.append(meta_lab)
        for text, wide in segments:
            lab = tk.Label(f, text=text, bg=bg, fg=T["t1"] if wide else T["t3"],
                           font=(BODY_B if on else BODY) if wide else META, anchor="w")
            lab.pack(side="left", fill="x" if wide else None, expand=wide, padx=(0, 6))
            kids.append(lab)

        def paint(color, x_on):
            for w in kids:
                w.config(bg=color)
            cross.config(bg=color, text="✕" if x_on else "")

        def leave(e):
            # Tk fires Leave on the row when the pointer crosses onto one of its own children
            # (the ✕ included), so check where the pointer actually went before un-hovering.
            under = f.winfo_containing(e.x_root, e.y_root)
            if under is not None and str(under).startswith(str(f)):
                return
            paint(bg, False)

        cross.bind("<Button-1>", lambda _, i=item: self.ask_delete(i))
        for w in kids + [cross]:
            w.bind("<Enter>", lambda _: paint(T["sel"] if on else T["s2"], True))
            w.bind("<Leave>", leave)
        hit = on_click or self.select
        for w in kids:
            if w is glyph_lab:                        # the pencil has its own job: edit
                continue
            w.bind("<Button-1>", lambda _, i=item: hit(i))
            w.bind("<Double-Button-1>", lambda _, i=item: self.edit(i))
        return f

    def empty(self, parent, what, how, action=None):
        box = tk.Frame(parent, bg=T["s1"])
        box.pack(pady=24)
        tk.Label(box, text=what, bg=T["s1"], fg=T["t2"], font=BODY).pack()
        tk.Label(box, text=how, bg=T["s1"], fg=T["t3"], font=META).pack(pady=(4, 0))
        if action:
            self.button(box, action[0], action[1], "primary").pack(pady=(12, 0))
        self.feel("curious")

    def label(self, parent, text):
        tk.Label(parent, text=text, bg=T["s1"], fg=T["t3"],
                 font=META_B).pack(anchor="w", pady=(16, 4))

    def segmented(self, parent, options, current, cmd, per_row=0):
        """Chip row in the tab style; wraps to further rows when per_row is set."""
        rows = [options] if not per_row else [options[i:i + per_row]
                                              for i in range(0, len(options), per_row)]
        for chunk in rows:
            track = tk.Frame(parent, bg=T["s2"])
            track.pack(fill="x", pady=(0, 2))
            for value, text in chunk:
                on = value == current
                t = tk.Label(track, text=text, bg=T["accent"] if on else T["s2"],
                             fg=T["on"] if on else T["t2"],
                             font=(UI, 9, "bold") if on else SMALL, cursor="hand2")
                t.pack(side="left", expand=True, fill="both", padx=2, pady=2, ipady=4)
                t.bind("<Button-1>", lambda _, v=value: cmd(v))
                if not on:
                    t.bind("<Enter>", lambda _, w=t: w.config(bg=T["hair"]))
                    t.bind("<Leave>", lambda _, w=t: w.config(bg=T["s2"]))

    def field(self, parent, **kw):
        e = tk.Entry(parent, font=BODY, bg=T["s3"], fg=T["t1"], relief="flat",
                     highlightthickness=1, highlightbackground=T["border"],
                     highlightcolor=T["press"], insertbackground=T["t1"], **kw)
        e.bind("<FocusIn>", lambda _: e.config(highlightthickness=2))
        e.bind("<FocusOut>", lambda _: e.config(highlightthickness=1))
        return e

    def bubble_widget(self, parent, mine, maxpx):
        """One chat bubble: a rounded canvas shape with a real Text inside it.

        A Text tag's background paints the whole line box, which is why tag-coloured
        messages looked like full-width bars — so each message gets its own widget, sized
        to its own content. The Text sits in a canvas window at a fixed pixel width, so its
        height can never feed back into its width.
        """
        c = tk.Canvas(parent, bg=T["s1"], highlightthickness=0, width=10, height=10)
        c.pack(side="right" if mine else "left", padx=(0, 2) if mine else (2, 0))
        t = tk.Text(c, wrap="word", bd=0, highlightthickness=0, padx=0, pady=0, width=1, height=1,
                    bg=T["accent"] if mine else T["s2"], fg=T["on"] if mine else T["t1"],
                    font=BODY, cursor="arrow", spacing1=0, spacing3=0,
                    selectbackground=T["t1"] if mine else T["accent"],
                    selectforeground=T["s1"] if mine else T["on"],
                    inactiveselectbackground=T["t1"] if mine else T["accent"])
        ink = T["on"] if mine else T["t1"]
        t.tag_config("b", font=(UI, 10, "bold"))
        t.tag_config("i", font=(UI, 10, "italic"))
        t.tag_config("h", font=(UI, 11, "bold"), spacing1=6, spacing3=2)
        t.tag_config("code", font=("Consolas", 9))
        t.tag_config("bullet", foreground=ink)
        menu = tk.Menu(t, tearoff=0)
        menu.add_command(label="Copy selection", command=lambda: t.event_generate("<<Copy>>"))
        menu.add_command(label="Copy message", command=lambda: (
            self.clipboard_clear(), self.clipboard_append(t.get("1.0", "end-1c"))))
        t.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        pad = 12
        win = c.create_window(pad, pad, window=t, anchor="nw")
        return {"canvas": c, "text": t, "win": win, "pad": pad, "max": maxpx, "mine": mine,
                "shape": None}

    def span_fonts(self):
        if not getattr(self, "_fonts", None):
            self._fonts = {"": tkfont.Font(font=BODY),
                           "b": tkfont.Font(font=(UI, 10, "bold")),
                           "i": tkfont.Font(font=(UI, 10, "italic")),
                           "h": tkfont.Font(font=(UI, 11, "bold")),
                           "code": tkfont.Font(font=("Consolas", 9)),
                           "bullet": tkfont.Font(font=BODY)}
        return self._fonts

    def measure(self, spans, limit):
        """Greedy word wrap over the rendered spans -> (lines, widest line, line height).

        Font metrics only: bubbles are built before the panel is mapped, and an unmapped
        widget reports no geometry at all — which is what made the whole chat disappear.
        """
        F = self.span_fonts()
        rows, cur, widest = 1, 0.0, 0.0
        tall = F[""].metrics("linespace")
        for chunk, tag in spans:
            f = F.get(tag, F[""])
            tall = max(tall, f.metrics("linespace"))
            for i, part in enumerate(chunk.split("\n")):
                if i:                                     # explicit newline
                    widest, cur, rows = max(widest, cur), 0.0, rows + 1
                for word in [w for w in part.split(" ") if w != ""] or [""]:
                    w = f.measure(word + " ")
                    if cur and cur + w > limit:
                        widest, cur, rows = max(widest, cur), 0.0, rows + 1
                    cur += w
        return rows, max(min(max(widest, cur), limit), 24), tall

    def bubble_fill(self, bub, text):
        """Put text in a bubble and resize the bubble around it."""
        for mark in ("**", "`"):                  # a half-typed marker mid-stream: hide it
            if text.count(mark) % 2:
                cut = text.rindex(mark)
                text = text[:cut] + text[cut + len(mark):]
        c, t, pad = bub["canvas"], bub["text"], bub["pad"]
        spans = md_spans(text) or [(text or " ", "")]
        t.config(state="normal")
        t.delete("1.0", "end")
        for chunk, tag in spans:
            t.insert("end", chunk, (tag,) if tag else ())
        t.config(state="disabled")

        limit = bub["max"] - 2 * pad
        rows, wide, tall = self.measure(spans, limit)
        iw, ih = int(wide) + 4, rows * tall + 4
        c.itemconfig(bub["win"], width=iw, height=ih)      # forces the child's pixel size
        w, h = iw + 2 * pad, ih + 2 * pad
        c.config(width=w, height=h)
        if bub["shape"]:
            c.delete(bub["shape"])
        r = 14
        pts = [r, 0, w - r, 0, w, 0, w, r, w, h - r, w, h, w - r, h,
               r, h, 0, h, 0, h - r, 0, r, 0, 0]
        bub["shape"] = c.create_polygon(pts, smooth=True, splinesteps=12,
                                        fill=T["accent"] if bub["mine"] else T["s2"], outline="")
        c.tag_lower(bub["shape"])

    def chat_bubble(self, parent, text, mine, maxpx):   # not `bubble`: that is the cat's
        row = tk.Frame(parent, bg=T["s1"])
        row.pack(fill="x", pady=3)
        bub = self.bubble_widget(row, mine, maxpx)
        self.bubble_fill(bub, text)
        return bub

    # ---------- views ----------    # ---------- views ----------    # ---------- views ----------
    def view_chats(self):
        self.chrome(APP, tabs=True, gear=True)
        if self.pending:
            self.confirm_footer()
        else:
            self.footer(("+ new chat", self.new_chat, "left", "primary"))
        col = self.scroller()
        now = datetime.now()
        for c in self.data["chats"]:
            self.row(col, [(short(chat_title(c), 34), True)], stamp(c["at"], now), ("chats", c),
                     on_click=self.edit)          # the chat list navigates, it does not select
        if not self.data["chats"]:
            self.empty(col, "no chats yet", "press + new chat below")

    def view_chat(self):
        self.chrome(short(chat_title(self.chat), 24) if self.chat["msgs"] else "new chat",
                    back=("chats", lambda: self.open_panel(self.view_chats)),
                    extra=(("＋", self.new_chat),))
        bar = self.footer()
        box = self.field(bar)
        box.pack(side="left", fill="x", expand=True, padx=(GUT, 6), pady=4, ipady=2)

        def send():
            text = box.get()
            box.delete(0, "end")
            self.send_chat(text)

        self.button(bar, "send", send, "primary").pack(side="left", padx=(0, GUT), pady=5)
        box.bind("<Return>", lambda _: send())
        box.focus_force()

        if not self.chat["msgs"] and not self.key():
            self.empty(self.column(), "no API key yet", "OpenRouter has free models",
                       ("Add API key", lambda: self.open_panel(self.view_settings)))
            return
        col = self.scroller(self.column(), bottom=True)
        wide = int(((READ_W if self.full else 372) - 2 * GUT) * 0.82)
        for m in self.chat["msgs"]:
            self.chat_bubble(col, m["text"], m["role"] == "user", wide)
        if self.waiting:                              # the reply grows in this one per chunk
            self.stream_label = self.chat_bubble(col, self.stream or "…", False, wide)

    def view_list(self):
        notes = self.tab == "notes"
        self.chrome(APP, tabs=True, gear=True)
        if self.pending:
            self.confirm_footer()
        else:
            self.footer(("+ new " + ("note" if notes else "meeting"),
                         lambda: self.open_panel(self.view_note if notes else self.view_meeting),
                         "left", "primary"),
                        ("delete", self.ask_delete, "right", "secondary"))
        col = self.scroller()
        now = datetime.now()
        if notes:
            for n in reversed(self.data["notes"]):
                self.row(col, [(short(n["text"], 40), True)], stamp(n["at"], now),
                         ("notes", n), glyph="✎")
            if not self.data["notes"]:
                self.empty(col, "no notes yet", "press + new note below")
        else:
            for m in sorted(self.data["meetings"], key=lambda m: m["at"]):
                d = datetime.fromisoformat(m["at"])
                left = human(d - now)
                self.row(col, [(f"{d:%d %b %H:%M}", False), (short(m["title"], 20), True)],
                         left, ("meetings", m), meta_fg=T["live"] if left == "now" else None)
            if not self.data["meetings"]:
                self.empty(col, "nothing scheduled", "press + new meeting below")

    def view_note(self, obj=None):
        self.chrome(short(obj["text"], 24) if obj else "new note",
                    back=("notes", lambda: self.switch("notes")))
        col = self.column()
        t = tk.Text(col, font=BODY, wrap="word", bg=T["s3"], fg=T["t1"], relief="flat",
                    highlightthickness=1, highlightbackground=T["border"],
                    highlightcolor=T["press"], padx=10, pady=8, undo=True,
                    insertbackground=T["t1"], height=6)

        def store():
            s = t.get("1.0", "end").strip()
            if s:
                now = datetime.now().isoformat(timespec="minutes")
                if obj:
                    obj.update(text=s, at=now)        # `at` doubles as last-edited
                else:
                    self.data["notes"].append({"at": now, "text": s})
                save(self.data)
                self.feel("happy")
                self.say("noted — " + short(s, 40))
            self.switch("notes")

        self.footer(("save", store, "left", "primary"),
                    ("cancel", lambda: self.switch("notes"), "right", "secondary"))
        t.pack(fill="both", expand=True, padx=GUT, pady=GUT)
        if obj:
            t.insert("1.0", obj["text"])
        t.focus_force()
        t.bind("<Control-Return>", lambda _: store())

    def view_meeting(self, obj=None):
        self.chrome(short(obj["title"], 24) if obj else "new meeting",
                    back=("schedule", lambda: self.switch("schedule")))
        when = datetime.fromisoformat(obj["at"]) if obj else round_up(datetime.now())
        state = {"h": when.hour, "m": when.minute // 5 * 5}

        def store():
            title = what.get().strip()
            day = parse_date(date.get())
            if not title:
                return err.config(text="give it a name")
            if not day:
                return err.config(text=f"that date doesn't parse — try {datetime.now():{DATE_FMT}}")
            at = day.replace(hour=state["h"], minute=state["m"])
            if at < datetime.now():
                return err.config(text="that time is already past — pick a later one")
            if obj:
                obj.update(title=title, at=at.isoformat(timespec="minutes"), alerted=False)
            else:
                self.data["meetings"].append(
                    {"at": at.isoformat(timespec="minutes"), "title": title, "alerted": False})
            self.data["meetings"].sort(key=lambda m: m["at"])
            save(self.data)
            self.say(f"{short(title, 30)} — {at:%a %d %b %H:%M}. I'll yell 5 min before.")
            self.switch("schedule")

        self.footer(("save", store, "left", "primary"),
                    ("cancel", lambda: self.switch("schedule"), "right", "secondary"))
        body = tk.Frame(self.column(), bg=T["s1"])
        body.pack(fill="both", expand=True, padx=GUT)

        self.label(body, "WHAT")
        what = self.field(body)
        what.pack(fill="x", ipady=4)

        self.label(body, "DATE")
        drow = tk.Frame(body, bg=T["s1"])
        drow.pack(fill="x")
        date = self.field(drow, justify="center")

        def step_day(n):
            date.delete(0, "end")
            date.insert(0, shift_day(date.get() or when.strftime(DATE_FMT), n))

        self.button(drow, "◀", lambda: step_day(-1)).pack(side="left")
        date.pack(side="left", fill="x", expand=True, ipady=4, padx=4)
        self.button(drow, "▶", lambda: step_day(1)).pack(side="left")
        self.button(drow, "today", lambda: (date.delete(0, "end"),
                                            date.insert(0, f"{datetime.now():{DATE_FMT}}"))
                    ).pack(side="left", padx=(8, 0))
        date.insert(0, when.strftime(DATE_FMT))

        self.label(body, "TIME")
        trow = tk.Frame(body, bg=T["s1"])
        trow.pack(fill="x")
        shown = {}

        def bump(part, n, lim, step):
            state[part] = (state[part] + n * step) % lim
            shown[part].config(text=f"{state[part]:02d}")

        for part, lim, step in (("h", 24, 1), ("m", 60, 5)):
            if part == "m":
                tk.Label(trow, text=":", bg=T["s1"], fg=T["t1"],
                         font=(UI, 12, "bold")).pack(side="left", padx=6)
            self.button(trow, "◀",
                        lambda p=part, l=lim, s=step: bump(p, -1, l, s)).pack(side="left")
            shown[part] = tk.Label(trow, text=f"{state[part]:02d}", bg=T["s3"], fg=T["t1"],
                                   font=(UI, 12), width=3, pady=3)
            shown[part].pack(side="left", padx=4)
            self.button(trow, "▶",
                        lambda p=part, l=lim, s=step: bump(p, 1, l, s)).pack(side="left")

        err = tk.Label(body, text="", bg=T["s1"], fg=T["danger"], font=META, anchor="w")
        err.pack(fill="x", pady=(10, 0))              # reserved height: the form never jumps
        if obj:
            what.insert(0, obj["title"])
        what.focus_force()
        what.bind("<Return>", lambda _: store())

    def view_welcome(self):
        self.chrome("Hello")
        box = tk.Frame(self.column(), bg=T["s1"])
        box.pack(fill="both", expand=True, padx=GUT, pady=GUT)
        tk.Label(box, text="I live on your desktop now.", bg=T["s1"], fg=T["t1"],
                 font=BODY).pack(anchor="w")
        tk.Label(box, text=f"Open {APP} when Windows starts?", bg=T["s1"], fg=T["t2"],
                 font=BODY, wraplength=320, justify="left").pack(anchor="w", pady=(10, 0))
        tk.Label(box, text="You can change this any time in ⚙ settings.", bg=T["s1"],
                 fg=T["t3"], font=META).pack(anchor="w", pady=(6, 0))

        def answer(on):
            self.data["settings"]["startup"] = set_startup(on)
            save(self.data)
            self.feel("happy" if on else "curious")
            self.switch("ai")

        self.footer(("yes, start with Windows", lambda: answer(True), "left", "primary"),
                    ("no thanks", lambda: answer(False), "right", "secondary"))

    def view_settings(self):
        self.chrome("Settings", back=("back", lambda: self.switch(self.tab)))
        s = self.data["settings"]
        outer = self.scroller(self.column())      # taller than the panel: it scrolls
        f = tk.Frame(outer, bg=T["s1"])
        f.pack(fill="both", expand=True, padx=GUT)
        saved = tk.Label(f, text="", bg=T["s1"], fg=T["live"], font=META)

        who = self.provider()

        def store():
            s.setdefault("keys", {})[who] = key.get().strip()
            s.setdefault("models", {})[who] = model.get().strip() or MODELS[who]
            save(self.data)
            self.feel("done")
            saved.config(text="saved")

        def pick_provider(name):
            store()                               # keep what is typed before swapping
            s["provider"] = name
            save(self.data)
            self.open_panel(self.view_settings)

        def theme(name):
            s["theme"] = name
            set_theme(name)
            save(self.data)
            self.open_panel(self.view_settings)

        self.footer(("save", store, "left", "primary"),
                    ("back", lambda: self.switch(self.tab), "right", "secondary"))

        def pick_cat(name):
            s["cat"] = name
            save(self.data)
            self.open_panel(self.view_settings)

        def pick_startup(v):
            s["startup"] = set_startup(v == "on")
            save(self.data)
            self.open_panel(self.view_settings)

        self.label(f, "PROVIDER")
        self.segmented(f, PROVIDERS, who, pick_provider)

        self.label(f, "API KEY")
        key = self.field(f, show="•")
        key.pack(fill="x", ipady=4)
        key.insert(0, s.get("keys", {}).get(who, ""))
        hint = (f"stored locally in {DATA.name} — sent only to Anthropic"
                if who == "anthropic" else
                f"stored locally in {DATA.name} — get one at openrouter.ai/keys")
        tk.Label(f, text=hint, bg=T["s1"], fg=T["t3"], font=META).pack(anchor="w", pady=(4, 0))

        self.label(f, "MODEL")
        model = self.field(f)
        model.pack(fill="x", ipady=4)
        model.insert(0, self.model(who))
        if who == "openrouter":
            tk.Label(f, text="free model ids end in :free — browse openrouter.ai/models",
                     bg=T["s1"], fg=T["t3"], font=META).pack(anchor="w", pady=(4, 0))

        self.label(f, "THEME")
        self.segmented(f, [("light", "Light"), ("dark", "Dark")],
                       s.get("theme", "light"), theme)

        self.label(f, "START WITH WINDOWS")
        self.segmented(f, [("on", "On"), ("off", "Off")],
                       "on" if get_startup() else "off", pick_startup)

        self.label(f, "CAT")
        self.segmented(f, CAT_NAMES, s.get("cat", DEFAULT_CAT), pick_cat, per_row=3)

        saved.pack(anchor="w", pady=(10, 12))

    # ---------- chat ----------
    def provider(self):
        return self.data["settings"].get("provider", "openrouter")

    def key(self, name=None):
        name = name or self.provider()
        return (self.data["settings"].get("keys", {}).get(name)
                or os.environ.get(ENV_KEYS[name], ""))

    def model(self, name=None):
        name = name or self.provider()
        return self.data["settings"].get("models", {}).get(name) or MODELS[name]

    def new_chat(self):
        self.chat = {"at": datetime.now().isoformat(timespec="minutes"), "msgs": []}
        self.tab, self.pending = "ai", None
        self.open_panel(self.view_chat)

    def open_chat(self, chat):
        self.chat, self.pending = chat, None
        self.open_panel(self.view_chat)

    def send_chat(self, text):
        text = text.strip()
        if not text or self.waiting:
            return
        if not self.key():
            self.feel("sulk", 4)
            self.open_panel(self.view_settings)
            return
        if not any(c is self.chat for c in self.data["chats"]):
            self.data["chats"].insert(0, self.chat)   # only kept once it has something in it
        self.chat["msgs"].append({"role": "user", "text": text})
        self.chat["msgs"] = self.chat["msgs"][-40:]
        self.chat["at"] = datetime.now().isoformat(timespec="minutes")
        save(self.data)
        self.waiting, self.stream = True, ""
        self.open_panel(self.view_chat)
        history = list(self.chat["msgs"])
        system = chat_system(datetime.now())
        key, model = self.key(), self.model()
        ask = ask_openrouter if self.provider() == "openrouter" else ask_claude

        def work():
            parts = []

            def on_text(chunk):                       # whole string each time: no ordering games
                parts.append(chunk)
                self.inbox.put(("delta", "".join(parts)))

            try:
                out = ask(key, model, history, system, on_text)
            except ImportError:
                self.inbox.put(("sulk", "I need the SDK first:  pip install anthropic"))
                return
            except Exception as e:                    # network, auth, bad model — say it plainly
                self.inbox.put(("sulk", f"{type(e).__name__}: {e}"))
                return
            self.inbox.put(("done", out))

        threading.Thread(target=work, daemon=True).start()

    def chat_delta(self, text):
        self.stream = text
        bub = self.stream_label
        if bub and bub["canvas"].winfo_exists():
            self.bubble_fill(bub, text)

    def chat_done(self, text):
        self.waiting, self.stream, self.stream_label = False, "", None
        self.chat["msgs"].append({"role": "assistant", "text": text})
        save(self.data)
        if self.panel and self.view == self.view_chat:
            self.open_panel(self.view_chat)
        else:
            self.say(short(text, 180))

    # ---------- selection / delete ----------
    def select(self, item):
        self.sel, self.pending = item, None
        self.open_panel(self.view)

    def edit(self, item):
        kind, obj = item
        self.sel = item
        if kind == "chats":
            self.open_chat(obj)
        else:
            self.open_panel(lambda: (self.view_note if kind == "notes"
                                     else self.view_meeting)(obj))

    def label_of(self, item):
        kind, obj = item
        return short(chat_title(obj) if kind == "chats" else
                     obj["text"] if kind == "notes" else obj["title"], 20)

    def confirm_footer(self):
        self.footer(("yes, delete", self.delete, "left", "danger"),
                    ("keep it", self.cancel_delete, "left", "secondary"),
                    note=f"delete “{self.label_of(self.pending)}”?")

    def ask_delete(self, item=None):
        self.pending = item or self.sel
        if self.pending:
            self.open_panel(self.view)
        else:
            self.say("pick something first")

    def cancel_delete(self):
        self.pending = None
        self.open_panel(self.view)

    def delete(self):
        kind, obj = self.pending
        self.data[kind].remove(obj)
        save(self.data)
        self.sel = self.pending = None
        if kind == "chats":
            if obj is self.chat:
                self.chat = self.data["chats"][0] if self.data["chats"] else \
                    {"at": datetime.now().isoformat(timespec="minutes"), "msgs": []}
            self.open_panel(self.view_chats)
        else:
            self.open_panel(self.view_list)

    # ---------- scheduler ----------
    def check(self):
        now = datetime.now()
        hits = [m for m in self.data["meetings"] if due(m, now)]
        for m in hits:
            m["alerted"] = True
            mins = round((datetime.fromisoformat(m["at"]) - now).total_seconds() / 60)
            if mins > -60:                       # don't shout about ones we slept through
                self.say(f"⏰ {short(m['title'], 30)} in {max(mins, 0)} min!", 20)
                meow()
        if hits:
            save(self.data)
        if self.panel and self.view == self.view_list and self.tab == "schedule":
            self.open_panel(self.view_list)       # keep the countdowns fresh
        self.after(15000, self.check)

    # ---------- animation ----------
    def tick(self):
        self.t += 1
        while not self.inbox.empty():             # tkinter is not thread-safe: the worker
            kind, text = self.inbox.get()         # queues, the mainloop applies
            if kind == "delta":
                self.chat_delta(text)
            else:
                if kind == "sulk":
                    self.feel("sulk", 4)
                self.chat_done(text)
        if self.t >= self.next_blink:
            self.blink, self.next_blink = 3, self.t + random.randint(60, 110)
        elif self.blink:
            self.blink -= 1
        if self.bubble:
            if self.shrink:                       # no fade in Tk: shrink out over 4 frames
                self.shrink -= 1
                if self.shrink:
                    self.draw_bubble(self.shrink / 4)
                else:
                    self.bubble.destroy()
                    self.bubble = None
            elif self.t > self.bubble_off:
                self.shrink = 4
            else:
                self.draw_bubble(1.0)
        if self.panel and self.drag and not self.full:
            self.place_panel()
        self.draw()
        self.after(50, self.tick)

    def draw(self):
        """Whichever cat is picked, wearing whichever emote the app is in."""
        c = self.cv
        c.delete("all")
        tilt, rise, mirror = peek_pose(self.x, self.y,
                                       self.winfo_screenwidth(), self.winfo_screenheight())
        self.tilt += max(-4, min(4, tilt - self.tilt))        # eases in over 4 frames
        self.rise += max(-6.5, min(6.5, rise - self.rise))
        peeking = bool(round(self.tilt) or round(self.rise))

        name = self.emote(peeking)
        em = dict(EMOTES[name])
        if em.get("eyes", "open") == "open" and self.blink:
            em["eyes"] = "closed"
        em["tilt"] = self.tilt if peeking else em.get("tilt", 0)
        alert = name == "alert"
        b = 0 if alert else round(math.sin(self.t / 8) * 1.5)
        s = 0 if alert else round(math.sin(self.t / 12) * 14)

        place(dy=-self.rise, mirror=mirror)
        CATS.get(self.data["settings"].get("cat", DEFAULT_CAT), CATS[DEFAULT_CAT])(
            c, b, s, em, T["catline"])
        if not peeking:                           # the glyph would sit off-screen at an edge
            _glyph(c, em.get("glyph"), self.t, T["catline"])
        place()


class _Block:                                    # stand-in for an SDK content block
    def __init__(self, type, text=""):
        self.type, self.text = type, text


def selftest():
    now = datetime(2026, 8, 22, 10, 5)
    assert round_up(now) == datetime(2026, 8, 22, 10, 30)
    assert round_up(now.replace(minute=35)) == datetime(2026, 8, 22, 11, 0)
    assert parse_date("22 Aug 2026") == datetime(2026, 8, 22)
    assert parse_date("2026-08-22") is None and parse_date("banana") is None
    assert shift_day("22 Aug 2026", 1) == "23 Aug 2026"
    assert shift_day("01 Aug 2026", -1) == "31 Jul 2026"
    assert shift_day("banana", 1) == "banana"
    soon = {"at": (now + timedelta(minutes=4)).isoformat(), "alerted": False}
    late = {"at": (now + timedelta(minutes=30)).isoformat(), "alerted": False}
    assert due(soon, now) and not due(late, now)
    assert not due(dict(soon, alerted=True), now)
    assert human(timedelta(minutes=-3)) == "done" and human(timedelta(seconds=20)) == "now"
    assert human(timedelta(minutes=45)) == "in 45m"
    assert human(timedelta(hours=2)) == "in 2h" and human(timedelta(minutes=135)) == "in 2h 15m"
    assert human(timedelta(days=3)) == "in 3d"
    assert stamp(now.isoformat(), now) == "10:05"
    assert stamp((now - timedelta(days=1)).isoformat(), now) == "yest."
    assert stamp((now - timedelta(days=4)).isoformat(), now) == "18 Aug"
    assert short("a" * 30) == "a" * 21 + "…" and short("hi\nthere") == "hi"
    sw, sh = 1920, 1080
    assert clamp(800, 500, sw, sh) == (800, 500)                    # middle: untouched
    assert clamp(-500, 500, sw, sh) == (-(SIZE - PEEK), 500)        # dragged off left
    assert clamp(5000, 5000, sw, sh) == (sw - PEEK, sh - PEEK)      # off right + bottom
    assert clamp(-(SIZE - PEEK) + 10, 10, sw, sh) == (-(SIZE - PEEK), 0)   # near edge: snaps
    assert reply_text([_Block("thinking"), _Block("text", " hi "), _Block("text", "there")]) \
        == "hi \nthere"
    assert reply_text([_Block("thinking")]) == ""
    assert "22 August 2026" in chat_system(now)
    assert chat_title({"msgs": []}) == "empty chat"
    assert chat_title({"msgs": [{"role": "assistant", "text": "hi"},
                                {"role": "user", "text": "why is the sky blue?\nreally"}]}) \
        == "why is the sky blue?"
    set_theme("dark")
    assert T["s1"] == THEMES["dark"]["s1"] and set(T) == set(THEMES["light"])
    set_theme("light")
    assert set(CATS) == {v for v, _ in CAT_NAMES} and len(CATS) == 5
    assert DEFAULT_CAT in CATS
    assert md_spans("**Title** hasci") == [("Title", "b"), (" hasci", "")]
    assert md_spans("plain") == [("plain", "")]
    assert md_spans("## Heading") == [("Heading", "h")]
    assert md_spans("- one\n- two") == [("  •  ", "bullet"), ("one", ""), ("\n", ""),
                                        ("  •  ", "bullet"), ("two", "")]
    assert md_spans("1. first") == [("  1.  ", "bullet"), ("first", "")]
    assert md_spans("use `pip install x` now") == [("use ", ""), ("pip install x", "code"),
                                                   (" now", "")]
    assert md_spans("*soft* and _also_") == [("soft", "i"), (" and ", ""), ("also", "i")]
    assert md_spans("```\ncode()\n```") == [("code()", "code")]
    assert md_spans("a * b * c") == [("a * b * c", "")]        # bare asterisks stay put
    assert md_spans("snake_case_name") == [("snake_case_name", "")]
    assert "".join(t for t, _ in md_spans("**a** b `c`")) == "a b c"
    assert sse_text('data: {"choices":[{"delta":{"content":"hi"}}]}') == "hi"
    assert sse_text("data: [DONE]") is None and sse_text(": keep-alive") is None
    assert sse_text('data: {"choices":[{"delta":{}}]}') is None      # role-only first chunk
    assert sse_text("data: not json") is None and sse_text("") is None
    assert set(MODELS) == set(ENV_KEYS) == {v for v, _ in PROVIDERS}
    assert PROVIDERS[0] == ("openrouter", "OpenRouter (Free)")
    cmd = startup_cmd()
    assert cmd.startswith('"') and cmd.endswith('"')
    assert (APP in cmd) if FROZEN else ("python" in cmd and "cat.py" in cmd)
    assert DATA.parent.exists() and MEOW.name == "cat-meow.mp3"
    assert set(EMOTES) == {"idle", "happy", "sleep", "alert", "curious",
                           "love", "working", "done", "sulk"}
    assert all(ord(ch) < 0x10000 for e in EMOTES.values() for ch in e.get("glyph", ""))
    assert peek_pose(900, 500, 1920, 1080) == (0, 0, False)          # loose in the middle
    assert peek_pose(-(SIZE - PEEK), 500, 1920, 1080) == (-16, 0, True)   # left: lean, mirrored
    assert peek_pose(1920 - PEEK, 500, 1920, 1080) == (-16, 0, False)     # right: lean
    assert peek_pose(900, 1080 - PEEK, 1920, 1080) == (0, 26, False)      # bottom: rise
    place()
    assert _pt(90, 118) == (90, 118)
    head_group(-16)
    assert _pt(90, 118) == (90, 118)                                 # the pivot never moves
    x, y = _pt(90, 60)
    assert round(x) == 74 and round(y) == 62                         # the head leans left
    head_group(0)
    place(dy=-26, mirror=True)
    assert _pt(70, 100) == (110, 74)
    place()
    print("ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else Cat().mainloop()
