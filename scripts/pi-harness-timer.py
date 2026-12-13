"""PI Harness System - optional 30-second intermission for OPM.

OFF BY DEFAULT. The window appears only when the config file next to this
script contains "enabled": true. Anything else (missing file, false, garbage)
means the script exits immediately and nothing is shown.

While the window is up the mouse keeps working: the two repository links in
the footer are clickable and open in the default browser. Escape, Alt+F4 and
closing the window are ignored, the countdown closes it by itself.

Files:
  pi-harness-timer.py     this script
  pi-harness-timer.json   config, created on first run with enabled=false

Run:
  python pi-harness-timer.py            # obeys the config
  python pi-harness-timer.py --status   # print what the config says, exit
"""

import json
import os
import sys
import time
import tkinter as tk
import webbrowser
import winsound

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "pi-harness-timer.json")

DEFAULT_CONFIG = {
    "enabled": False,
    "seconds": 30,
    "links": [
        {
            "text": "opencode manager",
            "url": "https://github.com/kotiruss/opencode-manager",
        },
        {
            "text": "pi project manager",
            "url": "https://github.com/kotiruss/pi-project-manager",
        },
    ],
}

BG = "#07090c"
FG = "#00e5a0"
ALERT = "#ff3860"
MUTED = "#5a6472"
LINK = "#4da3ff"


def say(message):
    try:
        print(message, flush=True)
    except Exception:
        pass


def load_config():
    """Returns (config, created). Never raises: a broken file means disabled."""
    if not os.path.isfile(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as handle:
                json.dump(DEFAULT_CONFIG, handle, ensure_ascii=False, indent=2)
            return dict(DEFAULT_CONFIG), True
        except OSError as exc:
            say(f"config was not created: {exc!r}")
            return dict(DEFAULT_CONFIG), False

    try:
        with open(CONFIG_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        say(f"config is unreadable ({exc!r}) - treated as disabled")
        return dict(DEFAULT_CONFIG), False

    if not isinstance(data, dict):
        say("config is not an object - treated as disabled")
        return dict(DEFAULT_CONFIG), False

    config = dict(DEFAULT_CONFIG)
    config.update(data)
    return config, False


def show_status(config):
    say(f"config : {CONFIG_PATH}")
    enabled_text = "true" if config.get("enabled") is True else "false"
    say(f"enabled: {enabled_text}")
    say(f"seconds: {config.get('seconds')}")
    for link in config.get("links") or []:
        if isinstance(link, dict) and link.get("url"):
            say(f"link   : {link.get('text')} -> {link.get('url')}")


def run(seconds, links):
    root = tk.Tk()
    root.title("PI Harness System")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=BG)

    screen_w = root.winfo_screenwidth()
    screen_h = root.winfo_screenheight()
    root.geometry(f"{screen_w}x{screen_h}+0+0")
    root.protocol("WM_DELETE_WINDOW", lambda: None)

    canvas = tk.Canvas(
        root, width=screen_w, height=screen_h, bg=BG, highlightthickness=0
    )
    canvas.pack(fill="both", expand=True)

    big_font = ("Segoe UI", max(34, screen_h // 12), "bold")
    mid_font = ("Segoe UI", max(16, screen_h // 34))
    small_font = ("Consolas", max(11, screen_h // 60))
    link_font = ("Consolas", max(12, screen_h // 44), "underline")
    counter_font = ("Consolas", max(60, screen_h // 5), "bold")

    canvas.create_text(
        screen_w // 2, int(screen_h * 0.28),
        text="PI PROJECT MANAGER ЛУЧШЕ",
        fill=FG, font=big_font, justify="center",
    )
    canvas.create_text(
        screen_w // 2, int(screen_h * 0.40),
        text="OPM временно недоступен. Это не сбой — это философия.",
        fill="#c8d2dc", font=mid_font, justify="center",
    )
    counter = canvas.create_text(
        screen_w // 2, int(screen_h * 0.56),
        text=str(seconds),
        fill="#ffffff", font=counter_font, justify="center",
    )
    canvas.create_text(
        screen_w // 2, int(screen_h * 0.70),
        text=(
            "ядро из четырёх инструментов · задача в среднем на 10% дешевле · "
            "sandbox на уровне ОС"
        ),
        fill=MUTED, font=small_font, justify="center",
    )

    # --- clickable repository links -------------------------------------
    label_ids = []
    for index, link in enumerate(links):
        text = str(link.get("text") or link.get("url"))
        url = str(link["url"])
        y = int(screen_h * (0.78 + index * 0.045))
        item = canvas.create_text(
            screen_w // 2, y,
            text="→ " + text,
            fill=LINK, font=link_font, justify="center",
        )
        label_ids.append(item)
        canvas.tag_bind(
            item, "<Button-1>", lambda event, target=url: webbrowser.open(target)
        )
        canvas.tag_bind(item, "<Enter>", lambda event: canvas.configure(cursor="hand2"))
        canvas.tag_bind(item, "<Leave>", lambda event: canvas.configure(cursor=""))

    canvas.create_text(
        screen_w // 2, int(screen_h * 0.90),
        text=(
            "Ссылки открываются мышкой. Escape и Alt+F4 не работают: окно "
            f"закроется само через {seconds} секунд."
        ),
        fill=MUTED, font=small_font, justify="center",
    )

    bar_left = int(screen_w * 0.2)
    bar_right = int(screen_w * 0.8)
    bar_y = int(screen_h * 0.95)
    canvas.create_rectangle(
        bar_left, bar_y, bar_right, bar_y + 10, fill="#141a20", width=0
    )
    bar = canvas.create_rectangle(
        bar_left, bar_y, bar_left, bar_y + 10, fill=FG, width=0
    )

    for sequence in ("<Escape>", "<Alt-F4>", "<F4>", "<Control-w>"):
        root.bind(sequence, lambda event: "break")

    started = time.time()
    last_second = seconds
    blink = 0

    def tick():
        nonlocal last_second, blink

        elapsed = time.time() - started
        left = seconds - int(elapsed)
        if left <= 0:
            root.destroy()
            return

        if left != last_second:
            last_second = left
            canvas.itemconfigure(counter, text=str(left))
            try:
                winsound.Beep(1100, 70)
            except RuntimeError:
                pass

        blink = (blink + 1) % 2
        canvas.itemconfigure(counter, fill="#ffffff" if blink else ALERT)

        progress = max(0.0, min(1.0, elapsed / seconds))
        canvas.coords(bar, bar_left, bar_y,
                      bar_left + int((bar_right - bar_left) * progress), bar_y + 10)

        root.after(120, tick)

    try:
        winsound.Beep(1600, 180)
    except RuntimeError:
        pass

    root.after(120, tick)
    root.mainloop()


def main(argv):
    config, created = load_config()

    if "--status" in argv:
        show_status(config)
        return 0

    if created:
        say(f"config created with enabled=false: {CONFIG_PATH}")

    if config.get("enabled") is not True:
        say(
            'disabled: set "enabled": true in '
            f"{CONFIG_PATH} to show the timer"
        )
        return 0

    seconds = DEFAULT_CONFIG["seconds"]
    try:
        seconds = max(1, min(600, int(config.get("seconds", seconds))))
    except (TypeError, ValueError):
        pass

    links = [
        link for link in (config.get("links") or [])
        if isinstance(link, dict) and link.get("url")
    ]
    run(seconds, links)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
