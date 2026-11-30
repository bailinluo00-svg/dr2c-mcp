[English](README.md) · **简体中文**

<a id="top"></a>

<h1 align="center">Death Road to Canada · MCP 工具层</h1>

<p align="center">
  <em>本地 MCP 服务，用于可重复的测试与自动化。</em><br><br>
  <img alt="版本" src="https://img.shields.io/badge/version-0.1.0-2f6feb?style=flat-square">
  <img alt="游戏版本" src="https://img.shields.io/badge/game%20build-JUN--20--2024.10.25-6e7781?style=flat-square">
  <img alt="Python" src="https://img.shields.io/badge/python-3.9%2B-3776AB?style=flat-square">
  <img alt="平台" src="https://img.shields.io/badge/platform-Windows-0078D4?style=flat-square">
  <img alt="许可" src="https://img.shields.io/badge/license-MIT-2ea44f?style=flat-square">
</p>

**快速跳转：** [一览](#at-a-glance) · [这是什么](#about) · [工具](#tools) · [前置条件](#prerequisites) · [安装](#install) · [命令行](#cli) · [已知限制](#limits) · [安全](#safety) · [版本](#version) · [许可](#license)

<a id="at-a-glance"></a>

## 一览

| 项 | 内容 |
| --- | --- |
| 版本 | `v0.1.0` |
| 目标游戏版本 | `JUN-20-2024.10.25` |
| 工具数量 | **23 个**，分五个功能组 |
| 运行环境 | Windows 10 / 11 · Python 3.9+ |
| 配套 | 已安装为游戏内 `hack.df` 脚本的 Trainer |
| 许可 | MIT |

<a id="about"></a>

## 1. 这是什么

本工具层是一个本地 **MCP（Model Context Protocol）服务**，让 AI agent 在《Death Road to Canada》中做可重复的测试与自动化：

- 读取当前阶段、队伍、载具、武器槽与地图物体；
- 推进事件卡、进入任务、暂停与恢复；
- 备份与还原存档；
- 为测试脚本提供结构化结果，而不是“截图 + 人眼判断”。

它配套 **Trainer**（游戏内 `hack.df` 脚本）使用，但**本身不是 Trainer**，也不包含游戏本体、素材或任何游戏文件。没有安装 Trainer 时，部分热键与面板相关能力不可用。

> **适用边界：** 这是一个面向开发者与测试者的工具层，不是面向普通玩家的开箱产品，也不承诺“全版本可用”。

<a id="tools"></a>

## 2. 工具（23 个，按功能分组）

| 分组 | 覆盖内容 | 数量 |
| --- | --- | ---: |
| 运行状态与取证 | 状态、启动、关闭、截图 | 4 |
| 阶段与读数 | 阶段判定、状态、批量读、事件、物体、等待 | 6 |
| 输入与流程 | 按键、悬停、点击、事件卡、流程、恢复、退出、热键 | 8 |
| 控制台与日志 | 控制台命令、日志尾部 | 2 |
| 存档 | 备份、还原、列出 | 3 |
| **合计** | | **23** |

### 2.1 运行状态与取证（4）

| 工具 | 作用 |
| --- | --- |
| `dr2c_status` | 进程 / 窗口 / PID、Trainer 脚本版本、存档目录、`gstats` 哈希、日志路径 |
| `dr2c_launch` | 通过 Steam 启动游戏并等待窗口；命令返回后游戏进程仍存活 |
| `dr2c_close` | 关闭游戏；`force=true` 时强制结束 |
| `dr2c_screenshot` | 截取游戏客户区 PNG，返回路径与图片 |

### 2.2 阶段与读数（6）

| 工具 | 作用 |
| --- | --- |
| `dr2c_phase` | 当前阶段、是否在游戏内、判定依据与建议下一步（唯一权威阶段来源） |
| `dr2c_read_state` | 队伍 / 任务、底盘 / 引擎、角色血量与士气、A/B/C 武器槽 |
| `dr2c_read_all` | 一次控制台往返取回阶段信号 + 载具 + 主控角色 + 武器槽，并返回耗时 |
| `dr2c_read_event` | 事件可读状态（`game_state` / `mission` / `cyoa_active` / 周期 / 当前选项） |
| `dr2c_read_objects` | 当前地图活动物体的 `id / itemtype / x / y` |
| `dr2c_wait_phase` | 等待指定阶段，超时返回 `timed_out` |

### 2.3 输入与流程（8）

| 工具 | 作用 |
| --- | --- |
| `dr2c_key` | 投递 `z/x/enter/space/esc/up/down/left/right`，可重复 |
| `dr2c_hover` | 客户区坐标悬停，不移动真实光标、不点击 |
| `dr2c_click` | 客户区坐标真实左键点击；会置前窗口，被遮挡时拒绝执行 |
| `dr2c_advance` | 自动按 Z 推进事件卡，卡住时自动悬停第一个按钮 |
| `dr2c_flow` | 按阶段推进到 `cards / road / mission / camp`，逐步复核 |
| `dr2c_resume` | 从“任务中·暂停”回到战斗，ESC 无效时退回点播放键 |
| `dr2c_quit_to_menu` | 退出当前局回主菜单；**动作前自动备份存档**，返回快照路径 |
| `dr2c_hotkey` | 投递 `Ctrl+0`~`Ctrl+9`，支持一次多个键 |

### 2.4 控制台与日志（2）

| 工具 | 作用 |
| --- | --- |
| `dr2c_console` | 发送 1..N 条游戏控制台命令，返回本次新增错误 |
| `dr2c_log_tail` | 读取日志尾部；`errors_only=true` 只看解释器错误 |

### 2.5 存档（3）

| 工具 | 作用 |
| --- | --- |
| `dr2c_backup_saves` | 存档快照 + SHA256 + 元数据 |
| `dr2c_restore_saves` | 校验并还原快照（要求游戏已关闭），支持 tag 或目录路径 |
| `dr2c_list_backups` | 列出已有快照 |

<a id="prerequisites"></a>

## 3. 前置条件

| 项 | 要求 |
| --- | --- |
| 操作系统 | Windows 10 / 11 |
| Python | 3.9+（验证环境 3.11） |
| 依赖 | `Pillow`（截图、控制台开关检测、阶段视觉判定） |
| 游戏 | Steam（Windows）版《Death Road to Canada》（AppID `252610`） |
| Trainer 脚本 | 游戏目录已安装 `hack.df`，版本与工具层匹配 |
| 运行环境 | Steam 客户端已登录；游戏窗口可正常创建 |
| 分辨率 | 输入坐标按 1280×720 客户区校准，其它分辨率需重新校准 |

> **目标游戏版本：** `JUN-20-2024.10.25`。仅在上述版本做过完整验证；其它版本不保证可用。

<a id="install"></a>

## 4. 安装与注册到 MCP 客户端

1. 克隆仓库后，仓库根目录即 `<MCP_DIR>`。
2. 安装依赖：

   ```powershell
   python -m pip install pillow
   ```

3. 自检（不需要先启动游戏）：

   ```powershell
   cd <MCP_DIR>
   python cli.py status
   ```

4. 在 MCP 客户端的配置文件中加入下面的条目（字段名为 `mcpServers`；不同客户端的配置文件路径不同，结构一致）：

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

   任何支持 MCP 的客户端都可以这样接入；路径或编码有问题的环境，可把 `command` 指向 `run-dr2c-mcp.cmd`。

5. 重载客户端或重开会话，工具列表应出现 23 个 `dr2c_*` 工具。

<a id="cli"></a>

## 5. 命令行用法

MCP 工具与命令行调用同一份实现，便于人工复现与排查：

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

## 6. 已知限制

| 限制 | 表现与规避 |
| --- | --- |
| **营地不可自动识别** | 营地与普通任务同属 `location=1`，脚本层没有区域名 getter；`dr2c_flow camp` 返回 `needs_manual`，只能截图人工确认。 |
| **道路阶段读不到疲劳** | `fatigue` 只在任务内可读；道路阶段从批量读中移除，避免拖垮整组读取。 |
| **道路文本只能读最新一条** | 游戏脚本层只暴露最后一条滚动文本；外部钩子也只读这一个指针，三行同屏时无法取回全部。 |
| **控制台逐字投递存在竞态** | 20ms/字符的间隔稳定；仍可能偶发丢字，但需要 Shift 的符号已单独放慢投递并加回读校验；其它命令需自行比对副作用。`ok=true` 只代表命令已投递，不代表效果已验证。 |
| **Steam 冷启动可能超时** | `launch` 返回 `ok=false` 只代表窗口没在预算内出现，游戏可能随后自行启动；重试前先用 `dr2c_phase` 确认。 |
| **`quit` 会删档** | 任务内退出走的是游戏自带的“QUIT AND DELETE SAVE”，本局进度会被删除；工具会在动作前自动备份并返回快照路径，可用 `restore` 还原。道路上退出保留存档。 |
| **新建游戏需人工完成** | 角色创建没有脚本 API；选档槽位名也需要看截图确认。 |
| **事件标题与正文不可结构化读取** | 脚本层没有 getter，只能截图查看；`read_event` 返回的是状态与当前选项。 |
| **不覆盖 Trainer 面板 UI** | 面板是独立 WinForms 程序，本工具层不驱动面板按钮；面板侧操作需另行自动化。 |

<a id="safety"></a>

## 7. 安全说明

| 边界 | 行为 |
| --- | --- |
| **游戏内存与注入** | 不写游戏内存、不加载 DLL、不修改进程内存、不 patch 可执行文件。唯一的进程内存读取是道路文本钩子，只读一个文本指针（`_last_blurbtxt`，128 字节）。 |
| **读数路径** | 读数走游戏自带控制台：通过 `PostMessage` 向游戏窗口投递命令，由游戏自身脚本层输出 `key=value`，工具层只读结果文件；控制台会短暂开关，游戏可能自动暂停，这是正常现象。 |
| **写入范围** | 截图、日志、快照写入 `.artifacts\`；存档目录只写临时探针文件（`mcp_probe.df` / `mcp_*.txt`），读完即删；不写游戏安装目录，不改 `hack.df` 与面板文件本身。 |
| **备份与还原** | `backup_saves` 生成快照并记录 SHA256；`restore_saves` 要求游戏已关闭，还原前校验、还原后复核。`quit_to_menu` 会在退出前自动备份。 |
| **窗口焦点** | `click` 使用真实鼠标点击，会把游戏窗口置前；`hover` 不移动真实光标。自动化运行期间不要同时操作同一台机器。 |
| **网络** | 无网络通信：服务通过本地 stdio 与 MCP 客户端通信，不上传数据、不访问外部接口。 |

<a id="version"></a>

## 8. 目标版本与地址解析兜底

本工具层在 **`JUN-20-2024.10.25`** 构建上完成验证；游戏更新后，窗口结构、阶段判定或地址都可能变化。若地址解析失败，只影响道路文本钩子；阶段与读数工具仍可正常使用。

<details>
<summary><strong>解析顺序（进阶）</strong></summary>

道路文本钩子的地址不硬编码，按以下顺序解析：

1. **缓存**：按 `prog.exe` 的大小 + 修改时间记录 RVA，游戏更新后自动失效；
2. **COFF 符号表**：本构建的符号块不可用，保留该分支仅为将来兼容；
3. **标记扫描**：通过控制台发一条唯一文本，在模块镜像内搜索该文本，命中地址减模块基址得到 RVA（验证机为 `0x4CE860`）；
4. **手动兜底**：`--rva 0x...` 直接指定，`--print-address` 只解析不读取。

游戏换版本后，建议先跑一次 `--print-address` 复核。

</details>

<a id="license"></a>

## 9. 许可与免责

- 本项目以 **MIT 许可**发布，许可证全文见仓库根目录的 `LICENSE` 文件。使用、修改与再分发请遵循 MIT 条款；Trainer 本体及其仓库仍按各自许可证执行。
- 本项目为**非官方工具**，与《Death Road to Canada》的开发商、发行商及 Steam 无隶属或背书关系；游戏名称、商标与素材归各自权利人所有。
- 工具按“现状”提供，不附带任何明示或暗示担保，包括适销性与特定用途适用性；游戏更新、系统差异或使用方式不当都可能造成失效或存档损失。
- 使用前请自行备份存档；`restore` 会覆盖当前存档，`quit` 在任务内会删除本局进度。
- 请仅将本工具用于个人测试、研究与自动化，遵守游戏许可协议与当地法律；不得用于侵害他人权益或破坏性用途。

---

<p align="center"><a href="#top">回到顶部</a> · <a href="README.md">English</a></p>
