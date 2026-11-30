"""Game lifecycle, window, screenshot and log helpers."""

from __future__ import annotations

import base64
import hashlib
import os
import re
import time

from . import config, console, win32

_VERSION_RE = re.compile(r"v(\d+\.\d+(?:\.\d+)?)")


def _mod_info():
    path = config.mod_file()
    info = {"game_dir": config.find_game_dir(), "path": path, "installed": False}
    if not path or not os.path.isfile(path):
        return info
    info["installed"] = True
    info["bytes"] = os.path.getsize(path)
    info["mtime"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(path)))
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            head = handle.read(4096)
        match = _VERSION_RE.search(head)
        info["version"] = match.group(1) if match else None
        info["has_item_spawner"] = "cheat-item" in head
    except OSError as exc:
        info["error"] = str(exc)
    return info


def _save_info():
    info = {"dir": config.SAVE_DIR, "exists": os.path.isdir(config.SAVE_DIR)}
    if not info["exists"]:
        return info
    names = os.listdir(config.SAVE_DIR)
    info["files"] = len([n for n in names
                         if os.path.isfile(os.path.join(config.SAVE_DIR, n))
                         and not n.startswith("mcp_")])
    stats = os.path.join(config.SAVE_DIR, "gstats.save")
    if os.path.isfile(stats):
        with open(stats, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()[:16]
        info["gstats"] = {
            "bytes": os.path.getsize(stats),
            "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(stats))),
            "sha256": digest,
        }
    return info


def status():
    window = win32.find_game_window()
    log_path = config.newest_game_log()
    return {
        "game": {
            "running": window is not None,
            "window": window,
            "process": window["process"] if window else None,
        },
        "mod": _mod_info(),
        "save": _save_info(),
        "log": {
            "path": log_path,
            "bytes": os.path.getsize(log_path) if log_path and os.path.isfile(log_path) else 0,
        },
    }


def _wait_for_window(deadline):
    while time.time() < deadline:
        window = win32.find_game_window()
        if window:
            return window
        time.sleep(1)
    return None


CREATE_BREAKAWAY_FROM_JOB = 0x01000000
DETACHED_PROCESS = 0x00000008


def _steam_exe():
    """Locate steam.exe from the registry, then the default install path."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            path = winreg.QueryValueEx(key, "SteamExe")[0]
        path = path.replace("/", os.sep)
        if os.path.isfile(path):
            return path
    except (OSError, ImportError, IndexError):
        pass
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            candidate = os.path.join(base, "Steam", "steam.exe")
            if os.path.isfile(candidate):
                return candidate
    return None


def _spawn_detached(exe, args=None):
    """Start a process that does not die with the caller.

    A plain Popen inherits the caller's job object, so the game is killed the
    moment the invoking shell exits. CREATE_BREAKAWAY_FROM_JOB detaches it; when
    the host job forbids breakaway, WMI is used instead (the parent becomes
    WmiPrvSE, outside any caller job).
    """
    import subprocess
    args = list(args or [])
    try:
        subprocess.Popen([exe] + args, cwd=os.path.dirname(exe),
                         creationflags=CREATE_BREAKAWAY_FROM_JOB | DETACHED_PROCESS)
        return "breakaway"
    except OSError:
        command = '"%s"' % exe
        if args:
            command += " " + " ".join(args)
        script = (
            "Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
            "-Arguments @{ CommandLine = '%s' } | Out-String" % command)
        subprocess.run(["powershell", "-NoProfile", "-Command", script],
                       capture_output=True, timeout=30)
        return "wmi"


def _confirm_window(window, settle=2.5):
    """A dying instance can flash a window; keep it only if the pid survives."""
    time.sleep(settle)
    again = win32.find_game_window()
    if again and again.get("pid") == window.get("pid"):
        return again
    return None


def _steam_running():
    import subprocess
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq steam.exe"],
                             capture_output=True, timeout=15).stdout
        return b"steam.exe" in out.lower()
    except (OSError, subprocess.SubprocessError):
        return False


def launch(wait_seconds=120):
    window = win32.find_game_window()
    if window:
        return {"ok": True, "already_running": True, "window": window, "waited": 0}

    started = time.time()
    deadline = started + max(0, wait_seconds)
    methods = []
    # Only `steam.exe -applaunch <id>` keeps the game alive: a bare prog.exe
    # exits by itself (Steam sees a stray second instance) and the steam:// URL
    # handler can stall for a minute on a cold client. Both the client and the
    # game are spawned detached so they outlive the calling shell.
    steam = _steam_exe()
    if steam:
        if not _steam_running():
            methods.append("steam-boot/" + _spawn_detached(steam))
            time.sleep(min(20, max(0, deadline - time.time() - 30)))
        for attempt in range(2):
            if time.time() >= deadline:
                break
            methods.append("applaunch%d/%s" % (
                attempt + 1, _spawn_detached(steam, ["-applaunch", config.STEAM_GAME_ID])))
            window = _wait_for_window(min(deadline, time.time() + 40))
            window = window and _confirm_window(window)
            if window:
                return {"ok": True, "already_running": False, "window": window,
                        "waited": round(time.time() - started, 1),
                        "method": methods[-1]}
    return {"ok": False, "already_running": False, "window": None,
            "waited": round(time.time() - started, 1), "methods": methods,
            "error": "game window did not appear within %ss (steam -applaunch)"
                     % wait_seconds}


def close(wait_seconds=20, force=False):
    window = win32.find_game_window()
    if not window:
        return {"ok": True, "was_running": False, "closed": True, "forced": False}
    hwnd, pid = window["hwnd"], window["pid"]
    win32.post_close(hwnd)
    deadline = time.time() + max(0, wait_seconds)
    while time.time() < deadline:
        if win32.find_game_window() is None:
            break
        time.sleep(0.5)
    closed = win32.find_game_window() is None
    hung = False if closed else win32.is_hung(hwnd)
    forced = False
    if not closed and force:
        forced = win32.terminate_pid(pid)
        time.sleep(1)
        closed = win32.find_game_window() is None
    return {
        "ok": closed,
        "was_running": True,
        "closed": closed,
        "hung": hung,
        "forced": forced,
        "error": None if closed else (
            "window still present after WM_CLOSE" +
            ("; the game is not responding (retry with force=true)" if hung else "")),
    }


def screenshot(name=None):
    window = console.require_window()
    name = name or ("shot-" + time.strftime("%Y%m%d-%H%M%S") + ".png")
    if not name.lower().endswith(".png"):
        name += ".png"
    path = os.path.join(config.ensure_artifacts(), name)
    width, height, used_printwindow = win32.capture_client_png(window["hwnd"], path)
    with open(path, "rb") as handle:
        encoded = base64.b64encode(handle.read()).decode("ascii")
    return {
        "ok": True,
        "path": path,
        "width": width,
        "height": height,
        "printwindow": used_printwindow,
        "png_base64": encoded,
    }


def log_tail(lines=60, errors_only=False):
    path = config.newest_game_log()
    if not path or not os.path.isfile(path):
        return {"ok": False, "error": "game log not found", "path": path}
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        content = handle.read()
    rows = [row for row in content.replace("\r", "").split("\n")]
    if errors_only:
        rows = console.find_errors("\n".join(rows))[-max(1, int(lines)):]
    else:
        rows = rows[-max(1, int(lines)):]
    return {"ok": True, "path": path, "lines": rows}


def hotkey(number, repeat=1, interval_ms=250):
    """Send one or more Ctrl+<digit> hotkeys; accepts a key or a list of keys."""
    if isinstance(number, (list, tuple)):
        keys = [int(item) for item in number]
    else:
        keys = [int(number)]
    for key in keys:
        if not 0 <= key <= 9:
            raise ValueError("hotkey number must be 0-9")
    window = console.require_window()
    for index in range(max(1, int(repeat))):
        for key in keys:
            win32.post_hotkey(window["hwnd"], key)
            if len(keys) > 1:
                time.sleep(0.12)
        if index + 1 < max(1, int(repeat)):
            time.sleep(max(0, interval_ms) / 1000)
    return {"ok": True,
            "hotkey": "ctrl+%d" % keys[0],
            "hotkeys": ["ctrl+%d" % key for key in keys],
            "count": len(keys),
            "repeat": max(1, int(repeat)),
            "window": window}


def console_run(commands, close_console=True, wait_ms=0, capture=False):
    if isinstance(commands, str):
        commands = [commands]
    result = console.exec_commands(commands, close=close_console, wait_ms=wait_ms,
                                   capture=capture)
    result.pop("window", None)
    shot = result.get("screenshot")
    if shot and os.path.isfile(shot):
        with open(shot, "rb") as handle:
            result["png_base64"] = base64.b64encode(handle.read()).decode("ascii")
    return result


KEY_ALIASES = {
    "z": win32.VK_Z,
    "x": win32.VK_X,
    "enter": win32.VK_RETURN,
    "return": win32.VK_RETURN,
    "space": win32.VK_SPACE,
    "esc": win32.VK_ESCAPE,
    "escape": win32.VK_ESCAPE,
    "up": win32.VK_UP,
    "down": win32.VK_DOWN,
    "left": win32.VK_LEFT,
    "right": win32.VK_RIGHT,
}


def key(name, repeat=1, hold_ms=90, interval_ms=180):
    """Post a game key press (z/x/enter/space/esc/arrows)."""
    alias = str(name).lower()
    if alias not in KEY_ALIASES:
        raise ValueError("unsupported key: %s (use %s)"
                         % (name, ", ".join(sorted(KEY_ALIASES))))
    window = console.require_window()
    for index in range(max(1, int(repeat))):
        win32.tap_key(window["hwnd"], KEY_ALIASES[alias], hold_ms)
        if index + 1 < repeat:
            time.sleep(max(0, interval_ms) / 1000)
    return {"ok": True, "key": alias, "repeat": max(1, int(repeat)),
            "window": window}


def hover(x, y, hold_ms=250):
    """Post a client-relative mouse move so the game highlights a button."""
    window = console.require_window()
    win32.post_mouse_move(window["hwnd"], int(x), int(y))
    time.sleep(max(0, hold_ms) / 1000)
    return {"ok": True, "x": int(x), "y": int(y), "window": window,
            "note": "只投递 WM_MOUSEMOVE；不移动真实光标、不点击。"}


def click(x, y, raise_window=True):
    """Real left click at a client point (the build ignores posted clicks)."""
    window = console.require_window()
    if not raise_window:
        return {"ok": False, "error": "raise_window=false is not supported: "
                                      "real clicks need the game in front"}
    result = win32.click_client_real(window["hwnd"], int(x), int(y))
    result["window"] = window
    result["note"] = ("真实鼠标点击，会先把游戏窗口置前；命中前会校验该坐标没有被"
                      "其他窗口遮挡，遮挡时拒绝点击。")
    return result

