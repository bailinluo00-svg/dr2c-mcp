"""Game phase detection.

Every read tool goes through :func:`snapshot`; a read only exposes numbers when
the game is really in play. The phase comes from two independent sources:

* numeric signals read through the console probe (`team-count`, `mission?`,
  `game.location`, `card_title`, ...);
* a visual check on the captured client image (the wide blue choice buttons of
  a CYOA card, and the green tab of the road team screen).

The visual check exists because the scripting layer has no "is a card open"
getter: `cyoa-active?` reports 0 even while a card fills the screen. The card
title is captured by redefining `cyoa-title!` inside the probe module.
"""

from __future__ import annotations

import os
import time

from . import config, console, probe, win32

PHASE_LABELS = {
    "not_running": "游戏未运行",
    "menu": "主菜单",
    "card": "事件卡",
    "prep": "整备页",
    "road": "道路",
    "camp": "营地",
    "mission": "任务",
    "mission_paused": "任务中·暂停",
    "game_over": "全员阵亡",
    "unknown": "未知",
}

# mission_paused is in_game: the map is loaded and the values below are a valid
# frozen snapshot of the same mission, not a different screen.
IN_GAME_PHASES = ("road", "camp", "mission", "mission_paused")


def _button_boxes(image):
    """Find the wide blue CYOA choice buttons in the lower part of the image."""
    width, height = image.size
    pixels = image.load()
    boxes = []
    run = None
    for y in range(int(height * 0.40), int(height * 0.98)):
        best_len, best_start = 0, None
        cur_len, cur_start = 0, None
        for x in range(width):
            r, g, b = pixels[x, y]
            if b > 110 and b > r + 40 and g > r + 20:
                if cur_len == 0:
                    cur_start = x
                cur_len += 1
                if cur_len > best_len:
                    best_len, best_start = cur_len, cur_start
            else:
                cur_len = 0
        if best_len >= int(width * 0.25):
            if run is None:
                run = {"x": best_start, "y": y, "w": best_len, "h": 1}
            else:
                run["h"] = y - run["y"] + 1
                run["w"] = max(run["w"], best_len)
        elif run is not None:
            boxes.append(run)
            run = None
    if run is not None:
        boxes.append(run)
    return boxes


def _green_tab(image):
    """The road team screen paints a large green tab in the top strip.

    Counting green pixels in the top 20% separates the tab (measured 4848 px on
    Equip/Team) from mission, card and menu screens (measured 0 px).
    """
    width, height = image.size
    pixels = image.load()
    count = 0
    for y in range(0, int(height * 0.20)):
        for x in range(width):
            r, g, b = pixels[x, y]
            if g > 85 and g > r + 20 and g > b + 18:
                count += 1
                if count >= 2000:
                    return True
    return False


def right_choice_center(image):
    """Return the click point of the right-most choice button of a card.

    Two side-by-side choices (e.g. the QUIT? card's NO / QUIT AND DELETE SAVE)
    are not separated by _button_boxes (it keeps one run per row), so this walks
    rows and keeps the row with the most wide blue runs.
    """
    width, height = image.size
    pixels = image.load()
    best = None
    for y in range(int(height * 0.40), int(height * 0.98), 3):
        runs = []
        cur, start = 0, None
        for x in range(width):
            r, g, b = pixels[x, y]
            if b > 110 and b > r + 40 and g > r + 20:
                if cur == 0:
                    start = x
                cur += 1
            else:
                if cur >= int(width * 0.12):
                    runs.append((start, x - 1))
                cur = 0
        if cur >= int(width * 0.12):
            runs.append((start, width - 1))
        if best is None or len(runs) > len(best[1]):
            best = (y, runs)
    if not best or len(best[1]) < 2:
        return None
    y, runs = best
    left, right = max(runs, key=lambda r: r[1])
    return {"x": (left + right) // 2, "y": min(height - 1, y + 10),
            "choices": len(runs)}


def visual_info(hwnd):
    # The console closes with a short fade; capturing too early sees a dimmed
    # frame and misses the card buttons.
    time.sleep(0.5)
    try:
        image, _used = win32.grab_client_image(hwnd)
    except RuntimeError as exc:
        return {"error": str(exc)}
    boxes = _button_boxes(image)
    return {
        "size": list(image.size),
        "card_buttons": len(boxes),
        "first_button": boxes[0] if boxes else None,
        "team_tabs": _green_tab(image),
    }


