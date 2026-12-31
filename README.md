# LoomCast

[English](#english) · [简体中文](#简体中文) · [Windows guide](packaging/USER_GUIDE.txt) · [Calibration example](docs/examples/synthetic_character_calibration/README.md)

[Illustrated guide / 图文教程](https://iifaneo.github.io/LoomCast/) · [Video tutorial / B 站视频](https://www.bilibili.com/video/BV1ta2sznEBm)

> **Video update** · Some controls and steps have changed since the video was recorded. In v0.4.4, use `1`, `2` and `3` for Perspective, Structure and Planes. The former top marker layer has been removed.
>
> **视频更新说明** · 视频中的部分界面和操作已有更新。v0.4.4 移除了最上方的「定位」层，现在用 `1`、`2`、`3` 分别开关透视、结构和切面。

## English

LoomCast turns a 3D pose and camera into drawing guides. Rotate a head, hand or figure in a floating window, adjust perspective and drag the result into your painting app. You can also fit a character to measurements from several views. A character's shape is stored in a Digital Node Archive (DNA).

### Start drawing

1. **Windows x64** — extract the whole ZIP and open `LoomCast.exe`. Keep the editor, CLI and resource folders together. The bundle includes its own runtime. With the Python package, run `loomcast ui`.
2. **Choose a language** — click `EN` or `中文` at the left end of the toolbar, or press `Ctrl+Shift+L`. The button names the language you can switch to. A Chinese system starts in Chinese. Other systems start in English. The canvas and full editor remember the choice per workspace.
3. **Frame the subject** — press `Tab` and choose `base_female` or `base_male`. Left-drag to orbit, Shift-drag to pan, Alt-drag to roll and scroll to zoom. Right-drag moves the floating window. Use `Ctrl+wheel` to change opacity.
4. **Select the guides** — in v0.4.4 the three layers from bottom to top are **Perspective**, **Structure** and **Planes**. Toggle them with `1`, `2` and `3`. Alt-click a layer to isolate it or restore the previous selection. The former top marker layer is gone and `4` is unused. Calibration and anchor queries still work.
5. **Export** — right-click the blue drag handle to select a format, then drag to your drawing app. `Ctrl+E` opens quick export and `Ctrl+C` copies a transparent image. `Ctrl+Shift+T` toggles always on top. For a temporary overlay, press `Ctrl+Shift+O`. Press the same shortcut again to regain control.

| Choose | What you get |
| --- | --- |
| Layered PSD | `guides.psd` with three editable guide layers and optional paper underneath |
| Split SVG | `01-Perspective.svg`, `02-Structure.svg` and `03-Planes.svg` at the same size |
| Layered SVG | `guides.svg` with three named groups. Some apps keep all groups in one vector layer |
| PNG | `guides.png` as a single raster image |

### Install and connect

Use the [latest public release](https://github.com/iifaneo/LoomCast/releases) or the installers below. Review the script for your platform before running it. To try a local build, use its ZIP or the source commands below. The public installer follows published releases.

**Windows x64** verifies SHA-256, installs under `%LOCALAPPDATA%\LoomCast\app`, adds the app to PATH, creates shortcuts and prints MCP configuration.

```powershell
irm https://raw.githubusercontent.com/iifaneo/LoomCast/main/install.ps1 | iex
```

**macOS and Linux** use the Python package with Qt, CLI and MCP.

```bash
curl -fsSL https://raw.githubusercontent.com/iifaneo/LoomCast/main/install.sh | bash
```

Run these commands in an extracted Windows bundle. With the Python package, replace `.\loomcast-cli.exe` with `loomcast`. Use a fresh output name each time.

```powershell
.\loomcast-cli.exe doctor
.\loomcast-cli.exe dna list
.\loomcast-cli.exe project --dna base_female --model portrait --lens two_point --name first_portrait
.\loomcast-cli.exe atlas --out-name landmarks
```

The GUI, CLI and MCP server share `%LOCALAPPDATA%\LoomCast\workspace` on Windows and `~/.loomcast/workspace` on macOS and Linux. Change it with `--workspace` or `LOOMCAST_WORKSPACE`. Use one live canvas per workspace. Open the canvas yourself before connecting if you want it to stay open when your AI client disconnects.

To connect an agent, copy the `mcpServers.loomcast` entry from `doctor` into your client's MCP configuration. Call `stage_get` to check the session or `stage_set(auto_launch=true)` to start the canvas. The server exposes 23 tools, 13 resources and four prompts over stdio or token-authenticated loopback HTTP. The Windows bundle finds its sibling canvas automatically.

### Calibrate a character

Press `Ctrl+Shift+C`. Load a reference or import the [86° sample](docs/examples/synthetic_character_calibration/step1_yaw86_register.json), then run **Trial fit**. The sample shows an **18.24 px** alignment error at `RightTragus` in view 2. Correcting the second camera to 90° restores the intended synthetic view. Check alignment before changing anatomy.

Choose `LeftMouthCorner` or `RightMouthCorner` to see the projected point. Left and right follow the neutral front view on the page and stay fixed as the head turns. Check mirrored images. During import, choose a side for an old `MouthCorner` measurement and resolve any duplicates. Canceling keeps your draft.

The two built-in characters are read-only. Save a copy to edit. DNA node names such as `Head.JawAngle`, projected landmarks, camera identifiers and exported layer names use English in both UI languages. Older Chinese identifiers are accepted when reading archives, scenes, measurements and presets. Opening older data leaves the source file intact. Save a new copy if you need to keep using an older version.

The [StarMist walkthrough](docs/examples/synthetic_character_calibration/README.md) covers three fitting passes, an audit and export. The [fitting skill](.agents/skills/fit-head-neck-dna/SKILL.md) explains the six-stage solver, seven safeguards, conditioning checks and gaze recovery. The same material is available through five `loomcast://guides/*` resources.

### Build from source

Use Python 3.10 or later. These PowerShell commands assume a repository checkout. Building the Windows bundle also requires Visual Studio 2022 C++ tools and a Windows SDK.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,build]"
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -X utf8 -m pytest --basetemp=.work/pytest-tmp -v
Remove-Item Env:QT_QPA_PLATFORM
.\.venv\Scripts\python.exe -X utf8 docs\examples\synthetic_character_calibration\run_example.py --out .work\starmist
.\packaging\build_portable.ps1
.\install.ps1 -LocalZip .\dist\LoomCast-0.4.4-win-x64.zip -InstallDir .work\test-install\app -NoPath -NoShortcut
```

Set `LOOMCAST_PURE_PYTHON=1` to skip extension builds or `LOOMCAST_REQUIRE_NATIVE=1` to require acceleration. `LOOMCAST_DESKTOP_EXE` accepts an absolute path to the Windows canvas.

[Design](docs/PRD.md) · [Roadmap](docs/ROADMAP.md) · [Performance](docs/PERFORMANCE.md) · [Development log](docs/DEVLOG.md) · [DNA terms](docs/DNA_LICENSE.md) · [MIT license](LICENSE)

The desktop interface dynamically links PySide6-Essentials under LGPLv3. The Windows bundle includes third-party notices.

## 简体中文

LoomCast 把三维人物的姿态和镜头转换成绘画辅助线。你可以在悬浮窗里旋转头像、手部或人体，调整透视，再把辅助线拖进绘画软件。也可以用多张参考图校准角色，参数保存在 DNA（Digital Node Archive）文件里。

### 快速上手

[在线图文教程](https://iifaneo.github.io/LoomCast/) · [B 站视频教程](https://www.bilibili.com/video/BV1ta2sznEBm)（视频中的部分操作已有更新，请以本页说明为准。）

1. **启动**。Windows x64 用户解压整个压缩包后双击 `LoomCast.exe`。编辑器、命令行程序和资源目录需要放在一起。便携包已包含运行环境。安装 Python 版后可运行 `loomcast ui`。
2. **切换语言**。点击工具栏左端的 `EN` 或 `中文`，也可以按 `Ctrl+Shift+L`。按钮显示可切换到的语言。首次启动时，中文系统使用中文，其他系统使用英文。画布和完整编辑器共用当前工作区的语言设置。
3. **选择视角**。按 `Tab` 打开控制台，选择基础女 `base_female` 或基础男 `base_male`。左键拖动旋转，按住 Shift 拖动平移，按住 Alt 拖动滚转，滚轮缩放。右键拖动移动窗口，`Ctrl+滚轮` 调整透明度。
4. **选择图层**。v0.4.4 移除了原来最上方的「定位」层。现在从下到上是**透视、结构、切面**，用 `1`、`2`、`3` 分别开关。按住 Alt 点击图层可独显，再次操作恢复。数字键 `4` 已停用。校准标点、报告和锚点查询仍然可用。
5. **导出**。右键蓝色拖出按钮选择格式，再拖进绘画软件。`Ctrl+E` 打开快捷导出栏，`Ctrl+C` 复制透明图片，`Ctrl+Shift+T` 切换置顶。用 `Ctrl+Shift+O` 开启临时穿透叠图，再按一次恢复操作。

| 格式 | 结果 |
| --- | --- |
| 分层 PSD | `guides.psd` 含三个可编辑辅助线图层，选用纸底时最下方另加一层 |
| 拆分 SVG | 三个等尺寸文件 `01-Perspective.svg`、`02-Structure.svg`、`03-Planes.svg` |
| 分层 SVG | `guides.svg` 含三个命名组，部分软件会把三组放入同一矢量层 |
| PNG | `guides.png` 合成参考图 |

### 安装与联动

可以使用[公开发行版](https://github.com/iifaneo/LoomCast/releases)或上方的[分平台安装命令](#install-and-connect)。运行前请先核对脚本。在线安装器跟随已发布版本，体验本地构建请直接解压对应 ZIP。Windows 安装脚本会校验 SHA-256，安装至 `%LOCALAPPDATA%\LoomCast\app`，配置 PATH 和快捷方式并输出 MCP 配置。macOS 与 Linux 使用 Python 包。

在便携版目录中运行 `.\loomcast-cli.exe doctor` 自检，把输出中的 `mcpServers.loomcast` 配置复制到客户端。Python 版可运行 `loomcast doctor`。调用 `stage_get` 查看当前状态，或用 `stage_set(auto_launch=true)` 启动画布。MCP 提供 23 个工具、13 个资源和 4 个提示模板，支持 stdio 和仅限本机回环的令牌鉴权 HTTP。

画布、CLI 和 MCP 共用工作区。Windows 默认为 `%LOCALAPPDATA%\LoomCast\workspace`，macOS 和 Linux 默认为 `~/.loomcast/workspace`。可用 `--workspace` 或 `LOOMCAST_WORKSPACE` 修改。每个工作区同时只开一个画布。希望断开 AI 后保留窗口时，请先手动启动程序再连接。

### 校准角色

按 `Ctrl+Shift+C` 打开校准，载入参考图，或导入[侧脸偏差样例](docs/examples/synthetic_character_calibration/step1_yaw86_register.json)后点「试算」。第 2 张的右耳屏 `RightTragus` 会偏 **18.24 px**。把样例的第 2 张镜头转回 90° 后再试算，检查留出点误差。实际使用时先核对镜头与标点，再调整角色结构。

选择「左嘴角」或「右嘴角」可以查看投影黄圈。左右按中性正面的画纸方向确定，转头后名称不变，镜像图请先核对。导入旧「嘴角」测量时需要选边，有同侧记录时可选择保留哪一项。取消导入会保留当前草稿。

两个内置角色只读，需要修改时请保存副本。切换界面语言不改变文件里的英文标识，例如 `Head.JawAngle`、`LeftMouthCorner`。旧中文角色档案、场景、测量和预设仍可读取，打开时原文件保持不变。如需与旧版共用，建议另存。

[星岚合成示例](docs/examples/synthetic_character_calibration/README.md)介绍三轮校准、审计和导出。[英文拟合 Skill](.agents/skills/fit-head-neck-dna/SKILL.md)及五个 `loomcast://guides/*` 资源说明六阶段求解、七条防耦合约束、病态检测与视线反解。

### 开发与许可

[源码构建步骤](#build-from-source)需要 Python 3.10 或更高版本。Windows 打包另需 Visual Studio 2022 C++ 工具及 Windows SDK。`LOOMCAST_PURE_PYTHON=1` 可跳过扩展构建，`LOOMCAST_REQUIRE_NATIVE=1` 要求启用加速。`LOOMCAST_DESKTOP_EXE` 可指定画布的绝对路径。

[中文图文教程](https://iifaneo.github.io/LoomCast/) · [设计文档](docs/PRD.md) · [更新规划](docs/ROADMAP.md) · [性能实测](docs/PERFORMANCE.md) · [开发日志](docs/DEVLOG.md) · [DNA 授权](docs/DNA_LICENSE.md) · [MIT 许可](LICENSE)

桌面界面动态链接 LGPLv3 许可的 PySide6-Essentials。Windows 便携包附带第三方声明。
