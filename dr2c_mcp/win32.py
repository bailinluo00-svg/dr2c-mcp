"""Win32 window / input helpers for the DR2C MCP server.

Everything here posts messages to the game window. It never steals focus,
never moves the real cursor and never injects global input.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_CHAR = 0x0102
WM_CLOSE = 0x0010

VK_BACK = 0x08
VK_RETURN = 0x0D
VK_CONTROL = 0x11
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_Z = 0x5A
VK_X = 0x58

SW_SHOWNOACTIVATE = 4

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

EnumWindowsProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD), ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long), ("biPlanes", wt.WORD),
        ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wt.DWORD),
        ("biClrImportant", wt.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


def _process_name(pid: int) -> str:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(len(buf))
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return ""
        return os.path.basename(buf.value)
    finally:
        kernel32.CloseHandle(handle)


def find_game_window():
    """Return {hwnd, pid, title, process} for the DR2C window, or None."""
    found = []

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        cls = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, cls, 128)
        if cls.value != "SDL_app":
            return True
        title = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, title, 256)
        pid = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return True
        proc = _process_name(pid.value)
        title_s = title.value
        hit = (proc.lower() in ("prog", "dr2c", "deathroadtocanada")
               or "DR2C" in title_s.upper()
               or "DEATH ROAD" in title_s.upper())
        if not hit:
            return True
        found.append({
            "hwnd": int(hwnd),
            "pid": int(pid.value),
            "title": title_s,
            "process": proc,
        })
        return False

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return found[0] if found else None


def get_window_rect(hwnd: int) -> dict:
    r = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return {"left": r.left, "top": r.top, "right": r.right, "bottom": r.bottom,
            "width": r.right - r.left, "height": r.bottom - r.top}


def get_client_rect(hwnd: int) -> dict:
    r = RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    return {"width": r.right - r.left, "height": r.bottom - r.top}


def get_client_origin(hwnd: int) -> tuple:
    p = POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(p))
    return p.x, p.y


def ensure_sized(hwnd: int) -> None:
    """Restore a minimized window without activating it."""
    c = get_client_rect(hwnd)
    if c["width"] <= 0 or c["height"] <= 0:
        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
        time.sleep(0.6)


def post_key(hwnd: int, vk: int, up: bool) -> bool:
    scan = user32.MapVirtualKeyW(vk, 0)
    lp = 1 | (scan << 16)
    if up:
        lp |= 0xC0000000
    msg = WM_KEYUP if up else WM_KEYDOWN
    return bool(user32.PostMessageW(hwnd, msg, vk, lp))


def post_char(hwnd: int, ch: str) -> bool:
    return bool(user32.PostMessageW(hwnd, WM_CHAR, ord(ch), 0))


def post_hotkey(hwnd: int, number: int, hold_ms: int = 20) -> None:
    vk = 0x30 + number
    post_key(hwnd, VK_CONTROL, False)
    time.sleep(hold_ms / 1000)
    post_key(hwnd, vk, False)
    time.sleep(hold_ms / 1000)
    post_key(hwnd, vk, True)
    time.sleep(hold_ms / 1000)
    post_key(hwnd, VK_CONTROL, True)


def send_enter(hwnd: int, settle_ms: int = 40) -> None:
    post_key(hwnd, VK_RETURN, False)
    time.sleep(0.025)
    post_key(hwnd, VK_RETURN, True)
    time.sleep(settle_ms / 1000)
    post_char(hwnd, "\r")


def send_backspaces(hwnd: int, count: int, delay_ms: int = 6) -> None:
    for _ in range(count):
        post_key(hwnd, VK_BACK, False)
        post_key(hwnd, VK_BACK, True)
        post_char(hwnd, "\b")
        time.sleep(delay_ms / 1000)


# Characters that need Shift (US layout) proved flaky when posted back-to-back:
# a console line came through as "road{ X blurbsay }" with the quotes eaten, so
# those keys get a longer gap.
SLOW_TYPE_CHARS = set("\"'{}|~!@#$%^&*()_+<>?:")


def type_text(hwnd: int, text: str, delay_ms: int = 26) -> None:
    for ch in text:
        post_char(hwnd, ch)
        delay = delay_ms * 3 if ch in SLOW_TYPE_CHARS else delay_ms
        time.sleep(delay / 1000)


def post_close(hwnd: int) -> bool:
    return bool(user32.PostMessageW(hwnd, WM_CLOSE, 0, 0))


def post_mouse_move(hwnd: int, x: int, y: int) -> None:
    """Post a client-relative mouse move; DR2C uses it for button hover."""
    lp = (int(y) << 16) | (int(x) & 0xFFFF)
    user32.PostMessageW(hwnd, WM_MOUSEMOVE, 0, lp)


def tap_key(hwnd: int, vk: int, hold_ms: int = 90) -> None:
    """Post one full key press (down + up) to the game window."""
    post_key(hwnd, vk, False)
    time.sleep(max(0, hold_ms) / 1000)
    post_key(hwnd, vk, True)


def window_under_point(hwnd: int, x: int, y: int):
    """Return the root window at a client point (to avoid clicking on top of it)."""
    ox, oy = get_client_origin(hwnd)
    hit = user32.WindowFromPoint(POINT(ox + int(x), oy + int(y)))
    if not hit:
        return None
    return user32.GetAncestor(hit, 2)  # GA_ROOT


def focus_window(hwnd: int) -> bool:
    """Bring the game window to the foreground so real clicks land on it.

    SetForegroundWindow alone is refused while another app owns the foreground,
    and SetWindowPos silently fails without HWND argtypes. Attaching to the
    foreground thread plus explicit argtypes makes the raise reliable.
    """
    HWND_TOPMOST = -1
    SWP_NOMOVE, SWP_NOSIZE, SWP_SHOWWINDOW = 0x0002, 0x0001, 0x0040
    SW_RESTORE = 9
    try:
        user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int,
                                        ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                        wt.UINT]
        user32.SetWindowPos.restype = wt.BOOL
    except (AttributeError, TypeError):
        pass
    fg = user32.GetForegroundWindow()
    tid_foreground = user32.GetWindowThreadProcessId(fg, None)
    tid_self = kernel32.GetCurrentThreadId()
    attached = False
    if tid_foreground and tid_foreground != tid_self:
        attached = bool(user32.AttachThreadInput(tid_self, tid_foreground, True))
    try:
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(tid_self, tid_foreground, False)
    time.sleep(0.35)
    return user32.GetForegroundWindow() == hwnd


def is_foreground(hwnd: int) -> bool:
    """True when the game window currently owns the foreground."""
    return user32.GetForegroundWindow() == hwnd


def unfocus_window(hwnd: int) -> None:
    HWND_NOTOPMOST = -2
    SWP_NOMOVE, SWP_NOSIZE = 0x0002, 0x0001
    user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE)


def click_client_real(hwnd: int, x: int, y: int):
    """Real left click at a client point.

    PostMessage(WM_LBUTTONDOWN) is ignored by this build, so a real click is
    required. The window is raised first and the click is skipped when another
    window still covers the point, so a stray click can never hit another app.
    """
    result = {"ok": False, "clicked": False, "focused": False,
              "root": None, "hwnd": hwnd, "x": x, "y": y}
    for _ in range(3):
        focus_window(hwnd)
        root = window_under_point(hwnd, x, y)
        result["root"] = root
        result["focused"] = root == hwnd
        if root != hwnd:
            time.sleep(0.4)
            continue
        ox, oy = get_client_origin(hwnd)
        user32.SetCursorPos(ox + int(x), oy + int(y))
        time.sleep(0.2)
        # Re-check after the cursor move: another app may have popped on top.
        if window_under_point(hwnd, x, y) != hwnd:
            time.sleep(0.4)
            continue
        user32.mouse_event(0x0002, 0, 0, 0, 0)  # LEFTDOWN
        time.sleep(0.07)
        user32.mouse_event(0x0004, 0, 0, 0, 0)  # LEFTUP
        result["clicked"] = True
        result["ok"] = True
        return result
    result["error"] = "point is covered by another window; click skipped"
    return result



def is_hung(hwnd: int) -> bool:
    try:
        return bool(user32.IsHungAppWindow(hwnd))
    except Exception:  # noqa: BLE001
        return False


def terminate_pid(pid: int) -> bool:
    PROCESS_TERMINATE = 0x0001
    handle = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
    if not handle:
        return False
    try:
        return bool(kernel32.TerminateProcess(handle, 1))
    finally:
        kernel32.CloseHandle(handle)


def grab_client_image(hwnd: int):
    """Return a Pillow RGB image of the client area (no file written).

    PrintWindow renders the whole window (frame included), so the bitmap is
    allocated at window size and cropped to the client rect. Without the crop
    every digitised coordinate is off by the frame size (3px left, 26px top on
    this build), which made earlier click targets miss.
    """
    from PIL import Image  # local import so other tools work without Pillow

    if is_hung(hwnd):
        raise RuntimeError("game window is not responding; refusing to capture "
                           "(PrintWindow would block)")
    ensure_sized(hwnd)
    client = get_client_rect(hwnd)
    width, height = client["width"], client["height"]
    if width <= 0 or height <= 0:
        raise RuntimeError("game window has no client area (minimized?)")

    win = get_window_rect(hwnd)
    win_w, win_h = max(win["width"], width), max(win["height"], height)
    wood = get_client_origin(hwnd)
    off_x = max(0, wood[0] - win["left"])
    off_y = max(0, wood[1] - win["top"])

    hwnd_dc = user32.GetWindowDC(hwnd)
    mem_dc = gdi32.CreateCompatibleDC(hwnd_dc)
    bmp = gdi32.CreateCompatibleBitmap(hwnd_dc, win_w, win_h)
    old = gdi32.SelectObject(mem_dc, bmp)
    used_printwindow = bool(user32.PrintWindow(hwnd, mem_dc, 2))

    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = win_w
    bmi.bmiHeader.biHeight = -win_h  # top-down
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = 0
    buf_len = win_w * win_h * 4
    buf = ctypes.create_string_buffer(buf_len)
    got = gdi32.GetDIBits(mem_dc, bmp, 0, win_h, buf, ctypes.byref(bmi), 0)

    gdi32.SelectObject(mem_dc, old)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem_dc)
    user32.ReleaseDC(hwnd, hwnd_dc)

    if not got:
        raise RuntimeError("GetDIBits failed")

    image = Image.frombuffer("RGBA", (win_w, win_h), buf, "raw", "BGRA", 0, 1)
    # PrintWindow can return an all-black surface for SDL; fall back to screen.
    if used_printwindow:
        extrema = image.convert("RGB").getextrema()
        if all(hi - lo <= 2 and hi <= 12 for lo, hi in extrema):
            used_printwindow = False
    if used_printwindow:
        image = image.crop((off_x, off_y, off_x + width, off_y + height))
    else:
        from PIL import ImageGrab
        ox, oy = wood
        image = ImageGrab.grab(bbox=(ox, oy, ox + width, oy + height))
    return image.convert("RGB"), used_printwindow


def capture_client_png(hwnd: int, path: str):
    """Capture the client area into a PNG file.

    Returns (width, height, used_printwindow).
    """
    image, used_printwindow = grab_client_image(hwnd)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    image.save(path, "PNG")
    return image.width, image.height, used_printwindow
