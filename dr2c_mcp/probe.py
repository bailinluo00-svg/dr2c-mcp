"""Structured state reading through the game console.

`print` output only goes to the on-screen console, so this module uses a small
probe module (probe/probe.df) that the game evaluates with `$sread` +
`evaluate`. Each probe word writes `key=value` lines into a file in the save
folder; the server reads that file back and deletes it.

Probe files only live in the save folder for the duration of a call; the game
install directory is never touched. Definitions are re-evaluated after a game
restart (tracked by PID + module hash), so the console input stays short.
"""

from __future__ import annotations

import hashlib
import json
import os

from . import config, console

MODULE_NAME = "mcp_probe.df"
LOCAL_MODULE = os.path.join(config.MCP_DIR, "probe", "probe.df")
LOAD_COMMAND = '"%s" $sread drop evaluate' % MODULE_NAME
STATE_FILE = "probe_state.json"

FILE_CORE = "mcp_core.txt"
FILE_CHAR = "mcp_char.txt"
FILE_WEAP = "mcp_weap.txt"

GROUPS = {
    "core": ("mcp-state-core", FILE_CORE),
    "char": ("mcp-state-char", FILE_CHAR),
    "weap": ("mcp-state-weap", FILE_WEAP),
    "phase": ("mcp-state-phase", "mcp_phase.txt"),
    "all": ("mcp-state-all", "mcp_all.txt"),
}


def _save_path(name):
    return os.path.join(config.SAVE_DIR, name)


