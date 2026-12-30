---
name: fit-head-neck-dna
description: 根据 LoomCast 新版 223+3 头颈 DNA 模板，从单张或多视图参考拟合或复核头颈节点、下颌角与眼部六项（内外眼角、眼球位置、眼球大小、视线方向、虹膜立体角、上下睑），解释节点、投影点与拟合报告。
---

# 头颈 DNA 拟合（LoomCast）

通过 LoomCast MCP Server、CLI（`loomcast-cli` / `loomcast`）或悬浮窗可视化校准面板（`Ctrl+Shift+C`）操作。**只用 DNA 时**，仅查节点、结构定义和本次投影，不得打开 `references` 列出的参考图、说明文档或旧稿。

- 新版基准模板（`基础女`、`基础男`）含 `nodes` **223 项必填 + 3 项可选 = 226 项**。带颈头像读取 **92 项必填 + 3 项可选 = 95 项**（含 5 项共享只读量）。
- 已退役的 `头.颌角`、`头.颌底`、`眼.虹膜半径比`、`眼.瞳孔*` 不得写入新版档案。内置 `基础女`、`基础男` 永久只读（试图修改返回 `READONLY_BUILTIN`）。
- 拟合报告默认按遮挡测量（`measure_visibility=True`）核对参考点；日常辅助线导出与悬浮窗默认按原笔色画实线（`full`），静止精算态可切换 `dim_occluded` / `visible_only`。

| 任务 | MCP / CLI / 文档入口 |
|---|---|
| 查点、解释投影 | [逐点定位表](references/landmarks.md)（`loomcast://guides/head-neck-spec`） · `generate_atlas` / `loomcast atlas` |
| 复核已有拟合 | [量取说明](references/measurements.md)（`loomcast://guides/measurements-and-reports`），调用 `fit_check` 或 `loomcast fit check`（忽略 `adjust` 与 `fit_gaze`），保留原档 |
| 新建或修正人物 | 用 `dna_copy` / `loomcast dna copy` 从完整模板复制工作区副本（默认 `基础女`）；采用建议时仅用带 `expected_before` 乐观锁的 `dna_patch` |
| 拟合方法与排错 | [拟合方法](references/fitting.md)（`loomcast://guides/fitting-methodology`） · [眼部参考](references/eyes.md)（`loomcast://guides/eye-fitting`） |
| 可视化标点校准 | 悬浮窗 `Ctrl+Shift+C` 打开「参考图配准与校准」面板（含底图叠放、配准、标点、试算预览与写入新副本） |

## 拟合顺序

