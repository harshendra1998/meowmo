#!/usr/bin/env python3
"""Install Meowmo as a normal Windows app: an icon, a Desktop and Start-menu shortcut.

    python install.py              install (or repair) the shortcuts
    python install.py --uninstall  remove them and the run-at-startup entry
    python install.py --exe        also build a standalone .exe (needs PyInstaller)

Shortcuts launch pythonw.exe, so there is no console window. Run-at-startup is not touched
here — the app asks on first run and keeps the switch in its own settings.
"""
import struct, subprocess, sys, zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE / "cat.py"
ICON = HERE / "cat.ico"
NAME = "Meowmo"
OLD_NAMES = ["Cat Floater"]
FUR, LINE, PINK, DARK = (232, 151, 60), (185, 102, 31), (255, 157, 176), (51, 35, 26)


# ---------------------------------------------------------------- icon
def _png(rgba, w, h):
    rows = b"".join(b"\x00" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def _ico(images):
    head, entries, body, off = struct.pack("<HHH", 0, 1, len(images)), b"", b"", 6 + 16 * len(images)
    for w, h, png in images:
        entries += struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, 32, len(png), off)
        off, body = off + len(png), body + png
    return head + entries + body


def _shade(x, y):
    """Colour of the cat face at (x, y) in a 0..1 square, or None for transparent."""
    def ell(cx, cy, rx, ry):
        return ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2

    def tri(a, b, c):
        def side(p, q):
            return (q[0] - p[0]) * (y - p[1]) - (q[1] - p[1]) * (x - p[0])
        s = (side(a, b), side(b, c), side(c, a))
        return all(v >= 0 for v in s) or all(v <= 0 for v in s)

    if ell(0.5, 0.60, 0.40, 0.34) < 1:                      # head
        if ell(0.36, 0.55, 0.075, 0.10) < 1 or ell(0.64, 0.55, 0.075, 0.10) < 1:
            return DARK                                     # eyes
        if tri((0.455, 0.68), (0.545, 0.68), (0.5, 0.75)):
            return PINK                                     # nose
        return LINE if ell(0.5, 0.60, 0.40, 0.34) > 0.84 else FUR
    for ear in (((0.18, 0.46), (0.22, 0.10), (0.50, 0.34)),
                ((0.82, 0.46), (0.78, 0.10), (0.50, 0.34))):
        if tri(*ear):
            inner = ((ear[0][0] * 0.75 + 0.125, 0.44), (ear[1][0] * 0.8 + 0.1, 0.20),
                     (0.5 * 0.8 + ear[0][0] * 0.2, 0.34))
            return PINK if tri(*inner) else FUR
    return None


def make_icon():
    images = []
    for size in (64, 32, 16):
        buf = bytearray()
        for py in range(size):
            for px in range(size):
                acc = [0, 0, 0, 0]
                for sy in (0.25, 0.75):                     # 2x2 supersample: no jagged ears
                    for sx in (0.25, 0.75):
                        col = _shade((px + sx) / size, (py + sy) / size)
                        if col:
                            acc = [acc[i] + col[i] for i in range(3)] + [acc[3] + 255]
                a = acc[3] // 4
                buf += bytes((acc[0] // 4, acc[1] // 4, acc[2] // 4, a)) if a else b"\0\0\0\0"
        images.append((size, size, _png(bytes(buf), size, size)))
    ICON.write_bytes(_ico(images))
    return ICON


# ---------------------------------------------------------------- shortcuts
def pythonw():
    exe = Path(sys.executable)
    win = exe.with_name("pythonw.exe")
    return win if win.exists() else exe


def shortcut(path, target, args, icon, workdir):
    ps = (f'$s=(New-Object -COM WScript.Shell).CreateShortcut("{path}");'
          f'$s.TargetPath="{target}";$s.Arguments=\'{args}\';'
          f'$s.WorkingDirectory="{workdir}";$s.IconLocation="{icon}";'
          f'$s.Description="{NAME}";$s.Save()')
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], check=True)


def places(name=NAME):
    home = Path.home()
    start = home / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs"
    return [home / "Desktop" / f"{name}.lnk", start / f"{name}.lnk"]


def drop_old():
    for old in OLD_NAMES:
        for lnk in places(old):
            if lnk.exists():
                lnk.unlink()
                print("removed the old", lnk.name)


def target():
    """Prefer the standalone exe once it has been built."""
    exe = HERE / "dist" / f"{NAME}.exe"
    return (exe, "") if exe.exists() else (pythonw(), f'"{APP}"')


def carry_data():
    """Move existing notes/chats to where the exe looks for them."""
    src = HERE / "catdata.json"
    dst = Path.home() / f"AppData/Roaming/{NAME}/catdata.json"
    if src.exists() and not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(src.read_bytes())
        print("copied your data to", dst)


def install():
    icon = make_icon()
    drop_old()
    exe, args = target()
    if exe.name == f"{NAME}.exe":
        carry_data()
    for lnk in places():
        lnk.parent.mkdir(parents=True, exist_ok=True)
        shortcut(lnk, exe, args, icon, HERE)
        print("created", lnk, "->", exe.name)
    print(f"\n{NAME} is installed. Double-click it on the Desktop or find it in the Start menu.")
    print("It will ask about opening at startup the first time it runs.")


def uninstall():
    drop_old()
    for lnk in places():
        if lnk.exists():
            lnk.unlink()
            print("removed", lnk)
    sys.path.insert(0, str(HERE))
    import cat                                          # reuse the app's own registry helper
    cat.set_startup(False)
    print("removed the run-at-startup entry")


def build_exe():
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile",
                    "--noconsole", f"--icon={make_icon()}", "--name", NAME,
                    "--add-data", f"{HERE / 'cat-meow.mp3'};.", str(APP)], check=True, cwd=HERE)
    print("\nstandalone exe:", HERE / "dist" / f"{NAME}.exe")


if __name__ == "__main__":
    if "--uninstall" in sys.argv:
        uninstall()
    else:
        install()
        if "--exe" in sys.argv:
            build_exe()
