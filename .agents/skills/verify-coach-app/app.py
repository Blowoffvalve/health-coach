#!/usr/bin/env python3
"""Runs this checkout's coach app on two emulators of its own, one per text size, against a throwaway server with made-up data.

    app.py start                   build, boot, seed, install, open Home
    app.py doctor                  read-only: is this run worth driving?
    app.py sweep [screen ...]      open each screen, at normal and large text; screenshots and layout checks
    app.py shot NAME [--expect "A,B"]   the screen that is open now, top to bottom, at both sizes
    app.py widget meal|medicine [--small] [--expect "A,B"]   puts it on the home screen if it isn't there, and pictures it at both sizes
    app.py mark FILE --at LEFT,TOP,RIGHT,BOTTOM   a copy of a screenshot with a box around that spot, in % of its width and height
    app.py tap TEXT | fill LABEL VALUE | back | home | look
    app.py dark on|off             the phone's dark theme, on both emulators
    app.py narrow on|off           the large-text emulator as the smallest phone the screens have to fit: 360 wide, at 200% text
    app.py mode simple|full        which Home the owner has; reopens the app
    app.py settings off|on         two of the settings the guided setup asks for: background, notifications
    app.py unpair                  back to a new install, on the pairing screen, with a code for it
    app.py install [APK]           build and install again after a change (or install that APK)
    app.py stop                    stop what start started; screenshots stay

Screenshots: reports/verify/app/ in this checkout (not in git). One run per checkout; other checkouts can have their own.
Exit code 1: a check failed. Standard library only.
"""
import argparse
import importlib.util
import json
import os
import random
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import zlib
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PROOF = ROOT / "reports" / "verify" / "app"
STATE = PROOF / ".run.json"
CHECK = ROOT / ".claude/hooks/app-check.py"
APK = ROOT / "android/coach/build/outputs/apk/debug/coach-debug.apk"
SIZES = {"normal": "1.0", "large": "1.5"}
# Each size has an emulator, so a sweep looks at both at once. Everything else drives the first.
DEVICE = os.environ.get("VERIFY_DEVICE", "normal")

FULL_HOME = ["Log a meal", "Today's meals", "Log weight", "Birth year, height and weight", "Budget settings",
             "Meal times", "Sleep times", "Walking times", "Late glucose", "My medicines", "My reminders", "My blood pressure", "My lab reports",
             "Features", "Privacy", "Who can see my data", "Simple or Full Home", "Something isn't working",
             "Text or voice, and quiet hours", "Save a copy of my data", "Move to a new phone",
             "Glucose", "Steps", "Heart rate", "Sleep", "Weight"]
# Screen: what to tap on Full Home, and labels that must be on it. A button added to a screen belongs here too:
# one squeezed to nothing isn't on screen at all, and only this list misses it.
SCREENS = {
    "home": (None, FULL_HOME),
    "meals": ("Today's meals", []),
    "weight": ("Log weight", ["Save"]),
    "profile": ("Birth year, height and weight", ["Save"]),
    "budget": ("Budget settings", ["Save"]),
    "meal-times": ("Meal times", ["Save"]),
    "sleep-times": ("Sleep times", ["Save"]),
    "walk-times": ("Walking times", ["Save", "No reminder", "Back"]),
    "late-glucose": ("Late glucose", ["3 hours later than usual", "Don't tell me", "Save"]),
    "medicines": ("My medicines", ["Add from a photo", "Type one in"]),
    "reminders": ("My reminders", ["Save", "When the phone makes a sound"]),
    "blood-pressure": ("My blood pressure", ["Say a reading", "Type in a reading", "Set a target"]),
    "lab-reports": ("My lab reports", ["Add a lab report"]),
    "features": ("Features", ["Your features"]),
    "privacy": ("Privacy", []),
    "chart-glucose": ("Glucose", ["6 h", "12 h", "24 h", "Earlier", "Later", "Move along the chart"]),
    "chart-steps": ("Steps", ["Day", "Week", "Earlier", "Later", "Move along the chart"]),
    "chart-heart": ("Heart rate", ["Day", "Week", "Earlier", "Later", "Move along the chart"]),
    "chart-sleep": ("Sleep", ["Top of a bar: fell asleep. Bottom: woke up. Dashed lines: midnight and 6 am."]),
    "chart-weight": ("Weight", ["Move along the chart"]),
}


def fail(why):
    sys.exit(f"FAILED: {why}")


