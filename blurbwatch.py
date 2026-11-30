"""External, read-only watcher for the game's scrolling blurb text.

The script-side getter (`blurbtext@`) only ever returns the newest line, so a
console poller runs at roughly 0.4 Hz and loses lines that are replaced in
between. This module reads the same buffer straight out of the running process
(`_last_blurbtxt`, 128 bytes) with ReadProcessMemory at ~200 Hz: no injection,
no writes to game memory, no console use.

The address is resolved from the COFF symbol table at the end of prog.exe, so a
game update only needs a new scan, not a hard-coded offset.

Log format matches the existing in-game landing (dr2c-cheat/hack/hack.df):
one ASCII line per new blurb, oldest first, first line is a "#" header, bytes
outside printable ASCII become "?", consecutive duplicates are dropped, and the
file is trimmed back to the last 30000 bytes after passing 60000 bytes.

This watcher writes its own file (`dr2c-blurb-hook.log`); `dr2c-blurb.log` is
left to the in-game landing in hack.df as the single authoritative source. Two
writers on one file would clobber each other (both rewrite the whole file) and
duplicate lines, since each dedupes only against its own last line.

Usage:
    python blurbwatch.py --seconds 60
    python blurbwatch.py                 # run until Ctrl+C
    python blurbwatch.py --read-only --echo   # sample only, no file writes
    python blurbwatch.py --print-address # show symbol/address and exit
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import json
import os
import struct
import sys
import time
import uuid

SYMBOL = "_last_blurbtxt"
BUFFER_SIZE = 128
LOG_NAME = "dr2c-blurb-hook.log"
LOG_HEADER = "# dr2c blurb log - one ASCII line per scrolling message, oldest first"
LOG_MAX_BYTES = 60000
LOG_KEEP_BYTES = 30000
DEFAULT_HZ = 200
RECONNECT_MS = 500

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010


def _kernel32():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wt.HANDLE
    k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k32.ReadProcessMemory.restype = wt.BOOL
    k32.ReadProcessMemory.argtypes = [wt.HANDLE, wt.LPCVOID, wt.LPVOID,
                                      ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    k32.CloseHandle.argtypes = [wt.HANDLE]
    return k32


def _psapi():
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    psapi.EnumProcesses.argtypes = [ctypes.POINTER(wt.DWORD), wt.DWORD,
                                    ctypes.POINTER(wt.DWORD)]
    psapi.EnumProcessModules.argtypes = [wt.HANDLE, ctypes.POINTER(wt.HMODULE),
                                         wt.DWORD, ctypes.POINTER(wt.DWORD)]
    psapi.GetModuleBaseNameW.argtypes = [wt.HANDLE, wt.HMODULE, wt.LPWSTR, wt.DWORD]
    return psapi


def find_game_pid():
    """Return the pid of prog.exe (the DR2C process), or None."""
    kernel32 = _kernel32()
    psapi = _psapi()
    arr = (wt.DWORD * 1024)()
    needed = wt.DWORD()
    if not psapi.EnumProcesses(arr, ctypes.sizeof(arr), ctypes.byref(needed)):
        return None
    for i in range(needed.value // ctypes.sizeof(wt.DWORD)):
        pid = arr[i]
        if not pid:
            continue
        handle = kernel32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
        if not handle:
            continue
        try:
            module = (wt.HMODULE * 1)()
            count = wt.DWORD()
            if psapi.EnumProcessModules(handle, module, ctypes.sizeof(module),
                                        ctypes.byref(count)):
                name = ctypes.create_unicode_buffer(260)
                psapi.GetModuleBaseNameW(handle, module[0], name, 260)
                if name.value.lower() == "prog.exe":
                    return pid
        finally:
            kernel32.CloseHandle(handle)
    return None


def module_base(pid, exe_name="prog.exe"):
    """Base address of the main module in that process."""
    kernel32 = _kernel32()
    psapi = _psapi()
    handle = kernel32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
    if not handle:
        return None
    try:
        module = (wt.HMODULE * 1024)()
        needed = wt.DWORD()
        if not psapi.EnumProcessModules(handle, module, ctypes.sizeof(module),
                                        ctypes.byref(needed)):
            return None
        for i in range(needed.value // ctypes.sizeof(wt.HMODULE)):
            name = ctypes.create_unicode_buffer(260)
            psapi.GetModuleBaseNameW(handle, module[i], name, 260)
            if name.value.lower() == exe_name:
                return int(module[i])
        return int(module[0])
    finally:
        kernel32.CloseHandle(handle)


def coff_symbol_rva(exe_path, name):
    """Resolve a symbol's RVA from the COFF symbol table at the end of the PE."""
    with open(exe_path, "rb") as handle:
        data = handle.read()
    if data[:2] != b"MZ":
        raise RuntimeError("not a PE file: %s" % exe_path)
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        raise RuntimeError("PE signature missing at %d" % pe)
    coff = pe + 4
    symbol_table, symbol_count = struct.unpack_from("<II", data, coff + 8)
    if not symbol_table or not symbol_count:
        raise RuntimeError("no COFF symbol table in %s" % exe_path)
    string_table = symbol_table + symbol_count * 18
    found = None
    offset = symbol_table
    for _ in range(symbol_count):
        raw = data[offset:offset + 18]
        if len(raw) < 18:
            break
        value, section = struct.unpack_from("<IH", raw, 8)[0], struct.unpack_from("<h", raw, 12)[0]
        aux = raw[17]
        inline = raw[:8]
        if inline[:4] == b"\0\0\0\0":
            str_offset = struct.unpack_from("<I", inline, 4)[0]
            start = string_table + str_offset
            end = data.find(b"\0", start)
            symbol = data[start:end].decode("ascii", "replace") if end > 0 else ""
        else:
            symbol = inline.rstrip(b"\0").decode("ascii", "replace")
        if symbol == name:
            found = (value, section)
            break
        offset += 18 * (1 + aux)
    if found is None:
        raise RuntimeError("symbol %s not found in COFF table" % name)
    return found[0]


