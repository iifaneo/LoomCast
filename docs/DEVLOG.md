# LoomCast 开发日志（DEVLOG）

本文档按轮次记录 LoomCast 各里程碑的交付内容、关键决策、踩坑与修复、验证数据以及待人工核验项，便于跨轮次接续开发。

- **仓库**：`D:\LoomCast`
- **产品需求基准**：[PRD.md](PRD.md)（v2.2）
- **开发 / 验证环境**：Windows 11（64 位）· Python `3.14.6` · `.venv` 虚拟环境
- **测试命令约定**：
  - 若默认临时目录不可写，可用 `--basetemp=.work\pytest-tmp` 指定专用的空测试目录。`.work/` 已在 `.gitignore` 中忽略。
  - 自动化运行 UI 测试时需设置 `QT_QPA_PLATFORM=offscreen`：
    ```powershell
    $env:QT_QPA_PLATFORM = "offscreen"
    .\.venv\Scripts\python.exe -X utf8 -m pytest --basetemp=D:\LoomCast\.work\pytest-tmp -v
    ```

---

## v0.4.3 控制台 14 种镜头预设修复（2026-12-31）

- **修复控制台 14 种镜头预设切换无反应**：在 Python 状态层（`StageManager._apply_delta_to_scene_locked`）、原生 Win32 画布控制层（`Controls::orbit`）与打包目录（`controls.json` 新增 `lens_angles`）中同步应用所选镜头预设的默认方位角/俯仰角并重置滚转角（保留当前 `target` 与 `extent`），彻底修复 9 套标准 34° 透视预设及 `平行`/`等距` 之间切换不生效的问题。
- **支持重选当前镜头预设复位**：Qt 控制台镜头下拉框改为监听 `textActivated` 信号，原生 Win32 `Window::choose` 允许重选当前镜头预设并在角度偏离默认值时立即复位重绘。
- **补充全量回归测试**：新增覆盖全部 14 种镜头预设与重选复位的状态层/UI 测试，并通过原生 `LoomCast.exe --inspect-controls` 与 Python 状态一致校验。

## v0.4.2 图文指南、内置拟合 Skill 与发厚区间校准（2026-12-30）

- **在线图文教程（`https://iifaneo.github.io/LoomCast/`）**：整合原 `TUTORIAL.md` 与 `ARTIST_GUIDE.md`，以在线交互网页（部署于 `gh-pages` 分支）覆盖窗口手势、控制台、分软件导出、头颈 DNA 拟合与 MCP 一句话遥控；仓库主分支与安装包内仅保留在线链接。
- **内置头颈拟合 Skill 与 MCP 指南资源扩展**：新增 `.agents/skills/fit-head-neck-dna/` 及包内镜像 `src/loomcast/assets/skills/fit-head-neck-dna/`；MCP Server 升级至 **23 个工具 / 13 个资源 / 4 个 Prompt**，将全部 5 份头颈拟合规范暴露为 `loomcast://guides/*` 资源，并强化 `calibrate_head_neck_workflow` 缺侧视冻结规则。
- **可视化校准面板增强**：扩展拟合预设（覆盖 `头.眼窝`、`眼.闭合切面角`、`眼.上/下睑随动比`、`眼.睑褶`、`头.半轴[1]`、`颈.半轴[0/2]`、`发.顶量[1]`），并在 Qt 完整编辑器与原生画布交接层补齐 `crown` 发厚区间校验、导入/导出往返与结果摘要显示。

## v0.4.1 Windows 全功能一体包与一键安装脚本（2026-12-30）

- 统一 Windows x64 全功能一体包（`LoomCast.exe` + `LoomCastEditor.exe` + `loomcast-cli.exe`），默认共享用户工作区与本地 IPC，内置 MCP 自动识别同目录 `LoomCast.exe`。
- 新增 `install.ps1` / `install.sh` 一键安装脚本与 `loomcast-cli doctor` 环境自检和标准 `mcpServers` JSON 输出。

## v0.4.0 低内存画布与分条导出（2026-12-30）

Windows 便携版将频繁使用的镜头、姿态、图层、校准和导出操作放在原生画布中。需要完整编辑器时，两个程序交接同一工作区、草稿、修订号和本地连接。原有 Python 接口仍可使用。几何计算支持 C++ 加速和纯 Python 两种方式。

