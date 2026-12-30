# LoomCast

[English](README.en.md) · [使用教程](docs/TUTORIAL.md) · [画师使用指南](docs/ARTIST_GUIDE.md) · [DNA 授权说明](docs/DNA_LICENSE.md) · [MIT License](LICENSE)

LoomCast 是一个跨主流绘画软件的三维人物辅助线引擎、分图层矢量/PSD 导出器、PureRef 形态独立悬浮窗、**AI 辅助多视角 DNA 拟合引擎**与双向联动 MCP Server。

## Windows 便携版 0.4.0

完整解压 `LoomCast-0.4.0-win-x64.zip` 到新目录，双击 **`LoomCast.exe`**。保留同目录的 `LoomCastEditor.exe`、`_internal` 和 `geometry`。默认工作区为 `%LOCALAPPDATA%\LoomCast\workspace`，支持 `--workspace` 和 `LOOMCAST_WORKSPACE`。升级时请先退出旧版。

常用绘图操作直接在 Win32 画布内完成。按 `Tab` 调姿态和图层，按 `Ctrl+Shift+C` 校准，按 `Ctrl+E` 导出。工作区角色按需生成几何数据，较大的 PNG 和 PSD 分条输出。复杂拟合、特殊镜头和已有角色写回仍可使用完整编辑器。收起面板后，程序会在空闲且场景兼容时返回轻量画布。

源码命令 `loomcast ui` 和 `loomcast-ui` 默认启动 Qt 编辑器。在 Windows 设置 `LOOMCAST_DESKTOP_EXE` 后，两条命令均可启动轻量画布，启动器随后退出。测量桌面内存请使用便携包的主程序。详见[实测结果和复现方法](docs/PERFORMANCE.md)。

## v0.4 核心能力

- **Python 几何内核与可选 C++ 加速 (`loomcast.core`)**：无头可运行（零 GUI / `PySide6` 依赖）；支持 Digital Node Archive (223 必填 + 3 可选字段)、4 类模型（`头像`、`手部`、`半身`、`全身`）× 14 种镜头预设、8 组细节标记、左右眼开度与注视点投影，以及 `WorldGuideCache` 向量化重投影缓存。
- **单视角 PureRef 形态悬浮窗（Windows 原生画布与可选 Qt 编辑器）**：
  - 无边框、全局置顶（`Ctrl+Shift+T`）、窗口透明度（`Ctrl+滚轮`）、OS 级鼠标穿透叠图（`Ctrl+Shift+O`，临时核形专用）与屏幕边缘吸附。
  - 类 PureRef 手势、暗色微调控制台（`Tab`）、角度与 35mm 等效焦距 `12–200mm` ⇄ `FOV` 双向滑块（默认开启 **Dolly Zoom 锁定主体大小**）、6 套显示预设、4 层独立显隐/`Alt+点击` 独显/不透明度、12 支辅助笔细控、3 种遮挡模式、预设缩略图卡片管理。
  - **可视化校准模式（`Ctrl+Shift+C`）**：支持拖入参考图作半透明底图、交互式配准相机、画布点选标点（`observed`/`register`/`check`）、一键试算/反解视线、就地预览拟合前后叠图差异，并经乐观锁安全写入工作区 DNA 副本。
  - 原生跨软件 Drag-Out 拖出把手与快捷导出条（`Ctrl+E`）。
- **多视角拟合与离线定位图谱 (`fitting_service` / `overlay_renderer` / `atlas_exporter`)**：
  - 6 阶段有界阻尼 Gauss-Newton 拟合管线与 7 条防耦合硬红线（`COUPLING_VIOLATION`）、SVD 病态检测（`ILL_CONDITIONED_FIT`）、`fit_gaze` 2/3-DoF 视线反解与拟合诊断叠图 PNG。
  - 一键生成零依赖单文件离线交互式 HTML 头颈定位图谱（`loomcast atlas` / `generate_atlas`）。
- **四套一等公民导出 (`loomcast.render`)**：
  - `guides.svg`（单文件 4 层命名矢量 SVG）· `layers/01-透视.svg` ~ `04-定位.svg`（CSP 多矢量层）· `guides.psd`（4 层命名 RGBA PSD + PackBits RLE）· `guides.png`（透明/纸底、局部放大、锚点标签与图例）。
- **双向联动 MCP Server v0.4（23 个工具 / 9 个资源 / 4 个 Prompt）**：
  - 支持默认 `stdio` 与仅限本机回环 Bearer Token 鉴权的 `streamable-http`。
  - 通过 `127.0.0.1` + 随机 Bearer Token 本地 IPC 与运行中的悬浮窗同步。请让 MCP 与画布使用同一个工作区。