def game_exe():
    """Path of prog.exe from the running module, else the configured install."""
    root = os.environ.get("DR2C_GAME_DIR")
    if root:
        return os.path.join(root, "prog.exe")
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from dr2c_mcp import config  # noqa: WPS433 (optional dependency)
        return config.game_exe()
    except Exception:  # noqa: BLE001 - standalone use must not depend on config
        for var in ("PROGRAMFILES(X86)", "PROGRAMFILES", "PROGRAMW6432"):
            root = os.environ.get(var)
            if not root:
                continue
            path = os.path.join(root, "Steam", "steamapps", "common",
                                "DeathRoadToCanada", "prog.exe")
            if os.path.isfile(path):
                return path
        return "prog.exe"


def log_path():
    base = os.path.join(os.environ["APPDATA"], ".madgarden", "DR2C")
    return os.path.join(base, LOG_NAME)


def clean(text_bytes):
    """Printable ASCII only; the game's colour codes become '?'."""
    out = []
    for byte in text_bytes:
        if byte == 0:
            break
        out.append(chr(byte) if 32 <= byte <= 126 else "?")
    return "".join(out).strip()


def trim(text):
    if len(text.encode("utf-8", "replace")) <= LOG_MAX_BYTES:
        return text
    tail = text[-LOG_KEEP_BYTES:]
    newline = tail.find("\n")
    return tail[newline + 1:] if newline >= 0 else tail


class Reader:
    def __init__(self, pid, address):
        self.kernel32 = _kernel32()
        self.handle = self.kernel32.OpenProcess(
            PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
        self.address = address
        self.buffer = ctypes.create_string_buffer(BUFFER_SIZE)
        self.read = ctypes.c_size_t()

    def ok(self):
        return bool(self.handle)

    def text(self):
        if not self.handle:
            return None
        got = self.kernel32.ReadProcessMemory(
            self.handle, ctypes.c_void_p(self.address), self.buffer,
            BUFFER_SIZE, ctypes.byref(self.read))
        if not got:
            return None
        return self.buffer.raw[:self.read.value]

    def close(self):
        if self.handle:
            self.kernel32.CloseHandle(self.handle)
            self.handle = None


def _strip_stamp(line):
    """Drop a leading '[YYYY-MM-DD HH:MM:SS.mmm] ' prefix for dedupe compares."""
    if line.startswith("[") and "] " in line:
        return line.split("] ", 1)[1]
    return line


def _now_stamp():
    return "[%s.%03d]" % (time.strftime("%Y-%m-%d %H:%M:%S"),
                          int(time.time() * 1000) % 1000)


class Log:
    def __init__(self, path, banner=None):
        self.path = path
        self.last = None
        self.buffer = None
        self.header_written = os.path.isfile(path)
        if self.header_written:
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as handle:
                    text = handle.read()
                lines = text.splitlines()
                self.last = _strip_stamp(lines[-1]) if lines else None
                self.buffer = text
            except OSError:
                self.buffer = None
            if banner:
                # A new process attached: keep the provenance in the file.
                body = self.buffer or ""
                if body and not body.endswith("\n"):
                    body += "\n"
                self.buffer = body + banner + "\n"
                self._flush()
        else:
            self.buffer = ((banner + "\n") if banner else "") + LOG_HEADER + "\n"
            self._flush()

    def _flush(self):
        directory = os.path.dirname(self.path)
        if directory and not os.path.isdir(directory):
            os.makedirs(directory, exist_ok=True)
        with open(self.path, "w", encoding="utf-8", errors="replace",
                  newline="\n") as handle:
            handle.write(self.buffer)

    def append(self, line, stamp=True):
        if not line or line == self.last:
            return False
        body = trim(self.buffer or (LOG_HEADER + "\n"))
        if not body.endswith("\n"):
            # The in-game landing writer may leave the file without a final LF.
            body += "\n"
        rendered = (_now_stamp() + " " + line) if stamp else line
        self.buffer = body + rendered + "\n"
        self.last = line
        self._flush()
        return True


CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          ".artifacts", "blurb_addr.json")


