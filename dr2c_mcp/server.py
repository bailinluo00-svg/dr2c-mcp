"""Minimal MCP (Model Context Protocol) server over stdio.

No third-party dependency: MCP stdio uses newline-delimited JSON-RPC 2.0.
Supported methods: initialize, notifications/initialized, ping, tools/list,
tools/call.
"""

from __future__ import annotations

import json
import sys
import traceback

from . import __version__, console, flow, game, phase, probe, saves

SERVER_NAME = "dr2c-mcp"


def _tool(name, description, properties=None, required=None):
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties or {},
            "required": required or [],
            "additionalProperties": False,
        },
    }


TOOLS = [
    _tool(
        "dr2c_status",
        "体检（只读）：游戏是否运行及窗口/PID、Mod 是否安装与版本、存档目录与 gstats 哈希、日志路径。",
    ),
    _tool(
        "dr2c_launch",
        "通过 Steam 启动 DR2C 并等待游戏窗口出现；已运行则直接返回现有窗口。",
        {"wait_seconds": {"type": "integer", "minimum": 0, "maximum": 600, "default": 90}},
    ),
    _tool(
        "dr2c_close",
        "向游戏窗口发送 WM_CLOSE，让游戏自行退出并等待窗口消失。"
        "若游戏卡死（WM_CLOSE 后窗口不再响应），可传 force=true 强制结束进程；先备份存档再使用。",
        {
            "wait_seconds": {"type": "integer", "minimum": 0, "maximum": 120, "default": 20},
            "force": {"type": "boolean", "default": False},
        },
    ),
    _tool(
        "dr2c_console",
        "向游戏内置控制台发送一条或多条命令（每条独立成行），返回游戏日志中本次新增的错误。"
        "命令执行后默认发送 console-close 关闭控制台。capture_screenshot=true 时在关闭前"
        "截取控制台画面并作为图片返回，用于读取 print 输出（日志里只有错误）。",
        {
            "command": {"type": "string", "description": "单条控制台命令"},
            "commands": {"type": "array", "items": {"type": "string"},
                          "description": "多条命令，按顺序各占一行"},
            "close_console": {"type": "boolean", "default": True},
            "wait_ms": {"type": "integer", "minimum": 0, "maximum": 10000, "default": 0},
            "capture_screenshot": {"type": "boolean", "default": False,
                                    "description": "关闭控制台前截图并作为图片返回"},
        },
    ),
    _tool(
        "dr2c_phase",
        "阶段判定（其余读数都以它为准）：返回当前阶段 menu/card/road/camp/mission、"
        "是否真的在游戏内（in_game）、判定依据（探针数值 + 截图视觉）、以及建议的下一步动作"
        "（auto/semi）。未进局时不会给出任何地图/角色数字。",
        {
            "include_screenshot": {"type": "boolean", "default": False,
                                    "description": "附带当前画面截图（作为阶段证据）"},
        },
    ),
    _tool(
        "dr2c_read_state",
        "读取游戏真实状态：队伍人数、是否任务中、载具底盘/引擎（当前与上限）、"
        "主控角色姓名/血量/血量上限/士气/疲劳、A/B/C 武器槽物品 ID。"
        "只有阶段属于 road/camp/mission 才返回数字；主菜单或事件卡阶段返回 ok=false + 未进入游戏。",
        {"include": {"type": "string", "enum": ["all", "core", "char", "weapons"], "default": "all"}},
    ),
    _tool(
        "dr2c_read_all",
        "批量读：一次控制台往返取回阶段信号 + 载具 + 主控角色 + 武器槽（相当于 read_state 的全部内容），"
        "并带 timings（各段耗时 ms）。未进局时与其他读工具一样只回阶段与原因，不给数字。",
        {},
    ),
    _tool(
        "dr2c_read_event",
        "读取当前事件：阶段 + 卡片标题/正文（探针模块运行时捕获 cyoa-title!/cyoa-text!）、"
        "game_state、mission、cyoa_active、事件周期、当前选项。"
        "未进局时只返回阶段与原因，不返回内部枚举数字；include_screenshot=true 附带卡片截图。",
        {"include_screenshot": {"type": "boolean", "default": False}},
    ),
    _tool(
        "dr2c_read_objects",
        "读取当前地图所有活动物体的坐标：id、itemtype、x、y（世界坐标）。"
        "只有 road/camp/mission 阶段才返回；主菜单/事件卡阶段返回未进入游戏，不给数量。",
        {"limit": {"type": "integer", "minimum": 1, "maximum": 5000, "default": 1000}},
    ),
    _tool(
        "dr2c_key",
        "向游戏窗口投递一次或多次按键：z/x/enter/space/esc/up/down/left/right。"
        "用于推进事件卡（Z）与菜单确认。",
        {
            "key": {"type": "string", "enum": ["z", "x", "enter", "space", "esc",
                                                 "up", "down", "left", "right"]},
            "repeat": {"type": "integer", "minimum": 1, "maximum": 50, "default": 1},
        },
        ["key"],
    ),
    _tool(
        "dr2c_hover",
        "把鼠标悬停投递到客户区坐标（WM_MOUSEMOVE），用于高亮/选中按钮；"
        "不移动真实光标、不点击。坐标为 1280x720 客户区像素。",
        {
            "x": {"type": "integer", "minimum": 0, "maximum": 4000},
            "y": {"type": "integer", "minimum": 0, "maximum": 4000},
        },
        ["x", "y"],
    ),
    _tool(
        "dr2c_click",
        "在客户区坐标做真实鼠标左键点击（本版本会忽略 PostMessage 的点击）。"
        "半自动步骤：会先把游戏窗口置前；点击前校验该坐标未被其他窗口遮挡，被遮挡则拒绝执行。",
        {
            "x": {"type": "integer", "minimum": 0, "maximum": 4000},
            "y": {"type": "integer", "minimum": 0, "maximum": 4000},
        },
        ["x", "y"],
    ),
    _tool(
        "dr2c_advance",
        "事件卡自动推进：检测到卡片按钮就按 Z；某次 Z 无效时先悬停第一个按钮再按 Z。"
        "返回按键次数与停止原因（离开卡片/达到上限）。",
        {"max_steps": {"type": "integer", "minimum": 1, "maximum": 40, "default": 10}},
    ),
    _tool(
        "dr2c_flow",
        "按阶段推进到目标：cards（走完事件卡）/road（到道路）/mission（进入任务）/camp（到营地）。"
        "每步都做「阶段判定 -> 动作 -> 复核」，返回步骤记录与最终截图。"
        "主菜单选档与新建角色没有脚本 API，会返回 needs_manual + 按键序列 + 截图。",
        {
            "target": {"type": "string", "enum": ["cards", "road", "mission", "camp"],
                        "default": "mission"},
            "max_seconds": {"type": "integer", "minimum": 5, "maximum": 600, "default": 90},
        },
    ),
    _tool(
        "dr2c_resume",
        "从「任务中·暂停」（mission?=1 且 Team/Swap Meet/Status 页签）按 ESC 回到战斗，"
        "并用阶段复核确认已恢复；不是暂停态时不发送按键。",
        {},
    ),
    _tool(
        "dr2c_quit_to_menu",
        "退出当前局回到游戏主菜单（不是暂停/恢复）：先自动备份存档，再触发退出卡并选择"
        "右侧退出项，最后复核 phase=menu。任务内退出会删除当前存档（本局进度丢弃），"
        "备份快照路径会在返回里给出；已在主菜单时不动作。",
        {},
    ),
    _tool(
        "dr2c_wait_phase",
        "等待到达指定阶段（超时返回最后阶段与 timed_out=true），可用于验证确实进入任务/营地。",
        {
            "phase": {"type": "string", "enum": ["menu", "card", "prep", "road", "camp",
                                                  "mission", "mission_paused", "game_over"],
                       "default": "mission"},
            "timeout": {"type": "integer", "minimum": 1, "maximum": 600, "default": 60},
        },
    ),
    _tool(
        "dr2c_backup_saves",
        "备份存档目录到快照目录，并生成 SHA256 校验文件与元数据；返回快照路径。",
        {
            "tag": {"type": "string", "description": "快照名，默认 manual-时间戳"},
            "dest_dir": {"type": "string", "description": "快照根目录，默认 .artifacts/backups"},
            "force": {"type": "boolean", "default": False},
        },
    ),
    _tool(
        "dr2c_restore_saves",
        "用快照还原存档（要求游戏已关闭）；默认先校验 SHA256，mirror=true 时删除快照中不存在的多余文件。",
        {
            "snapshot": {"type": "string", "description": "快照目录绝对路径"},
            "force": {"type": "boolean", "default": False},
            "mirror": {"type": "boolean", "default": False},
        },
        ["snapshot"],
    ),
    _tool(
        "dr2c_list_backups",
        "列出已有存档快照及元数据。",
        {"dest_dir": {"type": "string"}},
    ),
    _tool(
        "dr2c_screenshot",
        "截取游戏客户区为 PNG（不抢焦点），返回保存路径与 base64 图片。",
        {
            "name": {"type": "string", "description": "文件名，默认 shot-时间戳.png"},
            "include_image": {"type": "boolean", "default": True},
        },
    ),
    _tool(
        "dr2c_log_tail",
        "读取游戏日志尾部；errors_only=true 时只返回解释器错误行。",
        {
            "lines": {"type": "integer", "minimum": 1, "maximum": 2000, "default": 60},
            "errors_only": {"type": "boolean", "default": False},
        },
    ),
    _tool(
        "dr2c_hotkey",
        "向游戏窗口投递 Ctrl+0..Ctrl+9 热键，可一次投递多个键（numbers）并重复投递。",
        {
            "number": {"type": "integer", "minimum": 0, "maximum": 9},
            "numbers": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 9}},
            "repeat": {"type": "integer", "minimum": 1, "maximum": 50, "default": 1},
            "interval_ms": {"type": "integer", "minimum": 50, "maximum": 5000, "default": 250},
        },
        [],
    ),
]


