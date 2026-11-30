"""Phase-driven flow automation.

Every step is: detect phase -> perform one action -> detect again -> report.
Actions that only need the keyboard (Z on cards) run automatically; the road
preparation screen needs a real mouse click and is reported as a semi-automatic
step with its coordinates, so a caller can confirm with a screenshot.
"""

from __future__ import annotations

import hashlib
import os
import time

from . import config, console, game, phase, saves, win32

PLAY_BUTTON_RATIO = (0.935, 0.083)


def _grab(hwnd):
    image, _used = win32.grab_client_image(hwnd)
    return image


def advance_cards(max_steps=10, settle=1.3):
    """Press Z through CYOA cards until they are gone.

    A card with choices ignores Z until one button is hovered, so when a press
    changes nothing the first detected button is hovered and Z is retried.
    """
    window = console.require_window()
    hwnd = window["hwnd"]
    presses = 0
    hovers = 0
    prev = None
    stopped = "not_a_card"
    while presses < max_steps:
        try:
            image = _grab(hwnd)
            boxes = phase._button_boxes(image)
            if not boxes:
                # A card that just started may still be fading in; retry once.
                time.sleep(0.8)
                image = _grab(hwnd)
                boxes = phase._button_boxes(image)
        except RuntimeError as exc:
            return {"ok": False, "error": str(exc), "presses": presses}
        if not boxes:
            stopped = "no_card_buttons"
            break
        digest = hashlib.md5(image.tobytes()).hexdigest()
        if digest == prev:
            box = boxes[0]
            win32.post_mouse_move(hwnd, box["x"] + box["w"] // 2,
                                  box["y"] + box["h"] // 2)
            hovers += 1
            time.sleep(0.3)
        win32.tap_key(hwnd, win32.VK_Z)
        presses += 1
        time.sleep(settle)
        prev = digest
    else:
        stopped = "max_steps"
    return {"ok": True, "presses": presses, "hovers": hovers,
            "stopped": stopped, "window": window}


def click_play():
    """Click the top-right play button on the road preparation screen."""
    window = console.require_window()
    client = win32.get_client_rect(window["hwnd"])
    x = int(client["width"] * PLAY_BUTTON_RATIO[0])
    y = int(client["height"] * PLAY_BUTTON_RATIO[1])
    result = win32.click_client_real(window["hwnd"], x, y)
    result["at"] = {"x": x, "y": y}
    result["window"] = window
    result["note"] = "半自动步骤：真实鼠标点击，会先把游戏窗口置前。"
    return result


def resume_from_pause():
    """Leave the in-mission pause screen and verify the fight is back.

    The ESC pause menu closes with ESC. The mission load-out screen shown right
    after loading a save looks identical (same tabs) but ignores ESC; for that
    case the top-right play button is used as a fallback.
    """
    before = phase.snapshot(with_visual=True)
    if before["phase"] != "mission_paused":
        return {"ok": False, "phase": before["phase"],
                "phase_label": before.get("label"),
                "reason": "当前不是「任务中·暂停」，未发送 ESC。",
                "next": before.get("next")}
    # ESC only reaches the game when it owns the foreground, so take it back
    # first. Focus itself never unhides the pause overlay: ESC is still needed.
    window = console.require_window()
    focused = win32.focus_window(window["hwnd"])
    method = "esc"
    after = before
    for attempt in range(2):
        game.key("esc")
        time.sleep(1.1)
        after = phase.snapshot(with_visual=True)
        if after["phase"] != "mission_paused":
            method = "esc" if attempt == 0 else "esc x2"
            break
    if after["phase"] == "mission_paused":
        result = click_play()
        method = "esc+click_play"
        if not result.get("ok"):
            return {"ok": False, "before_phase": before["phase"],
                    "after_phase": after["phase"], "method": method,
                    "error": result.get("error"),
                    "screenshot": after.get("evidence", {}).get("screenshot")}
        time.sleep(3)
        after = phase.snapshot(with_visual=True, with_screenshot=True)
    shot_path = after.get("evidence", {}).get("screenshot")
    if after["phase"] == "mission" and not shot_path:
        try:
            shot_path = game.screenshot("resume-ok.png")["path"]
        except (RuntimeError, OSError):
            shot_path = None
    return {
        "ok": after["phase"] == "mission",
        "before_phase": before["phase"],
        "after_phase": after["phase"],
        "after_label": after.get("label"),
        "in_game": after.get("in_game"),
        "method": method,
        "focused": focused,
        "screenshot": shot_path,
        "next": after.get("next"),
        "note": "ESC 暂停页用 ESC 恢复；若该页是读档后的任务整备页，则退回点击右上播放键。"
                "恢复后读到的是实时值，不再是暂停快照。",
    }


def _trigger_quit_card(hwnd, attempts=3):
    """Raise the QUIT? card and return the right-most choice point.

    The console occasionally drops a character (e.g. "mani-event-do-quit"), so
    the command is retried until the interpreter does not report "not found"
    and a two-choice card is actually visible.
    """
    last_error = None
    for _ in range(attempts):
        result = console.exec_commands(["main-event-do-quit"])
        missing = [e for e in result.get("errors", []) if "not found" in e]
        if missing:
            last_error = missing[0]
            time.sleep(0.3)
            continue
        # Wait for the card slide-in; clicking during the intro animation is
        # what made an earlier run fall through to the default (NO) choice.
        time.sleep(1.8)
        try:
            image, _used = win32.grab_client_image(hwnd)
        except RuntimeError as exc:
            return None, str(exc)
        # While the pause overlay is still up its green tab strip is visible and
        # the quit card is not: never treat the pause screen's two character
        # panels as quit choices.
        if phase._green_tab(image):
            last_error = "pause overlay still up; quit card not shown"
            time.sleep(0.6)
            continue
        target = phase.right_choice_center(image)
        if target:
            return target, None
        time.sleep(0.8)
    return None, last_error or "quit card not detected"


def quit_to_menu():
    """Quit the current run back to the main menu, after an automatic backup.

    The game has no quit entry on the pause tabs: the exit is the window-close
    event `main-event-do-quit`, which raises a QUIT? card. In a mission that
    card only offers "QUIT AND DELETE SAVE" (the save is removed), on the road
    it offers YES (quit to title, save kept). The save folder is snapshotted
    before anything is triggered, and the snapshot is reported in the result.

    A card with two side-by-side choices is activated by a real mouse click:
    hovering + Z confirms the default (NO) instead of the hovered choice.
    """
    before = phase.snapshot(with_visual=True)
    if before["phase"] in ("menu", "not_running"):
        return {"ok": True, "already": True, "phase": before["phase"],
                "phase_label": before.get("label"),
                "reason": "已经在主菜单，无需退出。"}
    if before["phase"] == "card":
        shot = phase.snapshot(with_visual=True, with_screenshot=True)
        return {"ok": False, "phase": before["phase"], "needs_manual": True,
                "reason": "当前已有卡片（可能是事件或确认框），先处理完再退出，"
                          "避免把点击落在错误选项上。",
                "screenshot": shot.get("evidence", {}).get("screenshot"),
                "next": before.get("next")}

    tag = "prequit-" + time.strftime("%Y%m%d-%H%M%S")
    backup = saves.backup(tag)

    window = console.require_window()
    hwnd = window["hwnd"]

    # The ESC pause overlay swallows the deferred quit event, so the card is
    # always raised from the battle; leave the pause first and verify it.
    if before["phase"] == "mission_paused":
        for _ in range(2):
            game.key("esc")
            time.sleep(1.0)
            mid = phase.snapshot(with_visual=True)
            if mid["phase"] != "mission_paused":
                break
        if mid["phase"] == "mission_paused":
            return {"ok": False, "backup": backup, "phase": mid["phase"],
                    "needs_manual": True,
                    "reason": "暂停页按 ESC 没有退出，未触发退出卡。",
                    "next": mid.get("next")}

    target, error = _trigger_quit_card(hwnd)
    if not target:
        shot_path = os.path.join(config.ensure_artifacts(), "quit-card.png")
        try:
            win32.capture_client_png(hwnd, shot_path)
        except RuntimeError:
            shot_path = None
        return {"ok": False, "backup": backup, "needs_manual": True,
                "reason": "退出卡没有出现或不是两个选项，未点击。%s" % (error or ""),
                "screenshot": shot_path}

    click = None
    after = None
    for attempt in range(2):
        click = win32.click_client_real(hwnd, target["x"], target["y"])
        if not click.get("ok"):
            return {"ok": False, "backup": backup, "click": click,
                    "discarded": "未退出：点击被拒绝（窗口被遮挡）。"}
        # Let the quit-to-title transition finish before touching the console:
        # opening it mid-transition made the verification read the old mission.
        time.sleep(3.0)
        started = time.time()
        after = phase.snapshot(with_visual=True)
        while after["phase"] != "menu" and time.time() - started < 20:
            time.sleep(1.5)
            after = phase.snapshot(with_visual=True)
        if after["phase"] == "menu":
            break
        # The click may have landed on NO during an animation; the card is gone
        # but the run continues, so raise it once more and retry.
        target, error = _trigger_quit_card(hwnd)
        if not target:
            break

    if after is None or after["phase"] != "menu":
        shot_path = os.path.join(config.ensure_artifacts(), "quit-failed.png")
        try:
            win32.capture_client_png(hwnd, shot_path)
        except RuntimeError:
            shot_path = None
        return {"ok": False, "before_phase": before["phase"],
                "after_phase": after["phase"] if after else None,
                "backup": backup, "screenshot": shot_path,
                "discarded": "未回到主菜单，本局仍存在。"}

    shot_path = os.path.join(config.ensure_artifacts(), "quit-menu.png")
    try:
        win32.capture_client_png(hwnd, shot_path)
    except RuntimeError:
        shot_path = None
    return {
        "ok": True,
        "before_phase": before["phase"],
        "after_phase": after["phase"],
        "after_label": after.get("label"),
        "backup": backup,
        "click": click,
        "screenshot": shot_path,
        "discarded": "本局进度已丢弃（游戏删除当前存档）；退出前已自动备份，"
                     "快照在 %s，可用 dr2c_restore_saves 还原。" % backup["snapshot"],
        "note": "退出入口是窗口关闭事件 main-event-do-quit 弹出的 QUIT? 卡："
                "任务内只有 QUIT AND DELETE SAVE（删档），道路上为 YES（保留存档）。",
    }


def wait_phase(targets, timeout=60):
    if isinstance(targets, str):
        targets = [targets]
    started = time.time()
    last = None
    while time.time() - started < max(1, timeout):
        info = phase.snapshot(with_visual=True)
        last = info
        if info["phase"] in targets:
            info["waited"] = round(time.time() - started, 1)
            return info
        time.sleep(0.5)
    if last is None:
        last = phase.snapshot()
    last["timed_out"] = True
    last["waited"] = round(time.time() - started, 1)
    return last


def _step_record(action, info, detail=None):
    record = {
        "action": action,
        "phase_before": info.get("phase"),
        "phase_before_label": info.get("label"),
        "detail": detail,
    }
    return record


def flow(target="play", max_seconds=90):
    """Drive the game towards `target` and verify each transition.

    Supported targets: cards, road, mission, camp.
    The main-menu save selection is intentionally manual: it needs a slot
    choice and (on a new game) the character creator, which has no script API.
    """
    if target not in ("cards", "road", "mission", "camp"):
        raise ValueError("target must be one of cards, road, mission, camp")

    steps = []
    deadline = time.time() + max(5, max_seconds)
    info = phase.snapshot(with_visual=True)

    if info["phase"] == "not_running":
        steps.append(_step_record("none", info, "游戏未运行，请先 dr2c_launch"))
        return {"ok": False, "target": target, "steps": steps,
                "needs_manual": False, "phase": info["phase"]}

    if info["phase"] == "menu" and target != "cards":
        shot = phase.snapshot(with_visual=True, with_screenshot=True)
        steps.append(_step_record("manual_menu", info, "需要人工选档"))
        return {
            "ok": False,
            "target": target,
            "steps": steps,
            "needs_manual": True,
            "phase": info["phase"],
            "manual_reason": "主菜单需要选择 Continue Game/New Game 与存档槽位；"
                             "新游戏还有角色创建，脚本层没有对应 API。",
            "key_sequence": [
                "鼠标悬停 Continue Game -> Z",
                "鼠标悬停槽位 '...' -> Z",
                "悬停 YIKES -> Z（继续游戏）",
            ],
            "screenshot": shot.get("evidence", {}).get("screenshot"),
            "next": info.get("next"),
        }

    if target == "camp":
        return {
            "ok": False,
            "target": target,
            "steps": [],
            "needs_manual": True,
            "phase": info["phase"],
            "manual_reason": "营地（campsite）在脚本层与任务同属 location=1，且没有区域名 getter，"
                             "当前无法用字段自动判定；只能靠截图人工确认，"
                             "或由开发线在 hack.df 增加 region/营地标记字段。",
            "next": info.get("next"),
        }

    achieved = False
    while time.time() < deadline:
        if target == "cards" and info["phase"] != "card":
            achieved = True
            break
        if target == "road" and info["phase"] in ("road", "prep", "mission", "camp"):
            achieved = True
            break
        if target in ("mission", "play") and info["phase"] in ("mission", "camp"):
            achieved = True
            break

        if info["phase"] == "mission_paused":
            result = resume_from_pause()
            steps.append(_step_record("resume_from_pause", info, result))
            info = phase.snapshot(with_visual=True)
            continue

        if info["phase"] == "card":
            result = advance_cards()
            steps.append(_step_record("advance_cards", info, result))
            info = phase.snapshot(with_visual=True)
            if target == "cards":
                achieved = info["phase"] != "card"
            continue

        if info["phase"] == "prep":
            result = click_play()
            steps.append(_step_record("click_play", info, result))
            if not result.get("ok"):
                return {"ok": False, "target": target, "steps": steps,
                        "needs_manual": True, "phase": info["phase"],
                        "manual_reason": result.get("error"),
                        "next": info.get("next")}
            time.sleep(3)
            info = phase.snapshot(with_visual=True)
            continue

        if info["phase"] == "road":
            steps.append(_step_record("wait_road", info))
            time.sleep(3)
            info = phase.snapshot(with_visual=True)
            continue

        if info["phase"] == "menu":
            steps.append(_step_record("manual_menu", info))
            return {"ok": False, "target": target, "steps": steps,
                    "needs_manual": True, "phase": info["phase"],
                    "next": info.get("next")}

        if info["phase"] == "not_running":
            steps.append(_step_record("game_closed", info))
            break

        # mission/camp reached but not the target (e.g. waiting for camp)
        steps.append(_step_record("wait", info))
        time.sleep(3)
        info = phase.snapshot(with_visual=True)

    final = phase.snapshot(with_visual=True, with_screenshot=True)
    return {
        "ok": achieved or final["phase"] in ("mission", "mission_paused", "camp", "road"),
        "achieved": achieved,
        "target": target,
        "steps": steps,
        "final_phase": final["phase"],
        "final_phase_label": final["label"],
        "in_game": final["in_game"],
        "screenshot": final.get("evidence", {}).get("screenshot"),
        "next": final.get("next"),
    }