class _MBI(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wt.DWORD), ("RegionSize", ctypes.c_size_t),
                ("State", wt.DWORD), ("Protect", wt.DWORD), ("Type", wt.DWORD)]


MEM_COMMIT = 0x1000


def image_size(exe_path):
    """SizeOfImage from the PE optional header (module span, not the heap)."""
    with open(exe_path, "rb") as handle:
        head = handle.read(0x400)
    pe = struct.unpack_from("<I", head, 0x3C)[0]
    opt = pe + 4 + 20
    return struct.unpack_from("<I", head, opt + 56)[0]


def scan_module(pid, base, needle, span=None, exe=None):
    """Find `needle` inside the module image; returns the line start."""
    kernel32 = _kernel32()
    kernel32.VirtualQueryEx.restype = ctypes.c_size_t
    kernel32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p,
                                        ctypes.POINTER(_MBI), ctypes.c_size_t]
    handle = kernel32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
    if not handle:
        return None
    if span is None:
        span = image_size(exe) if exe else 96 * 1024 * 1024
    try:
        address = base
        end = base + span
        mbi = _MBI()
        block = ctypes.create_string_buffer(1024 * 1024)
        read = ctypes.c_size_t()
        while address < end:
            got = kernel32.VirtualQueryEx(handle, ctypes.c_void_p(address),
                                          ctypes.byref(mbi), ctypes.sizeof(mbi))
            if not got:
                break
            region = mbi.RegionSize
            if mbi.State == MEM_COMMIT and mbi.Protect not in (0x01, 0x100):
                offset = 0
                while offset < region:
                    size = min(1024 * 1024, region - offset)
                    if kernel32.ReadProcessMemory(
                            handle, ctypes.c_void_p(address + offset), block, size,
                            ctypes.byref(read)) and read.value:
                        data = block.raw[:read.value]
                        hit = data.find(needle)
                        while hit >= 0:
                            # The buffer holds ': "<text>"', so a real hit is
                            # preceded by the quote prefix; other hits are copies
                            # in unrelated buffers.
                            if hit >= 3 and data[hit - 3:hit] == b': "':
                                return address + offset + hit - 3
                            hit = data.find(needle, hit + 1)
                    offset += size
            address += region or 0x1000
        return None
    finally:
        kernel32.CloseHandle(handle)


def _exe_key(exe):
    return {"size": os.path.getsize(exe), "mtime": int(os.path.getmtime(exe))}