def classify(signals, visual=None):
    visual = visual or {}
    team = signals.get("team")
    if team is None:
        return "unknown"
    if team == 0:
        return "menu"
    if signals.get("alive") == 0:
        # Every character has health <= 0: the death/continue card is up.
        return "game_over"
    # Team/Swap Meet/Status tab strip: inside a mission it is the ESC pause
    # menu (ESC again resumes the fight); on the road it is the pre-departure
    # preparation screen whose top-right play button starts the next step.
    if visual.get("team_tabs"):
        return "mission_paused" if signals.get("mission") else "prep"
    if signals.get("mission"):
        # A campsite is a mission location too (location=1); the scripting
        # layer has no getter for the region name, so camp cannot be separated
        # from a regular mission by fields alone.
        return "mission"
    if (visual.get("card_buttons") or 0) > 0:
        return "card"
    return "road"


def _next_action(phase, visual):
    if phase == "not_running":
        return {"tool": "dr2c_launch", "mode": "auto", "why": "游戏未运行"}
    if phase == "menu":
        return {"tool": "dr2c_flow", "target": "load",
                "mode": "semi",
                "why": "主菜单需要选档：Continue Game（继续）或 New Game（新建）后选槽位",
                "keys": "鼠标/悬停选槽位 + Z"}
    if phase == "card":
        return {"tool": "dr2c_advance", "mode": "auto",
                "why": "事件卡：Z 逐张推进；有选项时先悬停按钮再 Z"}
    if phase == "prep":
        return {"tool": "dr2c_click", "mode": "semi",
                "why": "出发前整备页（mission?=0）：真实鼠标点右上角播放键才开始行程",
                "at_ratio": [0.935, 0.083]}
    if phase == "mission_paused":
        return {"tool": "dr2c_resume", "mode": "auto",
                "why": "任务中按 ESC 弹出的暂停页：再按一次 ESC 回到战斗"}
    if phase == "road":
        return {"tool": "dr2c_wait_phase", "mode": "auto",
                "why": "道路行车中，等待事件卡/任务"}
    if phase == "mission":
        return {"tool": "dr2c_read_objects", "mode": "auto",
                "why": "已在任务内，可读地图物体与角色数值"}
    if phase == "game_over":
        return {"tool": "dr2c_flow", "target": "load", "mode": "semi",
                "why": "全员阵亡：需要回主菜单读档（Continue Game）或新开一局"}
    if phase == "camp":
        return {"tool": "dr2c_read_state", "mode": "auto", "why": "营地内可读队伍数值"}
    return {"tool": "dr2c_screenshot", "mode": "semi", "why": "阶段未知，先截图确认"}


PAUSED_NOTE = ("暂停态（任务中·暂停）：地图、角色血量/士气/疲劳、载具、武器槽与物体坐标"
               "都是暂停瞬间的快照，可信；但时间、事件周期与僵尸行动不会推进，"
               "需要“实时”数据时先用 dr2c_resume 按 ESC 回到战斗。")


def _paused_note(phase_name):
    return PAUSED_NOTE if phase_name == "mission_paused" else None