def _call_tool(name, args):
    args = args or {}
    if name == "dr2c_status":
        return game.status(), False
    if name == "dr2c_launch":
        return game.launch(int(args.get("wait_seconds", 90))), False
    if name == "dr2c_close":
        return game.close(int(args.get("wait_seconds", 20)), bool(args.get("force", False))), False
    if name == "dr2c_console":
        commands = args.get("commands") or args.get("command")
        if not commands:
            raise ValueError("either command or commands is required")
        payload = game.console_run(commands,
                                   close_console=bool(args.get("close_console", True)),
                                   wait_ms=int(args.get("wait_ms", 0)),
                                   capture=bool(args.get("capture_screenshot", False)))
        return payload, bool(payload.get("png_base64"))
    if name == "dr2c_phase":
        return phase.snapshot(with_visual=True,
                              with_screenshot=bool(args.get("include_screenshot", False))), False
    if name == "dr2c_key":
        return game.key(args["key"], int(args.get("repeat", 1))), False
    if name == "dr2c_hover":
        return game.hover(int(args["x"]), int(args["y"])), False
    if name == "dr2c_click":
        return game.click(int(args["x"]), int(args["y"])), False
    if name == "dr2c_advance":
        result = flow.advance_cards(int(args.get("max_steps", 10)))
        result["phase"] = phase.snapshot(with_visual=True)
        return result, False
    if name == "dr2c_flow":
        return flow.flow(args.get("target", "mission"),
                         int(args.get("max_seconds", 90))), False
    if name == "dr2c_resume":
        return flow.resume_from_pause(), False
    if name == "dr2c_quit_to_menu":
        return flow.quit_to_menu(), False
    if name == "dr2c_wait_phase":
        return flow.wait_phase(args.get("phase", "mission"), int(args.get("timeout", 60))), False
    if name == "dr2c_read_state":
        return phase.gated_state(args.get("include", "all")), False
    if name == "dr2c_read_all":
        return phase.gated_all(), False
    if name == "dr2c_read_event":
        payload = phase.gated_event()
        if bool(args.get("include_screenshot", False)):
            shot = game.screenshot("event.png")
            payload["screenshot"] = shot["path"]
            payload["png_base64"] = shot["png_base64"]
            return payload, True
        return payload, False
    if name == "dr2c_read_objects":
        return phase.gated_objects(int(args.get("limit", 1000))), False
    if name == "dr2c_backup_saves":
        return saves.backup(args.get("tag"), args.get("dest_dir"), bool(args.get("force", False))), False
    if name == "dr2c_restore_saves":
        return saves.restore(args["snapshot"], bool(args.get("force", False)),
                             bool(args.get("mirror", False))), False
    if name == "dr2c_list_backups":
        return saves.list_backups(args.get("dest_dir")), False
    if name == "dr2c_screenshot":
        result = game.screenshot(args.get("name"))
        return result, bool(args.get("include_image", True))
    if name == "dr2c_log_tail":
        return game.log_tail(int(args.get("lines", 60)), bool(args.get("errors_only", False))), False
    if name == "dr2c_hotkey":
        raw = args.get("numbers", args.get("number"))
        return game.hotkey(raw, int(args.get("repeat", 1)),
                           int(args.get("interval_ms", 250))), False
    raise ValueError("unknown tool: " + name)


