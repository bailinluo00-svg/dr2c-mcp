**English** · [简体中文](README.zh-CN.md)

<a id="top"></a>

<h1 align="center">Death Road to Canada · MCP Tool Layer</h1>

<p align="center">
  <em>A local MCP service for repeatable testing and automation.</em><br><br>
  <img alt="Version" src="https://img.shields.io/badge/version-0.1.0-2f6feb?style=flat-square">
  <img alt="Game build" src="https://img.shields.io/badge/game%20build-JUN--20--2024.10.25-6e7781?style=flat-square">
  <img alt="Python" src="https://img.shields.io/badge/python-3.9%2B-3776AB?style=flat-square">
  <img alt="Platform" src="https://img.shields.io/badge/platform-Windows-0078D4?style=flat-square">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-2ea44f?style=flat-square">
</p>

**Jump to:** [At a glance](#at-a-glance) · [What it is](#about) · [Tools](#tools) · [Prerequisites](#prerequisites) · [Install](#install) · [CLI](#cli) · [Limitations](#limits) · [Safety](#safety) · [Version](#version) · [License](#license)

<a id="at-a-glance"></a>

## At a glance

| Item | Detail |
| --- | --- |
| Version | `v0.1.0` |
| Target game build | `JUN-20-2024.10.25` |
| Tools | **23**, in five functional groups |
| Runtime | Windows 10 / 11 · Python 3.9+ |
| Works with | A Trainer installed as the in-game `hack.df` script |
| License | MIT |

<a id="about"></a>

## 1. What this is

This tool layer is a local **MCP (Model Context Protocol) service** that lets an AI agent run repeatable tests and automation in *Death Road to Canada*:

- read the current phase, team, vehicle, weapon slots and map objects;
- advance event cards, enter missions, pause and resume;
- back up and restore save files;
- return structured results instead of "screenshot + human judgment".

It works together with a **Trainer** (the in-game `hack.df` script) but **is not the Trainer itself** and contains no game binaries, assets or game files. Without the Trainer installed, some hotkey and panel-related capabilities are unavailable.

> **Scope:** this is a tool layer for developers and testers, not a turnkey product for end users, and it does **not** claim to work on every game version.

<a id="tools"></a>

## 2. Tools (23, grouped by function)

| Group | Covers | Count |
| --- | --- | ---: |
| Runtime and evidence | Status, launch, close, screenshot | 4 |
| Phase and readings | Phase detection, state, batch read, events, objects, wait | 6 |
| Input and flow | Keys, hover, click, cards, flow, resume, quit, hotkeys | 8 |
| Console and logs | Console commands, log tail | 2 |
| Saves | Backup, restore, list | 3 |
| **Total** | | **23** |

### 2.1 Runtime and evidence (4)

| Tool | Purpose |
| --- | --- |
| `dr2c_status` | Process / window / PID, Trainer script version, save directory, `gstats` hash, log path |
| `dr2c_launch` | Launch the game through Steam and wait for the window; keeps the game running after the CLI call returns |
| `dr2c_close` | Close the game; `force=true` forces termination |
| `dr2c_screenshot` | Capture the game client area as PNG and return path plus image |

### 2.2 Phase and readings (6)

| Tool | Purpose |
| --- | --- |
| `dr2c_phase` | Current phase, whether in game, evidence and suggested next step (single authoritative source) |
| `dr2c_read_state` | Team / mission, chassis / engine, character health and morale, weapon slots A/B/C |
| `dr2c_read_all` | Phase signals + vehicle + active character + weapon slots in one console round trip, with timings |
| `dr2c_read_event` | Readable event state (`game_state` / `mission` / `cyoa_active` / period / current option) |
| `dr2c_read_objects` | Active map objects with `id / itemtype / x / y` |
| `dr2c_wait_phase` | Wait for a phase, returning `timed_out` on expiry |

### 2.3 Input and flow (8)

| Tool | Purpose |
| --- | --- |
| `dr2c_key` | Send `z/x/enter/space/esc/up/down/left/right`, optionally repeated |
| `dr2c_hover` | Hover at client-area coordinates without moving the real cursor or clicking |
| `dr2c_click` | Real left click at client-area coordinates; brings the window forward and refuses when occluded |
| `dr2c_advance` | Advance event cards with Z; hovers the first button when stuck |
| `dr2c_flow` | Advance by phase to `cards / road / mission / camp` with step checks |
| `dr2c_resume` | Return from "in mission, paused" to combat; falls back to clicking play |
| `dr2c_quit_to_menu` | Quit the run to the main menu; **backs up saves before acting** and returns the snapshot path |
| `dr2c_hotkey` | Send `Ctrl+0`..`Ctrl+9`, supporting multiple keys at once |

### 2.4 Console and logs (2)

| Tool | Purpose |
| --- | --- |
| `dr2c_console` | Send 1..N in-game console commands and return new errors |
| `dr2c_log_tail` | Read the log tail; `errors_only=true` shows interpreter errors only |

### 2.5 Saves (3)

| Tool | Purpose |
| --- | --- |
| `dr2c_backup_saves` | Save snapshot + SHA256 + metadata |
| `dr2c_restore_saves` | Verify and restore a snapshot (game must be closed), by tag or directory path |
| `dr2c_list_backups` | List existing snapshots |

<a id="prerequisites"></a>

## 3. Prerequisites

| Item | Requirement |
| --- | --- |
| OS | Windows 10 / 11 |
| Python | 3.9+ (tested on 3.11) |
| Dependency | `Pillow` (screenshots, console-open detection, phase visual checks) |
| Game | Steam (Windows) copy of *Death Road to Canada* (AppID `252610`) |
| Trainer script | `hack.df` installed in the game directory, version matching this tool layer |
| Runtime | Steam client signed in; the game window can be created |
| Resolution | Input coordinates were calibrated at 1280×720 client area; other resolutions need recalibration |

> **Target game version:** `JUN-20-2024.10.25`. Full verification was done on this build only; other versions are not guaranteed.

<a id="install"></a>

## 4. Installation and MCP client registration

1. Clone the repository; the repository root is `<MCP_DIR>`.
2. Install the dependency:

   ```powershell
   python -m pip install pillow
   ```

3. Self-check (the game does not need to be running):

   ```powershell
   cd <MCP_DIR>
   python cli.py status
   ```

4. Add this entry to your MCP client's configuration file (the field name is `mcpServers`; config paths differ by client, the structure is the same):

   ```json
   "dr2c": {
     "command": "python",
     "args": ["C:\\path\\to\\dr2c-mcp\\server.py"],
     "env": {
       "PYTHONUTF8": "1",
       "PYTHONIOENCODING": "utf-8"
     }
   }
   ```

   Any MCP-capable client can connect this way. If paths or encoding are problematic, point `command` to `run-dr2c-mcp.cmd` instead.

5. Reload the client or reopen the session; the tool list should show 23 `dr2c_*` tools.

<a id="cli"></a>

## 5. Command line usage

MCP tools and the CLI share the same implementation for manual reproduction and troubleshooting:

```powershell
cd <MCP_DIR>
python cli.py status
python cli.py phase --shot
python cli.py state --include all
python cli.py objects --limit 20
python cli.py advance --max-steps 8
python cli.py flow mission --max-seconds 90
python cli.py wait mission --timeout 60
python cli.py key z
python cli.py hover 334 420
python cli.py click 1196 59
python cli.py console "team-count print"
python cli.py hotkey 1 2 3
python cli.py backup --tag before-test
python cli.py restore before-test
python cli.py shot --name menu.png
python cli.py log --lines 40 --errors
python cli.py launch --wait 90
python cli.py quit
python cli.py close --wait 20
```

<a id="limits"></a>

## 6. Known limitations

| Limitation | Behavior and workaround |
| --- | --- |
| **Camp cannot be identified automatically** | Campsites and ordinary missions share `location=1`, and the script layer has no region-name getter. `dr2c_flow camp` returns `needs_manual` and requires visual confirmation. |
| **Fatigue is unreadable on the road** | `fatigue` is only available inside missions. It was removed from the road-phase batch read to avoid failing the whole group. |
| **Only the latest road text can be read** | The game script layer exposes only the last scrolling line; the external hook reads the same single pointer, so three lines on screen cannot all be captured. |
| **Console typing has races** | A 20 ms per-character delay is stable; characters can still be dropped occasionally, but Shift-required symbols are paced more slowly and covered by read-back verification. Other commands must verify side effects themselves. `ok=true` means the command was delivered, not that the effect was verified. |
| **Steam cold start may time out** | `launch` returning `ok=false` only means the window did not appear within budget; the game may still start later. Check `dr2c_phase` before retrying. |
| **`quit` deletes the run save** | Quitting inside a mission uses the game's own "QUIT AND DELETE SAVE", so current-run progress is deleted. The tool backs up automatically before acting and returns the snapshot path for `restore`. Quitting on the road keeps the save. |
| **New game requires manual steps** | Character creation has no script API; save-slot names also need visual confirmation. |
| **Event title and body are not structured** | The script layer has no getters; use screenshots. `read_event` returns state and current options only. |
| **Trainer panel UI is not covered** | The panel is a separate WinForms program; this tool layer does not drive its buttons. Panel automation needs a separate solution. |

<a id="safety"></a>

## 7. Safety

| Boundary | Behavior |
| --- | --- |
| **Game memory and injection** | No game memory writes, no DLL loading, no process memory modification, no executable patching. The only process-memory read is the road-text hook, which reads a single text pointer (`_last_blurbtxt`, 128 bytes). |
| **Reading path** | Readings use the game's own console: commands are posted to the game window via `PostMessage` and executed by the game's script layer, which writes `key=value`; the tool layer only reads the result file. The console briefly opens and closes, and the game may pause automatically — this is expected. |
| **Write scope** | Screenshots, logs and snapshots go to `.artifacts\`. The save directory only receives temporary probe files (`mcp_probe.df` / `mcp_*.txt`) that are deleted after reading. The game installation directory is never written, and `hack.df` and panel files are not modified. |
| **Backup and restore** | `backup_saves` creates snapshots with SHA256; `restore_saves` requires the game to be closed, verifies before restoring and re-checks afterwards. `quit_to_menu` backs up before quitting. |
| **Window focus** | `click` performs a real mouse click and brings the game window forward; `hover` does not move the real cursor. Do not use the same machine interactively while automation is running. |
| **Network** | No network communication: the service talks to the MCP client over local stdio; it uploads nothing and calls no external APIs. |

<a id="version"></a>

## 8. Target version and address fallback

This tool layer was verified on build **`JUN-20-2024.10.25`**. Game updates may change window structure, phase detection or addresses. If resolution fails, only the road-text hook is affected; phase and reading tools keep working.

<details>
<summary><strong>Resolution order (advanced)</strong></summary>

The road-text hook does not hard-code an address; it resolves in this order:

1. **Cache**: RVA keyed by `prog.exe` size + modification time; invalidated after a game update.
2. **COFF symbol table**: not usable in this build; the branch is kept for future compatibility.
3. **Marker scan**: send a unique string through the console, search the module image for it, and subtract the module base to get the RVA (`0x4CE860` on the verified machine).
4. **Manual fallback**: `--rva 0x...` to set it directly, `--print-address` to resolve without reading.

After a game update, run `--print-address` once to re-check.

</details>

<a id="license"></a>

## 9. License and disclaimer

- This project is released under the **MIT License**; see the `LICENSE` file in the repository root. Use, modification and redistribution are governed by the MIT terms. The Trainer and its repository remain under their own licenses.
- This is an **unofficial tool** and is not affiliated with or endorsed by the developers or publishers of *Death Road to Canada* or by Steam. Game names, trademarks and assets belong to their respective owners.
- The tool is provided "as is", without any express or implied warranty, including merchantability or fitness for a particular purpose. Game updates, system differences or misuse may break it or cause save loss.
- Back up your saves before use. `restore` overwrites the current save, and `quit` inside a mission deletes current-run progress.
- Use this tool only for personal testing, research and automation, in compliance with the game's license agreement and applicable law. Do not use it to harm others or for destructive purposes.

---

<p align="center"><a href="#top">Back to top</a> · <a href="README.zh-CN.md">简体中文</a></p>