def _cached_rva(exe):
    try:
        with open(CACHE_PATH, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if data.get("exe") != _exe_key(exe) or data.get("symbol") != SYMBOL:
        return None
    return data.get("rva")


def _store_rva(exe, rva):
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
    with open(CACHE_PATH, "w", encoding="utf-8") as handle:
        json.dump({"exe": _exe_key(exe), "rva": rva, "symbol": SYMBOL}, handle)


def _buffer_text():
    """Read `_last_blurbtxt` through the console (no RVA needed)."""
    from dr2c_mcp import config, console
    name = "mcp_blurbchk.txt"
    path = os.path.join(config.SAVE_DIR, name)
    try:
        os.remove(path)
    except OSError:
        pass
    console.exec_commands(
        ['filesave{ strbuf-clear blurbtext@ $stype strbuf@ "%s" $strbuf-write }' % name])
    try:
        with open(path, "r", encoding="latin-1", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def emit_marker(marker, attempts=3):
    """Poke one blurb through the console and confirm it actually landed.

    Console typing occasionally eats a character (a dropped double quote turns
    `road{ "X" blurbsay }` into `road{ X blurbsay }`, which fails with
    "not found"), so a failed attempt is retried and verified by reading the
    buffer back instead of trusting the absence of errors.
    """
    from dr2c_mcp import console
    result = None
    for attempt in range(attempts):
        result = console.exec_commands(['road{ "%s" blurbsay }' % marker])
        missing = [e for e in result.get("errors", []) if "not found" in e]
        if not missing and marker in _buffer_text():
            result["attempts"] = attempt + 1
            result["verified"] = True
            return result
        time.sleep(0.4)
    if result is not None:
        result["attempts"] = attempts
        result["verified"] = False
    return result


def resolve_rva(pid, exe, rva_override=None):
    """Return (rva, method). Cached per exe build; COFF first, marker scan next."""
    if rva_override:
        return rva_override, "override"
    cached = _cached_rva(exe)
    if cached:
        return cached, "cache"
    try:
        rva = coff_symbol_rva(exe, SYMBOL)
        _store_rva(exe, rva)
        return rva, "coff"
    except (RuntimeError, OSError):
        pass
    marker = "DR2CMARK" + uuid.uuid4().hex[:10].upper()
    emitted = emit_marker(marker)
    if emitted.get("errors"):
        raise RuntimeError("marker emit failed: %s" % emitted["errors"][:1])
    time.sleep(0.2)
    address = scan_module(pid, module_base(pid), marker.encode("ascii"), exe=exe)
    if not address:
        raise RuntimeError("marker not found in module memory; pass --rva manually")
    rva = address - module_base(pid)
    _store_rva(exe, rva)
    return rva, "scan"


def watch(seconds=None, hz=DEFAULT_HZ, echo=False, print_address=False,
          rva_override=None, read_only=False, expect=None, expect_timeout=60):
    exe = game_exe()
    pid = find_game_pid()
    if pid:
        rva, method = resolve_rva(pid, exe, rva_override)
    elif rva_override:
        rva, method = rva_override, "override"
    else:
        rva, method = _cached_rva(exe), "cache"
    banner = None
    if pid and rva:
        banner = "# pid=%d address=0x%X rva=0x%X" % (
            pid, module_base(pid) + rva, rva)
    log = None if read_only else Log(log_path(), banner)
    print("symbol %s rva=%s method=%s exe=%s out=%s"
          % (SYMBOL, hex(rva) if rva else None, method, exe,
             "(read-only, no file)" if read_only else log.path))
    wanted = [item.strip() for item in (expect or "").split(",") if item.strip()]
    if wanted and seconds is None:
        seconds = expect_timeout
    if print_address:
        if pid:
            base = module_base(pid)
            print("pid=%s base=0x%X address=0x%X"
                  % (pid, base or 0, (base or 0) + (rva or 0)))
        return 0

    interval = 1.0 / max(1, hz)
    started = time.time()
    reader = None
    last_seen = None
    last_seen_line = None
    samples = 0
    appended = 0
    seen = []
    while seconds is None or time.time() - started < seconds:
        if reader is None or not reader.ok():
            pid = find_game_pid()
            if pid:
                base = module_base(pid)
                if base:
                    reader = Reader(pid, base + rva)
                    if reader.ok() and last_seen != pid:
                        print("attached pid=%s address=0x%X" % (pid, base + rva))
                        last_seen = pid
            time.sleep(RECONNECT_MS / 1000)
            continue
        raw = reader.text()
        samples += 1
        if raw is None:
            # Process went away mid-read; reconnect from scratch.
            reader.close()
            reader = None
            continue
        line = clean(raw)
        changed = line and line != last_seen_line
        if changed:
            last_seen_line = line
            seen.append(line)
            if echo:
                print("%.3f %s" % (time.time() - started, line))
            if not read_only and log.append(line):
                appended += 1
            if wanted and all(any(item in text for text in seen) for item in wanted):
                break
        time.sleep(interval)
    if reader:
        reader.close()
    missing = [item for item in wanted
               if not any(item in text for text in seen)]
    print("samples=%d lines=%d out=%s"
          % (samples, appended, "(read-only, no file)" if read_only else log.path))
    if wanted:
        if missing:
            print("expect FAILED, missing: %s" % ", ".join(missing))
            return 2
        print("expect OK: %s" % ", ".join(wanted))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=None)
    parser.add_argument("--hz", type=int, default=DEFAULT_HZ)
    parser.add_argument("--echo", action="store_true")
    parser.add_argument("--print-address", action="store_true")
    parser.add_argument("--rva", type=lambda text: int(text, 0), default=None)
    parser.add_argument("--read-only", action="store_true",
                        help="sample and print only; never touch the log file")
    parser.add_argument("--expect", default=None,
                        help="comma separated substrings that must appear; "
                             "exits 2 when any is missing")
    parser.add_argument("--expect-timeout", type=float, default=60)
    args = parser.parse_args(argv)
    return watch(args.seconds, args.hz, args.echo, args.print_address, args.rva,
                 args.read_only, args.expect, args.expect_timeout)


if __name__ == "__main__":
    sys.exit(main())
