"""Path and environment configuration for the DR2C MCP server.

All values can be overridden with environment variables so the same server can
be reused by another checkout or another machine:
  DR2C_WORKSPACE  workspace root (default: two levels above this file)
  DR2C_GAME_DIR   game install directory
  DR2C_SAVE_DIR   save directory
  DR2C_ARTIFACTS  directory for screenshots and probe files
"""

from __future__ import annotations

import ctypes
import os

MCP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKSPACE = os.environ.get("DR2C_WORKSPACE") or os.path.dirname(MCP_DIR)
ARTIFACTS = os.environ.get("DR2C_ARTIFACTS") or os.path.join(MCP_DIR, ".artifacts")
SAVE_DIR = os.environ.get("DR2C_SAVE_DIR") or os.path.join(
    os.environ.get("APPDATA", ""), ".madgarden", "DR2C")

STEAM_GAME_ID = "252610"


def _steam_common_dirs():
    """Common Steam library folders, without assuming a drive letter."""
    seen = set()
    for var in ("PROGRAMFILES(X86)", "PROGRAMFILES", "PROGRAMW6432"):
        root = os.environ.get(var)
        if not root or root in seen:
            continue
        seen.add(root)
        yield os.path.join(root, "Steam", "steamapps", "common")
    try:
        mask = ctypes.windll.kernel32.GetLogicalDrives()
    except (AttributeError, OSError):
        return
    for index in range(26):
        if mask & (1 << index):
            yield os.path.join("%s:\\" % chr(ord("A") + index),
                               "SteamLibrary", "steamapps", "common")


_GAME_CANDIDATES = tuple(
    os.path.join(base, "DeathRoadToCanada") for base in _steam_common_dirs())


def _registry_steam_paths():
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam")
        try:
            value, _ = winreg.QueryValueEx(key, "SteamPath")
        finally:
            key.Close()
        yield os.path.join(value, "steamapps", "common", "DeathRoadToCanada")
    except OSError:
        return


def find_game_dir():
    override = os.environ.get("DR2C_GAME_DIR")
    if override:
        return override if os.path.isfile(os.path.join(override, "deathforth", "boot.df")) else None
    for candidate in list(_GAME_CANDIDATES) + list(_registry_steam_paths()):
        if os.path.isfile(os.path.join(candidate, "deathforth", "boot.df")):
            return candidate
    return None


def game_exe(game_dir=None):
    game_dir = game_dir or find_game_dir()
    if not game_dir:
        return None
    for name in ("prog.exe", "DR2C.exe", "DeathRoadToCanada.exe"):
        path = os.path.join(game_dir, name)
        if os.path.isfile(path):
            return path
    return None


def mod_file(game_dir=None):
    game_dir = game_dir or find_game_dir()
    return os.path.join(game_dir, "deathforth", "hack", "hack.df") if game_dir else None


def newest_game_log():
    if not os.path.isdir(SAVE_DIR):
        return None
    best, best_time = None, -1.0
    for name in os.listdir(SAVE_DIR):
        if not (name.startswith("dr2c_log_") and name.endswith(".txt")):
            continue
        path = os.path.join(SAVE_DIR, name)
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        if mtime > best_time:
            best, best_time = path, mtime
    return best


def ensure_artifacts():
    os.makedirs(ARTIFACTS, exist_ok=True)
    return ARTIFACTS


def probe_file(name="probe.txt"):
    return os.path.join(ensure_artifacts(), name)
