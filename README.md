# LoomCast

[English](README.en.md) · [在线图文教程](https://iifaneo.github.io/LoomCast/) · [DNA 授权说明](docs/DNA_LICENSE.md) · [MIT License](LICENSE)

> **在线图文教学**：https://iifaneo.github.io/LoomCast/

LoomCast 是一个跨主流绘画软件的三维人物辅助线引擎、分图层矢量/PSD 导出器、PureRef 形态独立悬浮窗、**AI 辅助多视角 DNA 拟合引擎**与双向联动 MCP Server。

## 一句话安装全部功能（推荐）

不用再挑版本、不用装 Python、不用手动配环境变量。直接对你的 AI Agent（Cursor、Trae、Windsurf、Antigravity、Claude Code 等）说：

> **帮我安装 GitHub 上的 LoomCast**

### 给 AI Agent / 命令行的一键安装指令

- **Windows x64（全功能一体包，无需 Python）** — 自动安装并加入 `PATH`、创建快捷方式、校验 SHA-256、运行自检并输出标准 MCP 配置 JSON：
  ```powershell
  irm https://raw.githubusercontent.com/iifaneo/LoomCast/main/install.ps1 | iex
  ```
- **macOS / Linux（全功能 Python 包：含 UI + CLI + MCP）**：
  ```bash
  curl -fsSL https://raw.githubusercontent.com/iifaneo/LoomCast/main/install.sh | bash
  ```

### Agent 完成清单（3 步）

1. 执行上面对应系统的单行安装脚本。
2. 将脚本末尾（或 `loomcast-cli doctor` / `loomcast doctor`）输出的 `mcpServers.loomcast` JSON 注册到当前 Agent / IDE 的 MCP 配置中。
3. 提示用户完成（或调用 `stage_set(auto_launch=true)` 启动悬浮窗并验证连通）。

## 只有一个完整版包含什么

安装完成后，**所有功能开箱即用**，默认统一共享同一个用户工作区（Windows：`%LOCALAPPDATA%\LoomCast\workspace`；macOS/Linux：`~/.loomcast/workspace`）：

- **Windows 原生轻量悬浮画布 (`LoomCast.exe`)**：11.7 MiB 空闲内存、75ms 启动；无边框、全局置顶（`Ctrl+Shift+T`）、透明度调节（`Ctrl+滚轮`）、鼠标穿透叠图（`Ctrl+Shift+O`）、控制台（`Tab`）、参考图可视化校准（`Ctrl+Shift+C`）、快捷导出（`Ctrl+E`）与原生拖出把手。
- **按需无缝衔接的 Qt 完整编辑器 (`LoomCastEditor.exe`)**：复杂拟合、特殊镜头和已有角色写回自动切换至完整编辑器，收起面板且场景兼容时自动返回轻量画布。
- **内置命令行与离线定位图谱 (`loomcast-cli.exe` / `loomcast`)**：`doctor` 自检与 MCP 配置生成、`dna` 管理/审计、`project` 分图层导出、`fit` 多视角拟合、`atlas` 离线单文件 HTML 头颈定位图谱，无需单独安装 Python。
- **双向联动 MCP Server v0.4.2（23 个工具 / 13 个资源 / 4 个 Prompt）**：支持 `stdio` 与仅限本机回环 Bearer Token 鉴权的 `streamable-http`；内置 MCP 自动识别同目录 `LoomCast.exe` 并自动共享默认工作区与本地 IPC（`127.0.0.1` + Bearer Token），无需手动配置 `LOOMCAST_DESKTOP_EXE`。
  - *提示*：部分 Windows MCP 客户端在会话断开时会一并关闭它自动启动的子进程；希望断开 AI 后保留画布，请先双击 `LoomCast.exe` 再连接 MCP。
- **四套一等公民导出 (`loomcast.render`)**：`guides.svg`（4 层命名矢量 SVG）· `layers/01-透视.svg` ~ `04-定位.svg`（CSP 多矢量层）· `guides.psd`（4 层命名 RGBA PSD + PackBits RLE）· `guides.png`（透明/纸底、局部放大、锚点标签与图例）。
- **多视角 DNA 拟合引擎与内置拟合 Skill**：6 阶段有界阻尼 Gauss-Newton 管线、7 条防耦合硬红线（`COUPLING_VIOLATION`）、SVD 病态检测（`ILL_CONDITIONED_FIT`）、2/3-DoF 视线反解（`fit_gaze`）；配套独立 Agent Skill（`.agents/skills/fit-head-neck-dna/`）并已将全部 5 篇拟合规范暴露为 `loomcast://guides/*` MCP 资源（`head-neck-spec`、`fitting-workflow`、`fitting-methodology`、`eye-fitting`、`measurements-and-reports`）。

实测性能与复现方法详见 [docs/PERFORMANCE.md](docs/PERFORMANCE.md)。

## 开发者 / 从源码构建

```powershell
# 创建开发与测试环境（已默认包含 PySide6-Essentials、CLI、MCP 与测试工具）
.\.venv\Scripts\python.exe -m pip install -e ".[dev,build]"

# 运行全量测试
$env:QT_QPA_PLATFORM="offscreen"
.\.venv\Scripts\python.exe -X utf8 -m pytest --basetemp=.work/pytest-tmp -v

# 在 Windows x64 上构建全功能一体包（需 Visual Studio 2022 C++ 工具和 Windows SDK）
# 输出至 dist\LoomCast-0.4.2-win-x64\、ZIP 与 SHA-256 校验文件
.\packaging\build_portable.ps1

# 本地测试一键安装脚本（不改 PATH 与快捷方式）
.\install.ps1 -LocalZip .\dist\LoomCast-0.4.2-win-x64.zip -InstallDir .work\test-install\app -NoPath -NoShortcut

# 运行公开原创合成角色校准示例（星岚 / StarMist）
.\.venv\Scripts\python.exe -X utf8 docs\examples\synthetic_character_calibration\run_example.py --out .work\example_check
```

可选环境变量：`LOOMCAST_WORKSPACE`（覆盖默认工作区）、`LOOMCAST_DESKTOP_EXE`（显式指定 `LoomCast.exe` 绝对路径）、`LOOMCAST_PURE_PYTHON=1`（源码安装跳过 C++ 扩展编译）、`LOOMCAST_REQUIRE_NATIVE=1`（强制校验加速模块可用）。

详细文档：
- 在线图文教程（从用户视角讲解全部功能入口）：https://iifaneo.github.io/LoomCast/
- 产品需求与设计：[docs/PRD.md](docs/PRD.md)
- DNA 模板与衍生数据授权：[docs/DNA_LICENSE.md](docs/DNA_LICENSE.md)
- 性能与内存实测：[docs/PERFORMANCE.md](docs/PERFORMANCE.md)
- 原创合成校准示例：[docs/examples/synthetic_character_calibration/README.md](docs/examples/synthetic_character_calibration/README.md)
- 开发日志：[docs/DEVLOG.md](docs/DEVLOG.md)