发布前使用真实窗口、旧版文件和独立安装环境做对照。普通启动 5 轮的空闲工作集中位数从 172.742 MiB 降到 11.723 MiB。带纸底的 4800 × 6000 导出所在会话，最高工作集中位数从 621.840 MiB 降到 16.914 MiB。完整编辑器、系统对话框和独立服务有额外开销。详见[实测结果、适用范围及复测方法](PERFORMANCE.md)。

## 开发总览（2026-12-29）

已完成 `v0.1`（内核去耦与四套导出）、`v0.2`（PureRef 独立悬浮窗、MCP 双向实时联动、Windows 绿色便携包）与 `v0.3`（多视角拟合引擎、视线反解、叠图诊断、离线 HTML 定位图谱、窗口可视化校准模式、Loopback Streamable HTTP、开源发布准备）三个里程碑，自动化测试从 `49 passed` → `58 passed` → **`67 passed`**。

---

## v0.3 — Fitting, Visual Calibration & Open-Source Prep（2026-12-29）

### 交付内容

1. **多视角拟合引擎与叠图诊断 (`src/loomcast/services/fitting_service.py`、`src/loomcast/render/overlay_renderer.py`)**
   - 完整迁入 6 阶段有界阻尼 Gauss-Newton 拟合管线（`geometry` → `眼.外眦退深比` → `眼.球半径比/眼.球心后退比` → `calibrate_gaze` → `眼.虹膜立体角` → 眼睑分步），零 `bridge/`、零 Krita、零 `PySide6` 依赖。
   - 完整落实 7 条防耦合硬红线，违者返回结构化 `COUPLING_VIOLATION`；SVD 秩亏/试探越界返回 `ILL_CONDITIONED_FIT`；参考图与场景路径强制经 `workspace.resolve_ref_file()` 白名单沙箱校验（`SANDBOX_VIOLATION`）。
   - 纯 Pillow 叠图诊断渲染器 `render_fit_overlay` / `export_fit_overlays`：支持 EXIF 自动转正、写前尺寸预校验（避免留下空报告目录）与原子写盘。
2. **离线交互式 HTML 定位图谱 (`src/loomcast/assets/atlas/atlas.html`、`src/loomcast/render/atlas_exporter.py`、`src/loomcast/services/atlas_service.py`)**
   - 迁入单文件零依赖离线图谱（95 个头颈字段、4 个角度、开/闭眼独立投影、旧档只读兼容、`<` 安全转义），默认对照 `基础女` 与 `基础男`。
3. **MCP Server v0.3（23 工具 / 9 资源 / 4 Prompt）与 CLI v0.3**
   - `mcp_server.py` 新增 `fit_check`、`fit_solve`、`fit_gaze`、`generate_atlas`，补齐 PRD §5.2 规划的全部 **23 个工具**。
   - 新增仅限本机回环（`127.0.0.1` / `localhost` / `::1`）+ 常量时间 Bearer Token 鉴权的 `streamable-http` 传输（`--transport streamable-http`，自动写出/清理 `.mcp_http.json`）。
   - `cli.py` 新增 `loomcast fit check|solve|gaze`、`loomcast atlas` 以及 `loomcast mcp --transport streamable-http`。
4. **PureRef 窗口内可视化校准模式 (`src/loomcast/ui/calibration.py`、`canvas.py`、`window.py`)**
   - 新增左侧暗色毛玻璃校准面板（`Ctrl+Shift+C` 或工具栏「校准」按钮），支持直接拖入 PNG/JPG/WebP/BMP 参考图作半透明底图、交互式配准相机、画布点选锚点（`observed` / `register` / `check`）、一键检查/试算/视线反解、内存级候选 DNA 实时叠图预览，以及通过 `dna_copy` + `dna_patch` 乐观锁安全写入工作区副本。