1. **选档与逐图配准**　按[配准规则](references/fitting.md#配准每张图)记录方向、镜像、裁切与等比缩放。每张图分别设定 `size`、`scene`（镜头、头颈姿势、开颌、眼睛开度与视线）；多视图共用一套中性 `nodes`。读取工作区外参考图时需显式加入 `--allow-ref-dir` 白名单（越界返回 `SANDBOX_VIOLATION`）。
2. **去发厚与定裸头**　按[去发厚步骤](references/fitting.md#先定裸头再放回发量)分开记录发际、裸头顶截面、颅顶和主发团外顶，先定头部半轴、截面、后颅深度与面中线。
3. **鼻唇颏、下颌角与耳颈**　按[下颌角与面部转折拟合](references/fitting.md#下颌角与面部转折拟合)独立校准 `头.下颌角`（耳下下颚线转向下巴处，随下颌转动）；`颊面分界落点` 由模板按 `cheek_split = 0.155` 自动推算，不可作为实测点写入拟合。核对耳根、耳块与颈截面，胸廓与共享中环只读。
4. **眼部六项分步拟合**　按[眼部参考](references/eyes.md)依次分开校准，不混调耦合项（违者触发 `COUPLING_VIOLATION`）：
   - **内外眼角**：`头.内眦`、`头.外眦` 与可选 `眼.外眦退深比`（绑定球面，复核三维眦距 `W`）。
   - **眼球位置**：`头.眼窝`（用视线已知的正/斜视图 `虹膜心` 定位，禁止与球体或退深同轮求解，禁止只靠 `fit_gaze` 视图求解）。
   - **眼球大小与前后位置**：`眼.球半径比`、`眼.球心后退比`（固定眼窝，至少两张视线已知的独立视图，排除 `fit_gaze` 视图）。
   - **视线方向**：每图在量取 JSON 设 `fit_gaze` 或直接调用 `fit_gaze`（单眼固定距离解 2 自由度偏航/俯仰，双眼默认可联解 3 自由度汇聚），写回该图的 `scene.gaze.target`，不写入 DNA。
   - **虹膜立体角**：`眼.虹膜立体角`（单位 sr，依赖正确视线法向；量同眼对端或单端加实测中心）。
   - **上下睑与睑褶**：`眼.闭合切面角`（闭眼）→ `眼.上睑切面角`、`眼.下睑切面角`（正视全开优先）→ `眼.上睑随动比`、`眼.下睑随动比`（同眼同开度、不同视线俯仰）→ `眼.睑褶`（固定上睑后单独拟合）。
5. **分组试算与放回发量**　用 `fit_solve` / `loomcast fit solve` 按组试算（`render_overlay=True` 输出 `view-*.png` 叠图），比较 `observed`、`used` 与留出 `check` 的像素偏差及遮挡。头形、眼窝、两眦或球体变动后复量 `W`。裸头与五官确认后，再单独校准 `发.*`。
6. **保存和验收**　按[保存和验收](references/fitting.md#保存和验收)记录改值、依据、未校准项、`W`、各图视线与误差；用 `dna_patch`（`expected_before`）写入获准的工作区副本，重新跑 `fit_check` 复投，再完成 `dna_compare`、`dna_audit`（确认 `unverified` 为空）与可选 `generate_atlas`。

## 7 条防耦合硬红线（违者返回 `COUPLING_VIOLATION`）

1. 裸头字段与 `发.*` 不得同轮混调。
2. 按 `crown` 区间试算 `头.半轴[1]` 时，不得同时调整 `头.颅顶`。
3. `头.眼窝` 不得与 `眼.球半径比` / `眼.球心后退比` 同轮放开。
4. `眼.外眦退深比` 不得与 `头.外眦`、`头.内眦`、`头.眼窝`、`眼.球半径比` 或 `眼.球心后退比` 同轮放开。
5. `眼.上睑随动比` / `眼.下睑随动比` 不得与对应中性切面角同轮放开。
6. `眼.睑褶` 不得与 `眼.上睑切面角` 或 `眼.上睑随动比` 同轮放开。
7. 开启 `fit_gaze` 的视图绝不参与 `头.眼窝`、`眼.球半径比` 或 `眼.球心后退比` 的求解。

## 常见结构化错误码

| 错误码 | 含义与处理 |
|---|---|
| `COUPLING_VIOLATION` | 违反 7 条防耦合红线；拆分成多轮独立试算，或补充未开启 `fit_gaze` 的已知视线视图 |
| `ILL_CONDITIONED_FIT` | SVD 奇异值过小或局部试探越界；补充独立视角、冻结弱项或缩小 `adjust` 幅度 |
| `SANDBOX_VIOLATION` | 参考图/场景路径越出工作区或白名单；显式配置 `--allow-ref-dir` |
| `CONFLICT_OR_EXISTS` | 报告/图谱输出目录已存在，或 `dna_patch` 的 `expected_before` 过期；换新 `out_name` 或先 `dna_get` 回读 |
| `READONLY_BUILTIN` | 试图修改内置 `基础女` / `基础男`；先用 `dna_copy` 创建工作区副本 |
| `VALIDATION_ERROR` | 字段缺失、类型/数值越界、图片尺寸与 `size` 不一致；按 `message` / `hint` / `details` 修正 |
