# LoomCast 产品需求与设计文档（PRD）

> **文档版本**：v2.2（已吸收画师评审意见 · Ready for Implementation）  
> **源项目**：`D:\AI-painting`（迁入几何内核、DNA 与 AI 辅助拟合算法）\
> **目标仓库**：`D:\LoomCast`  
> **更新日期**：2026-12-29  
> **产品定位**：**单视角 PureRef 形态三维辅助线独立悬浮窗（角度/焦距 Dolly Zoom 滑块 · 预设管理 · 4 层导出 + 12 笔细控 + 6 套显示预设）+ 分图层矢量/PSD 导出器 + 双向联动 MCP Server**

---

> **0.4.0 实现说明** Windows 便携版使用原生常驻画布和按需加载的完整编辑器。几何、预览与导出保留 Python 接口，新增 C++ 加速和分条写入。下文的历史规划保留原始技术选型。当前版本的操作与测量见[在线图文教程](https://iifaneo.github.io/LoomCast/)和[性能报告](PERFORMANCE.md)。

## 1. 文档元信息与产品定位（Overview & Scope）

### 1.1 背景与核心价值

`D:\AI-painting` 已经沉淀了一套成熟、可审计、纯数学驱动的参数化人物几何体系（Digital Node Archive 223+3 字段模板、多视角有界阻尼 Gauss-Newton 拟合与视线反解算法、以及 3D-to-2D 辅助线投影引擎）。

**LoomCast v2.0** 的产品目标，是把这套几何与 **AI 辅助 DNA 拟合**能力做成一款**跨软件、极简悬浮、人机协同**的独立辅助线工具：
1. **跨主流绘画软件通用**：通过标准分层矢量 SVG / 分层 PSD / 透明 PNG 导入 CSP、Photoshop、Krita、Procreate、SAI2、Figma 等主流绘画与设计软件。
2. **PureRef 形态的独立悬浮窗口**：无边框极简画布、全局置顶、半透明与鼠标穿透叠图（Click-through Overlay）、类 PureRef 鼠标手势操作、悬停/按键唤出轻量微调 HUD，并支持直接从窗口拖出（Drag-Out）导入画布。
3. **主流绘画软件分图层导入**：针对不同软件对 SVG 图层的兼容差异，提供「单文件 4 层命名 SVG + 拆分 4 独立 SVG + 纯 Python 分层 RGBA PSD + 透明底 PNG/剪贴板」四套通用方案。
4. **自然语言一键生成 ⇄ 窗口内手动微调双向联动**：通过 MCP Server（配合内置摄影/姿态语义词表）用自然语言一键布景并实时推送到窗口；画师直接在窗口内拖拽鼠标/滑杆以 60fps 手动微调；AI 可随时回读用户手调后的精确镜头与姿态继续迭代。

### 1.2 版本演进概览

| 版本 | 代号 | 核心目标 |
|---|---|---|
| `v0.1` | Core & Multi-Format Export | 几何内核去耦迁入、DNA 管理/对比/审计、预设存取服务、4 模型 × 14 镜头投影、四套一等公民分图层导出（分层 SVG / 拆分 SVG / 纯 Python 分层 PSD / 透明 PNG）、基础 `stdio` MCP 与语义词表、与 `D:\AI-painting` 数值对齐回归 |
| `v0.2` | PureRef Stage, Portable Trial & Live Link | **单视角** PureRef 形态独立悬浮窗（无边框/置顶/半透明/鼠标穿透/手势微调/暗色毛玻璃 HUD/**角度与 35mm 等效焦距 Dolly Zoom 滑块**/预设缩略图卡片/4 层显隐独显及不透明度 + **窗内 12 笔细控与 6 套显示预设**/静止态可选遮挡显示模式/一键拖出）、本地 IPC 状态中枢、MCP `stage_*` & `preset_*` 双向实时联动、**交付 Windows 绿色便携试用包** |
| `v0.3` | Fitting, Visual Calibration & Open-Source Prep | 完整多视角拟合引擎与 `fit_gaze`、窗口内「参考图底图 + 交互式配准与点选标点」校准模式、离线交互式 HTML 定位图谱、`uvx` 分发，以及**开源社区发布准备**（许可证、画师使用指南、公开原创案例、中/英/日 README） |
| `v0.4` | Artist DNA Sculpting Studio | **面向普通画师的语义化 DNA 编辑界面**：宏观造型滑块（眼睛大小/圆润度/面中长度/脸颊丰满度/下巴尖圆/幼态程度）与基于强先验锁深度的单视角画布拖点反解（直接复用 `fitting_service` 求解体系） |

### 1.3 明确边界（In-Scope vs Out-of-Scope）

#### 纳入范围（In-Scope）
- **DNA 模板体系**：内置只读基准库（`基础女`、`基础男`）与用户可写档案库的存取、校验、复制、带乐观锁的安全补丁、同镜头对比与全字段敏感性审计。
- **多视角拟合与视线反解**：单/多视图参考点对齐、正交平视截面采样、发厚区间软约束、外眦球面重装配、每图视线反解（2-DoF / 3-DoF 汇聚）、分项眼部与眼睑校准、非破坏性报告与叠图诊断。
- **三维构造与分图层投影**：`头像`（含可选独立 `颈`）、`手部`、`半身`、`全身` 4 类模型；14 种镜头预设与自定义透视/正交/鱼眼相机；8 组细节标记、左右眼开度表情与共同注视点。
- **PureRef 形态独立悬浮窗**：无边框、置顶、透明调节、鼠标穿透叠图、类 PureRef 手势微调、极简 HUD、跨软件 Drag-Out 拖出、参考图底图对齐。
- **通用分图层导出**：单文件 4 层命名 SVG、4 层拆分 SVG、纯 Python 4 层 RGBA PSD、透明底/纸底 PNG 与剪贴板。
- **自然语言与手动微调双向联动**：MCP `stage_*` 工具、内置摄影构图与姿态语义词表、`revision` 乐观并发同步。

#### 明确剔除（Out-of-Scope）
- **特定宿主专属桥接**：独立 Krita 进程管理、Qt 桥接插件、原生油漆桶、KRA 文档读写、逐笔回放播放器以及专用 `plan.json` 导出器（原 `bridge/`）。
- **画风、手绘与笔刷体系**：正式线稿手绘批次、笔序、画风技能规则、笔刷库与预设查询（原 `styles/`、`brushes/`、`drawing/hand.py`、`drawing/linework.py`）。
- **压感曲线**：数位笔采样与压感曲线拟合（原 `pressure/`、`drawing/pressure.py`）。
- **私有角色档案与教材**：原工作区个人校准角色（如 `自设`、`丰川祥子`、`莱万汀` 等 `private/` 资产）、参考原图、历史作品与教材 PDF。
- **自动人脸识别 / CV 打点模型**：首期坚守纯确定性几何内核，不内置 OpenCV/PyTorch/人脸检测模型；认点与读数误差评估由人类或 VLM 完成。

---

## 2. 目标用户与核心场景（Target Users & User Journeys）

### 2.1 目标用户画像

| 用户类型 | 核心诉求 | 主要交互方式 |
|---|---|---|
| **日常插画师 / 漫画家** | 像 PureRef 一样把 3D 辅助线浮在绘画软件旁或半透明叠在画布上核形；快速拖拽调角度，直接把分层矢量/PSD 拖进 CSP / PS / Krita 开始起稿 | PureRef 独立浮窗手势 + 悬浮 HUD + 一键拖出 |
| **AI 绘画 Agent / 多模态 VLM** | 接收用户自然语言构图需求后一键把镜头与姿态推送到窗口；读取用户手动微调后的精确状态继续迭代；导出结构化锚点或预览图 | 通过 MCP `stage_*`、`dna_*`、`project_guides` 等工具调用 |
| **角色设定师 / DNA 资产作者** | 从单/多张参考图拟合、留出验证并迭代可复用角色 DNA，保证跨视角一致性 | MCP 批量拟合 + 窗口内参考图底图可视化标点 + `dna_compare` / `dna_audit` |

### 2.2 核心主打闭环（自然语言 ⇄ 手动微调 ⇄ 跨软件导入）

```mermaid
flowchart LR
    NL["自然语言需求 · 如: 微仰视 3/4 侧脸看向右上方"] --> MCP["MCP Server · 解析语义词表调用 stage_set / stage_adjust"]
    MCP --> HUB["StageState 状态中枢 · revision 递增"]
    HUB -- "< 50ms 实时推送" --> WIN["PureRef 独立浮窗 · 60fps 矢量预览"]
    WIN -- "左键旋转 / 滚轮缩放 / 滑杆微调" --> HUB
    HUB -- "stage_get 回读精确参数" --> MCP
    WIN -- "一键拖出 / Ctrl+E / Ctrl+C" --> EXP["分层 SVG · 拆分 SVG · 分层 PSD · 透明 PNG"]
    EXP --> APPS["CSP · Photoshop · Krita · Procreate · SAI2 · Figma"]
```

### 2.3 四条完整端到端旅程

#### 旅程 1：自然语言一键生成 + 窗口内手调 + 一键导入绘画软件
1. 用户在 AI 对话中说：「用基础女，给我一个微仰视四分之三侧脸，广角稍微强一点，双眼看向镜头右上方」。
2. Agent 读取 `loomcast://presets/camera-vocabulary`，调用 `stage_set` 将精确场景推送到正在运行的 LoomCast PureRef 窗口。
3. 画师觉得仰角略大、下颌可以微张，直接用鼠标在窗口里轻微拖拽 `pitch` 并拨动 HUD 里的下颌滑杆（60fps 实时反馈）。
4. 画师继续对 AI 说：「保持我刚才调的角度，把镜头拉远一点、去掉细节定位标」，Agent 调用 `stage_get` 读回当前 `revision` 与精确参数，再调用 `stage_adjust` 增量更新。
5. 满意后，画师直接抓起窗口边缘的「拖出把手」把 4 层 SVG / PSD 拖入 CSP、Photoshop 或 Krita，或按 `Ctrl+E` / `Ctrl+C` 导出。

#### 旅程 2：PureRef 置顶叠图参考模式
1. 画师把无边框窗口放到绘画软件上方，右键拖动摆好位置，按置顶快捷键保持 `Always-on-Top`。
2. `Ctrl+滚轮` 把窗口透明度调到 35%–50%，切换棋盘格/透明背景，开启**鼠标穿透叠图模式（Click-through Overlay）**。
3. 鼠标与数位笔操作直接穿透到下方绘画软件正常落笔，需要重新调整辅助线角度时按全局热键退出穿透即可。

#### 旅程 3：参考图多视角 DNA 拟合与校准
1. 从内置 `基础女` 或 `基础男` 复制出独立工作副本（如 `青岚`）。
2. 通过 MCP 批处理（`fit_check` → `fit_solve` → `fit_gaze`）或 `v0.3` 窗口内校准模式（拖入参考图作底图 → 交互配准相机 → 画布点选打标 → 一键试算）。
3. 核对 `errors_px`（`observed`/`register`/`check`/`used`）、三维眦距 `W` 变化、`limits_reached`、`visibility_changed` 和叠图 PNG。通过后用 `dna_patch`（携带 `expected_before` 乐观锁）将采纳字段写入副本。

#### 旅程 4：跨角色同镜头对照、全字段审计与离线图谱
1. 使用 `dna_compare` 在完全一致的场景下对比两份 DNA 的节点差异与锚点位移（`shift_px`）。
2. 使用 `dna_audit` 逐字段施加有效微扰，确认无失效或未响应字段。
3. 调用 `generate_atlas` 生成离线单文件 `atlas.html`，辅助人工或 VLM 精准认点。

---

## 3. 源系统能力盘点与彻底解耦映射（Source Audit & Decoupling Matrix）

### 3.1 模块迁移映射表

| 源路径（`D:\AI-painting`） | 目标路径（`D:\LoomCast`） | 处理策略 | 说明 |
|---|---|---|---|
| `drawing/space.py` | `src/loomcast/core/space.py` | 直接迁入 | 向量、矩阵、`Rz @ Ry @ Rx` 旋转、`Frame`、`Camera`（透视/正交/鱼眼）、14 种 `ANGLES` 预设、Liang-Barsky 裁剪 |
| `drawing/solids.py` | `src/loomcast/core/solids.py` | 直接迁入 | `Profile` 分段单调三次截面插值、后颅深度比平滑混合、遮挡射线检测、`Jaw` 下颌铰链、`lowest_contact` |
| `drawing/construction.py` | `src/loomcast/core/construction.py` | 去耦迁入 | `Form`、`Construction` 骨骼树；用 `core.validation` 替代 `bridge.protocol` |
| `drawing/models.py` | `src/loomcast/core/models.py` | 去耦迁入 | `Builder`（4 类模型）与 `head_guides` 加载，指向包内 `assets/guides/头颈.json` |
| `drawing/guides/头颈.json` | `src/loomcast/assets/guides/头颈.json` | 直接迁入 | `cheek_split = 0.155`、`eyelid_marks`、`portrait_neck` 定义 |
| `drawing/dna.py` | `src/loomcast/core/dna.py` | 去耦迁入 | DNA 读取、校验、退役字段工作副本转换、`Nodes` 使用追踪；双层只读/可写隔离 |
| `drawing/node_fields.json` | `src/loomcast/assets/schema/node_fields.json` | 直接迁入 | 223 必填 + 3 可选字段类型定义 |
| `dna/基础女.json`、`dna/基础男.json` | `src/loomcast/assets/dna/` | 直接迁入 | 内置只读公共基准模板 |
| `drawing/lids.py` | `src/loomcast/core/lids.py` | 直接迁入 | 外眦球面绑定联立求解 `W`、`Opening` 定高切面与随动、`睑褶` |
| `drawing/eyes.py` | `src/loomcast/core/eyes.py` | 直接迁入 | `EyeStudy`、虹膜立体角圆锥模型、注视复算 `fixation`、视轴箭头 |
| `drawing/aperture.py` | `src/loomcast/core/aperture.py` | 直接迁入 | `Aperture` 混合眼裂可见性、鼻梁遮挡检测 |
| `drawing/neck.py` | `src/loomcast/core/neck.py` | 直接迁入 | `PortraitNeck` 倾斜截环与胸锁乳突肌穿环求解 |
| `drawing/details.py` | `src/loomcast/core/details.py` | 去耦迁入 | 8 组细节锚点生成与校验 |
| `drawing/planes.py` | `src/loomcast/core/planes.py` | 直接迁入 | `ConstructionGuides` 颅球、侧削圆、耳块、耳前分面、切面辅助线 |
| `drawing/face_metrics.py` | `src/loomcast/core/face_metrics.py` | 直接迁入 | `chord_metrics`、`summary` 面部几何摘要 |
| `drawing/projection.py` | `src/loomcast/core/projection.py` | 去耦迁入 | `Projector` 投影引擎；新增快速交互投影模式（供窗口 60fps 拖拽） |
| `drawing/guide_pens.json` | `src/loomcast/assets/guides/guide_styles.json` | 纯化迁入 | **彻底移除 Krita 预设字段**（`brush`/`flow`/`blend`/`pressure`/`speed`/`tilt`），仅保留 12 支笔的 `color`、`size`、`opacity` 与 `paper` 开关 |
| `drawing/scene.py` | `src/loomcast/core/scene.py` | 去耦迁入 | 默认姿势、`make_scene`、`camera_settings` 校验 |
| `drawing/audit.py` | `src/loomcast/services/audit_service.py` | 去耦迁入 | 逐字段微扰回归审计，彻底移除 `bridge.layers.LAYOUT` |
| `drawing/compare.py` | `src/loomcast/services/compare_service.py` | 去耦迁入 | 同场景 DNA 对比与位移排序 |
| `.agents/skills/fit-head-neck-dna/scripts/fit.py` | `src/loomcast/services/fitting_service.py` | 重构迁入 | 拆分为纯服务函数 `fit_check` / `fit_solve` / `fit_gaze` 与独立叠图渲染 |
| `.agents/skills/fit-head-neck-dna/scripts/atlas.py` | `src/loomcast/render/atlas_exporter.py` | 去耦迁入 | 离线单文件 HTML 图谱生成 |
| `.agents/skills/fit-head-neck-dna/assets/atlas.html` | `src/loomcast/assets/atlas/atlas.html` | 直接迁入 | 图谱前端模板 |
| `.agents/skills/fit-head-neck-dna/references/landmarks.md` | `src/loomcast/assets/atlas/landmarks.md` | 直接迁入 | 逐点定位结构化词汇表 |

### 3.2 核心模块化措施
1. **无 `bridge/` 依赖**：原 `drawing/` 核心仅借用了 `bridge.ai_painting_bridge.protocol` 的轻量纯工具函数（`keys`、`label`、`number`、`slug`、`child`、`read_json`、`write_json`），全部独立收敛至 `src/loomcast/core/validation.py`。
2. **通用标准格式导出**：统一通过标准 `guides.svg`、`layers/*.svg`、`guides.psd` 与 `guides.png` 服务 CSP、Photoshop、Krita、Procreate 等主流软件。
3. **纯视觉样式表**：`core/guide_styles.py` 仅定义 4 个语义图层与 12 支笔的色值、线宽、不透明度，与任何宿主笔刷引擎解耦。
4. **内核与 GUI 隔离**：`loomcast.core` 与 `loomcast.services` 完全不导入 `PySide6`；无头 MCP / CLI 仅安装核心依赖即可运行，PureRef 窗口通过可选依赖组 `loomcast[ui]` 启用。

> **说明**：`aperture.py` 与 `planes.py` 中出现的 `bridge` 字样（如 `bridge_occluded`）均为解剖学术语"鼻梁（nose bridge）"，与 Krita `bridge/` 插件无关。

### 3.3 明确留在 `D:\AI-painting` 不迁入的模块
- `bridge/` 全部内容（Krita worker、插件、油漆桶、分区 `probe`、回放播放器）
- `styles/`、`brushes/`、`pressure/` 全部内容
- `drawing/hand.py`、`drawing/linework.py`、`drawing/pressure.py`、`drawing/styles.py`、`drawing/project_tools.py`、`drawing/workflow.py`（仅借鉴 `compile_plan` 与 SHA-256 `fingerprint` 思路）
- 全部私有 DNA、参考原图、历史作品与教材 PDF

---

## 4. 核心功能模块详细设计（Functional Specifications）

### 4.1 DNA 模板引擎（Digital Node Archive v1）

#### 档案结构与字段规模
```json
{
  "format": "Digital Node Archive",
  "version": 1,
  "detail_version": 1,
  "character": "基础女",
  "description": "按路米斯女性头像、骨架和手部图版设定的起始节点。",
  "calibration": "未校准",
  "references": ["..."],
  "nodes": { "...": "..." }
}
```
- **必填字段**：223 项；**可选字段**：3 项（`眼.外眦退深比`、`眼.上睑随动比`、`眼.下睑随动比`）；两套基准模板共 **226 项**。
- **带颈头像实际读取**：92 项必填 + 3 项可选 = **95 项**（含 5 项共享只读量：`躯干.截面环`、`胸廓.半轴`、`胸廓.颈窝`、`胸廓.胸骨窝`、`中心`）。
- **校准状态**：仅允许 `"未校准"` 或 `"已校准"`；后者要求 `references` 非空。

#### 坐标系与 11 类参数语义
- **右手局部坐标系**：`X` 向右、`Y` 向上、`Z` 向前；姿态旋转矩阵固定按列向量 `Rz @ Ry @ Rx` 计算。
- **单侧存储、动态镜像**：DNA 仅存右侧/基准侧节点，左侧在 `Builder` 装配期以 `镜像.<键名>` 动态生成，永不落盘。

| 语义类型 | 分量格式与单位含义 |
|---|---|
| 盒（Box） | `[u, v, w] → [a·u, b·v, c·w]`，相对所属体块半轴 `[a, b, c]` 的归一化坐标 |
| 正中（Frontal） | `[0, y, k]`，头截面经度 0°、高度 `y` 基点沿头部 `+Z` 加 `k·R`（`R = 头.半轴[1] × (头.颅顶[1] - 头.颅心[1])`） |
| 曲（Surface） | `[经度°, y, d]`，0° 正前、+90° 右侧、±180° 正后，`y ∈ [-1, 1]`，`d` 为沿局部外法线的场景长度 |
| 耳曲（Ear Surface） | `[经度°, 纬度°, d]`，耳椭球纬度 `[-90°, 90°]`，`d` 为法线偏移 |
| 睑（Crease） | 仅用于 `眼.睑褶`：`[t, h, q]`，沿实际眦弦取 `t ∈ (0,1)`，上向加 `h·W`、前向加 `q·W` 并随上睑响应视线 |
| 度（Angle） | 相对眼球赤道的定高切面角，向头顶为正 |
| 球面度（Solid Angle） | 仅用于 `眼.虹膜立体角`：圆锥立体角 Ω（`sr`），满足 Ω = 2π(1 - cos α) |
| 弦（Chord） | `[t, dy, dz]`，两端点线段上取 `t ∈ [0,1]`，叠加头局部 `[0, b·dy, c·dz]` |
| 偏（Offset） | `[dx, dy, dz]`，以指定锚点为原点叠加头局部 `[a·dx, b·dy, c·dz]` |
| 比（Ratio） | 无量纲比例系数（乘以对应参照长度，如 `W`、截面深或削前横半径） |
| 系数（Control） | 范围 `[0, 1]`，含 `眼.外眦退深比`、`眼.上睑随动比`、`眼.下睑随动比` |

#### 核心几何约束
- 所有 `.半轴` 及 `头.颅球宽深` 各分量必须 `> 0`。
- `.截面` 行格式 `[y, x0, z0, rx, rz]`，`y` 从 `-1` 到 `1` 严格递增，内部行 `rx, rz > 0`，端面半径 `>= 0`。
- `头.后颅深度比 > 0`、`0 < 头.侧削位置 < 1`、`-1 <= 头.下颌角[1] <= 1`；`指.节面高度`、`指.末节面高度` 位于 `(-1, 1)`。
- 眼部约束：`眼.球半径比 >= 0.5`、`眼.球心后退比 > 0`、`0 < 眼.虹膜立体角 < 2π`；`-90° < 下睑 < 闭合 < 上睑 < 90°`；`0 < 眼.睑褶[0] < 1`；可选控制系数在 `[0, 1]`；眼球心不得超出后颅截面。
- 缺省回退：缺 `眼.外眦退深比` 取 `1.0`；缺 `眼.上睑随动比` 取 `(U - S) / (U - L)`；缺 `眼.下睑随动比` 取 `(S - L) / (U - L)`。

#### 旧档工作副本兼容与双层库隔离
- **内存迁移**：读取旧档时仅在内存副本中剔除退役键（`头.颌角`、`头.颌底`、`眼.瞳孔*`），将 `眼.虹膜半径比` 无损换算为 `Ω = 4π · sin²(0.5 · asin(iris / r))`，保留旧版眼睑三元组只读兼容投影。
- **双层隔离**：包内内置库（`基础女`、`基础男`）永久只读，修改返回 `READONLY_BUILTIN`；用户工作区库（`--workspace/dna/`）支持 `dna_copy` 与带 `expected_before` 乐观锁的 `dna_patch`。

---

### 4.2 多视角拟合与视线反解引擎（Multi-View Fitting Engine）

#### 输入模型与特殊采样
- 每视图包含：`size`、`scene`、可选授权 `image`（EXIF 转正后须与 `size` 一致）、`observed`（`[x, y, sigma]`，`sigma > 0`）、`register`（`[x, y]`）、`check`（`[x, y]`）、可选 `crown`（`{outer, inward, range_px, basis?, sigma_px?}`）、可选 `fit_gaze`（`bool | {distance?, vergence?}`）。
- 全局 `adjust`：`字段[下标] -> 最大绝对改量`（单位与字段原生一致）。
- 支持正交平视下的 `头截面[i]左/右/前/后端` 与 `颈截面[i]左/右/前/后端` 稀疏采样（`头截面` 要求中性下颌）。
- 自动排除：出框、遮挡、`头面读数`、投影估计点（含 `cheek_split = 0.155` 自动推算的 `颊面分界落点` 与颈侧肌交点）、阶段不符（裸头 vs `发.*`）、眼睑开闭状态不符，以及内部锚点（`*基点`、`*眼球心`、`*颌枢`、`*眼窝`、`*耳根`、`颅顶`/`颅心`/`颅底`/`头根`/`颈根`/`枕后点`/`枕底点`/`顶后点`/`*顶侧点`/`*耳后颅面`）。

#### 固定 6 阶段串联管线

```mermaid
flowchart LR
    S1["1. geometry · 有界阻尼 GN + 模板先验 · SVD 检验 + crown 软约束"] --> S2["2. 眼.外眦退深比 · 需斜侧外眦观测"]
    S2 --> S3["3. 眼.球半径比 / 眼.球心后退比 · 仅非 fit_gaze 已知视线视图"]
    S3 --> S4["4. calibrate_gaze · 逆射线求交 + 2/3-DoF 迭代 · 回写视图 gaze.target"]
    S4 --> S5["5. 眼.虹膜立体角 · 对端向量残差(平移不变) · 横纵一致性校验"]
    S5 --> S6["6. 眼睑分步 · 闭合角 → 上/下睑中性角 → 上/下睑随动比"]
```

- **求解器细节**：`bounded_fit` 将参数归一化至 `[-1, 1]`，最多 8 步阻尼 Gauss-Newton `(JᵀJ + I)Δx = -Jᵀr - x` 配回溯线搜索；SVD 奇异值过小时（常规 `< 1e-6 * max(1, σ_max)`，眼睑/眼球深度专项 `< 1.0`）立即返回 `ILL_CONDITIONED_FIT`。
- **`calibrate_gaze`**：支持透视/正交/鱼眼相机逆射线求交初始化，实测 `虹膜心` 落出轮廓（`px_miss > max(3σ, 3px)`）或背向头部（`dot(n, fwd) <= 0.02`）则拒收；阻尼迭代上限 15 步，单眼/固定距离解 2-DoF（`yaw`/`pitch`），双眼默认解 3-DoF（含汇聚）。结果仅写入视图 `gaze_after`。

#### 7 条防耦合硬红线（违者返回 `COUPLING_VIOLATION`）
1. 裸头与 `发.*` 不得同轮混调。
2. 按 `crown` 区间试算 `头.半轴[1]` 时，不得同时调整 `头.颅顶`。
3. `头.眼窝` 不得与 `眼.球半径比` / `眼.球心后退比` 同轮放开。
4. `眼.外眦退深比` 不得与 `头.外眦`、`头.内眦`、`头.眼窝`、`眼.球半径比` 或 `眼.球心后退比` 同轮放开。
5. `眼.上睑随动比`/`眼.下睑随动比` 不得与对应中性切面角同轮放开。
6. `眼.睑褶` 不得与 `眼.上睑切面角` 或 `眼.上睑随动比` 同轮放开。
7. 开启 `fit_gaze` 的视图绝不参与 `头.眼窝`、`眼.球半径比` 或 `眼.球心后退比` 的求解。

#### 非破坏性报告与窗口可视化校准模式（`v0.3`）
- 拟合永不自动写回 DNA，输出 `report.json`（含 `changes`、`errors_px` 四组对比、`eye_calibration`、`lid_calibration`、`gaze_calibration`、`warnings`、`limits_reached`、`visibility_changed`）与可选叠图 PNG（青圈参考点、红/灰紫方点投影、头顶发厚四色标示）。
- **`v0.3` 窗口校准模式**：用户可将参考图直接拖入 PureRef 窗口作半透明底图 → 交互式拖拽配准相机 → 在画布点选锚点记录像素与 `sigma` → 点击「试算」就地预览拟合前后叠加差异，确认后一键写入工作区 DNA 副本。

---

### 4.3 三维构造与分图层矢量投影引擎

- **4 类模型**：`头像`（可选独立 `颈`）、`手部`（含 `拇掌骨` 对掌）、`半身`、`全身`。
- **8 组 `detail_marks`**：`眼睑`、`口唇`、`鼻耳`、`发量`（非手部）；`指甲`、`指垫`（非头像）；`趾群`（全身）；`衣口`（半身/全身）。
- **表情与视线**：`expression` 控制左右眼开度 `[0, 1]`；`gaze` 支持省略（正前）、`{}`（朝相机/平行）或 `{"target": [x, y, z]}`（共同注视点）；`head_marks` 输出 `颏底` 与 `头面最低点`。
- **14 种内置镜头预设**（均支持覆盖 `target`/`extent`/`yaw`/`pitch`/`roll`/`fov`/`distance`，并支持全自定义透视/正交/鱼眼相机）：

| 镜头名 | 类型 | 默认 `yaw` (°) | 默认 `pitch` (°) | 默认 `fov` (°) |
|---|---|---:|---:|---:|
| `一点` | perspective | 0 | 0 | 34 |
| `两点` | perspective | 32 | 0 | 34 |
| `三点` | perspective | 32 | 25 | 34 |
| `俯视` | perspective | 0 | 40 | 34 |
| `仰视` | perspective | 0 | -32 | 34 |
| `鸟瞰` | perspective | 25 | 68 | 34 |
| `虫视` | perspective | 30 | -60 | 34 |
| `平行` | orthographic | 0 | 0 | — |
| `等距` | orthographic | 45 | 35.2644 | — |
| `鱼眼` | fisheye | 0 | 0 | 118 |
| `广角` | perspective | 17 | 12 | 78 |
| `长焦` | perspective | 16 | 0 | 16 |
| `正上方` | perspective | 0 | 90 | 34 |
| `正下方` | perspective | 0 | -90 | 34 |

- **4 语义图层与 12 支语义辅助笔**（默认采用全部实线以完整表达空间穿透关系；静止态可选按已有 `obstructed()` 射线检测切换遮挡显示模式）：

| 遮挡显示模式 | 枚举值 | 表现 | 适用阶段 |
|---|---|---|---|
| **完整透视（默认）** | `full` | 全部辅助线按各自笔色绘制实线 | 结构研究、交互拖拽态（恒定启用保 60fps） |
| **弱化遮挡**（`v0.2`） | `dim_occluded` | 被遮挡线段降低至原不透明度的 25%–30% | 日常起稿，兼具空间感与前景辨识度 |
| **仅可见结构**（`v0.2`） | `visible_only` | 隐藏被遮挡线段 | 侧脸五官、眼部与轮廓核形 |

> **实施边界**：遮挡分段复用源项目向量化射线检测 `obstructed()`（及已有眼部/鼻梁遮挡判定），优先在头像与眼部验证；仅在静止精算态（Settle Pass）计算，并可同步生效于 SVG / PSD / PNG 导出。

| 语义图层 | 包含语义笔 | 色值 | 默认线宽 (px) | 不透明度 | 语义用途 |
|---|---|---|---:|---:|---|
| `透视` | `透视` | `#986021` | 2.2 | 0.42 | 视平线、世界坐标参考轴 |
| `结构` | `辅助` | `#2056CC` | 2.7 | 0.64 | 主轴线、颅轴、两耳轴、颈轴、颈侧肌方向 |
| `结构` | `截面` | `#00897B` | 2.5 | 0.63 | 侧削圆、眼环、鼻底环、躯干与颈截环 |
| `结构` | `背线` | `#78828E` | 2.1 | 0.32 | 枕颈支架、颌下支架、眼球截圈等弱参考线 |
| `结构` | `骨点` | `#DC5413` | 3.0 | 0.69 | 耳块轮廓与骨性基准参考 |
| `结构` | `眼球经纬` | `#4286A1` | 2.1 | 0.54 | 眼球赤道、垂直中线、定高弧 |
| `结构` | `球冠` | `#2459AD` | 2.5 | 0.76 | 虹膜截圈、视轴与视向箭头 |
| `结构` | `眼裂` | `#DB9D00` | 3.1 | 0.83 | 眼裂四边形（内直线 + 外球弧） |
| `切面` | `切面` | `#873ABB` | 2.6 | 0.57 | 耳前分面、颊侧与面部转折线 |
| `定位` | `定位` | `#397B12` | 4.6 | 0.92 | 基础骨点短横定位标 |
| `定位` | `眼角` | `#B85B00` | 5.6 | 0.97 | 内外眦琥珀定位点 |
| `定位` | `细节定位` | `#C00078` | 3.8 | 0.95 | `detail_marks` 启用的细节短横定位标 |

---

### 4.4 PureRef 形态独立窗口设计（核心亮点）

#### 窗口形态与核心体验
- **极致单视口（Single Viewport）**：专注单一主画布的丝滑交互、角度微调与快速预设切换，不引入多切片画板复杂性。
- **无边框极简画布（Frameless）**：默认零菜单栏、零固定侧边栏、零标题栏占用，四周可自由缩放并支持屏幕边缘微吸附。
- **背景模式一键切换**：透明底（搭配桌面/绘画软件叠图）、纯白纸底、中性灰纸底、棋盘格。
- **PureRef 级悬浮特性**：
  - **全局置顶（Always-on-Top）**：始终浮于 Photoshop / CSP / Krita 等绘画软件之上（快捷键 `Ctrl+Shift+T`）。
  - **窗口级透明度**：20%–100% 平滑调节（`Ctrl+滚轮`）。
  - **鼠标穿透叠图模式（Click-through Overlay）**：开启后 OS 级透传所有鼠标与数位笔事件到下层绘画软件，辅助线变为纯视觉浮层；通过全局热键（如 `Ctrl+Shift+O`）随时恢复交互，防止"锁死无法点击"。
  - **清晰的使用场景边界**：在 UI 引导与文档中明确区分——**浮窗鼠标穿透叠图 = 临时核形与结构对比**（独立窗口天然不随宿主绘画软件同步缩放、旋转、水平翻转或平移）；**分图层导出导入 = 正式起稿与长时间绘制**。以此避免建立错误的跨软件画布同步预期，也无需重新引入宿主耦合。
  - **位置与画布记忆**：自动保存上次窗口位置、尺寸、置顶状态与画布设置。

#### 交互手势与快捷键映射表

| 操作 | 作用 |
|---|---|
| `左键拖拽` | 轨道旋转相机（`yaw` / `pitch`） |
| `Shift + 左键` 或 `中键拖拽` | 平移镜头观察目标（`target`） |
| `Alt + 左键拖拽` | 镜头滚转（`roll`） |
| `滚轮` | 缩放取景范围（`extent`）；广角透视时也可切换为推拉 `distance` |
| `右键拖拽` | 像 PureRef 一样拖动整个无边框窗口位置 |
| `Ctrl + 滚轮` | 调节整个窗口透明度（20%–100%） |
| `数字键 1 / 2 / 3 / 4` | 快速显隐 `透视` / `结构` / `切面` / `定位` 四个图层 |
| `Tab` 或鼠标移至窗口底/侧边缘 | 唤出/收起极简悬浮微调 HUD（半透明浮层，不挤压画布） |
| `Ctrl + C` | 复制当前画布（透明底高清 PNG，可选 SVG 文本）到系统剪贴板 |
| `Ctrl + E` | 打开紧凑导出条（分层 SVG / 拆分 SVG / 分层 PSD / PNG） |
| `Ctrl + Shift + T` / `Ctrl + Shift + O` | 切换全局置顶 / 切换鼠标穿透叠图模式 |
| `R` | 重置当前视角到上一个预设或 AI 推送快照 |

#### 悬浮微调 HUD 内容（默认收起，暗色毛玻璃风格）
1. **角色与模型**
   - DNA 快速下拉切换（内置基准 + 工作区自定义档案）、模型切换（`头像` / `手部` / `半身` / `全身`）。
2. **角度与焦距滑块区（核心微调控件）**
   - **角度滑块**：`Yaw`（方位 `-180° ~ +180°`）、`Pitch`（俯仰 `-90° ~ +90°`）、`Roll`（滚转 `-180° ~ +180°`）。
   - **焦距 / 视角双向联动滑块**：透视镜头下按 35mm 全画幅竖向高度 24mm 换算，实时同步显示 **等效焦距 `12mm ~ 200mm`** 与 **垂直视角 `FOV (°)`**（换算关系：`f_35mm = 12 / tan(fov_y / 2)`；参考锚点：`16mm ≈ 74°` 强烈近大远小、`24mm ≈ 53°` 动态感、`35mm ≈ 38°` 略带夸张、`50mm ≈ 27°` 自然、`85mm ≈ 16°` 柔和肖像、`135mm ≈ 10°` 趋近正交压缩）；鱼眼模式扩展至 `180°`；正交镜头自动灰置焦距滑块并突出 **`Extent` 取景缩放滑块**。
   - **🔒 锁定主体大小（Dolly Zoom · 默认开启）**：复用底层 `space.py` `preset()` 的原生机制（`dist = extent / (2 * tan(fov / 2))`）。开启时调节焦距自动联动相机距离，使角色头部在画面中的占比基本保持不变，画师可直观对比 `16mm ↔ 135mm` 的纯透视形变；关闭时固定机位距离，按普通变焦裁剪画面。
   - **精密微调交互**：支持 `Shift + 拖动` 细调（0.1× 灵敏度）、双击数值框精确键盘输入、双击滑杆标题或右键单键复位，拖动期间实时 60fps 刷新主画布。
3. **用户预设保存与管理区（Presets）**
   - **一键保存当前预设**：填写名称与备注即可保存，自动截取当前画布生成轻量缩略图卡片，持久化在 `<workspace>/presets/`。
   - **三种保存粒度**：
     - `camera_only`（仅镜头类型、角度、焦距/FOV、`Extent`、`target`）
     - `camera_and_pose`（镜头 + 头/颈/下颌/四肢姿态、眼开度、视线模式与 `detail_marks`）
     - `full`（完整方案：含选定 DNA、镜头、姿态及 4 层显隐/不透明度）
   - **预设操作**：单击卡片即刻应用、覆盖更新、重命名、删除、置顶收藏、按类型筛选；支持与 MCP 的 `preset_*` 工具双向实时互通。
4. **各图层与 12 支辅助笔精细显示控制区**
   - **4 层独立显隐与独显（导出层结构保持整洁）**：`透视`、`结构`、`切面`、`定位` 四层各有独立眼睛开关（同步快捷键 `1–4`）；`Alt + 点击` 某层进入独显（Solo），再次 `Alt + 点击` 恢复全部先前状态。导出文件仍保持 **4 个顶层图层**，避免导入 CSP / PS 后产生 12 个碎图层。
   - **折叠展开 12 支辅助笔细控**：点击「展开笔类」可独立开关 `辅助`、`截面`、`背线`、`骨点`、`眼球经纬`、`球冠`、`眼裂`、`切面`、`透视`、`定位`、`眼角`、`细节定位` 12 支笔（例如细化眼睛时仅保留眼球、眼裂、虹膜与眼角）。
   - **6 套开箱即用显示预设（View Profiles）**：降低新用户面对密集网格的理解成本：

| 显示预设 | 标识 | 保留的辅助笔 / 图层内容 | 适用场景 |
|---|---|---|---|
| **极简起稿** | `minimal_sketch` | `辅助` 主轴线、`定位` 与 `眼角` 五官骨点（隐藏繁密截环与切面） | 新手上手、快速起稿 |
| **头部体块** | `head_planes` | `截面`、`切面`、`背线`、`辅助`（含侧削圆与下颌转折） | 确定头骨朝向与明暗转折 |
| **眼部研究** | `eye_study` | `眼球经纬`、`球冠`、`眼裂`、`眼角`（关掉其余无关辅助线） | 精细刻画眼睛、虹膜与眼睑 |
| **五官定位** | `landmarks_only` | `定位`、`眼角`、`细节定位`、`骨点` | 核对眉眼鼻口耳相对位置 |
| **透视分析** | `perspective_grid` | `透视`、`辅助`、`截面` | 检查近大远小与镜头压缩 |
| **完整结构** | `full_structure` | 全部 4 层 12 支笔（默认） | 深入解剖研究与参数审计 |

   - **独立不透明度滑块与遮挡模式**：四层各有独立的 `0% ~ 100%` 不透明度滑块，另提供全局描边粗细倍率（`0.5× ~ 2.5×`）与遮挡模式切换器（`完整透视` / `弱化遮挡` / `仅可见结构`）。
   - **与导出结果严格同步**：当前窗口的图层显隐、12 支笔开关、遮挡模式与不透明度直接生效于导出——SVG / 拆分 SVG 中隐藏层或隐藏笔类默认跳过（或按选项标注 `display="none"`），可见层精确写入 `<g opacity="...">`；PSD 中精确写入图层隐藏标志与 byte 级 `opacity`（`0–255`）；PNG 中按相同显隐与透明度合成。
5. **姿势、表情与导出把手**
   - 头/颈旋转、下颌张开度、左右眼开度、视线模式（正前/朝镜头/手动 XY 靶盘）、`detail_marks` 标签开关。
   - 底部/角落常驻极简「拖出图标（Drag-Out Handle）」：默认按用户偏好拖出 `guides.svg`、`layers/*.svg`、`guides.psd` 或透明 `guides.png`。

#### 双态渲染管线（保证跟手）
- **交互拖拽态（Interactive Pass）**：拖动鼠标/滑杆时关闭 `measure_visibility` 遮挡射线与冗余点简化，直接通过 `QPainter` 抗锯齿绘制投影折线，单帧目标 `< 16ms`（≥ 60fps）。
- **静止精算态（Settle Pass）**：松手 `120ms` 后自动补算一次完整投影（更新 `positions`、`face` 摘要与按需遮挡诊断），无界面闪烁，并把最终状态写入 `StageState`。

---

### 4.5 主流绘画软件分图层导入方案

由于各大绘画软件对 SVG 多图层的导入行为差异极大，LoomCast 提供 **4 套互补的标准通用导出格式**：

#### 1. `guides.svg` — 单文件 4 层命名矢量 SVG（首选矢量方案）
- 纯 Python 生成，严格遵循 SVG 1.1 + Inkscape 图层命名规范：
  ```xml
  <g id="透视" inkscape:groupmode="layer" inkscape:label="透视" opacity="1.0">
    <polyline points="..." fill="none" stroke="#986021" stroke-width="2.2"
              stroke-opacity="0.42" stroke-linecap="round" stroke-linejoin="round"
              data-part="视平线" data-pen="透视" />
  </g>
  ```
- 包含 `透视`、`结构`、`切面`、`定位` 4 个顶层命名 `<g>` 组；每个对象保留 `data-part` 与 `data-pen`，无损放大不失真。

#### 2. `layers/*.svg` — 4 层拆分独立矢量 SVG 组（专治 CSP 合并图层问题）
- 导出 `01-透视.svg`、`02-结构.svg`、`03-切面.svg`、`04-定位.svg`（尺寸与 viewBox 严格一致）。
- **核心价值**：Clip Studio Paint 导入单文件 SVG 时通常会将全部路径合并为单个矢量图层；通过一次性全选拖入或批导入这 4 个等尺寸文件，即可在 CSP 里得到 **4 个完全独立、可各自擦改与调整线宽的矢量图层**。

#### 3. `guides.psd` — 纯 Python 4 层命名 RGBA PSD（专治 PS / Procreate / SAI2）
- 不依赖 Photoshop 或第三方重型 C++ 库，基于纯 Python + `numpy` + `Pillow` 写出标准 Adobe PSD 二进制格式（RGB 8-bit、PackBits RLE 压缩）。
- 内置 `透视`、`结构`、`切面`、`定位` **4 个独立透明通道的命名栅格图层**，保留每层独立图层名称、显隐状态与默认不透明度，支持任意导出倍率（如 1× / 2× 高清）。
- *可选附带背景参考纸层（默认关闭，确保导入即透明可叠）*。

#### 4. `guides.png` & 系统剪贴板
- 高清透明底/纸底光栅预览图（支持 2× 超采样抗锯齿、局部 `box + zoom` 放大、可选编号与色卡图例）。
- 支持 `Ctrl+C` 一键写入剪贴板（Windows 优先保留透明 PNG + DIB 双格式），任意软件 `Ctrl+V` 即用。

#### 主流绘画软件兼容性矩阵（预期行为，待 `v0.1` 按具体版本实测确认）

> **说明**：不同绘画软件在「**直接打开文件**」与「**拖入已有文档**」两种操作下的图层表现往往不同。下表先记录设计预期，所有条目均须在 `v0.1` 验收时标注具体软件版本号并完成人工开图实测后再定案。

| 绘画软件 | 推荐导出格式 | 直接打开文件（预期） | 拖入已有文档（预期） | 验证状态 |
|---|---|---|---|---|
| **Clip Studio Paint (CSP)** | `layers/*.svg`（或 `guides.psd`） | 分别打开为单层矢量 / 打开 PSD 得 4 独立栅格层 | 全选拖入 4 个拆分 SVG 预计得 **4 个独立矢量图层**；单文件 SVG 易合并为单层 | 待实测（记版本） |
| **Photoshop** | `guides.psd` | 直接打开得 **4 个独立命名透明图层** | 拖入现有画布通常默认变为**单个智能对象**（双击可进分层） | 待实测（记版本） |
| **Krita** | `guides.svg`（或 `guides.psd`） | 直接打开预计解析 `inkscape:groupmode="layer"` 得 4 层 | 拖入/作为图层导入需实测是否合并或保留子组 | 待实测（记版本） |
| **Procreate (iPad)** | `guides.psd`（AirDrop/云盘导入） | 导入新作品预计得 **4 个独立命名透明图层** | 不适用（移动端无桌面拖入） | 待实测（记版本） |
| **SAI2 / MediBang** | `guides.psd` | 直接打开预计得 **4 个独立命名透明图层** | 拖入行为按软件版本待核 | 待实测（记版本） |
| **Illustrator / Affinity / Inkscape / Figma** | `guides.svg` | 打开预计得 **4 个命名分组/图层，全矢量可编辑** | Figma 粘贴/拖入 SVG 预计保留 `<g id="...">` 命名结构 | 待实测（记版本） |

#### 窗口内一键拖出（Drag-Out）
- 抓起悬浮 HUD 或角落极简拖出把手即可触发 OS 原生 `QDrag`（携带临时目录生成的目标格式文件 URL）。
- 支持用户预设默认拖出格式：`分层 SVG` / `4 个拆分 SVG` / `分层 PSD` / `透明 PNG`。

---

### 4.6 自然语言一键生成 ⇄ 窗口手动微调双向联动

#### 自然语言解析策略
1. **主入口：MCP Agent（唯一自然语言入口）**
   - 内置只读资源 `loomcast://presets/camera-vocabulary`，系统化沉淀摄影构图与姿态口语到精确数值的映射：
     - **视角方位**：`正面` (`yaw=0`)、`微侧脸` (`yaw=15`)、`四分之三侧脸` (`yaw=32..38`)、`正侧面` (`yaw=90`)、`背斜` (`yaw=145`)。
     - **机位俯仰**：`平视` (`pitch=0`)、`微俯拍` (`pitch=15`)、`高俯视` (`pitch=40`)、`微仰视` (`pitch=-12..-18`)、`低机位仰视` (`pitch=-32`)、`虫视` (`pitch=-60`)。
     - **镜头感**：`人像压缩/特写` (`长焦`, `fov=16..24`)、`标准` (`fov=34..45`)、`强透视/冲击感` (`广角`, `fov=70..90`)、`夸张畸变` (`鱼眼`, `fov=110..130`)、`设定稿三视图/无透视` (`平行`)。
     - **取景景别**：`面部特写`、`胸像`、`半身`、`全身`（映射到对应 `model` 与 `extent`）。
     - **表情/视线**：`微张口`（`下颌 rotation[0]=8..14`）、`闭眼`/`半睁`（`开度=0 / 0.5`）、`看向镜头`（`gaze: {}`）、`看左上方/右上方`（世界坐标 `gaze.target`）。
   - Agent 既可一次性调用 `stage_set`，也可在多轮对话中先 `stage_get` 读取当前窗口状态（保留用户刚手动拖过的角度），再用 `stage_adjust` 做**相对增量修改**（如「仰角再抬高 8 度」「把焦距拉广一点」）。

#### `StageState` 状态中枢与并发同步
- 以单一 `StageState` 作为窗口与 MCP 的唯一真相源，包含：`revision`（单调递增整数）、`source`（`"ui" | "mcp" | "preset"`）、`dna`、`scene`、`size`、`layer_visibility`、`layer_opacity`、`stroke_scale`、`export_preset`、`updated_at`。
- **防互相覆盖**：MCP 调用 `stage_set` / `stage_adjust` 时可传 `expected_revision`（可选乐观锁）；若期间画师恰好在窗口里拖过镜头，返回 `REVISION_CONFLICT` 及最新 `state`，避免 AI 覆盖掉用户手调成果。
- **单实例拉起**：如果用户通过 MCP 调用 `stage_set` 时悬浮窗尚未启动，可根据配置自动拉起（或提示启动），未启动时仍可通过无头 `project_guides` 正常工作。

---

## 5. MCP 协议接口设计（MCP Interface Specification）

### 5.1 传输与运行配置
- **默认传输**：`stdio`（适配 Antigravity、Claude Desktop、Cursor、Codex 等）。
- **扩展传输**（`v0.3`）：`Streamable HTTP`（仅绑定 `127.0.0.1`，令牌鉴权）。
- **启动参数 / 环境变量**：
  - `--workspace <path>`（`LOOMCAST_WORKSPACE`）：可写工作区根目录。
  - `--allow-ref-dir <path>`（可重复）：只读参考图目录白名单。
  - `--stage-ipc <addr>`（可选）：连接已启动 PureRef 悬浮窗的本地 IPC 地址与 token 文件。

### 5.2 Tools 清单（6 组共 23 个工具）

**上下文防膨胀原则**：大产物（IR JSON、SVG、PSD、PNG）默认落盘返回摘要 + 路径 + SHA-256 哈希；Agent 通过 `dna_get`、`query_landmarks`、`render_guide_preview` 按需切片读取。

| 分组 | 工具名 | 副作用 | 核心输入 | 核心输出（摘要） |
|---|---|---|---|---|
| **Stage 联动** | `stage_get` | 只读 | `include_landmarks?: bool` | 当前 PureRef 窗口的 `revision`、`dna`、`scene`、`size`、`lock_subject_size`、`view_profile`、`layer_visibility`、`pen_visibility`、`layer_opacity`、`occlusion_mode`、`stroke_scale`、`source` 与可选核心锚点 |
| **Stage 联动** | `stage_set` | 更新窗口 | `dna?`, `scene?`, `size?`, `lock_subject_size?`, `view_profile?`, `layer_visibility?`, `pen_visibility?`, `layer_opacity?`, `occlusion_mode?`, `stroke_scale?`, `expected_revision?`, `auto_launch?: bool` | 更新后的 `revision` 与场景摘要；`< 50ms` 推送刷新窗口 |
| **Stage 联动** | `stage_adjust` | 更新窗口 | `delta: {yaw?, pitch?, roll?, fov?, focal_mm?, lock_subject_size?, extent?, distance?, target_delta?, jaw_angle?, head_rot?, neck_rot?, left_eye_open?, right_eye_open?, gaze_mode?, gaze_offset?, view_profile?, show_layers?, hide_layers?, pen_visibility?, layer_opacity?, occlusion_mode?, detail_marks?}`, `expected_revision?` | 基于当前窗口状态叠加相对增量，适合连续自然语言对话微调 |
| **Stage 联动** | `stage_export` | 写工作区 | `formats: ("svg_layered"\|"svg_split"\|"psd"\|"png"\|"ir")[]`, `out_name`, `scale?: 1\|2`, `transparent?: bool`, `copy_to_clipboard?: bool` | 基于当前窗口精确状态（含图层显隐与不透明度）导出的各文件路径、图层清单、哈希与剪贴板状态 |
| **用户预设** | `preset_list` | 只读 | `scope?: "all"\|"camera_only"\|"camera_and_pose"\|"full"`, `pinned_only?: bool` | 用户已保存预设列表（名称、粒度、缩略图路径、收藏状态、摘要参数） |
| **用户预设** | `preset_save` | 写工作区 | `name`, `scope: "camera_only"\|"camera_and_pose"\|"full"`, `overwrite?: bool`, `description?`, `source?: "stage"\|"scene"` | 从当前窗口或指定场景保存预设及自动缩略图至 `<workspace>/presets/` |
| **用户预设** | `preset_apply` | 更新窗口 | `name`, `expected_revision?` | 将指定预设应用到 PureRef 悬浮窗并返回新 `revision` 与状态摘要 |
| **用户预设** | `preset_delete` | 写工作区 | `name` | 删除工作区指定预设及其缩略图 |
| **DNA** | `dna_list` | 只读 | `source?: "all"\|"builtin"\|"workspace"` | 角色名、来源、校准状态、字段数、描述 |
| **DNA** | `dna_get` | 只读 | `name`, `prefix?: string`, `keys?: string[]` | 元数据与筛选后的 `nodes` 子集 |
| **DNA** | `dna_validate` | 只读 | `name?` 或 `data?` | 校验结果、字段数、兼容迁移提醒、约束错误明细 |
| **DNA** | `dna_copy` | 写工作区 | `source`, `dest`, `description?` | 新建副本路径；`calibration` 重置为 `"未校准"` |
| **DNA** | `dna_patch` | 写工作区 | `name`, `changes: [{key, expected_before, after}]`, `calibration?`, `references?`, `description?` | 乐观锁 + 全约束校验后原子写入（内置只读库拒写） |
| **DNA** | `dna_compare` | 只读 | `dna_a`, `dna_b`, `scene`, `size`, `parts?: string[]`, `lens?` | 差异节点列表、按 `shift_px` 排序的锚点偏移对照 |
| **DNA** | `dna_audit` | 只读 | `name`, `include_details?: bool`, `models?: string[]` | `counts`、`by_model`、`no_guide_change`、`unverified`；支持 progress notification |
| **无头投影** | `scene_init` | 只读/可选写 | `model`, `lens`, `width?`, `height?`, `output_path?` | 合法默认 `scene.json` |
| **无头投影** | `project_guides` | 写工作区 | `dna`, `scene`, `size: [w,h]`, `name`, `formats: ("ir"\|"svg_layered"\|"svg_split"\|"psd"\|"png")[]`, `view_profile?`, `pen_visibility?`, `occlusion_mode?`, `measure_visibility?: bool`, `lens_override?` | `out_dir`、各产物路径、`projection_hash`、计数与几何摘要 |
| **无头投影** | `query_landmarks` | 只读 | `projection_dir`, `parts?: string[]`, `groups?: string[]`, `in_frame_only?: bool`, `include_paths?: bool` | 按条件过滤后的 `anchors` 坐标/深度/遮挡状态与路径元数据 |
| **无头投影** | `render_guide_preview` | 可写/内联 | `projection_dir`, `layers?: string[]`, `transparent?: bool`, `box?: [x,y,w,h]`, `zoom?: 2..8`, `show_labels?: bool`, `show_legend?: bool`, `inline_image?: bool`, `out_name?` | PNG 路径及可选 MCP `ImageContent` |
| **拟合** | `fit_check` | 写报告 | `dna`, `views[]`, `out_name`, `render_overlay?: bool` | 忽略 `adjust`/`fit_gaze`，返回四组误差统计、遮挡排除与发厚检查 |
| **拟合** | `fit_solve` | 写报告 | `dna`, `views[]`, `adjust: Record<string, number>`, `out_name`, `render_overlay?: bool` | 6 阶段防耦合求解，返回 `changes`、`errors_px`、眼部/眼睑/视线报告与叠图（绝不改写 DNA） |
| **拟合** | `fit_gaze` | 写报告 | `dna`, `views[]`, `out_name`, `distance?: number`, `vergence?: bool`, `render_overlay?: bool` | 高频封装：固定眼球反解每图 `scene.gaze.target` 与虹膜法向 |
| **图谱** | `generate_atlas` | 写工作区 | `dna_primary?`, `dna_compare?`, `out_name` | 离线交互式 HTML 定位图谱路径与覆盖率摘要 |

#### 关键联动工具示例

**`stage_adjust`（连续自然语言对话微调）**：
```json
{
  "expected_revision": 7,
  "delta": {
    "pitch": -6.0,
    "yaw": 8.0,
    "fov": 12.0,
    "jaw_angle": 10.0,
    "gaze_offset": [1.5, 0.8, 0.0],
    "hide_layers": ["定位"]
  }
}
```

### 5.3 Resources 清单（9 个 URI）

| URI | MIME 类型 | 说明 |
|---|---|---|
| `loomcast://presets/camera-vocabulary` | `application/json` | 自然语言摄影构图、角度、焦距、景别与表情语义词表（供 MCP `nl_to_camera_stage` 使用） |
| `loomcast://presets/user` | `application/json` | **新增**：用户已保存镜头/姿态/完整预设索引列表 |
| `loomcast://dna/catalog` | `application/json` | 内置与工作区全部 DNA 目录索引 |
| `loomcast://dna/{name}` | `application/json` | 指定人物完整 DNA JSON |
| `loomcast://schema/node-fields` | `application/json` | 223 必填 + 3 可选字段类型清单 |
| `loomcast://presets/lenses` | `application/json` | 14 种镜头预设与参数说明 |
| `loomcast://presets/models` | `application/json` | 4 类模型、`detail_marks` 可选组与默认取景框 |
| `loomcast://presets/guide-styles` | `application/json` | 4 层语义结构与 12 支辅助笔色卡/宽度/透明度 |
| `loomcast://guides/head-neck-spec` | `text/markdown` | 精简结构化头颈逐点定位与单位说明 |

### 5.4 Prompts 清单（4 个工作流模板）

| Prompt 名称 | 参数 | 用途 |
|---|---|---|
| `nl_to_camera_stage` | `description`, `character?`, `preserve_current?` | 指导 Agent 将口语化描述（机位/景别/角度/焦距/表情/视线）或用户预设名转译为精确 `stage_set` / `stage_adjust` / `preset_apply` 调用 |
| `calibrate_head_neck_workflow` | `character`, `view_count`, `has_side_view` | 固化 6 阶段头颈拟合 SOP 与 7 条防耦合红线 |
| `create_character_guides` | `character`, `model`, `lens`, `purpose` | 无头生成分图层矢量/PSD 并执行局部预览复核 |
| `audit_dna_change` | `before_dna`, `after_dna`, `focus_parts` | 改参后的 `dna_compare`、留出视角复核与 `dna_audit` 流程 |

### 5.5 结构化错误模型

统一返回 `isError: true` + `{ code, message, hint, details }`：

| 错误码 | 触发场景 | 建议修正方向 |
|---|---|---|
| `VALIDATION_ERROR` | 字段缺失、类型/范围错误、截面无序、相机或导出参数非法 | 按 `details` 修正数值与类型 |
| `COUPLING_VIOLATION` | 触发 7 条拟合防耦合红线之一 | 拆分 `adjust` 到独立轮次或移除 `fit_gaze` 视图 |
| `ILL_CONDITIONED_FIT` | SVD 奇异值过小、缺少斜侧/多视角证据、试探越界 | 补充独立角度、冻结弱项或缩小步幅 |
| `CONFLICT_OR_EXISTS` | 目标输出目录已存在、`dna_patch` 的 `expected_before` 或 `stage_*` 的 `expected_revision` 不匹配 | 换名输出或先读回最新状态再提交 |
| `READONLY_BUILTIN` | 尝试改写内置 `基础女` / `基础男` | 先调用 `dna_copy` 创建工作区副本 |
| `SANDBOX_VIOLATION` | 路径穿越或越界访问非授权目录 | 将文件移入 `--workspace` 或 `--allow-ref-dir` |

---

## 6. 技术架构、GUI 选型与目录规划

### 6.1 GUI 框架选型：已锁定 PySide6 (Qt6) · 体验优先

PureRef 本身即基于 Qt 架构构建；在「一切以极致使用体验优先」原则下，**已最终锁定 PySide6 (Qt6)**，搭配定制暗色毛玻璃悬浮控件：

| 评估维度 | **PySide6 (Qt6) · 推荐** | Tauri + Python Sidecar |
|---|---|---|
| PureRef 级无边框/置顶/透明度 | 原生 `FramelessWindowHint` + `WindowStaysOnTopHint` + `windowOpacity` 极度成熟 | 需额外处理 WebView2 背景透明与 Win32 API 兼容 |
| **鼠标穿透叠图（Click-through）** | 原生 `WindowTransparentForInput`，一行开启/关闭 | 需自定义 Rust Win32 钩子 |
| **跨软件原生拖出（Drag-Out）** | 原生 `QDrag` + `QMimeData.setUrls`，直接拖进 CSP/PS/Krita | Web 拖拽难以直接向桌面宿主投递本地文件 |
| 60fps 矢量渲染与零拷贝 | `QPainter` 直接消费 `loomcast.core` 内存折线，**同进程零序列化** | 每次拖拽需跨进程 IPC 传 JSON 或重绘 Canvas |
| 工程复杂度与维护 | 单语言（全 Python），打包体积可控，与几何内核紧耦合 | 需同时维护 Python + Rust + TypeScript 三套工具链 |

### 6.2 分层与双端通信架构图

```mermaid
flowchart TB
    subgraph External["外部调用方与目标软件"]
        A1["AI Agent / VLM (MCP stdio)"]
        A2["画师鼠标 / 数位笔"]
        A3["CSP · Photoshop · Krita · Procreate · Figma"]
    end

    subgraph App["LoomCast 桌面浮窗进程 (loomcast ui)"]
        U1["PureRef 无边框画布 (QPainter 60fps)"]
        U2["悬浮微调 HUD · 拖出把手"]
        U3["本地 IPC 服务 (127.0.0.1 + token)"]
        U4["StageState 状态中枢 (revision)"]
    end

    subgraph MCP["MCP 协议进程 (loomcast mcp)"]
        M1["mcp_server.py (23 Tools / 9 Resources / 4 Prompts)"]
        M2["IPC 客户端 (连接运行中的浮窗)"]
    end

    subgraph Shared["共享纯 Python 核心 (无 GUI 依赖)"]
        S1["services · dna / projection / presets / fitting / compare / audit / atlas"]
        S2["core · validation / dna / space / solids / models / eyes / lids / projection"]
        S3["render · svg_exporter / psd_exporter / png_renderer / atlas_exporter"]
    end

    A1 --> M1
    M1 --> S1
    M1 --> M2
    M2 -- "stage_get / set / adjust / export" --> U3
    U3 <--> U4
    A2 <--> U1
    A2 <--> U2
    U1 <--> U4
    U2 <--> U4
    U1 --> S2
    U2 --> S3
    S1 --> S2
    S1 --> S3
    S3 -- "分层 SVG / 拆分 SVG / 分层 PSD / PNG" --> A3
    U2 -- "QDrag 拖出" --> A3
```

### 6.3 推荐目录结构

```text
D:\LoomCast\
├── pyproject.toml                  # 依赖分组：core(mcp, numpy, Pillow) + ui(PySide6)
├── README.md
├── docs\
│   └── PRD.md
├── src\
│   └── loomcast\
│       ├── __init__.py
│       ├── mcp_server.py           # MCP Server (23 Tools / 9 Resources / 4 Prompts)
│       ├── cli.py                  # CLI 调试与批处理入口 (loomcast ui / mcp / project / fit)
│       ├── workspace.py            # 路径沙箱、参考图白名单、不可变目录管理
│       ├── errors.py               # 6 类标准错误码
│       ├── stage\                  # 窗口与 MCP 双向联动中枢
│       │   ├── state.py            # StageState 与 revision 乐观锁
│       │   └── ipc.py              # 本地回环 IPC (token 鉴权)
│       ├── core\                   # 纯几何内核（零 Qt 依赖）
│       │   ├── validation.py
│       │   ├── guide_styles.py     # 纯视觉 4 层 12 笔色卡
│       │   ├── dna.py
│       │   ├── space.py
│       │   ├── solids.py
│       │   ├── construction.py
│       │   ├── models.py
│       │   ├── lids.py
│       │   ├── eyes.py
│       │   ├── aperture.py
│       │   ├── neck.py
│       │   ├── details.py
│       │   ├── planes.py
│       │   ├── face_metrics.py
│       │   ├── projection.py       # 支持 interactive 快速模式与 full 精算模式
│       │   └── scene.py
│       ├── services\
│       │   ├── dna_service.py
│       │   ├── projection_service.py
│       │   ├── presets_service.py      # 用户预设读写、三种粒度与缩略图
│       │   ├── fitting_service.py
│       │   ├── compare_service.py
│       │   ├── audit_service.py
│       │   └── atlas_service.py
│       ├── render\
│       │   ├── svg_exporter.py     # 单文件 4 层命名 SVG + 4 层拆分独立 SVG
│       │   ├── psd_exporter.py     # 纯 Python 4 层命名 RGBA PSD (PackBits RLE)
│       │   ├── png_renderer.py     # 离线预览 / 透明底 / 局部放大 / 图例
│       │   ├── overlay_renderer.py # 拟合叠图检查图
│       │   └── atlas_exporter.py   # 离线交互式 HTML 图谱
│       ├── ui\                     # 单视角 PureRef 形态独立悬浮窗（PySide6）
│       │   ├── app.py
│       │   ├── window.py           # Frameless / 置顶 / 透明 / 鼠标穿透
│       │   ├── canvas.py           # QPainter 60fps 矢量渲染与 PureRef 手势
│       │   ├── hud.py              # 角度/焦距滑块、4 层显隐与透明度控制、Drag-Out 把手
│       │   ├── presets_panel.py    # 预设缩略图卡片保存/加载/收藏/管理
│       │   └── calibration.py      # v0.3 参考图底图配准与可视化标点
│       └── assets\
│           ├── dna\
│           │   ├── 基础女.json
│           │   └── 基础男.json
│           ├── schema\
│           │   ├── node_fields.json
│           │   └── camera_vocabulary.json
│           ├── guides\
│           │   ├── 头颈.json
│           │   └── guide_styles.json
│           └── atlas\
│               ├── atlas.html
│               └── landmarks.md
└── tests\
    ├── test_parity_with_ai_painting.py
    ├── test_dna_and_patch.py
    ├── test_svg_and_psd_exports.py
    ├── test_fitting_and_gaze.py
    ├── test_stage_sync.py
    └── test_mcp_contract.py
```

### 6.4 依赖分层
- **无头核心（默认安装）**：Python `>= 3.10`、`mcp >= 1.0`、`numpy >= 1.24, < 3`、`Pillow >= 10.0, < 14`。
- **桌面浮窗扩展（`loomcast[ui]`）**：额外仅需 `PySide6 >= 6.6`。
- **零重型依赖承诺**：无 Qt WebEngine、无 OpenCV、无 PyTorch、无 Cairo。

---

## 7. 非功能需求、安全边界与验收标准

### 7.1 数值等价验收（Parity Baseline）
- 在相同 DNA（`基础女`/`基础男`）、相同 `scene.json` 和画布尺寸下：
  - 4 模型 × 代表镜头（`两点`、`平行`、`鱼眼`、`仰视`）锚点投影误差与 `D:\AI-painting` 基准 `< 1e-6 px`。
  - 现有拟合模拟用例（下颌角三视图、眼球/虹膜三视图、未知视线串联拟合、正交颈截面拟合、发厚区间头高拟合）建议值偏差 `< 1e-6`。
  - 两份内置基准 DNA 执行 `dna_audit` 的 `unverified` 为 0。

### 7.2 PureRef 窗口与导出性能验收
- **窗口冷启动**：`< 1.5 s`；常驻内存：`< 120 MB`。
- **交互帧率**：拖拽旋转/缩放单帧计算 `< 16 ms`（≥ 60fps）；松手精算 `< 100 ms`（离屏软件渲染计时仅用于回归基准，实际帧率与数位笔跟手性需在真实屏幕与数位板环境验收）。
- **MCP 联动延迟**：从 `stage_set` / `stage_adjust` 返回到窗口画面刷新 `< 50 ms`。
- **导出耗时**：1200×1500 分层 SVG `< 50 ms`；4 层拆分 SVG `< 80 ms`；4 层 RGBA PSD `< 350 ms`。
- **分层导入实测**：
  - `guides.svg`：XML 校验恰好含 4 个顶层 `<g inkscape:groupmode="layer">` 组；Illustrator / Figma 打开保留分组（实测 Krita 5.3.4.1 直接打开 `guides.svg` 仅生成 1 个含 4 组的矢量层）。
  - `layers/*.svg`：4 个文件等尺寸，全选导入 CSP 得到 4 个独立可编辑矢量层（纸底模式下仅 `01-透视.svg` 携带纸底矩形）。
  - `guides.psd`：可被 Photoshop / Krita / Procreate（及 Pillow/psd-tools 自动校验）正常打开，准确包含 `透视`/`结构`/`切面`/`定位` 4 个命名透明图层（含纸底时底层额外包含可编辑 `纸底` 图层）。

### 7.3 安全与隐私红线
- **路径沙箱**：所有磁盘读写经 `child(base, ...)` 校验真实规范化路径，拒绝路径穿越；拟合 `image` 仅允许读取 `--workspace` 或 `--allow-ref-dir` 内文件。
- **本地 IPC 安全**：仅监听 `127.0.0.1` 随机/配置端口，启用启动时生成的随机临时 token 校验，绝不暴露至局域网。
- **内置模板只读 & 拟合零破坏**：内置 `基础女`/`基础男` 永久不可改；拟合只出报告，采纳必须走带乐观锁的 `dna_patch`。
- **导出脱敏**：未来支持人物包分享时自动剥离本机绝对路径与原参考图。

### 7.4 绘画实用性验收（Artist Usability Acceptance）

工程指标（`< 1e-6 px`、60fps、低内存）只证明工具按预期运行；以下指标衡量画师使用 LoomCast 后是否真的画得**更快、更准、更轻松**：

| 验收项目 | 验收方法 | 建议目标 |
|---|---|---|
| **新用户上手** | 无开发背景的画师首次启动便携包 | 3 分钟内独立导出第一张可用辅助图，并了解 AI 拟合 DNA 的进阶能力 |
| **镜头构图** | 根据给定角度/透视描述调整目标参考 | 30 秒内获得满意辅助参考 |
| **辅助线可读性** | 观察复杂角度与侧脸下的结构（对比 6 套显示预设与遮挡模式） | 能迅速辨认主要五官及体块转折 |
| **跨视角一致性** | 使用未参与拟合的同人设定图留出验证 | 主要结构比例无明显失真 |
| **角色辨识度** | 多角色隐藏名称后进行纯结构辨认 | 相较 `基础女`/`基础男` 模板有明显提升 |
| **起稿效率** | 与画师原有工作流进行同难度对照 | 记录实际起稿耗时与结构返工次数变化 |
| **数位笔操作** | 在主流数位板与数位屏上实测旋转、滑块与穿透 | 无明显误触、穿透失效或锁死 |
| **自主复用** | 试用结束后回访后续实际约稿/练习 | 画师愿意在下一张遇阻时主动重新打开 LoomCast |

---

## 8. 里程碑与开源发布准备（Milestones & Open-Source Prep）

### 8.1 研发里程碑

| 阶段 | 交付内容 | 出口验收依据 |
|---|---|---|
| **`v0.1` Core & Multi-Format Export** | 完成 `loomcast.core` 无头内核迁入；实现 `dna_*`、`presets_service` 基础存取、`scene_init`、`project_guides`、`query_landmarks`、`render_guide_preview`；将 `psd_exporter`（纯 Python 4 层 RGBA PSD）与 `svg_exporter`（分层+拆分）并列作为一等公民实现；发布 `camera_vocabulary.json` 与基础 `stdio` MCP Server | 零 GUI 依赖；与 `D:\AI-painting` 投影数值对齐 `< 1e-6`；`dna_audit` `unverified == 0`；PSD 与两类 SVG 通过自动化结构校验，并在 **CSP / Photoshop / Krita** 明确记录版本完成「直接打开」与「拖入文档」双场景实测 |
| **`v0.2` PureRef Stage, Portable Trial & Live Link** | 开发 **单视角** PySide6 PureRef 悬浮窗（无边框/置顶/透明/鼠标穿透/手势微调/暗色毛玻璃 HUD/**角度与 35mm 等效焦距 Dolly Zoom 滑块**/预设缩略图保存切换面板/4 层显隐独显及不透明度 + **窗内 12 笔细控与 6 套显示预设**/静止态可选 `弱化遮挡` 与 `仅可见结构` 模式/一键拖出/剪贴板）；实现 `StageState` + 本地 IPC + MCP `stage_*` & `preset_*` 工具；上线 `nl_to_camera_stage` Prompt；**打包首批 Windows 绿色便携试用版** | 交互拖拽 ≥ 60fps；MCP 推送到窗口刷新 `< 50ms`；跑通「自然语言生成 → 鼠标与滑块手调 → 保存/切换预设 → 调显示预设与遮挡模式 → AI 回读微调 → 拖出导入绘画软件」闭环；完成首轮画师试用并收集第 7.4 节反馈 |
| **`v0.3` Fitting, Visual Calibration & Open-Source Prep** | 迁入 `fitting_service`（`fit_check`/`fit_solve`/`fit_gaze`）与 `overlay_renderer`；上线窗口内「参考图底图 + 交互式配准与标点校准」模式；迁入离线 `atlas.html` 与 `generate_atlas`；提供 `uvx` 分发；补齐开源发布清单 | 5 组核心拟合模拟用例与源项目对齐 `< 1e-6`；7 条防耦合红线测试全绿；离线图谱与窗口校准闭环实测通过；开源发布清单全部就绪 |
| **`v0.4` Artist DNA Sculpting Studio** | 面向普通画师的语义化 DNA 编辑界面：宏观造型滑块（眼睛大小、眼睛圆润度、面中长度、脸颊丰满度、下巴尖锐度、幼态程度等协同参数向量）与基于强先验锁深度的单视角画布拖点反解 | 普通画师无需了解 226 项字段名即可安全微调角色外观，改后自动通过跨视角一致性检查与 `dna_validate` |

### 8.2 开源社区发布准备清单

正式公开前需同步完成以下资产，覆盖普通画师、技术型画师与 AI 开发者三个圈层：

- [ ] **明确的开源许可证**（如 MIT / Apache-2.0，需与内置依赖及参考图来源相容）
- [ ] **DNA 模板及其衍生数据的独立授权说明**（清晰界定内置模板与用户自建/拟合 DNA 的分享与商用边界）
- [ ] **面向画师的清晰使用指南**（含悬浮窗操作、分图层导出与 AI 拟合 DNA 工作流引导）
- [ ] **一份完整公开的原创角色 DNA 拟合案例**（从参考图、量取、留出验证到多视角对比全流程可复现）
- [ ] **一组真实画师使用 LoomCast 辅助线完成草稿的案例**（含不同镜头与显示预设对照）
- [ ] **中 / 英双语 README**（后续精力允许时补充日语版本，覆盖同人与漫画创作生态）

---

## 9. 已确认产品决策记录（Decision Log）

以下 7 项产品决策已于 2026-12-29 全部确认并锁定（D1–D4 来自用户拍板，D5–D7 来自画师评审吸收）：

| 编号 | 决策主题 | 最终结论 | 落地约束 |
|---|---|---|---|
| **D1** | GUI 技术栈 | **PySide6 (Qt6)** | 以极致使用体验优先（同 PureRef 原生技术路线）：真系统级无边框透明与鼠标穿透、原生跨软件 `QDrag` 拖出、同进程 60fps 零拷贝渲染；核心 `loomcast.core` 保持零 Qt 依赖 |
| **D2** | 窗内微调、预设与图层控制 | **MCP 自然语言主入口 + 角度/焦距滑块 + 预设保存 + 图层显示控制** | 提供 `Yaw`/`Pitch`/`Roll` 与 35mm 等效焦距 `12–200mm` ⇄ `FOV` 双向滑块；支持 `camera_only` / `camera_and_pose` / `full` 三种粒度预设持久化与缩略图；4 层独立显隐、`Alt` 独显与 `0%–100%` 不透明度滑块严格同步到导出 |
| **D3** | 首批软件适配与导出优先级 | **CSP + Photoshop + Krita 首批打磨，PSD 与 SVG 并列一等公民** | 在 `v0.1` 同步完成 `guides.svg`（4 层命名）、`layers/*.svg`（4 独立矢量）与纯 Python `guides.psd`（4 层命名 RGBA PSD）；兼容性矩阵须按软件版本实测「直接打开」与「拖入文档」 |
| **D4** | 窗口视口形态 | **单视角（Single Viewport）** | `v0.2` 悬浮窗聚焦单主画布极致体验，通过预设卡片一键切换视角，不引入多切片画板 |
| **D5** | 细粒度显示与遮挡模式 | **4 层导出 + 窗内 12 笔细控 + 6 套显示预设 + 3 种可选遮挡模式** | 保持导出为 4 顶层不碎裂；窗内提供 `极简起稿`/`头部体块`/`眼部研究`/`五官定位`/`透视分析`/`完整结构` 预设；拖拽态恒定全实线保 60fps，静止态可选 `完整透视`/`弱化遮挡`/`仅可见结构`（复用 `obstructed()`） |
| **D6** | 焦距滑块主体大小锁定 | **默认开启 Dolly Zoom（锁定主体大小）** | 直接复用底层 `space.py` 固定 `extent` 联动 `distance` 机制，方便画师直观比较 `16mm ↔ 135mm` 的透视压缩与形变；关闭开关后可做普通变焦裁剪 |
| **D7** | 交付节奏、叠图边界与长期演化 | **便携试用包提前至 `v0.2`；语义 DNA 造型工坊排入 `v0.4`；明确叠图与导入分工** | 浮窗穿透叠图定位为「临时核形」，分层导入定位为「正式起稿」；`v0.2` 面向真实画师发放零配置 Windows 便携包收集第 7.4 节实用性反馈；面向普通画师的语义滑块与单视角拖点反解留作 `v0.4` |