def _module_digest():
    with open(LOCAL_MODULE, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def _install_module():
    """Copy the probe module next to the save data so $sread can reach it."""
    if not os.path.isfile(LOCAL_MODULE):
        raise RuntimeError("probe module missing: %s" % LOCAL_MODULE)
    target = _save_path(MODULE_NAME)
    with open(LOCAL_MODULE, "r", encoding="utf-8") as handle:
        content = handle.read()
    if os.path.isfile(target):
        try:
            with open(target, "r", encoding="utf-8") as handle:
                if handle.read() == content:
                    return target
        except OSError:
            pass
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
    return target


def _state_path():
    return os.path.join(config.ensure_artifacts(), STATE_FILE)


def _is_loaded(pid, digest):
    try:
        with open(_state_path(), "r", encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, ValueError):
        return False
    return state.get("pid") == pid and state.get("module") == digest


def _mark_loaded(pid, digest):
    try:
        with open(_state_path(), "w", encoding="utf-8") as handle:
            json.dump({"pid": pid, "module": digest}, handle)
    except OSError:
        pass


def _cleanup():
    for _word, filename in GROUPS.values():
        try:
            os.remove(_save_path(filename))
        except OSError:
            pass


def _coerce(value):
    text = value.strip()
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def _read_probe(filename):
    path = _save_path(filename)
    if not os.path.isfile(path):
        return None
    data = {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                data[key.strip()] = _coerce(value)
    except OSError:
        return None
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return data


def _run(commands, names):
    execution = console.exec_commands(commands, close=True)
    data = {}
    missing = []
    for name in names:
        value = _read_probe(GROUPS[name][1])
        if value is None:
            missing.append(name)
        else:
            data[name] = value
    return execution, data, missing


def _clean_errors(errors, ok):
    """Hide the expected 'mcp-state-* not found' from the very first attempt.

    On a fresh game the probe module is evaluated in the same console line; if
    that line drops a character the word is missing once, the retry loads it and
    the read succeeds. Reporting that transient error is just noise.
    """
    if not ok:
        return errors
    return [e for e in errors if "mcp-state" not in e and "mcp_probe" not in e]


def read_state(include="all"):
    """Read car/team/player state plus phase signals in one console pass."""
    include = (include or "all").lower()
    if include in ("char", "player"):
        names = ["char"]
    elif include in ("weapons", "weapon"):
        names = ["weap"]
    else:
        names = ["core", "char", "weap"]
    names = ["phase"] + names

    window = console.require_window()
    pid = window["pid"]
    digest = _module_digest()
    _cleanup()
    _install_module()

    def attempt(load_first, wanted):
        commands = ([LOAD_COMMAND] if load_first else []) + [GROUPS[n][0] for n in wanted]
        return _run(commands, wanted)

    need_load = not _is_loaded(pid, digest)
    execution, data, missing = attempt(need_load, names)

    # Retry once with the module freshly evaluated: this covers a dropped
    # character on the load line and a game that was restarted mid-session.
    if missing:
        retry, retry_data, missing = attempt(True, missing)
        data.update(retry_data)
        execution["errors"].extend(retry["errors"])

    if need_load and not missing:
        _mark_loaded(pid, digest)

    result = {
        "ok": not missing,
        "missing": missing,
        "errors": _clean_errors(execution["errors"], not missing),
        "loaded_probe_module": need_load and not missing,
        "active": False,
    }
    if "phase" in data:
        result["phase_signals"] = data["phase"]

    core = data.get("core")
    if core:
        result["core"] = core
        team = core.get("team")
        result["active"] = bool(isinstance(team, (int, float)) and team > 0)
        result["car"] = {
            "chassis": core.get("chassis"),
            "chassis_max": core.get("chassis_max"),
            "engine": core.get("engine"),
            "engine_max": core.get("engine_max"),
        }

    char = data.get("char")
    if char and ("name" in char or "hp" in char):
        result["player"] = {
            "name": char.get("name"),
            "health": char.get("hp"),
            "health_max": char.get("hp_max"),
            "morale": char.get("morale"),
            "fatigue": char.get("fatigue"),
        }

    weap = data.get("weap")
    if weap and "a" in weap:
        result["weapons"] = {"a": weap.get("a"), "b": weap.get("b"), "c": weap.get("c")}

    return result


FILE_OBJECTS = "mcp_obj.txt"
FILE_EVENT = "mcp_event.txt"


def read_phase():
    """Read the numeric phase signals (no screenshot, no classification)."""
    window = console.require_window()
    pid = window["pid"]
    digest = _module_digest()
    _install_module()
    try:
        os.remove(_save_path(GROUPS["phase"][1]))
    except OSError:
        pass
    need_load = not _is_loaded(pid, digest)

    def attempt(load_first):
        commands = ([LOAD_COMMAND] if load_first else []) + [GROUPS["phase"][0]]
        return _run(commands, ["phase"])

    execution, data, missing = attempt(need_load)
    if missing:
        retry, retry_data, missing = attempt(True)
        data.update(retry_data)
        execution["errors"].extend(retry["errors"])
    if not missing:
        _mark_loaded(pid, digest)

    result = {
        "ok": not missing,
        "missing": missing,
        "errors": _clean_errors(execution["errors"], not missing),
        "console_closed": execution.get("console_closed"),
    }
    result.update(data.get("phase") or {})
    return result


def read_all():
    """Read phase + car + player + weapons in one console round trip.

    Batch counterpart of read_state(): one probe word writes every value into
    a single file, so the fixed console cost is paid once instead of per group.
    """
    window = console.require_window()
    pid = window["pid"]
    digest = _module_digest()
    _install_module()
    path = _save_path(GROUPS["all"][1])
    try:
        os.remove(path)
    except OSError:
        pass
    need_load = not _is_loaded(pid, digest)
    execution = console.exec_commands(
        ([LOAD_COMMAND] if need_load else []) + [GROUPS["all"][0]])
    data = _read_probe(GROUPS["all"][1])
    if data is None:
        retry = console.exec_commands([LOAD_COMMAND, GROUPS["all"][0]])
        execution["errors"].extend(retry["errors"])
        data = _read_probe(GROUPS["all"][1])
    if data is not None:
        _mark_loaded(pid, digest)
    data = data or {}
    active = bool(data.get("active"))
    phase_keys = ("team", "alive", "location", "road", "mission", "game_state",
                  "period", "cyoa_active", "days")
    return {
        "ok": bool(data),
        "active": active,
        "phase_signals": {k: data[k] for k in phase_keys if k in data},
        "car": {
            "chassis": data.get("chassis"),
            "chassis_max": data.get("chassis_max"),
            "engine": data.get("engine"),
            "engine_max": data.get("engine_max"),
        } if "chassis" in data else None,
        "player": {
            "name": data.get("name"),
            "health": data.get("hp"),
            "health_max": data.get("hp_max"),
            "morale": data.get("morale"),
            "fatigue": data.get("fatigue"),
        } if "name" in data else None,
        "weapons": {
            "a": data.get("weap_a"),
            "b": data.get("weap_b"),
            "c": data.get("weap_c"),
        } if "weap_a" in data else None,
        "timings": execution.get("timings"),
        "errors": _clean_errors(execution["errors"], bool(data)),
    }


EXTRA_GROUPS = {
    "objects": ("mcp-state-objects", FILE_OBJECTS),
    "event": ("mcp-state-event", FILE_EVENT),
}


def _read_text(filename):
    path = _save_path(filename)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return None
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _read_extra(group, with_phase=False):
    """Run one extra probe word (optionally plus the phase word); returns
    (text, errors, phase_data)."""
    word, filename = EXTRA_GROUPS[group]
    phase_word, phase_file = GROUPS["phase"]
    window = console.require_window()
    pid = window["pid"]
    digest = _module_digest()
    path = _save_path(filename)
    phase_path = _save_path(phase_file)
    for target in (path, phase_path):
        try:
            os.remove(target)
        except OSError:
            pass
    _install_module()

    words = ([phase_word] if with_phase else []) + [word]
    need_load = not _is_loaded(pid, digest)
    execution = console.exec_commands(([LOAD_COMMAND] if need_load else []) + words)
    text = _read_text(filename)
    phase_data = _read_probe(phase_file) if with_phase else None
    errors = list(execution["errors"])
    if text is None:
        retry = console.exec_commands([LOAD_COMMAND] + words)
        errors.extend(retry["errors"])
        text = _read_text(filename)
        if with_phase:
            phase_data = _read_probe(phase_file)
    if text is not None:
        _mark_loaded(pid, digest)
    return text, _clean_errors(errors, text is not None), phase_data


def read_objects(limit=1000):
    """Return every active thing's id, itemtype and world position."""
    text, errors, phase_data = _read_extra("objects", with_phase=True)
    objects = []
    if text:
        for row in text.split(";"):
            row = row.strip()
            if not row:
                continue
            parts = row.split(",")
            if len(parts) != 4:
                continue
            objects.append({
                "id": _coerce(parts[0]),
                "itemtype": _coerce(parts[1]),
                "x": _coerce(parts[2]),
                "y": _coerce(parts[3]),
            })
    limit = max(1, int(limit))
    return {
        "ok": text is not None,
        "count": len(objects),
        "truncated": len(objects) > limit,
        "objects": objects[:limit],
        "phase_signals": phase_data,
        "errors": errors,
    }


def read_event():
    """Return the readable event state (no event-name getter exists)."""
    text, errors, phase_data = _read_extra("event", with_phase=True)
    data = {}
    if text:
        for line in text.splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                data[key.strip()] = _coerce(value)
    return {
        "ok": text is not None,
        "phase_signals": phase_data,
        "game_state": data.get("game_state"),
        "mission": data.get("mission"),
        "cyoa_active": data.get("cyoa_active"),
        "main_event_period": data.get("main_event_period"),
        "chosen": {
            "num": data.get("chosen_num"),
            "picked": data.get("picked"),
            "text": data.get("chosen_text"),
        },
        "note": "卡片标题/正文在脚本层不可读（cyoa-title!/cyoa-text! 只有 setter，"
                "且为编译期绑定，运行时包装无效）；用 include_screenshot=true 看图，"
                "或由开发线在 hack.df 增加包装词。",
        "errors": errors,
    }
