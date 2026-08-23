<table border="0">
<tr>
<td width="150" valign="middle"><img src="docs/cat.png" width="138" alt="Meowmo"></td>
<td valign="middle">

# Meowmo

### A desk cat that keeps your notes, meetings and AI chat

Windows · one Python file · no cloud, no account · free to run

[![Download Meowmo.exe](https://img.shields.io/badge/Download-Meowmo.exe-E08A2E?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/harshendra1998/meowmo/releases/latest/download/Meowmo.exe)

</td>
</tr>
</table>

A cartoon cat sits on top of everything on your desktop, breathing and blinking in its own
transparent window. Click it and the whole app opens beside it: a chat with an AI, quick notes,
and a schedule that makes the cat meow five minutes before a meeting.

![Meowmo on the desktop](docs/01-hero.png)

---

## What it does

- **AI chat** — talk to a model through [OpenRouter](https://openrouter.ai) (free models available) or
  Anthropic with your own key. Replies stream in, render markdown, and are selectable and copyable.
- **Notes** — multiline notes with last-edited stamps, one click from the cat.
- **Schedule** — meetings with live countdowns; five minutes before, the cat pops a speech bubble,
  puts its ears up and meows.
- **A cat that reacts** — nine emotes (happy, sleepy, alert, curious, working, done, love, sulk),
  five character designs, light and dark themes, and an edge-peek that leans its head back into
  the screen when you park it on the side.

## Install

### The easy way

[![Download Meowmo.exe](https://img.shields.io/badge/Download-Meowmo.exe-E08A2E?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/harshendra1998/meowmo/releases/latest/download/Meowmo.exe)

1. Download **[`Meowmo.exe`](https://github.com/harshendra1998/meowmo/releases/latest/download/Meowmo.exe)** — 20 MB, nothing else needed.
2. Double-click it. That's it: no Python, no installer, no admin rights.
3. The first launch asks whether it should start with Windows. You can change that any time in
   **⚙ → START WITH WINDOWS**.

> The exe is unsigned, so SmartScreen may warn on first run — *More info → Run anyway*.

### From source

```bash
git clone https://github.com/harshendra1998/meowmo.git
cd meowmo
python cat.py
```

Python 3.10+ with Tkinter (bundled with the python.org installer). The Anthropic SDK is optional —
`pip install anthropic` — and only needed if you pick the Anthropic provider; OpenRouter works with
the standard library alone.

To get a Desktop and Start-menu shortcut with the cat icon:

```bash
python install.py            # shortcuts (launched via pythonw, no console window)
python install.py --uninstall
```

### Connect a model

Open **⚙ settings** and paste a key:

- **OpenRouter (free)** — get one at [openrouter.ai/keys](https://openrouter.ai/keys); any model id
  ending in `:free` costs nothing.
- **Anthropic** — your own API key.

Each provider keeps its own key and model, so switching back and forth doesn't lose anything. Keys
live in `catdata.json` next to the app (`%APPDATA%\Meowmo\` for the exe) and are sent nowhere except
the provider you picked. `$OPENROUTER_API_KEY` / `$ANTHROPIC_API_KEY` work too.

## Screenshots

| Chat | Schedule |
|---|---|
| ![](docs/03-chat.png) | ![](docs/06-schedule.png) |
| **Notes** | **Settings** |
| ![](docs/04-notes.png) | ![](docs/08-settings.png) |
| **Dark mode** | **Meeting alert** |
| ![](docs/09-dark.png) | ![](docs/10-alert.png) |

### Five cats, all drawn in code

No sprites, no image files — every cat is ovals, polygons and rectangles on a Tk canvas, animated
at 20 fps.

![The cats](docs/11-cats.png)

## Build the exe yourself

```bash
pip install pyinstaller
python -m PyInstaller --noconfirm --onefile --noconsole --icon cat.ico --name Meowmo \
    --add-data "cat-meow.mp3;." --hidden-import anthropic cat.py
```

The result lands in `dist/Meowmo.exe`. Quit any running copy first — Windows locks the file.

Pushing a `v*` tag builds it on a Windows runner and publishes a release automatically —
see [`.github/workflows/release.yml`](.github/workflows/release.yml).

## Repo layout

| Path | What it is |
|---|---|
| `cat.py` | the whole app: UI, cat drawing, emotes, scheduler, providers |
| `install.py` | generates `cat.ico` and creates the shortcuts |
| `demo.py` | drives the app through a scripted demo and records it with ffmpeg |
| `shots.py` | captures the screenshot set in `docs/` |
| `cat-meow.mp3` | the meeting alert |

Run the app's own checks with:

```bash
python cat.py --selftest
```

## Notes on the build

- One file, ~1500 lines, standard library only apart from the optional Anthropic SDK.
- The cat window is chroma-keyed for transparency, always on top, and clamps to screen edges so it
  can never be dragged off.
- Data is a single JSON file you can read, edit or delete.
- Run-at-startup is a per-user `HKCU\...\Run` entry — no scheduled task, no admin.

## License

MIT — see [LICENSE](LICENSE).