def snapshot(with_visual=True, with_screenshot=False):
    window = win32.find_game_window()
    if not window:
        return {
            "phase": "not_running",
            "label": PHASE_LABELS["not_running"],
            "in_game": False,
            "paused": False,
            "paused_reason": None,
            "paused_signals": [],
            "foreground": None,
            "evidence": {"window": None},
            "next": _next_action("not_running", {}),
            "readings_note": "游戏未运行：没有窗口，foreground 无意义（null）。",
        }
    hwnd = window["hwnd"]
    # Recorded before touching the console: opening it steals/restores focus.
    was_foreground = win32.is_foreground(hwnd)
    signals = probe.read_phase()
    console_state = console.console_is_open(hwnd)
    visual = {}
    if with_visual:
        if console_state and console_state.get("open"):
            visual = {"skipped": "console still open after probe; visual check skipped"}
        else:
            visual = visual_info(hwnd)
    phase = classify(signals, visual)
    screenshot = None
    if with_screenshot:
        name = "phase-" + time.strftime("%Y%m%d-%H%M%S") + ".png"
        path = os.path.join(config.ensure_artifacts(), name)
        try:
            win32.capture_client_png(hwnd, path)
            screenshot = path
        except RuntimeError as exc:
            screenshot = {"error": str(exc)}
    evidence = {
        "window": {"pid": window["pid"], "title": window["title"],
                   "process": window["process"]},
        "signals": {k: v for k, v in signals.items()
                    if k not in ("ok", "missing", "errors", "console_closed")},
        "probe_ok": signals.get("ok"),
        "probe_errors": signals.get("errors"),
        "console_open": bool(console_state and console_state.get("open")),
        "visual": visual,
    }
    if screenshot:
        evidence["screenshot"] = screenshot
    # "paused" alone is misleading: the game pauses itself when it loses the
    # foreground, and every console/panel poke steals it. Both causes are
    # reported, with the visible one (the overlay) named first.
    fields = _pause_fields(phase, was_foreground)
    note = _paused_note(phase)
    if not was_foreground and fields["paused"]:
        note = ("暂停页已打开，且窗口当前不在前台；暂停页是 ESC 暂停菜单，"
                "窗口失焦只是前台状态，两者互不因果。")
    elif not was_foreground:
        note = ("窗口不在前台（foreground=false），但游戏没有暂停："
                "实测任务在后台仍按 mission 继续，不弹暂停页。")
    return {
        "phase": phase,
        "label": PHASE_LABELS.get(phase, phase),
        "in_game": phase in IN_GAME_PHASES,
        "paused": fields["paused"],
        "paused_reason": fields["paused_reason"],
        "paused_signals": fields["paused_signals"],
        "foreground": was_foreground,
        "evidence": evidence,
        "next": _next_action(phase, visual),
        "readings_note": note,
    }


def blocked(info, what):
    """Payload for a read that is not allowed outside a real game phase."""
    phase = info.get("phase")
    return {
        "ok": False,
        "phase": phase,
        "phase_label": info.get("label") or PHASE_LABELS.get(phase, phase),
        "in_game": False,
        "reason": "未进入游戏：当前阶段为「%s」，不返回%s。" % (
            info.get("label") or PHASE_LABELS.get(phase, phase), what),
        "next": info.get("next"),
        "evidence": info.get("evidence"),
    }


# Phases where numbers are readable but not live: the page/card does not tick,
# so the values are the snapshot taken when that screen was entered.
STALE_READABLE = ("prep", "mission_paused", "card")


def _stale_note(phase):
    if phase == "mission_paused":
        return ("暂停快照：数值是按下 ESC 那一刻的，任务逻辑不推进；"
                "恢复战斗后读数才回到实时。")
    if phase == "card":
        return ("事件卡阶段快照：卡面不刷新属性，数值停留在进卡前，"
                "不代表卡内选项已生效。")
    if phase == "prep":
        return ("整备页快照：尚未上路，返回的是当前队伍/载具的静态值。")
    return "非实时读数。"


def _pause_fields(phase_name, foreground):
    """One definition of "paused", shared by phase.snapshot and the gated reads.

    `paused` only means "the pause overlay is up" (phase==mission_paused).
    Losing the foreground does NOT imply a pause: a mission keeps running and
    `team_tabs` stays false while the window sits in the background for
    minutes. Focus is therefore reported separately as `foreground`, so callers
    never read "unfocused" as "paused".
    """
    overlay = phase_name == "mission_paused"
    return {"paused": overlay,
            "paused_reason": "pause_menu" if overlay else None,
            "foreground": foreground,
            "paused_signals": ["pause_menu"] if overlay else []}


def _annotate(payload, phase, info, what, foreground=True):
    """Attach phase metadata; stale phases keep numbers but are flagged."""
    stale = phase in STALE_READABLE
    payload["phase"] = phase
    payload["phase_label"] = info["label"]
    payload["in_game"] = phase in IN_GAME_PHASES
    payload.update(_pause_fields(phase, foreground))
    payload["realtime"] = phase in IN_GAME_PHASES and phase != "mission_paused"
    payload["readings_note"] = _stale_note(phase) if stale else _paused_note(phase)
    if stale:
        payload["warnings"] = ["非实时读数（%s）" % payload["phase_label"]]
    payload["next"] = info.get("next")
    return payload


