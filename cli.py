"""Small CLI wrapper around the same functions the MCP tools expose.

Usage examples:
    python cli.py status
    python cli.py state --include core
    python cli.py console "cheat-morale"
    python cli.py hotkey 2 --repeat 3
    python cli.py backup --tag before-test
    python cli.py restore ".artifacts/backups/before-test"
    python cli.py shot --name menu.png
    python cli.py log --lines 40 --errors
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dr2c_mcp import flow, game, phase, probe, saves  # noqa: E402


def _print(payload):
    if isinstance(payload, dict) and payload.get("png_base64"):
        payload = dict(payload)
        payload.pop("png_base64", None)
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def main():
    parser = argparse.ArgumentParser(description="DR2C MCP helper CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status")

    ph = sub.add_parser("phase")
    ph.add_argument("--shot", action="store_true")

    key = sub.add_parser("key")
    key.add_argument("name")
    key.add_argument("--repeat", type=int, default=1)

    hov = sub.add_parser("hover")
    hov.add_argument("x", type=int)
    hov.add_argument("y", type=int)

    clk = sub.add_parser("click")
    clk.add_argument("x", type=int)
    clk.add_argument("y", type=int)

    adv = sub.add_parser("advance")
    adv.add_argument("--max-steps", type=int, default=10)

    fl = sub.add_parser("flow")
    fl.add_argument("target", nargs="?", default="mission")
    fl.add_argument("--max-seconds", type=int, default=90)

    wp = sub.add_parser("wait")
    wp.add_argument("target")
    wp.add_argument("--timeout", type=int, default=60)

    sub.add_parser("resume")
    sub.add_parser("quit")

    state = sub.add_parser("state")
    state.add_argument("--include", default="all", choices=["all", "core", "char", "weapons"])

    sub.add_parser("all")

    event = sub.add_parser("event")
    event.add_argument("--shot", action="store_true")

    objects = sub.add_parser("objects")
    objects.add_argument("--limit", type=int, default=1000)

    con = sub.add_parser("console")
    con.add_argument("text", nargs="+", help="one command per argument")
    con.add_argument("--no-close", action="store_true")
    con.add_argument("--capture", action="store_true")

    hot = sub.add_parser("hotkey")
    hot.add_argument("number", type=int, nargs="+")
    hot.add_argument("--repeat", type=int, default=1)

    back = sub.add_parser("backup")
    back.add_argument("--tag")
    back.add_argument("--dest")
    back.add_argument("--force", action="store_true")

    restore = sub.add_parser("restore")
    restore.add_argument("snapshot")
    restore.add_argument("--force", action="store_true")
    restore.add_argument("--mirror", action="store_true")

    backups = sub.add_parser("backups")
    backups.add_argument("--dest")

    shot = sub.add_parser("shot")
    shot.add_argument("--name")

    log = sub.add_parser("log")
    log.add_argument("--lines", type=int, default=60)
    log.add_argument("--errors", action="store_true")

    launch = sub.add_parser("launch")
    launch.add_argument("--wait", type=int, default=90)

    close = sub.add_parser("close")
    close.add_argument("--wait", type=int, default=20)
    close.add_argument("--force", action="store_true")

    args = parser.parse_args()
    if args.command == "status":
        _print(game.status())
    elif args.command == "phase":
        _print(phase.snapshot(with_visual=True, with_screenshot=args.shot))
    elif args.command == "key":
        _print(game.key(args.name, repeat=args.repeat))
    elif args.command == "hover":
        _print(game.hover(args.x, args.y))
    elif args.command == "click":
        _print(game.click(args.x, args.y))
    elif args.command == "advance":
        _print(flow.advance_cards(args.max_steps))
    elif args.command == "flow":
        _print(flow.flow(args.target, args.max_seconds))
    elif args.command == "wait":
        _print(flow.wait_phase(args.target, args.timeout))
    elif args.command == "resume":
        _print(flow.resume_from_pause())
    elif args.command == "quit":
        _print(flow.quit_to_menu())
    elif args.command == "state":
        _print(phase.gated_state(args.include))
    elif args.command == "all":
        _print(phase.gated_all())
    elif args.command == "event":
        payload = phase.gated_event()
        if args.shot:
            payload["screenshot"] = game.screenshot("event.png")["path"]
        _print(payload)
    elif args.command == "objects":
        _print(phase.gated_objects(args.limit))
    elif args.command == "console":
        _print(game.console_run(args.text, close_console=not args.no_close,
                                capture=args.capture))
    elif args.command == "hotkey":
        _print(game.hotkey(args.number, repeat=args.repeat))
    elif args.command == "backup":
        _print(saves.backup(args.tag, args.dest, args.force))
    elif args.command == "restore":
        _print(saves.restore(args.snapshot, args.force, args.mirror))
    elif args.command == "backups":
        _print(saves.list_backups(args.dest))
    elif args.command == "shot":
        _print(game.screenshot(args.name))
    elif args.command == "log":
        _print(game.log_tail(args.lines, args.errors))
    elif args.command == "launch":
        _print(game.launch(args.wait))
    elif args.command == "close":
        _print(game.close(args.wait, args.force))


if __name__ == "__main__":
    main()