## 安装与 `uvx` 分发

只使用悬浮窗时，解压 Windows 便携包即可。需要 Python 接口、CLI 或 MCP 时，Windows x64 的 CPython 3.14 用户可在安装包目录运行 `python -m pip install .\loomcast-0.4.0-cp314-cp314-win_amd64.whl`。如需独立 Qt 编辑器，安装时在文件名末尾添加 `[ui]`。其他 Python 版本可从源码安装。

```powershell
# 源码可编辑安装（无 Qt 核心）
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"

# 完整测试环境（含桌面悬浮窗测试）
.\.venv\Scripts\python.exe -m pip install -e ".[dev,ui]"

# 使用 uvx 直接运行无头 CLI / MCP（无需手动管理虚拟环境）
uvx --from . loomcast --help
uvx --from . loomcast-mcp --workspace .\workspace
```

## 快速上手

```powershell
# 启动单视角 PureRef 独立悬浮窗（含参考图校准模式与本地 IPC）
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli ui --workspace workspace

# 生成离线头颈 DNA 定位图谱
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli atlas --out-name head_neck_atlas --workspace workspace

# 运行公开原创合成角色校准示例（星岚 / StarMist）
.\.venv\Scripts\python.exe -X utf8 docs\examples\synthetic_character_calibration\run_example.py --out .work\example_check

# 在 Windows x64 上构建便携版，需 Visual Studio 2022 C++ 工具和 Windows SDK
.\.venv\Scripts\python.exe -m pip install -e ".[ui,build]"
# 输出至 dist\LoomCast-0.4.0-win-x64\，另生成 ZIP 和校验文件
.\packaging\build_portable.ps1

# 从源码归档构建当前 Python 版本的加速 wheel，附 WebP 解码器、许可和校验文件
.\.venv\Scripts\python.exe packaging\build_sdk.py

# 启动 MCP Server（stdio / loopback Streamable HTTP）
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli mcp --workspace workspace
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli mcp --transport streamable-http --host 127.0.0.1 --port 8765 --workspace workspace
```

构建脚本在 `build` 中使用隔离目录。首次构建会下载并核对 Pillow 绘图源码、zlib、libwebp 的 SHA-256，后续可复用 `build/downloads`。使用 `-StageOnly` 只构建和自检，使用 `-Destination` 指定新的输出目录。脚本拒绝覆盖已有同版本发布包。Python 源码安装可用 `LOOMCAST_PURE_PYTHON=1` 跳过扩展编译，或用 `LOOMCAST_REQUIRE_NATIVE=1` 检查加速模块是否可用。

## MCP 配置示例（`stdio`）

如需 `stage_set(auto_launch=true)` 直接启动 Windows 轻量画布，请在 MCP 客户端的环境变量中把 `LOOMCAST_DESKTOP_EXE` 设为可信的 `LoomCast.exe` 绝对路径，并指定同一工作区。未设置时沿用 Python 编辑器。已打开的窗口优先复用。

部分 Windows 客户端在断开时会一并关闭它自动启动的画布。若要保留窗口，请先打开 `LoomCast.exe`，再连接 MCP。

```json
{
  "mcpServers": {
    "loomcast": {
      "command": "D:\\LoomCast\\.venv\\Scripts\\python.exe",
      "args": ["-X", "utf8", "-m", "loomcast.mcp_server", "--workspace", "D:\\LoomCast\\workspace"]
    }
  }
}
```

## 测试

```powershell
# 运行全量测试（含桌面悬浮窗需安装 .[dev,ui]；仅装 .[dev] 会自动跳过 UI 用例）
$env:QT_QPA_PLATFORM="offscreen"
.\.venv\Scripts\python.exe -X utf8 -m pytest --basetemp=.work/pytest-tmp -v
```

详细文档：
- 完整使用教程（悬浮窗 / CLI / AI+MCP 实时联动 / 多视角 DNA 拟合）：[docs/TUTORIAL.md](docs/TUTORIAL.md)
- 产品需求与设计：[docs/PRD.md](docs/PRD.md)
- 画师使用指南（悬浮窗操作、分图层导出与参考图校准）：[docs/ARTIST_GUIDE.md](docs/ARTIST_GUIDE.md)
- DNA 模板与衍生数据授权：[docs/DNA_LICENSE.md](docs/DNA_LICENSE.md)
- 原创合成校准示例：[docs/examples/synthetic_character_calibration/README.md](docs/examples/synthetic_character_calibration/README.md)
- 开发日志与待核验清单：[docs/DEVLOG.md](docs/DEVLOG.md)