def _not_running(what):
    return {
        "ok": False,
        "phase": "not_running",
        "phase_label": PHASE_LABELS["not_running"],
        "in_game": False,
        "paused": False,
        "paused_reason": None,
        "paused_signals": [],
        "foreground": None,
        "reason": "未进入游戏：游戏未运行，不返回%s。" % what,
        "next": _next_action("not_running", {}),
        "evidence": {"window": None},
    }


def gated_state(include="all"):
    window = win32.find_game_window()
    if not window:
        return _not_running("角色/载具数值")
    # Sample before the probe: opening the console moves focus, so reading it
    # afterwards reports the state *after* our own tooling touched the game.
    foreground = win32.is_foreground(window["hwnd"])
    payload = probe.read_state(include)
    signals = payload.get("phase_signals") or {}
    visual = {}
    if window:
        state = console.console_is_open(window["hwnd"])
        if not (state and state.get("open")):
            visual = visual_info(window["hwnd"])
    phase = classify(signals, visual) if signals else "unknown"
    info = {"phase": phase, "label": PHASE_LABELS.get(phase, phase),
            "in_game": phase in IN_GAME_PHASES,
            "next": _next_action(phase, visual)}
    if phase not in IN_GAME_PHASES and phase not in STALE_READABLE:
        return blocked(info, "角色/载具数值")
    return _annotate(payload, phase, info, "角色/载具数值", foreground)


def gated_all():
    """Batch read: one console round trip for phase + car + player + weapons."""
    window = win32.find_game_window()
    if not window:
        return _not_running("全部数值")
    # Sampled before the probe; see gated_state().
    foreground = win32.is_foreground(window["hwnd"])
    payload = probe.read_all()
    signals = payload.get("phase_signals") or {}
    visual = {}
    if window:
        state = console.console_is_open(window["hwnd"])
        if not (state and state.get("open")):
            visual = visual_info(window["hwnd"])
    phase = classify(signals, visual) if signals else "unknown"
    info = {"phase": phase, "label": PHASE_LABELS.get(phase, phase),
            "in_game": phase in IN_GAME_PHASES,
            "next": _next_action(phase, visual)}
    if phase not in IN_GAME_PHASES and phase not in STALE_READABLE:
        return blocked(info, "全部数值")
    return _annotate(payload, phase, info, "全部数值", foreground)


def gated_objects(limit=1000):
    window = win32.find_game_window()
    if not window:
        return _not_running("地图物体坐标")
    # Sampled before the probe; see gated_state().
    foreground = win32.is_foreground(window["hwnd"])
    payload = probe.read_objects(limit)
    signals = payload.get("phase_signals") or {}
    visual = {}
    if window:
        state = console.console_is_open(window["hwnd"])
        if not (state and state.get("open")):
            visual = visual_info(window["hwnd"])
    phase = classify(signals, visual) if signals else "unknown"
    info = {"phase": phase, "label": PHASE_LABELS.get(phase, phase),
            "in_game": phase in IN_GAME_PHASES,
            "next": _next_action(phase, visual)}
    if phase not in IN_GAME_PHASES and phase not in STALE_READABLE:
        return blocked(info, "地图物体坐标")
    return _annotate(payload, phase, info, "地图物体坐标", foreground)


def gated_event():
    window = win32.find_game_window()
    if not window:
        return _not_running("事件状态")
    # Sampled before the probe; see gated_state().
    foreground = win32.is_foreground(window["hwnd"])
    payload = probe.read_event()
    signals = payload.get("phase_signals") or {}
    visual = {}
    if window:
        state = console.console_is_open(window["hwnd"])
        if not (state and state.get("open")):
            visual = visual_info(window["hwnd"])
    phase = classify(signals, visual) if window else "not_running"
    info = {"phase": phase, "label": PHASE_LABELS.get(phase, phase),
            "in_game": phase in IN_GAME_PHASES,
            "next": _next_action(phase, visual)}
    _annotate(payload, phase, info, "事件状态", foreground)
    if phase in ("menu", "not_running"):
        for key in ("game_state", "mission", "cyoa_active", "main_event_period",
                    "chosen", "card"):
            payload.pop(key, None)
        payload["ok"] = False
        payload["reason"] = "未进入游戏：当前阶段为「%s」。" % payload["phase_label"]
    return payload