def sdk():
    settings = ROOT / "android/local.properties"
    found = re.search(r"^sdk\.dir=(.+)$", settings.read_text(), re.M) if settings.exists() else None
    return Path(found[1] if found else os.environ.get("ANDROID_HOME") or Path.home() / "Library/Android/sdk")


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def state():
    if not STATE.exists():
        fail("nothing is running for this checkout; app.py start")
    return json.loads(STATE.read_text())


def adb(*args, binary=False, check=True, stdin=None):
    """Always to this run's emulator, never to a phone that is plugged in."""
    out = subprocess.run([sdk() / "platform-tools/adb", "-s", state()["emulators"][DEVICE]["serial"], *args], capture_output=True, input=stdin, timeout=90)
    if check and out.returncode:
        fail(f"adb {' '.join(args[:3])}: {(out.stderr or out.stdout).decode()[-400:]}")
    return out.stdout if binary else out.stdout.decode()


def shell(command, **more):
    return adb("shell", command, **more)


def free_port():
    """The app uses the same port on the emulator, so one below those Android hands out itself (32768 and up)."""
    while True:
        port = random.randrange(18000, 30000)
        if not taken(port):
            return port


def emulator_port():
    """An even port that is free with the one after it, as an emulator needs."""
    for port in range(5580, 5680, 2):
        try:
            with socket.socket() as a, socket.socket() as b:
                a.bind(("127.0.0.1", port))
                b.bind(("127.0.0.1", port + 1))
            return port
        except OSError:
            continue
    fail("no free emulator port")