5. **分发升级与开源发布准备（PRD §8.2）**
   - 版本升至 `0.3.0`，完善 `pyproject.toml`（MIT 元数据、`classifiers`、`keywords`、`urls`、`uvx` 入口保持无头零 Qt）。
   - 新增 [LICENSE](../LICENSE)、[DNA_LICENSE.md](DNA_LICENSE.md)、`ARTIST_GUIDE.md`（后整合至[在线图文教程](https://iifaneo.github.io/LoomCast/)）、中英双语 [README.md](../README.md) / [README.en.md](../README.en.md) 以及公开原创合成校准案例 [examples/synthetic_character_calibration/](examples/synthetic_character_calibration/README.md)（**星岚 / StarMist**，零私有数据）。
   - 重建 `v0.3` Windows 绿色便携包：`D:\LoomCast\dist\LoomCast`（**143.3 MB**，零 `Qt6WebEngine*` DLL，`LoomCast.exe --smoke-test-exit` 退出码 `0`）。

### 踩坑与修复记录

1. **`test_streamable_http_loopback_and_auth` 读取 SSE 响应体为空**
   - 现象：Bearer 校验通过且返回 `200`，但自定义 ASGI `receive()` 在请求体投递后立即返回 `http.disconnect`，导致 Starlette 流式 SSE 响应提前取消。
   - 修复：改用 `asyncio.Event()` 等待 `send()` 收到 `more_body=False` 后再投递断连信号；复测 `1.16s` 通过并断言响应包含 `LoomCast`。
2. **PowerShell 5.1 内联 `python -c` 引号剥离**
   - 现象：生成合成校准 JSON 时双引号被 PowerShell 解析剥离导致 `SyntaxError`。
   - 修复：将生成逻辑写入 `.work/gen_example.py` 执行并验证产出。

### 验证结果

- **5 组核心拟合用例数值对齐**（`test_parity_5_core_fitting_cases` vs `D:\AI-painting\...\fit.py`）：下颌角 3 视图、眼球/虹膜 3 视图、未知视线串联拟合、正交颈截面、发厚区间头高全部 **`< 1e-6`** 对齐。
- **7 条防耦合红线测试**（`test_seven_coupling_red_lines`）：全部触发 `COUPLING_VIOLATION`；病态几何触发 `ILL_CONDITIONED_FIT`；沙箱越界触发 `SANDBOX_VIOLATION`。
- **合成角色校准示例**：`.\.venv\Scripts\python.exe -X utf8 docs\examples\synthetic_character_calibration\run_example.py --out D:\LoomCast\.work\example_check` 退出码 `0`：
  - 基线最大留出误差 `8.921 px` → Step 1 `0.0006 px` → Step 2 `0.0005 px` → Step 3 `0.0022 px`
  - `audit_unverified: []`，生成 `starmist_atlas.html` 与 5 套全格式导出产物。
- **全量自动化测试**：`67 passed`（`task-118` 中 `66 passed, 1 failed`；修复 ASGI 测试 `receive()` 后该项复测 `1 passed in 1.16s`），含零 Krita / 零 Qt 无头导入校验、23 工具 MCP 契约与离线 UI 可视化校准端到端测试。
- **Windows 便携包重建与自检**：`.\packaging\build_portable.ps1` 退出码 `0`，零 `Qt6WebEngine*` DLL，体积 **`143.3 MB`**。

---

## v0.2 — PureRef Stage, Live Link & Portable Trial（2026-12-29）

### 提交记录

| Commit | 摘要 |
|---|---|
| `1b02574` | `feat(stage): add WorldGuideCache, StageManager, token IPC, NL parser, and clipboard` |
| `82a60ca` | `feat(mcp): upgrade MCP server to v0.2 (19 tools) with live IPC stage sync and CLI ui` |
| `8212566` | `feat(ui): implement PySide6 PureRef floating stage, frosted HUD, and Drag-Out` |
| `e2c7a89` | `build(packaging): add Windows portable PyInstaller spec, build script, and artist guide` |
| `9c287fd` | `test: add v0.2 stage sync, NL parser, offscreen UI, and live IPC MCP tests` |

### 交付内容

1. **60fps 交互投影缓存 (`src/loomcast/core/projection.py`)**
   - 新增 `WorldGuideCache`：在 `Projector` 中增加 `record_world=True` 可选通道，预打包非透视线段与定位标的世界坐标数组；镜头轨道拖拽时仅重算透视线与一次批量 `project_many()`。
   - 保持 `compile_projection(..., interactive=False)` 与 `v0.1` 数值完全一致。
2. **Stage 状态中枢、IPC、本地 NL 解析与剪贴板 (`src/loomcast/stage/`)**
   - `state.py`：线程安全 `StageManager`、`revision` 乐观锁（`expected_revision`）、35mm 等效焦距 `12–200mm` ⇄ `FOV` 双向换算、无跳变 **Dolly Zoom（锁定主体大小）** 切换、`stage_adjust` 全增量、3 种粒度预设抽取/应用、锚点重置与缩略图渲染。
   - `ipc.py`：仅绑定 `127.0.0.1` 的随机 Bearer Token 鉴权 HTTP IPC 服务与客户端（未授权返回 `401`），自动读写工作区 `.stage_ipc.json`。
   - `nl_parser.py`：复用 `camera_vocabulary.json` 的零 API Key 中/英文快捷指令解析器（支持绝对构图、相对转向/仰俯/推拉、焦距 mm、表情/视线、显示预设、遮挡模式、图层显隐/独显与窗口动作）。
   - `clipboard.py`：活跃 Qt 进程优先使用 `QGuiApplication.clipboard()`（raw `image/png` + `QImage`），无头 Windows 回退 `win32clipboard`（`PNG` + `CF_DIB`）。
3. **预设服务、MCP Server v0.2（19 工具）与 CLI `ui`**
   - `presets_service.py`：新增 `preset_update`（重命名、收藏置顶、备注更新并同步缩略图）。
   - `mcp_server.py`：升级至 19 个工具，新增 `stage_get`、`stage_set`、`stage_adjust`、`stage_export`、`preset_apply`；升级 `preset_save(source="stage")` 自动从当前窗口抽取并生成缩略图；无运行窗口时自动降级到无头 `StageManager`。
   - `cli.py`：新增 `loomcast ui` 子命令与 `--stage-ipc` 参数（惰性导入 `PySide6`）。
4. **单视角 PureRef 形态独立悬浮窗 (`src/loomcast/ui/`)**
   - `window.py` / `win_hotkeys.py`：无边框、全局置顶（`Ctrl+Shift+T`）、窗口级透明度（`Ctrl+滚轮`）、鼠标穿透叠图（`Ctrl+Shift+O`，含 Windows 全局热键防锁死）、`ipcStateUpdated` 跨线程队列信号与窗口几何/设置记忆。
   - `canvas.py`：`QPainter` 抗锯齿实时绘制、`120 ms` 静止精算态（Settle Pass）、PureRef 鼠标手势、8 向边缘缩放与屏幕边缘微吸附。
   - `hud.py` / `presets_panel.py` / `command_bar.py` / `theme.py`：暗色毛玻璃悬浮控制台（`Tab`）、角度与 35mm 等效焦距 Dolly Zoom 滑块（`Shift+拖动` 0.1× 细调）、6 套显示预设、4 层独立显隐/`Alt+点击` 独显/不透明度、折叠展开 12 支辅助笔细控、3 种遮挡模式、头/颈/下颌/眼开度/注视靶盘、预设缩略图卡片、`Ctrl+K` 快捷指令栏、`Ctrl+E` 导出条与 4 格式原生 Drag-Out 拖出把手。
5. **Windows 绿色便携试用包 (`packaging/`)**
   - `loomcast.spec`、`entry_ui.py`、`build_portable.ps1`、`使用说明.txt` 与更新后的 `README.md`。
   - 产物：`D:\LoomCast\dist\LoomCast`（**143.1 MB**，含 `LoomCast.exe`、`使用说明.txt`、`workspace\`；零 `Qt6WebEngine*` DLL）。

### 关键技术决策与性能数据

- **为何引入 `WorldGuideCache`**：首轮 `cProfile` 采样发现 `compile_projection(..., interactive=True)` 单帧耗时平均 **`99.47 ms`**（`77.47–136.41 ms`），瓶颈在于每帧重建 3D 截面与骨骼几何（`solids.at`、`construction.world`、`planes.*`、`neck.world`）。改用世界坐标缓存 + 向量化重投影后：
  - 缓存首次构建：`120.71 ms`（仅在 DNA / 模型 / 姿态 / 表情 / 视线变化时触发）
  - 交互拖拽重投影：**平均 `5.90 ms/帧`**（头像模型 83 条世界折线 + 24 个定位标，远低于 `16 ms` / 60fps 目标）
  - 静止态 `dim_occluded` 精算（参考基线）：`272.41 ms`（松手 `120 ms` 后异步执行）
- **为何锁定 `PySide6-Essentials`（`6.12.1`）而非完整 `PySide6`**：完整包会拉取 `PySide6_WebEngine` 与 `PySide6_Pdf`，违背 PRD §6.4 零 WebEngine 约束；改用 `PySide6-Essentials` 并显式在 `loomcast.spec` 中排除无关 Qt 模块后，便携包体积控制在 `143.1 MB`。
- **IPC 绕过系统代理**：`StageIPCClient` 使用 `build_opener(ProxyHandler({}))` 直连 `127.0.0.1`，避免本机开启代理工具时 localhost 请求被劫持。

### 踩坑与修复记录

1. **`PySide6 6.12` 中 `Qt.WidgetAttribute.WA_TransparentForInput` 不存在**
   - 现象：创建 `LoomCastWindow` 时抛出 `AttributeError`。
   - 修复：在 `src/loomcast/ui/win_hotkeys.py` 改用 `Qt.WidgetAttribute.WA_TransparentForMouseEvents`，并配合原生 Win32 `WS_EX_LAYERED | WS_EX_TRANSPARENT`（仅在 `platformName() == "windows"` 时调用）。
2. **`test_zero_krita_and_qt_coupling` 在全量 pytest 中误报**
   - 现象：同一进程先收集/执行 `test_ui_pureref_stage.py` 后，`sys.modules` 已存在 `PySide6`，导致零 Qt 耦合检查失败。
   - 修复：将该检查改为在独立干净子进程中导入 `loomcast.core` / `render` / `services` / `stage` / `mcp_server` / `cli` 并断言未加载 `PySide6` 或 `bridge`。
3. **PyInstaller 入口直接指向 `src/loomcast/ui/app.py` 导致相对导入失败**
   - 现象：首次打包后运行 `LoomCast.exe --smoke-test-exit` 报 `ImportError: attempted relative import with no known parent package`。
   - 修复：新增 `packaging/entry_ui.py` 包装入口并通过 `from loomcast.ui.app import main` 启动；重打包后自检退出码 `0`。
4. **测试中 `gaze_offset` 误落在眼球内部**
   - 现象：`test_stage_adjust_deltas_presets_and_reset` 中 `gaze_offset=[0.5, 0.2, 0.0]` 与 `camera` 模式叠加后触及 `EyeStudy` 前向校验（共同注视点须位于头部前方且眼球外）。
   - 修复：将测试用例调整为合法前向偏移 `[0.5, 0.2, 2.5]`。

### 验证结果

- 全量测试：`$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -X utf8 -m pytest --basetemp=.work/pytest-tmp -v` → **`58 passed in 69.34s`**
- 零 Qt / 零 Krita 无头导入校验：通过
- 便携包构建与自检：`.\packaging\build_portable.ps1` 退出码 `0`，零 `Qt6WebEngine*` DLL，`D:\LoomCast\dist\LoomCast\LoomCast.exe --smoke-test-exit` 退出码 `0`，体积 **`143.1 MB`**
- 版本与工作树：`pyproject.toml` / `src/loomcast/__init__.py` 为 `0.2.0`，`git status -s` 干净（`dist/`、`build/`、`.work/` 均已忽略）

---

## v0.1 — Core & Multi-Format Export（2026-12-29）

### 提交记录

| Commit | 摘要 |
|---|---|
| `1a231c4` | `chore: initialize git repository, project packaging, and PRD baseline` |
| `1ff0462` | `feat(core): port decoupled 3D geometry kernel, DNA engine, and bundled assets` |
| `1404eb8` | `feat(render): implement layered SVG, split SVG, pure-Python RGBA PSD, and PNG exporters` |
| `655e811` | `feat(services): add workspace sandbox and DNA/presets/projection/compare/audit services` |
| `38a062d` | `feat(mcp): implement v0.1 stdio MCP server, camera vocabulary, and CLI` |
| `5cd0f48` | `test: add parity baseline, DNA, SVG/PSD export, and MCP contract tests` |

### 交付内容

1. **去耦纯 Python 几何内核 (`src/loomcast/core/`)**：从 `D:\AI-painting` 迁入并彻底剥离 `bridge/`、Krita 与 `PySide6` 依赖；包含 Digital Node Archive 223 必填 + 3 可选字段校验与旧档内存兼容迁移、4 类模型（`头像`、`手部`、`半身`、`全身`）× 14 种镜头预设、8 组细节标记、左右眼开度与注视点投影、4 图层 × 12 支纯视觉辅助笔、6 套显示预设与 3 种遮挡模式。
2. **四套一等公民导出 (`src/loomcast/render/`)**：
   - `guides.svg`：单文件 4 层命名矢量 SVG（Inkscape 图层规范）
   - `layers/01-透视.svg` ~ `04-定位.svg`：等尺寸拆分 4 独立矢量 SVG（适配 CSP 多矢量层）
   - `guides.psd`：纯 Python 标准 4 层命名 RGBA PSD（UTF-16BE `luni` 中文层名 + PackBits RLE 压缩）
   - `guides.png`：支持透明/纸底、局部 `box + zoom` 矢量放大、锚点标签与色卡图例
3. **工作区沙箱与无头服务 (`src/loomcast/workspace.py`、`src/loomcast/services/`)**：路径穿越与符号链接/联接拦截、DNA 列表/校验/复制/乐观锁补丁/对比/全字段审计、预设基础存取、场景初始化、投影导出与局部预览。
4. **基础 `stdio` MCP Server 与 CLI**：14 个 `v0.1` 工具、9 个只读/动态资源（含 `camera_vocabulary.json` 自然语言摄影语义词表）、4 个工作流 Prompt 模板。

### 验证结果

- 全量测试（`--basetemp=D:\LoomCast\.work\pytest-tmp`）：**`49 passed`**（代码侧自动化校验全绿）
- 与 `D:\AI-painting` 数值等价回归：4 模型 × 代表镜头（`两点`、`平行`、`鱼眼`、`仰视`）× 双基准 DNA（`基础女`、`基础男`）全部 `< 1e-6 px`
- 内置基准 `dna_audit`：`基础女`、`基础男` 均 `unverified == 0`
- PSD 导出通过 `psd-tools` 结构与层名校验；导出性能预算测试通过

### 环境备注（自 v0.1 起保留）

- 当时的默认临时目录有权限限制，测试改用 `--basetemp=.work\pytest-tmp`。

---

## 待人工核验清单（v0.1 + v0.2）

### 1. 主流绘画软件分图层导入实测（v0.1 遗留，需记录具体版本号）

| 绘画软件 | 软件版本 | 测试格式 | 直接打开结果 | 拖入已有文档结果 | 状态 |
|---|---|---|---|---|---|
| Clip Studio Paint (CSP) | 待填 | `layers/*.svg` / `guides.svg` / `guides.psd` | 待实测 | 待实测 | 待验收 |
| Photoshop | 待填 | `guides.psd` / `guides.svg` | 待实测 | 待实测 | 待验收 |
| Krita | 待填 | `guides.svg` / `guides.psd` | 待实测 | 待实测 | 待验收 |

### 2. PureRef 悬浮窗与便携试用包真机验收（v0.2）

- [ ] 双击 `D:\LoomCast\dist\LoomCast\LoomCast.exe` 冷启动 `< 1.5 s`、常驻内存 `< 120 MB`（无 Python 环境机器亦可用）。
- [ ] 真机桌面验证 `Ctrl+Shift+O` 鼠标穿透叠图与数位笔穿透/退出恢复，确认不会锁死。
- [ ] 验证窗口内 `Ctrl+K` 指令、滑杆 `Shift+拖动` 细调、Dolly Zoom 开关、Preset 缩略图保存与切换、Drag-Out 直接拖入 CSP / PS / Krita。
- [ ] 验证 `loomcast mcp` 连接运行中的 `LoomCast.exe` 完成「自然语言生成 → 手动微调 → AI 回读继续微调 → 导出」全闭环（观察 `< 50 ms` 实时刷新）。
- [ ] 面向真实画师完成首轮便携试用，按 [PRD.md](PRD.md) §7.4 记录上手时长、构图效率、可读性与复用反馈。

---

### 3. 开源发布前待补人工素材（v0.3）

- [ ] 真实画师使用 LoomCast 辅助线完成草稿的公开展示案例（含不同镜头与显示预设对照）。
- [ ] 真机桌面验证 `Ctrl+Shift+C` 参考图拖拽载入、标点与校准写回流程。
- [ ] 视社区需求决定是否补充日文版 README。

---

## 下一步计划（v0.4）

- **Artist DNA Sculpting Studio**：面向普通画师的语义化 DNA 编辑界面——宏观造型滑块（眼睛大小、眼睛圆润度、面中长度、脸颊丰满度、下巴尖圆度、幼态程度等协同参数向量）与基于强先验锁深度的单视角画布拖点反解（直接复用 `fitting_service` 求解体系）。