def _send(payload):
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _ok(msg_id, result):
    _send({"jsonrpc": "2.0", "id": msg_id, "result": result})


def _error(msg_id, code, message):
    _send({"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}})


def _handle(message):
    method = message.get("method")
    msg_id = message.get("id")
    params = message.get("params") or {}

    if method == "initialize":
        _ok(msg_id, {
            "protocolVersion": params.get("protocolVersion") or "2024-11-05",
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": __version__},
            "instructions": "DR2C trainer dev/test tools. Call dr2c_phase first: "
                            "every read is phase-gated and returns numbers only in "
                            "road/camp/mission. Read tools are safe; console/hotkey/"
                            "restore change live game or save state.",
        })
        return
    if method in ("notifications/initialized", "initialized"):
        return
    if method == "ping":
        _ok(msg_id, {})
        return
    if method == "tools/list":
        _ok(msg_id, {"tools": TOOLS})
        return
    if method == "tools/call":
        name = params.get("name")
        try:
            payload, with_image = _call_tool(name, params.get("arguments"))
        except Exception as exc:  # noqa: BLE001
            text = "%s: %s" % (type(exc).__name__, exc)
            sys.stderr.write(text + "\n")
            _ok(msg_id, {"content": [{"type": "text", "text": text}], "isError": True})
            return
        content = []
        if with_image and isinstance(payload, dict) and payload.get("png_base64"):
            image = dict(payload)
            image.pop("png_base64", None)
            content.append({"type": "text", "text": json.dumps(image, ensure_ascii=False)})
            content.append({"type": "image", "data": payload["png_base64"], "mimeType": "image/png"})
        else:
            text_payload = payload
            if isinstance(payload, dict) and "png_base64" in payload:
                text_payload = dict(payload)
                text_payload.pop("png_base64", None)
            content.append({"type": "text",
                            "text": json.dumps(text_payload, ensure_ascii=False, indent=2)})
        is_error = isinstance(payload, dict) and payload.get("ok") is False
        _ok(msg_id, {"content": content, "isError": bool(is_error)})
        return
    if msg_id is None:
        return
    _error(msg_id, -32601, "method not found: %s" % method)


def main():
    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8", "replace").strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            _error(None, -32700, "parse error")
            continue
        try:
            _handle(message)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc(file=sys.stderr)
            _error(message.get("id"), -32603, "%s: %s" % (type(exc).__name__, exc))


if __name__ == "__main__":
    main()