def wait_for(what, ready, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if ready():
            return
        time.sleep(0.5)
    fail(f"{what}: not ready after {seconds} s")


# ---- The screen

def bounds(node):
    return tuple(map(int, re.findall(r"-?\d+", node.get("bounds", "[0,0][0,0]"))))


READ = {}


def nodes():
    """What is on screen now. Reading it takes 2 s, so a screen that looks exactly as before isn't read again."""
    looks = frame()
    if looks not in READ:
        found = read()
        if frame() != looks or not words(found):
            return found  # It moved meanwhile, or a web page is drawn but can't be read yet: not kept for that frame.
        READ[looks] = found
    return READ[looks]


def read():
    for _ in range(6):
        # exec-out: the file's text alone. A progress bar can keep the screen from settling, so it is asked again.
        said = shell("rm -f /sdcard/v.xml; uiautomator dump /sdcard/v.xml >/dev/null 2>&1; cat /sdcard/v.xml 2>/dev/null", check=False)
        if "<hierarchy" in said:
            tree = ET.fromstring(said[said.index("<?xml") if "<?xml" in said else said.index("<hierarchy"):])
            found = [n for n in tree.iter("node")]
            wait = next((n for n in found if n.get("text") == "Wait"), None)
            if wait is not None and any(n.get("text") == "Close app" for n in found):
                if any("Coach" in n.get("text", "") for n in found):
                    fail("Android says Coach isn't responding")
                press(wait)  # The emulator's own, just after booting.
                time.sleep(1)
                continue
            return found
        time.sleep(0.5)
    fail("couldn't read the screen")


def label(node):
    return node.get("text") or node.get("content-desc") or ""


def labels(found):
    return [label(n) for n in found if label(n)]


def words(found):
    """The app's own text: none for a web page until a moment after it is drawn."""
    return [label(n) for n in found if n.get("package") == "coach.app" and label(n)]


def press(node):
    left, top, right, bottom = bounds(node)
    shell(f"input tap {(left + right) // 2} {(top + bottom) // 2}")


def swipe(up=True):
    width, height = state()["size"]
    a, b = int(height * .85), int(height * .25)
    if not up:
        a, b = b, a
    # Slow, so it doesn't fling past anything.
    shell(f"input swipe {width // 2} {a} {width // 2} {b} 600")
    time.sleep(0.3)


def frame():
    """What is drawn below the status bar, to tell whether anything moved. Much quicker than reading the text."""
    raw = adb("exec-out", "screencap", binary=True)
    return hash(raw[16 + state()["size"][0] * 4 * 140:])


def to_top():
    before = None
    for _ in range(12):
        now = frame()
        if now == before:
            return
        before = now
        swipe(up=False)


def find(text):
    """The node with that label, scrolling from here to the bottom for it, then from the top."""
    for restart in (False, True):
        if restart:
            to_top()
        before = None
        for _ in range(12):
            found = nodes()
            # The last: a title can say the same as the button under it.
            for n in reversed(found):
                # Not half under the status bar or the edge, where a tap would miss.
                if label(n) == text and bounds(n)[1] > 60 and bounds(n)[3] < state()["size"][1] - 140:
                    return n
            now = frame()
            if now == before:
                break
            before = now
            swipe()
    fail(f'"{text}" is not on this screen. It has: {labels(nodes())}')


def tap(text):
    press(find(text))
    time.sleep(0.5)


def fill(name, value):
    """Replaces what is in the text field with that label, and checks that it took."""
    fields = [n for n in nodes() if n.get("class") == "android.widget.EditText"]
    spot = bounds(find(name))
    # The app's own labels are in the field; a web form's are above it.
    below = [n for n in fields if 0 <= bounds(n)[1] - spot[3] < 200]
    field = next((n for n in fields if overlaps(bounds(n), spot)), None) or min(below, key=lambda n: bounds(n)[1], default=None)
    if field is None:
        fail(f'no text field labelled "{name}"')
    press(field)
    time.sleep(0.5)
    shell("input keyevent KEYCODE_MOVE_END; input keyevent " + " ".join(["67"] * 80))
    shell(f"input text '{value}'")
    time.sleep(0.5)
    now = [label(n) for n in nodes() if n.get("class") == "android.widget.EditText" and n.get("password") != "true"]
    if value not in now and not any(n.get("password") == "true" for n in fields if n is field):
        fail(f'"{name}" should hold "{value}"; the fields hold {now}')
    shell("input keyevent KEYCODE_ESCAPE")


def overlaps(a, b):
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def text_size(size):
    return "2.0" if size == "large" and state().get("narrow") else SIZES[size]


def narrow(on):
    """Until it is turned off again, `sweep` and `shot` look at 360 wide and 200% text in place of large text."""
    global DEVICE
    s = state()
    s["narrow"] = on
    # In one go: another command may be reading it.
    new = STATE.with_suffix(".new")
    new.write_text(json.dumps(s))
    new.replace(STATE)
    DEVICE = "large"
    # Android's density is for 160 to the inch: the width of the screen is then 360.
    shell(f"wm density {s['size'][0] * 160 // 360 if on else 'reset'}")
    open_app(DEVICE)


def open_app(size="normal"):
    shell(f"settings put system font_scale {text_size(size)}")
    shell("am force-stop coach.app")
    shell("am start -W -n coach.app/.MainActivity")
    settle()


def settle():
    """Waits until the screen stands still and nothing on it says it is loading."""
    before = None
    for _ in range(20):
        now = frame()
        if now == before and words(found := nodes()) and "…" not in labels(found):
            return
        before = now
        time.sleep(0.3)


# ---- The checks

def squeezed(found):
    """Text, or a button, in a narrow strip and much taller than wide: broken to a letter or two a line."""
    wrong = []
    narrow = state()["size"][0] / 3
    for n in found:
        left, top, right, bottom = bounds(n)
        wide, high = right - left, bottom - top
        text = label(n)
        if n.get("package") != "coach.app" or wide > narrow or high <= 1.5 * wide or high < 150:
            continue
        if len(text) >= 4 or n.get("clickable") == "true":
            wrong.append(f'"{text or "a button with no text showing"}" is {wide} px wide and {high} px tall')
    return wrong


def capture(name, size, expect=(), at_top=False):
    """Screenshots of the open screen, top to bottom, with what is wrong on it."""
    PROOF.mkdir(parents=True, exist_ok=True)
    for old in PROOF.glob(f"{name}-{size}-*"):
        old.unlink()
    if not at_top:
        to_top()
    wrong, seen, before = [], [], None
    for page in range(1, 13):
        now = frame()
        if now == before:
            break
        before = now
        found = nodes()
        if not any(n.get("package") == "coach.app" for n in found):
            wrong.append("another app is in front")
        (PROOF / f"{name}-{size}-{page}.png").write_bytes(adb("exec-out", "screencap", "-p", binary=True))
        seen += labels(found)
        wrong += squeezed(found)
        swipe()
    if not seen:
        wrong.append("no text could be read, so nothing was checked")
    wrong += [f'"{text}" is missing' for text in expect if text not in seen]
    crash = shell("logcat -b crash -d", check=False)
    if "coach.app" in crash:
        wrong.append("the app crashed (adb logcat -b crash)")
    return report(name, size, seen, wrong)


def report(name, size, seen, wrong):
    (PROOF / f"{name}-{size}-text.txt").write_text("\n".join(dict.fromkeys(seen)) + "\n")
    wrong = list(dict.fromkeys(wrong))
    print(f"{'WRONG' if wrong else 'ok   '} {name}, {size} text: reports/verify/app/{name}-{size}-*.png", flush=True)
    for line in wrong:
        print(f"      {line}", flush=True)
    keep(name, size, not wrong)
    return not wrong


def keep(name, size, ok):
    """Notes the result with the code it is about, for the pass a PR needs (.claude/hooks/app-check.py)."""
    spec = importlib.util.spec_from_file_location("app_check", CHECK)
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    # A file for each size: the two emulators are swept at the same time.
    mine = PROOF / f".results-{size}.json"
    results = json.loads(mine.read_text()) if mine.exists() else {}
    results[name] = {"ok": ok, "code": check.fingerprint(ROOT)}
    mine.write_text(json.dumps(results, indent=1))


# ---- Widgets

def on_home_screen(widget):
    """What the widget shows, its box first: on the page of the home screen that is open now. Empty if it isn't there."""
    found = read()
    root = next((n for n in found if n.get("resource-id") == f"coach.app:id/{widget}_widget_root"), None)
    return [root, *(n for n in root.iter("node") if n is not root)] if root is not None else []


def next_page():
    """Of the home screen. Swiped low, where no widget would take it."""
    width, height = state()["size"]
    shell(f"input swipe {width * 9 // 10} {height * 3 // 4} {width // 10} {height * 3 // 4} 200")
    time.sleep(1)


def find_widget(widget):
    """Goes to the page of the home screen with it. Its nodes, or nothing if it isn't on any."""
    shell("input keyevent KEYCODE_HOME")
    time.sleep(1)
    if found := on_home_screen(widget):
        return found
    # From the app, Home goes to the page that was open last; from there, to the first.
    shell("input keyevent KEYCODE_HOME")
    time.sleep(1)
    before = None
    for _ in range(5):
        if found := on_home_screen(widget):
            return found
        now = frame()
        if now == before:
            break
        before = now
        next_page()
    return []


def place(widget):
    open_app(DEVICE)  # Android only lets an app that is in front ask.
    said = shell(f"am broadcast --receiver-foreground -n coach.app/.DemoWidget --es widget {widget}")
    if 'data="asked"' not in said:
        fail(f"couldn't ask for the widget: {said.strip()[-300:]}")
    for _ in range(10):
        time.sleep(0.5)
        add = next((n for n in read() if label(n) == "Add to home screen"), None)
        if add is not None:
            press(add)
            time.sleep(1.5)
            return
    fail("Android didn't offer to add the widget")


def resize(widget, found, small):
    """What it shows then. As narrow as it goes, or as wide as the screen: held until its frame shows, then pulled by the handle on the right."""
    left, top, right, bottom = bounds(found[0])
    width = state()["size"][0]
    is_small = right - left < width // 2
    if small == is_small:
        return found
    x, y = (left + right) // 2, (top + bottom) // 2
    shell(f"input swipe {x} {y} {x} {y} 1200")
    time.sleep(1)
    shell(f"input swipe {right} {y} {left + 30 if small else width - 20} {y} 1000")
    time.sleep(1)
    shell("input keyevent KEYCODE_BACK")  # Puts the frame away, and stays on this page.
    time.sleep(1)
    return on_home_screen(widget)


def widget_one(widget, small, expect):
    """The widget on one of the emulators: how it is drawn by the phone's own home screen."""
    shell(f"settings put system font_scale {text_size(DEVICE)}")
    time.sleep(1.5)
    found = find_widget(widget)
    if not found:
        place(widget)
        # It is on the page that is open now. If not, somewhere else.
        found = on_home_screen(widget) or find_widget(widget)
    if found and widget == "meal":
        found = resize(widget, found, small)
    if not found:
        fail(f"the {widget} widget isn't on the home screen")
    name = f"widget-{widget}{'-small' if small else ''}"
    PROOF.mkdir(parents=True, exist_ok=True)
    for old in PROOF.glob(f"{name}-{DEVICE}-*"):
        old.unlink()
    (PROOF / f"{name}-{DEVICE}-1.png").write_bytes(adb("exec-out", "screencap", "-p", binary=True))
    seen = labels(found)
    wrong = squeezed(found) + [f'"{text}" is missing' for text in expect if text not in seen]
    left, _, right, _ = bounds(found[0])
    if widget == "meal" and small != (right - left < state()["size"][0] // 2):
        wrong.append("the widget couldn't be made small" if small else "the widget isn't wide")
    if "coach.app" in shell("logcat -b crash -d", check=False):
        wrong.append("the app crashed (adb logcat -b crash)")
    return report(name, DEVICE, seen, wrong)


# ---- Marking what is wrong

def unpack(png):
    """A screenshot's width, height, bytes per pixel, and rows of plain pixels."""
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        fail("that is no PNG")
    at, data = 8, b""
    while at < len(png):
        size, kind = struct.unpack(">I4s", png[at:at + 8])
        part = png[at + 8:at + 8 + size]
        if kind == b"IHDR":
            width, height, depth, colour, _, _, interlaced = struct.unpack(">IIBBBBB", part)
        elif kind == b"IDAT":
            data += part
        at += size + 12
    if depth != 8 or colour not in (2, 6) or interlaced:
        fail("only screenshots can be marked: 8 bits, in colour, not interlaced")
    step = 3 if colour == 2 else 4
    data, wide, rows = zlib.decompress(data), width * step, []
    above = bytes(wide)
    for y in range(height):
        how, row = data[y * (wide + 1)], bytearray(data[y * (wide + 1) + 1:(y + 1) * (wide + 1)])
        if how == 1:
            for i in range(step, wide):
                row[i] = (row[i] + row[i - step]) & 255
        elif how == 2:
            row = bytearray((a + b) & 255 for a, b in zip(row, above))
        elif how == 3:
            for i in range(wide):
                row[i] = (row[i] + ((row[i - step] if i >= step else 0) + above[i]) // 2) & 255
        elif how == 4:
            for i in range(wide):
                a, b, c = (row[i - step], above[i], above[i - step]) if i >= step else (0, above[i], 0)
                p, q, r = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                row[i] = (row[i] + (a if p <= q and p <= r else b if q <= r else c)) & 255
        rows.append(row)
        above = row
    return width, height, step, rows


def pack(width, height, step, rows):
    part = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2 if step == 3 else 6, 0, 0, 0))
            + part(b"IDAT", zlib.compress(b"".join(b"\0" + row for row in rows), 6)) + part(b"IEND", b""))


