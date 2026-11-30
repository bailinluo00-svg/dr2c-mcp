"""Driving the in-game console through PostMessage.

Sequence (verified against dropped characters on this game build):

  [Ctrl+9 if closed] -> wait -> clear input -> wait -> type -> Enter -> wait

Two separate lines are used for "command" and "console-close": if a command
raises an interpreter error the rest of that line is dropped, so a second line
is the only reliable way to always close the console.
"""

from __future__ import annotations

import os
import re
import time

from . import config, win32

CONSOLE_OPEN_TIMEOUT_MS = 1200
CONSOLE_OPEN_POLL_MS = 30
CONSOLE_BS_COUNT = 24
CONSOLE_BS_MS = 6
CONSOLE_CLEAR_MS = 180
CONSOLE_TYPE_MS = 20
CONSOLE_EXEC_MS = 240
CONSOLE_SETTLE_MS = 150
CONSOLE_CLOSE_TIMEOUT_MS = 600

_ERROR_LINE = re.compile(r'at\s+"[^"]*"\s+in\s+\S+\s+on line', re.IGNORECASE)


class ConsoleError(RuntimeError):
    pass


def _log_offset():
    path = config.newest_game_log()
    if not path:
        return None, 0
    try:
        return path, os.path.getsize(path)
    except OSError:
        return path, 0


def _read_delta(path, offset):
    if not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, "rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            if offset > size:
                offset = 0
            handle.seek(offset)
            return handle.read().decode("utf-8", "replace")
    except OSError:
        return ""


def find_errors(text):
    """Collect interpreter errors from a slice of the game log.

    The log uses two shapes:
        <0xF3>ERROR: not found at " word " in INTERPRET ...
           at " word " in .stat@ on line 1, stack: [ ... ]
    """
    errors = []
    if not text:
        return errors
    for raw in text.replace("\r", "").split("\n"):
        line = raw.strip()
        idx = line.upper().find("ERROR")
        if 0 <= idx <= 6:
            errors.append(line[idx:].strip()[:220])
            continue
        if _ERROR_LINE.search(line):
            errors.append(line[:220])
    return errors


def require_window():
    window = win32.find_game_window()
    if not window:
        raise ConsoleError("game window not found (is DR2C running?)")
    return window


def console_is_open(hwnd=None):
    """Detect the console overlay from the thin bright border it draws.

    Calibrated on 1280x720 client images (frame cropped): the console paints
    near-white lines at client rows 34-37 and 678-681 spanning almost the full
    width. Returns None when the client area is too small or cannot be captured.
    """
    if hwnd is None:
        hwnd = require_window()["hwnd"]
    try:
        image, _used = win32.grab_client_image(hwnd)
    except RuntimeError:
        return None
    width, height = image.size
    if height < 400:
        return None
    top_y, bottom_y = 35, height - 41
    need = int(width * 0.70)
    pixels = image.load()

    def longest_run(y):
        best = current = 0
        for x in range(width):
            r, g, b = pixels[x, y]
            if r > 110 and g > 110 and b > 110:
                current += 1
                if current > best:
                    best = current
            else:
                current = 0
        return best

    run_top = max(longest_run(top_y + delta) for delta in (-2, -1, 0, 1, 2))
    run_bottom = max(longest_run(bottom_y + delta) for delta in (-2, -1, 0, 1, 2))
    return {"open": run_top >= need and run_bottom >= need,
            "run_top": run_top, "run_bottom": run_bottom}



def _wait_console(hwnd, want_open, timeout_ms):
    """Poll the console border until it matches `want_open`; returns elapsed ms.

    Replaces the old fixed open/close sleeps: the overlay appears in ~50ms on
    this build, so waiting for the actual border saves the rest of the budget.
    """
    started = time.perf_counter()
    while (time.perf_counter() - started) * 1000 < timeout_ms:
        state = console_is_open(hwnd)
        if state is not None and bool(state["open"]) == want_open:
            break
        time.sleep(CONSOLE_OPEN_POLL_MS / 1000)
    return (time.perf_counter() - started) * 1000


def open_console(hwnd, timings=None):
    """Open the console (if needed) and clear the input line."""
    state = console_is_open(hwnd)
    already_open = bool(state and state["open"])
    if not already_open:
        win32.post_hotkey(hwnd, 9)
        waited = _wait_console(hwnd, True, CONSOLE_OPEN_TIMEOUT_MS)
        if timings is not None:
            timings["open_wait"] = waited
        backspaces = 4
    else:
        # Avoid Ctrl+9 here: while the console is open it would type a "9".
        backspaces = CONSOLE_BS_COUNT
        if timings is not None:
            timings["open_wait"] = 0
    started = time.perf_counter()
    win32.send_backspaces(hwnd, backspaces, CONSOLE_BS_MS)
    time.sleep(CONSOLE_CLEAR_MS / 1000)
    if timings is not None:
        timings["clear"] = (time.perf_counter() - started) * 1000
    return already_open


def run_line(hwnd, command, timings=None):
    # Two leading spaces absorb the first characters while the console is still
    # draining the backspaces; the interpreter ignores them.
    started = time.perf_counter()
    win32.type_text(hwnd, "  " + command, CONSOLE_TYPE_MS)
    win32.send_enter(hwnd)
    if timings is not None:
        timings["type_enter"] = (time.perf_counter() - started) * 1000
    time.sleep(CONSOLE_EXEC_MS / 1000)


def close_console(hwnd, timings=None):
    for attempt in range(2):
        if attempt:
            # A dropped Enter can leave a fragment on the input line.
            win32.send_backspaces(hwnd, CONSOLE_BS_COUNT, CONSOLE_BS_MS)
            time.sleep(0.15)
        started = time.perf_counter()
        win32.type_text(hwnd, "console-close", CONSOLE_TYPE_MS)
        win32.send_enter(hwnd)
        waited = _wait_console(hwnd, False, CONSOLE_CLOSE_TIMEOUT_MS)
        if timings is not None:
            timings["close"] = (time.perf_counter() - started) * 1000
        if waited < CONSOLE_CLOSE_TIMEOUT_MS:
            return True
    return False


def exec_commands(commands, close=True, wait_ms=0, capture=False):
    """Run one or more console lines; return execution details.

    Each entry in `commands` becomes its own console line, so one failing
    command does not swallow the next one. With capture=True a PNG of the
    console is taken before closing, so `print` output can be read visually.
    """
    window = require_window()
    hwnd = window["hwnd"]
    log_path, offset = _log_offset()
    timings = {}
    started = time.perf_counter()

    open_console(hwnd, timings)
    for command in commands:
        if command is None or command == "":
            continue
        run_line(hwnd, command, timings)
    if wait_ms:
        time.sleep(wait_ms / 1000)
    screenshot = None
    if capture:
        name = "console-" + time.strftime("%Y%m%d-%H%M%S") + ".png"
        screenshot = os.path.join(config.ensure_artifacts(), name)
        win32.capture_client_png(hwnd, screenshot)
    closed = close_console(hwnd, timings) if close else False
    timings["total"] = (time.perf_counter() - started) * 1000

    delta = _read_delta(log_path, offset)
    errors = find_errors(delta)
    return {
        "ok": not errors,
        "window": window,
        "commands": [c for c in commands if c],
        "error": errors[0] if errors else None,
        "errors": errors,
        "log_delta": delta.strip(),
        "console_closed": closed,
        "screenshot": screenshot,
        "timings": {k: round(v, 1) for k, v in timings.items()},
    }