def boxed(png, at):
    """The picture with a red box around a spot, with a white edge on both sides so that it shows on any colour."""
    width, height, step, rows = unpack(png)
    left, top, right, bottom = (round(share * size / 100) for share, size in zip(at, (width, height) * 2))
    thick = max(2, width // 90)
    edge = max(1, thick // 3)
    for out, colour in ((thick + 2 * edge, b"\xff\xff\xff\xff"), (thick + edge, b"\xe0\x00\x2b\xff"), (edge, b"\xff\xff\xff\xff")):
        # Each is a frame from `out` pixels outside the spot to the spot itself: the later ones are drawn over the earlier.
        x1, x2, y1, y2 = max(0, left - out), min(width, right + out), max(0, top - out), min(height, bottom + out)
        for y in range(y1, y2):
            for a, b in ((x1, left), (right, x2)) if top <= y < bottom else ((x1, x2),):
                if a < b:
                    rows[y][a * step:b * step] = colour[:step] * (b - a)
    return pack(width, height, step, rows)


def mark(file, at):
    """Needs no emulator. The name keeps the screenshot's, so that taking that again removes it."""
    name = Path(file).name
    picture = PROOF / name
    if not re.fullmatch(r"[\w-]+\.png", name) or not picture.is_file():
        fail(f"no screenshot {name} in {PROOF.relative_to(ROOT)}")
    if "-marked-" in name:
        fail("that one is marked already; mark the screenshot itself")
    try:
        spot = [float(n) for n in at.split(",")]
    except ValueError:
        spot = []
    if len(spot) != 4 or not (0 <= spot[0] < spot[2] <= 100 and 0 <= spot[1] < spot[3] <= 100):
        fail("--at takes LEFT,TOP,RIGHT,BOTTOM in % of the picture, such as 5,40,60,48")
    number = 1
    while (made := PROOF / f"{picture.stem}-marked-{number}.png").exists():
        number += 1
    made.write_bytes(boxed(picture.read_bytes(), spot))
    print(made.relative_to(ROOT))


# ---- Commands

def build():
    if not (ROOT / "android/local.properties").exists():
        fail("android/local.properties is missing; run `task setup`")
    out = subprocess.run([ROOT / "android/build.sh", "-q", "-PdemoHealth", ":coach:assembleDebug"], capture_output=True, text=True)
    if out.returncode:
        fail("the app doesn't build:\n" + (out.stdout + out.stderr)[-3000:])


def install(apk=APK):
    # -g: every permission, so Home has no questions on top. -d: an APK built earlier has a lower version.
    adb("install", "-r", "-g", "-d", str(apk))


def pids(s):
    return [s["server"], *(e["pid"] for e in s["emulators"].values())]


def boot(avd, name, run):
    """-read-only: the emulator keeps nothing, and several can run from one device."""
    port = emulator_port()
    process = subprocess.Popen([sdk() / "emulator/emulator", "-avd", avd, "-port", str(port), "-read-only", "-no-window", "-no-audio",
                                "-no-boot-anim", "-no-snapshot"], start_new_session=True,
                               stdout=open(run / f"emulator-{name}.log", "w"), stderr=subprocess.STDOUT)
    wait_for("the emulator's port", lambda: process.poll() is not None or taken(port), 30)
    return {"pid": process.pid, "serial": f"emulator-{port}"}


def taken(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def in_front():
    return shell("dumpsys window | grep mCurrentFocus", check=False).strip().removeprefix("mCurrentFocus=")


def set_up():
    """Makes one emulator ready, in a process of its own: VERIFY_DEVICE says which."""
    s = state()
    wait_for("the emulator", lambda: shell("getprop sys.boot_completed", check=False).strip() == "1", 150)
    wait_for("the emulator's package manager", lambda: "package:" in shell("pm path android", check=False), 60)
    shell("settings put global window_animation_scale 0; settings put global transition_animation_scale 0; "
          "settings put global animator_duration_scale 0; svc power stayon true; wm dismiss-keyguard")
    adb("reverse", f"tcp:{s['port']}", f"tcp:{s['port']}")
    install()
    shell("dumpsys deviceidle whitelist +coach.app >/dev/null")
    adb("shell", "run-as coach.app sh -c 'mkdir -p shared_prefs; cat > shared_prefs/coach.xml'", stdin=(Path(s["run"]) / "coach.xml").read_bytes())
    # Two made-up weeks in Health Connect, for the charts (DemoHealth.kt).
    said = shell("am broadcast --include-stopped-packages --receiver-foreground -n coach.app/.DemoHealth")
    if 'data="done"' not in said:
        fail(f"no health data was made: {said.strip()[-400:]}")
    # Just after booting, the emulator's own apps can still come up on top.
    for _ in range(5):
        open_app(DEVICE)
        time.sleep(2)
        if "coach.app" in in_front():
            break


def on_each(*command):
    """Runs one of these commands on both emulators at once. Whether both passed."""
    running = [subprocess.Popen([sys.executable, __file__, *command], env={**os.environ, "VERIFY_DEVICE": size}) for size in SIZES]
    return not any([r.wait() for r in running])


def start():
    if STATE.exists():
        old = state()
        if any(map(alive, pids(old))):
            fail("already running for this checkout; app.py doctor, or app.py stop first")
        stop()
    tools = sdk()
    avds = subprocess.run([tools / "emulator/emulator", "-list-avds"], capture_output=True, text=True).stdout.split()
    if not avds:
        fail("no emulator is set up; make one in Android Studio's Device Manager")
    PROOF.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="coach-app-verify."))
    port = free_port()
    # Only what it needs: no keys, so it calls no outside service (serve.py).
    env = {"PATH": os.environ["PATH"], "HOME": str(run), "COACH_HOST": "127.0.0.1", "COACH_PORT": str(port), "COACH_DB": str(run / "coach.db")}
    server = subprocess.Popen([sys.executable, HERE / "serve.py"], cwd=ROOT / "server", env=env, start_new_session=True,
                              stdout=open(run / "server.log", "w"), stderr=subprocess.STDOUT)
    now = {"run": str(run), "port": port, "server": server.pid, "emulators": {}, "size": [1080, 2400], "started": time.time()}
    STATE.write_text(json.dumps(now))
    try:
        for size in SIZES:
            now["emulators"][size] = boot(avds[0], size, run)
            STATE.write_text(json.dumps(now))
        building = subprocess.Popen([sys.executable, __file__, "build"])  # While the emulators boot.
        wait_for("the server", lambda: "coach listening" in (run / "server.log").read_text(), 30)
        seeded = subprocess.run([sys.executable, HERE / "seed.py", run, str(port)], cwd=ROOT / "server", env=env, capture_output=True, text=True)
        if seeded.returncode:
            fail("seeding: " + seeded.stderr[-1500:])
        if building.wait():
            fail("the build")
        wait_for("the emulator", lambda: re.search(r"\d+x\d+", shell("wm size", check=False)), 150)
        now["size"] = [int(n) for n in re.search(r"(\d+)x(\d+)", shell("wm size")).groups()]
        STATE.write_text(json.dumps(now))
        if not on_each("set-up"):
            fail("setting up the emulators")
        doctor()
    except BaseException:
        stop()
        raise


def doctor(quiet=False, in_app=True):
    """`in_app`: whether Coach has to be in front."""
    global DEVICE
    s = state()
    problems = []

    def say(good, text):
        if not (good and quiet):
            print(("ok    " if good else "WRONG ") + text)
        if not good:
            problems.append(text)

    say(alive(s["server"]), f"server process {s['server']}")
    owner = subprocess.run(["lsof", "-nP", "-t", f"-iTCP:{s['port']}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout.split()
    say(owner == [str(s["server"])], f"port {s['port']} is this run's server")
    sources = [p for p in (ROOT / "android/coach/src/main").rglob("*") if p.is_file()]
    say(APK.exists() and APK.stat().st_mtime >= max(p.stat().st_mtime for p in sources), "the last build has every source change")
    pages = max(p.stat().st_mtime for p in (ROOT / "server/coach").glob("*.py"))
    say(s["started"] >= pages, "the server runs the latest server/ (stop and start after changing it)")
    driven = DEVICE
    for DEVICE, emulator in s["emulators"].items():
        up = alive(emulator["pid"]) and shell("getprop sys.boot_completed", check=False).strip() == "1"
        say(up, f"{DEVICE} text: {emulator['serial']} is up")
        if not up:
            continue
        say(f"tcp:{s['port']}" in adb("reverse", "--list", check=False), "      it reaches the server")
        version = re.search(r"versionCode=(\d+)", shell("dumpsys package coach.app", check=False))
        say(bool(version), f"      it has the app, version {version[1] if version else 'none'}")
        where = re.search(r'name="server_url">([^<]*)', shell("run-as coach.app cat shared_prefs/coach.xml", check=False))
        say(where is None or where[1] == f"http://localhost:{s['port']}", f"      it is paired with {where[1] if where else 'nothing'}")
        front = in_front()
        if not in_app:
            continue
        say("coach.app" in front, "      Coach is in front" if "coach.app" in front else f"      in front is {front or 'nothing'}, not Coach")
    DEVICE = driven
    if problems:
        sys.exit(1)


def sweep(names):
    unknown = set(names) - set(SCREENS)
    if unknown:
        fail(f"no screen {', '.join(unknown)}; there are {', '.join(SCREENS)}")
    doctor(quiet=True)  # So that the pictures are of this code.
    if not on_each("sweep-one", *names):
        sys.exit(1)


def sweep_one(names):
    """The sweep on one of the emulators."""
    good = True
    for name in names or SCREENS:
        opened_by, expect = SCREENS[name]
        open_app(DEVICE)
        if opened_by:
            tap(opened_by)
            settle()
            if "Simple or Full Home" in labels(nodes()):
                print(f'WRONG {name}: tapping "{opened_by}" stayed on Home')
                good = False
                continue
        # A screen opened from low on Home can start scrolled down.
        good &= capture(name, DEVICE, expect, at_top=opened_by is None)
    if not good:
        sys.exit(1)


def shot(name, expect):
    global DEVICE
    doctor(quiet=True)
    good = True
    driven = DEVICE
    for size in SIZES:
        # At 360 wide it is another emulator, which has to show that screen too.
        if state().get("narrow"):
            DEVICE = size
        shell(f"settings put system font_scale {text_size(size)}")
        time.sleep(1.5)
        settle()
        good &= capture(name, size, expect)
    DEVICE = driven
    shell(f"settings put system font_scale {text_size(DEVICE)}")
    if not good:
        sys.exit(1)


def mode(which):
    import sqlite3
    with sqlite3.connect(Path(state()["run"]) / "coach.db", timeout=20) as db:
        db.execute("UPDATE person SET home = ? WHERE id = (SELECT owner_id FROM circle)", (which,))
    open_app()


def settings(on):
    """Opens two steps of the guided setup, or does them. Reopens the app."""
    shell(f"dumpsys deviceidle whitelist {'+' if on else '-'}coach.app >/dev/null;"
          f" pm {'grant' if on else 'revoke'} coach.app android.permission.POST_NOTIFICATIONS")
    open_app()


def unpair():
    s = state()
    shell("pm clear coach.app")
    install()  # Clearing took its permissions too.
    open_app()
    env = {"PATH": os.environ["PATH"], "COACH_DB": f"{s['run']}/coach.db"}
    print(f"Server: http://localhost:{s['port']}")
    subprocess.run([sys.executable, "-m", "coach", "pair-code"], cwd=ROOT / "server", env=env, check=True)


def stop():
    s = state()
    for e in s["emulators"].values():
        subprocess.run([sdk() / "platform-tools/adb", "-s", e["serial"], "emu", "kill"], capture_output=True)
    for pid in pids(s):
        for sign in (None, signal.SIGTERM, signal.SIGKILL):
            if pid == s["server"] and sign is None:
                continue
            if sign and alive(pid):
                os.kill(pid, sign)
            end = time.time() + 10
            while alive(pid) and time.time() < end:
                try:
                    os.waitpid(pid, os.WNOHANG)
                except ChildProcessError:
                    pass
                time.sleep(0.2)
            if not alive(pid):
                break
    shutil.rmtree(s["run"], ignore_errors=True)
    STATE.unlink(missing_ok=True)
    print(f"Stopped. Screenshots stay in {PROOF}")


def main():
    global DEVICE
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("start", "doctor", "back", "home", "look", "unpair", "stop", "build", "set-up"):
        commands.add_parser(name)
    for name in ("sweep", "sweep-one"):
        commands.add_parser(name).add_argument("screens", nargs="*")
    one = commands.add_parser("shot")
    one.add_argument("name")
    one.add_argument("--expect", default="")
    spot = commands.add_parser("mark")
    spot.add_argument("file")
    spot.add_argument("--at", required=True)
    for name in ("widget", "widget-one"):
        one = commands.add_parser(name)
        one.add_argument("widget", choices=("meal", "medicine"))
        one.add_argument("--small", action="store_true", help="the meal widget at its narrowest")
        one.add_argument("--expect", default="")
    commands.add_parser("tap").add_argument("text")
    field = commands.add_parser("fill")
    field.add_argument("label")
    field.add_argument("value")
    commands.add_parser("dark").add_argument("on", choices=("on", "off"))
    commands.add_parser("narrow").add_argument("on", choices=("on", "off"))
    commands.add_parser("mode").add_argument("which", choices=("simple", "full"))
    commands.add_parser("settings").add_argument("on", choices=("on", "off"))
    for name in ("install", "install-one"):
        commands.add_parser(name).add_argument("apk", nargs="?")
    a = parser.parse_args()
    match a.command:
        case "start": start()
        case "doctor": doctor()
        case "set-up": set_up()
        case "sweep": sweep(a.screens)
        case "sweep-one": sweep_one(a.screens)
        case "shot": shot(a.name, [t.strip() for t in a.expect.split(",") if t.strip()])
        case "widget":
            if a.small and a.widget != "meal":
                fail("only the meal widget has a small layout of its own")
            doctor(quiet=True, in_app=False)
            if not on_each("widget-one", a.widget, *["--small"] * a.small, "--expect", a.expect):
                sys.exit(1)
        case "widget-one":
            if not widget_one(a.widget, a.small, [t.strip() for t in a.expect.split(",") if t.strip()]):
                sys.exit(1)
        case "mark": mark(a.file, a.at)
        case "tap": tap(a.text); settle(); print("\n".join(labels(nodes())))
        case "fill": fill(a.label, a.value)
        case "back": shell("input keyevent KEYCODE_BACK"); settle(); print("\n".join(labels(nodes())))
        case "home": open_app()
        case "look": print("\n".join(labels(nodes())))
        case "dark":
            for size in SIZES:
                DEVICE = size
                shell(f"cmd uimode night {'yes' if a.on == 'on' else 'no'}")
        case "narrow": narrow(a.on == "on")
        case "mode": mode(a.which)
        case "settings": settings(a.on == "on")
        case "unpair": unpair()
        case "build": build()
        case "install":
            if a.apk is None:
                build()
            if not on_each("install-one", a.apk or str(APK)):
                sys.exit(1)
        case "install-one": install(a.apk); open_app(DEVICE)
        case "stop": stop()


if __name__ == "__main__":
    main()
