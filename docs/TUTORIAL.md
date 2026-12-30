# LoomCast 零基础手把手教程

欢迎使用 LoomCast！这份教程**专门写给完全不懂技术的朋友**——就算你从来没打开过黑框命令行、没听过 Python、JSON、MCP 是什么，也能照着一步一步把 LoomCast 装好、用起来，甚至让 AI 帮你自动搭环境、调角度、捏专属脸型。

> **先吃一颗定心丸**：整份教程里，你**不需要自己敲任何一行代码或指令**。凡是需要“动技术”的地方，我们都为你准备好了可以直接复制粘贴的 **「发给 AI Agent 的一句话」**——你只需要把这句话发给 AI，让它替你干活，弹窗问你是否允许时点「允许」就行。
>
> 教程里部分小节末尾会有折叠起来的「给 AI 或进阶玩家看的技术参考」盒子。**普通用户完全不用点开**；如果你让 AI 顺着这份文档帮你干活，AI 会自己看里面的精确细节。

---

## 30 秒看懂几个词（后面会用到）

- **LoomCast 是什么**：一个能浮在你的绘画软件（CSP、PS、Krita、SAI2 等）旁边的 **3D 人物辅助线小人偶**。你可以任意转角度、换镜头（广角/长焦/仰视/俯视），然后把分好图层的辅助线直接拖进画布起稿。
- **角色 DNA（数字脸模档案）**：就像捏脸游戏的存档文件，里面记着角色的头骨宽窄、眼睛大小、下颌角位置等数据。软件自带的 **`基础女` / `基础男`** 是只读保护模板（绝对不会被弄坏）；校准后生成的专属脸模会另存一份副本。
- **工作区（`workspace`）**：你的**专属存档文件夹**。你捏好的角色副本、保存的常用角度预设、导出的辅助线文件、窗体位置记忆，全都在这个文件夹里。
- **AI Agent（会动手的 AI 助手）**：和只能陪你聊天的普通 AI 不同，本地 AI 编程助手（比如 Cursor、Trae、Windsurf、Antigravity、Claude Code 等）能**直接帮你打开文件夹、装软件、改配置、跑任务**。
- **MCP（AI 遥控器）**：给 LoomCast 插上一个小接口后，你就能直接用大白话吩咐 AI「帮我摆个微仰视 3/4 侧脸」，悬浮窗里的小人偶会立刻跟着动起来。

## 先选你的起步路线

| 你现在的情况 | 直接从哪一章开始 |
|---|---|
| 拿到的文件夹里**已经有 `LoomCast.exe`**（绿色便携版） | 直接双击启动，然后跳到 [第 2 章](#第-2-章手把手玩转悬浮窗5-分钟看懂所有按钮和手感) |
| 拿到的文件夹里**没有 `.exe`**（全是代码文件夹） | 从 [第 1 章](#第-1-章零基础安装与启动不会敲命令用-ai-agent-一句话部署) 开始，用一句话让 AI 帮你部署 |
| 已经打开悬浮窗，想**用大白话指挥 AI 摆角度** | 看 [第 4 章](#第-4-章给-loomcast-接上-ai-遥控器一句话配置-mcp-实时联动) |
| 已经会用，想**照着自己的参考图捏出专属角色脸型** | 看 [第 5 章](#第-5-章照着你画的角色捏出专属脸型角色-dna-校准) |

---

## 目录

- [第 1 章：零基础安装与启动（不会敲命令？用 AI Agent 一句话部署）](#第-1-章零基础安装与启动不会敲命令用-ai-agent-一句话部署)
- [第 2 章：手把手玩转悬浮窗（5 分钟看懂所有按钮和手感）](#第-2-章手把手玩转悬浮窗5-分钟看懂所有按钮和手感)
- [第 3 章：把辅助线放进你的绘画软件（核形叠图 vs 分图层起稿）](#第-3-章把辅助线放进你的绘画软件核形叠图-vs-分图层起稿)
- [第 4 章：给 LoomCast 接上 AI 遥控器（一句话配置 MCP 实时联动）](#第-4-章给-loomcast-接上-ai-遥控器一句话配置-mcp-实时联动)
- [第 5 章：照着你画的角色，捏出专属脸型（角色 DNA 校准）](#第-5-章照着你画的角色捏出专属脸型角色-dna-校准)
- [第 6 章：更多懒人进阶玩法（全部都能一句话让 AI 搞定）](#第-6-章更多懒人进阶玩法全部都能一句话让-ai-搞定)
- [第 7 章：遇到卡壳怎么办？（常见小状况自救 + 一句话找 AI 修）](#第-7-章遇到卡壳怎么办常见小状况自救--一句话找-ai-修)

---

## 第 1 章：零基础安装与启动（不会敲命令？用 AI Agent 一句话部署）

### 情况 A：你拿到的是绿色便携版（文件夹里有 `LoomCast.exe`）

这是最省心的方式，**不需要安装任何东西**：

1. 把压缩包**完整解压**到一个你找得到的文件夹（比如 `D:\Tools\LoomCast\`）。
   - 小提醒：不要直接在压缩包预览界面里双击打开，先解压出来。
2. 打开解压后的文件夹，找到 **`LoomCast.exe`**，直接**双击**。
3. 看到浮窗就可以开始使用。请把 `geometry`、`_internal` 和 `LoomCastEditor.exe` 留在原位。升级时先退出旧版，再解压到新文件夹。

0.4.0 的 Windows 主程序会直接打开轻量画布。复杂拟合、需特殊处理的量取文件或其他场景可能短时启动计算进程，或打开完整编辑器。编辑结束后收起面板，兼容场景会自动返回画布。两边使用相同工作区和本地连接。Python 的 `loomcast ui` 和 `loomcast-ui` 默认启动 Qt 编辑器。如需从命令行打开轻量画布，请先设置 `LOOMCAST_DESKTOP_EXE` 为主程序的完整路径。

> **你的数据存在哪里？**  
> 绿色便携版会自动把你的角色副本、预设、窗口位置记忆和导出的文件保存在应用文件夹外面的 `%LOCALAPPDATA%\LoomCast\workspace\`（在文件管理器地址栏粘贴这一串回车就能打开）。以后升级或重新解压新版本便携包，你的个人存档**不会丢失**。

---

### 情况 B：你拿到的是源码文件夹（里面没有 `LoomCast.exe`）

完全不用慌，你不需要学怎么敲命令，只要让 AI Agent 替你装好就行。

#### 第 1 步：打开一个能帮你操作电脑的 AI Agent

在电脑上打开任意一款支持操作本地文件夹和运行命令的 AI 工具（常见如 **Cursor**、**Trae**、**Windsurf**、**Antigravity**、**Claude Code** 等）。

#### 第 2 步：把 `LoomCast` 文件夹交给它

点击工具界面里的 **「打开文件夹 / Open Folder」**，选中你存放 LoomCast 的那个文件夹（里面能看到 `README.md`、`docs`、`src` 这些东西的那一层）。

#### 第 3 步：复制下面的一句话发给它

把下面整段话复制粘贴到 AI 聊天框里发送：

> **💬 发给 AI Agent 的一句话（自动部署并启动悬浮窗）**
>
> 请帮我部署并启动当前文件夹里的 LoomCast 桌面悬浮窗：先检查电脑上是否安装了 Python 3.10 或更高版本（没有的话告诉我怎么安装或帮我安装）；在这个文件夹里创建 `.venv` 虚拟环境并安装包含桌面界面的依赖 `.[ui]`；然后用 UTF-8 模式启动 `loomcast.cli ui --workspace workspace`。全程自动完成，最后用通俗中文告诉我是否启动成功以及以后怎么一键打开。

接下来你只需要做一件事：**当 AI 弹出确认框询问是否允许执行安装/运行操作时，点击「允许 / Run / Accept」**，泡杯茶等它跑完。几分钟后，LoomCast 悬浮窗就会自动弹出来！

#### 顺手再做一个「一劳永逸」的选择

如果你不想以后每次打开都要找 AI，可以再复制下面**任意一句**发给它：

> **💬 发给 AI Agent 的一句话（打包成双击就能开的绿色便携版 `LoomCast.exe`）**
>
> 请帮我把当前 LoomCast 打包成 Windows 绿色便携版：安装 `.[ui,build]` 依赖并运行 `.\packaging\build_portable.ps1`，完成后告诉我 `LoomCast.exe` 在哪个文件夹里，并帮我打开那个文件夹。

打包完成后，你以后只要像普通软件一样**双击 `dist\LoomCast-0.4.0-win-x64\LoomCast.exe`** 就能打开了。

如果不想打包，只想在桌面留一个双击启动图标，也可以发这一句：

> **💬 发给 AI Agent 的一句话（创建桌面一键启动快捷方式）**
>
> 请在我的电脑桌面上创建一个名为「LoomCast」的一键启动脚本或快捷方式，双击就能用当前 `.venv` 启动 LoomCast 悬浮窗（记得加 `-X utf8` 并使用当前目录的 `workspace`），不要弹出报错黑框。

当然，最简单的时候也可以随时重新打开这个文件夹，对 AI 说一句：**「帮我启动 LoomCast 悬浮窗」**。

<details>
<summary>🔧 给 AI 或进阶玩家看的技术参考（部署命令，不懂可完全忽略）</summary>

环境要求：Python `>= 3.10`（便携版无需 Python）。Windows PowerShell 5.1 下调用 Python 建议加 `-X utf8`，避免中文 JSON 乱码。

```powershell
# 1. 创建虚拟环境并安装（不含 UI 的纯核心用 -e . ；含悬浮窗用 -e ".[ui]" ；含测试与打包用 -e ".[dev,ui,build]"）
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[ui]"

# 2. 启动单视角 PureRef 独立悬浮窗（带参考图校准与本地 IPC）
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli ui --workspace workspace

# 3. 安装 Visual Studio 2022 C++ 工具和 Windows SDK 后，在 Windows x64 上构建绿色便携版（输出到 dist\LoomCast-0.4.0-win-x64\LoomCast.exe，不含 Qt6WebEngine*）
.\.venv\Scripts\python.exe -m pip install -e ".[ui,build]"
.\packaging\build_portable.ps1

# 4. 可选：使用 uvx 免管理虚拟环境直接运行无头 CLI / MCP
uvx --from . loomcast --help
uvx --from . loomcast-mcp --workspace .\workspace
```

三个注册命令入口：`loomcast`（统一 CLI）、`loomcast-ui`（直接开悬浮窗）、`loomcast-mcp`（直接开 MCP 服务）。  
工作区优先级：`--workspace` > `LOOMCAST_WORKSPACE` 环境变量 > 默认值（源码运行为 `./workspace`；便携版为 `%LOCALAPPDATA%\LoomCast\workspace`）。

</details>

---

## 第 2 章：手把手玩转悬浮窗（5 分钟看懂所有按钮和手感）

悬浮窗打开后界面非常干净，没有复杂菜单。你只需要记住**右上角一排小按钮**和**鼠标手势**就能立刻上手。

### 2.1 右上角一排小按钮分别管什么

| 按钮文字 | 快捷键 | 用白话说它的作用 |
|---|---|---|
| **`⤢ 拖出 SVG`** | 按住往外拖 / 右键切格式 | **最常用的导出把手**！按住直接拖进你的绘画软件画布。**右键点它**可以切换默认格式（分层 SVG / 4 个拆分 SVG / 4 层 PSD / 透明 PNG） |
| **`控制台`** | `Tab` | 打开 / 收起右侧的深色调节面板（换角色、调角度、开关图层、存预设都在里面） |
| **`校准`** | `Ctrl + Shift + C` | 打开 / 收起左侧的「参考图配准与校准」面板（照着自己的参考图捏脸用，见 [第 5 章](#第-5-章照着你画的角色捏出专属脸型角色-dna-校准)） |
| **`置顶`** | `Ctrl + Shift + T` | 让小窗口一直浮在所有软件最前面，不会点一下画布就躲到后面去 |
| **`穿透`** | `Ctrl + Shift + O` | 开启**鼠标穿透叠图**（鼠标直接点穿到下面的绘画软件，方便临时对形） |
| **`底色`** | — | 点一下循环切换背景：**透明 / 白纸 / 灰底 / 棋盘** |
| **`×`** | — | 关闭窗口（会自动记住你刚才的位置、大小和透明度） |

### 2.2 像 PureRef 一样丝滑的鼠标手势

| 你怎么按鼠标 | 画面怎么变 |
|---|---|
| **`左键拖动`** | 围绕人物**转镜头**（左右看侧脸 / 上下看俯仰） |
| **`Shift + 左键拖动`** 或 **`中键拖动`** | 上下左右**平移**人物位置 |
| **`Alt + 左键拖动`** | **歪斜滚转**画面（想画倾斜镜头时用） |
| **`滚轮`** | **放大 / 缩小**画面 |
| **`右键拖动`** | 拖动**整个小窗口**在屏幕上的位置（靠近屏幕边缘会自动轻轻吸住） |
| **`拖动窗口四条边 / 四个角`** | 自由拉大拉小窗口尺寸 |
| **`Ctrl + 滚轮`** | 调节整个窗口的**透明程度**（20%–100%，叠在画布上核形特别好用） |

### 2.3 右侧「微调控制台」（按 `Tab` 展开）

点右上角 **`控制台`**（或按键盘 **`Tab`**），右侧会出现四个标签页：**`镜头` / `图层` / `姿态` / `预设`**。

#### 标签页 1：「镜头」——换人、选镜头、调广角长焦

- **`角色`**：下拉切换脸模（默认内置 `基础女`、`基础男`，以后你自己捏的角色也会出现在这里）。
- **`模型`**：切换 **`头像` / `手部` / `半身` / `全身`** 四种模型。
- **`镜头`**：内置 14 种常用镜头预设，直接点就能切：
  - 日常最常用：**`一点`**（正对）、**`两点`**（经典 3/4 侧脸）、**`三点`**（带俯视立体感）、**`俯视`**、**`仰视`**、**`鸟瞰`**（大俯视）、**`虫视`**（大仰视）。
  - 特殊透视：**`广角`**（夸张近大远小）、**`长焦`**（压平五官更像平视肖像）、**`鱼眼`**（极强弯曲畸变）、**`平行`**（无近大远小，适合做三视图）、**`等距`**、**`正上方`**、**`正下方`**。
- **`背景`**：快速切换 **`透明` / `白纸` / `灰底` / `棋盘`**。
- **三个角度滑杆**：
  - **`方位 Yaw`**：往右拉看到角色左侧面，往左拉看到右侧面。
  - **`俯仰 Pitch`**：往右拉变成俯视，往左拉变成仰视。
  - **`滚转 Roll`**：画面逆时针/顺时针倾斜。
- **焦距滑杆（`等效焦距 (35mm)`）与 `🔒 锁定主体大小（Dolly Zoom）`**：
  - 把它当成相机的镜头焦距就好：
    - **`16mm` 左右**：强烈近大远小，动态冲击感强（漫画张力镜头）。
    - **`35mm` 左右**：略带一点自然透视感，最百搭。
    - **`50mm` 左右**：接近人眼自然看人的感觉。
    - **`85mm`–`135mm`**：五官几乎不变形、很柔和，像证件照或立绘肖像。
  - **推荐保持勾选 `🔒 锁定主体大小（Dolly Zoom）`**：这样你左右拖焦距时，人头的大小基本不变，能一眼对比出“广角变形”和“长焦压平”的区别。
  - **小疑问**：切到 **`平行`** 或 **`等距`** 时，焦距滑杆变灰拖不动是**正常的**！因为这类镜头本来就没有近大远小，此时直接用 **`取景范围 Extent`** 滑杆（或滚轮）控制大小就行。
- **滑杆隐藏小技巧**（所有滑杆通用）：
  - **按住 `Shift` 再拖滑杆**：进入慢速 `0.1×` 精密微调模式。
  - **双击滑杆标题** 或 **右键点滑杆**：瞬间恢复默认值。
  - **双击右侧数字框**：直接用键盘输入精确数字。

#### 标签页 2：「图层」——觉得线条太密？一秒变清爽

刚打开时如果觉得辅助线密密麻麻眼花，来这个页面挑一套最适合你此刻步骤的预设就好！

- **显示预设（6 套开箱即用）**：
  - **`极简起稿`**：只留中轴线、基础五官点位和眼角，画面最干净，适合**起草稿**。
  - **`头部体块`**：突出头骨朝向和侧削转折面，适合**定头部立体感**。
  - **`眼部研究`**：只留眼球、眼裂、虹膜和眼角，适合**专门扣眼睛**。
  - **`五官定位`**：重点看眉眼鼻口耳和骨点位置，适合**核对五官比例**。
  - **`透视分析`**：留出视平线、坐标轴和主要截面环，适合**检查空间透视**。
  - **`完整结构`**：全部 12 支辅助笔全开，适合**深入研究解剖结构**。
- **4 语义图层（`1 透视`、`2 结构`、`3 切面`、`4 定位`）**：
  - 点按钮（或按键盘数字键 **`1` / `2` / `3` / `4`**）可以单独隐藏或显示这一层。
  - **按住 `Alt` 再点击某个图层按钮**：可以**只看这一层（独显）**，再 `Alt + 点击` 一次就全部恢复。
  - 每层右边都有透明度滑杆，想让参考线淡一点就往左拖。
- **`▸ 展开 12 支辅助笔细控`**：点开后可以像调色盘一样，把具体某一种线（比如只关掉“背线”或只留下“球冠/眼裂”）单独开关。
- **遮挡模式**：
  - **`完整透视`**：前后所有线都画成实线（像透明玻璃人偶）。
  - **`弱化遮挡`**：被脸挡在背面的线自动变淡，更容易分辨正反面。
  - **`仅可见`**：被挡住的背面线条直接隐藏，画面最整洁。
  - *小贴士*：你用鼠标拖动旋转时，画面会暂时保持全实线保证不卡顿；**松开手等一小会儿（约 0.1 秒）**，遮挡效果就会自动算好显示出来。
- **`描边粗细倍率`**：觉得线条太细或太粗，左右拖这个滑杆（`0.5×–2.5×`）。

#### 标签页 3：「姿态」——歪头、张嘴、眨眼、看镜头

- **`头 / 颈 / 下颌`**：分别调节头部和脖子的俯仰/偏转/歪头，还有 **`下颌张开度`**（让角色微张嘴或大张嘴）。
- **`表情与视线`**：
  - 默认勾选 **`双眼开度联动`**，拖 **`左眼开度`** / **`右眼开度`** 就能同时做半睁眼或闭眼；取消勾选就能做单眼眨眼（Wink）。
  - 视线按钮：**`正前`**（呆呆看正前方）、**`朝镜头`**（一直盯着屏幕前的你）、**`手动靶盘`**（点它之后，用鼠标拖动下面的**蓝色小圆点**，指哪看哪）。
- **`细节定位组 (detail_marks)`**：勾选后会在画面上多标出 **`眼睑`、`口唇`、`鼻耳`、`发量`** 等更细的定位点（换成手部或全身模型时，还会自动变成 `指甲`/`指垫`/`趾群`/`衣口`）。

#### 标签页 4：「预设」——存下你最爱用的机位

调到一个特别顺眼的角度，不想下次重调？

1. 在上方 **`预设名称`** 框里起个名字（例如 `微仰3/4女主`）。
2. 选择要保存的内容范围：
   - **`仅镜头`**：只存角度、广角/长焦、画面大小（以后换什么姿势都能套用这个机位）。
   - **`镜头+姿态`**：连带转头、张嘴、眼神一起存。
   - **`完整方案`**：连同角色、图层开关、透明度、显示预设全部存下来。
3. 点 **`保存`**。下面会自动生成一张带**缩略图**的小卡片。
4. 以后可以随时点卡片**一键应用**，也可以给常用卡片**星标收藏**（筛选框勾 **`仅收藏`** 就能只看常用）、覆盖、改名或删除。

---

## 第 3 章：把辅助线放进你的绘画软件（核形叠图 vs 分图层起稿）

画师朋友记住这一个原则就够了：

- **鼠标穿透叠图（`Ctrl + Shift + O`）= 临时核形对比**（把浮窗垫在你的画上检查脸有没有画歪）。
- **分图层拖出 / 导出 = 正式起稿画画**（把辅助线变成你绘画软件里的真实图层，可以缩放、旋转、翻转、降低不透明度安心描线）。

### 3.1 临时核形怎么用（穿透叠图 3 步）

1. 先把 LoomCast 摆在你的画上，按住 **`Ctrl + 滚轮`** 把窗口调到半透明，用鼠标左键/滚轮对齐你的草稿。
2. 按一下 **`Ctrl + Shift + O`**（或点右上角 **`穿透`**）。这时屏幕底部会弹出提示条，你的鼠标和数位笔就会直接点穿浮窗，照常在下面的绘画软件里改画。
3. 核对完了，**再按一次 `Ctrl + Shift + O`**，浮窗就会恢复正常点击。

> **小提醒**：独立的悬浮窗**不会**跟着你绘画软件里的画布同步放大、缩小、旋转或水平翻转。所以画长稿时，一定要用下面「分图层拖出」的方法。  
> 另外，如果启动时提示 `Ctrl + Shift + O` 快捷键被其他软件占用了，LoomCast 会自动禁用穿透按钮，防止你开完退不出来。

### 3.2 正式起稿怎么导出（3 种顺手入口）

1. **最快——直接拖进去**：先**右键点**右上角的 **`⤢ 拖出 SVG`** 按钮，选好最适合你软件的格式（看下表）；然后**左键按住它**，直接拖到绘画软件窗口里松手。
2. **多选导出——`Ctrl + E`**：按键盘 **`Ctrl + E`** 底部会弹出导出条，勾上想要的格式（可多选）、分辨率倍率（`1×` / `2×`）和是否 **`透明底`**，点 **`导出`**（文件存在工作区的 `projections/export_时间戳/` 文件夹里）。
3. **随手粘贴——`Ctrl + C`**：按 **`Ctrl + C`** 把当前画面复制成透明底图片，切到绘画软件直接 **`Ctrl + V`** 粘贴。

### 3.3 主流绘画软件选哪种格式最省心？

| 你用的绘画软件 | 推荐选哪种格式 | 怎么导入（避坑重点！） |
|---|---|---|
| **Clip Studio Paint (CSP)** | **`4 个拆分 SVG`**（`layers/01-透视.svg` ~ `04-定位.svg`） | **全选 4 个等尺寸 SVG 一次性拖进画布**，就会得到 4 个独立的、随便放大都不糊的矢量图层。*避坑：不要用单个 `guides.svg`，CSP 很容易把它们合并成一层。* |
| **Photoshop / Procreate / SAI2 / MediBang / Krita**（想要 4 个独立图层） | **`4 层 RGBA PSD`**（`guides.psd`） | 用软件里的 **「文件 → 打开」** 打开这个 PSD，就会立刻得到 **`透视` / `结构` / `切面` / `定位`** 4 个命名整齐的透明图层！*避坑：Photoshop 里如果直接把 PSD 拖进**已有画布**，它会变成一个「智能对象」，双击那个图层缩略图就能看到里面的 4 层。* |
| **Illustrator / Affinity / Inkscape / Figma** | **`分层 SVG`**（`guides.svg`） | 直接打开就能保留 4 个命名图层组，无限放大不糊。*避坑：实测 Krita 5.3.4.1 直接打开整张 `guides.svg` 只会生成 1 个含 4 组的矢量层，所以 Krita 建议用上面的 PSD。* |
| **任何软件只想快速垫个参考** | **`透明 PNG`**（`Ctrl + C` / `guides.png`） | 复制后直接 `Ctrl + V` 粘贴到画布。 |

> **导出同步说明**：你在悬浮窗里隐藏的图层、关掉的辅助笔、调淡的不透明度，以及选好的遮挡模式，**都会原封不动地带进导出的 SVG / PSD / PNG 里**。

---

## 第 4 章：给 LoomCast 接上 AI 遥控器（一句话配置 MCP 实时联动）

这一步是 LoomCast 最爽的地方：**接好之后，你和 AI 可以同时操控同一个悬浮窗！**

- 你可以直接打字告诉 AI「用基础女，给我摆一个微仰视四分之三侧脸，广角稍微夸张一点，看右上方」，窗口里的小人偶会**瞬间自己转过去**。
- 如果觉得还差一点点，你不用跟 AI 反复文字拉扯，直接**用鼠标在窗口里拖一下**；下一句你再跟 AI 说「把嘴微张开一点，隐藏定位层」，AI 会先**自动读取你刚拖好的新角度**，不会把你的微调覆盖掉！

### 4.1 一句话让 AI Agent 自动帮你接好遥控器

打开你平时用的支持 MCP 的 AI 工具（如 Antigravity、Cursor、Claude Desktop、Trae、Windsurf 等），在 `LoomCast` 文件夹里直接复制下面这句话发给它：

> **💬 发给 AI Agent 的一句话（自动配置 LoomCast MCP 实时联动）**
>
> 请帮我配置 LoomCast 的 MCP 服务（使用本机 `stdio` 模式），让你可以实时控制我正在运行的 LoomCast 悬浮窗。注意让 MCP 使用的 `--workspace` 路径与悬浮窗保持完全一致（源码运行用当前目录的 `workspace`；如果我用的是绿色便携版，用 `%LOCALAPPDATA%\LoomCast\workspace`）。配置好之后告诉我下一步需要重启什么或怎么测试是否连通。

若希望 AI 在你允许自动启动时打开轻量画布，可在 MCP 宿主的环境变量中设置 `LOOMCAST_DESKTOP_EXE`，填写可信便携包中 `LoomCast.exe` 的完整路径。`stage_set` 的 `auto_launch` 默认关闭。你也可以先双击主程序，再连接同一个工作区。

**如果要在退出 AI 客户端后继续绘图，请先单独打开 LoomCast，再连接 MCP。** 在本机 Windows 测试中，Python MCP 客户端关闭 stdio 会话时会结束它自动启动的子进程，包括画布。单独打开的窗口可以在断开后继续使用。切换客户端或关闭会话前，建议先保存预设或导出文件。

*小提醒*：部分 AI 工具在改完 MCP 配置后，需要你**重启一下该 AI 工具**（或者在设置里点一下刷新），新接入的工具才会生效。

### 4.2 测试一下连通没！

1. 先正常打开 LoomCast 悬浮窗（保持它开着）。
2. 在 AI 聊天框里发这一句：

> **💬 发给 AI Agent 的一句话（测试联动）**
>
> 帮我连一下现在打开的 LoomCast 悬浮窗，把角色换成基础女，摆一个「微仰视 3/4 侧脸、广角、看向右上方」的姿势，并告诉我你连上的是不是实时窗口（`live_window`）。

如果你亲眼看到悬浮窗里的小人偶“刷”地一下转过去了，而且 AI 回复说连上了实时窗口，恭喜你，配置成功！

### 4.3 试试最丝滑的「人机配合三步法」

1. **先让 AI 粗摆**：直接对 AI 描述你脑海里的构图：「用基础女，半身，俯视三点透视，焦距 24mm 强透视，低头看向镜头」。
2. **你用鼠标精调**：看一眼悬浮窗，觉得头稍微偏了点？直接用鼠标左键轻轻拖顺眼。
3. **再让 AI 收尾 + 导出**：对 AI 说：「保留我刚拖好的角度，只把下颌微张开一点、切到『弱化遮挡』、隐藏定位层，然后帮我导出 CSP 用的 4 个拆分 SVG 和一份 PSD，顺便复制一份透明图到剪贴板。」

<details>
<summary>🔧 给 AI 或进阶玩家看的技术参考（MCP 配置与接口清单，不懂可完全忽略）</summary>

#### `stdio` 配置示例（推荐默认方式）

```json
{
  "mcpServers": {
    "loomcast": {
      "command": "D:\\LoomCast\\.venv\\Scripts\\python.exe",
      "args": [
        "-X", "utf8",
        "-m", "loomcast.mcp_server",
        "--workspace", "D:\\LoomCast\\workspace"
      ]
    }
  }
}
```

也可改用 `uvx` 启动（`command: "uvx"`, `args: ["--from", "D:\\LoomCast", "loomcast-mcp", "--workspace", "D:\\LoomCast\\workspace"]`）。  
拟合时需要读取工作区之外的参考图目录，在 `args` 中追加 `"--allow-ref-dir", "D:\\MyRefs"`（可重复）。

#### 本机回环 `streamable-http` 模式（可选，强制 Bearer Token 鉴权）

```powershell
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli mcp `
  --transport streamable-http `
  --host 127.0.0.1 `
  --port 8765 `
  --workspace workspace
```

`--host` 仅允许 `127.0.0.1`、`localhost` 或 `::1`；省略 `--token` 时自动生成随机 Bearer Token 并写入 `workspace\.mcp_http.json`，退出自动清理。

#### 实时同步机制

- 悬浮窗与 MCP 指向同一 `--workspace` 时，MCP 自动读取 `workspace/.stage_ipc.json`，经 `127.0.0.1` + Bearer Token 在 `< 50ms` 内实时同步（返回 `"stage_mode": "live_window"`）。未开悬浮窗时自动回退无头模式（`"headless"`），或在 `stage_set` 传 `auto_launch=true`。
- 每次修改递增 `revision`；`stage_set` / `stage_adjust` / `preset_apply` 传入 `expected_revision` 可防止覆盖画师手动微调（冲突返回 `CONFLICT_OR_EXISTS` 与最新 `current_state`）。

#### 能力总览（23 个工具 / 9 个资源 / 4 个 Prompt）

- **Stage 实时联动 (4)**：`stage_get`、`stage_set`、`stage_adjust`、`stage_export`
- **DNA 管理与审计 (7)**：`dna_list`、`dna_get`、`dna_validate`、`dna_copy`、`dna_patch`、`dna_compare`、`dna_audit`
- **无头投影与预览 (4)**：`scene_init`、`project_guides`、`query_landmarks`、`render_guide_preview`
- **用户预设 (4)**：`preset_list`、`preset_save`、`preset_apply`、`preset_delete`
- **多视角拟合与图谱 (4)**：`fit_check`、`fit_solve`、`fit_gaze`、`generate_atlas`
- **9 个 Resources**：`loomcast://presets/camera-vocabulary`、`loomcast://presets/user`、`loomcast://dna/catalog`、`loomcast://dna/{name}`、`loomcast://schema/node-fields`、`loomcast://presets/lenses`、`loomcast://presets/models`、`loomcast://presets/guide-styles`、`loomcast://guides/head-neck-spec`
- **4 个 Workflow Prompts**：`nl_to_camera_stage`、`calibrate_head_neck_workflow`、`create_character_guides`、`audit_dna_change`

</details>

---

## 第 5 章：照着你画的角色，捏出专属脸型（角色 DNA 校准）

内置的 `基础女` 和 `基础男` 是通用标准脸。如果你画固定原创角色（OC）、漫画主角或设定图，可以**照着 2–3 张不同角度的角色图**，把小人偶调成和她/他一模一样的脸型比例。

**完全不用担心弄坏软件**：内置模板是永久只读的，校准出来的新脸型一定会**另存为你自己的角色副本**。

你可以选**任意一种方式**：在窗口里自己点鼠标，或者把参考图文件夹直接丢给 AI 一句话自动跑完。

---

### 方法一：在悬浮窗里纯点鼠标校准（零代码 5 步）

1. **打开校准面板并放进参考图**  
   点击右上角 **`校准`**（或按 **`Ctrl + Shift + C`**），左侧会弹出校准面板。直接把你的参考图（PNG / JPG / WebP / BMP）**拖进画布**，或者点 **`载入参考图…`**。  
   用面板里的 **`显示底图`** 和透明度滑杆，调到你能同时看清底图和辅助线的舒适状态。

2. **先把小人偶的角度对齐参考图**  
   保持选中 **`🎥 配准相机`**，像平时一样用鼠标旋转、平移、滚轮缩放辅助线，让它的头位、朝向尽量和底图重合。  
   - 强烈建议点 **`+ 视图`** 多加 1–2 张不同角度的参考图（比如一张正面 + 一张 3/4 侧脸或正侧面），算出来会稳很多。  
   - 如果某张图里角色眼睛往哪看不太确定，勾选 **`开启本图视线反解 (fit_gaze)`**，让软件自己反推视线方向。

3. **在参考图上点几个关键位置（标点）**  
   点 **`🎯 画布标点`** 切换成打点模式：
   - 在 **`锚点`** 下拉框选一个名字（比如 `鼻尖`、`眉心`、`左外眦`、`左下颌角`）。
   - 在 **`分组`** 下拉框选它干什么用（用大白话记住就行）：
     - **`observed`（参与调整）**：主要用来让软件“照着这里捏脸”的点。
     - **`check`（留着检查）**：先不参与计算，专门用来检验“软件算完后别的地方有没有歪”。
     - **`register`（仅辅助核对）**：只用来帮你检查镜头角度对没对准，不参与脸型修改。
   - 旁边的 **`σ px`** 可以理解成“你点得有多准”（默认 `1.5`，手稍微抖一点也不用改）。
   - 选好后，**直接在参考图的对应位置上点一下鼠标**，就记好一个点了！点错了可以在下面的列表里选中点 **`删除选中点`**。

4. **点「试算」，眼见为实地预览贴合效果**  
   - 在下面的推荐下拉框里**直接挑一组你想调整的部位**（比如 `下颌角 (头.下颌角)`、`外眼角 (头.外眦)`、`鼻尖与眉心`、`眼球大小与深度` 等）。*这样选最稳，软件会自动避开容易互相打架的参数组合。*
   - 如需缩小调整范围，在轻量画布上点预设旁的 **`编辑`**。例如输入 `{"头.鼻尖[2]": 0.03}`，只让鼻尖的第三个分量在当前值上下 0.03 内变化。点 **`取消`** 可以保留原稿。修改参数后，先前的试算就会失效。
   - 依次点 **`检查`**（看看现在差多少）→ **`试算`**（让软件算怎么改最贴合）；如果你有勾选视线反解，再点 **`反解视线`**。
   - 保持勾选 **`预览拟合后结构（不修改磁盘 DNA）`**，这时候画布上会立刻显示调整前后的贴合对比，而你的硬盘文件还没被改动，非常安全！

5. **把试算结果写入工作区**
   在轻量画布上点击 **`写入新副本…`**，输入尚未用过的名称（如 `星岚`）。程序会复核当前试算，保留同名文件。要更新已有角色或处理更复杂的参数，请选 **`完整编辑器`**，核对副本名后点击 **`写入副本`**。如果期间改了镜头、标点或原始角色，请重新试算。

   「导出量取」保存镜头、标点、参数和参考图路径，方便下次用「导入量取」继续。图片本身需要单独保管。关闭窗口前记得保存。
   以后打开右侧控制台「镜头」页的 **`角色`** 下拉框，就能随时选中她了！

---

### 方法二：把参考图文件夹交给 AI Agent，一句话自动校准

如果你不想自己一颗颗点标点，也可以把同一个角色的 **2–3 张清晰参考图**（最好有**正面 + 3/4 侧脸或正侧面**）放进一个文件夹（比如 `D:\我的角色参考图\`），然后把下面这句话复制发给已经接好 LoomCast MCP 的 AI Agent：

> **💬 发给 AI Agent 的一句话（多视角自动校准专属角色）**
>
> 请帮我根据参考图文件夹 `D:\我的角色参考图\`（把这里换成你自己的文件夹路径）校准一个名为「我的角色A」的新角色 DNA：先从「基础女」（如果是男生请改成「基础男」）复制出可写副本，绝不修改内置模板；只读白名单加上这个参考图文件夹；严格按 LoomCast 的 6 阶段防耦合顺序和 7 条防耦合红线分轮试算；每轮生成带底图的诊断叠图（`view-*.png`）并汇报误差变化，**写回副本之前先停下来把叠图给我看、等我确认**；全部完成后再帮我生成一份离线 HTML 头颈定位图谱方便检查。

*(记得把句子里的文件夹路径和角色名换成你自己的！)*

#### 怎么一眼看懂 AI 发回来的对比叠图（`view-*.png`）？

你根本不用看懂满屏数字，直接打开 AI 生成的 `view-0.png` / `view-1.png` 肉眼看颜色就行：

- **青色空心圆圈**：这是你参考图上的真实位置（目标）。
- **橙红色小方块**：这是小人偶算出来的对应位置（可见）。
- **灰紫色小方块**：小人偶算出来但被脸挡在背面的位置。

**小方块越紧地落进青色圆圈里，说明脸型贴得越准！** 觉得满意就回复 AI 一句 **「可以，写入副本吧」**。

<details>
<summary>🔧 给 AI 或进阶玩家看的技术参考（6 阶段管线、7 条红线与 CLI 校准，不懂可完全忽略）</summary>

#### 固定 6 阶段串联拟合管线

```text
1. geometry（基础头颈骨点 / 截面 / 可选 crown 软约束）
   → 2. 眼.外眦退深比（需斜侧外眦观测）
   → 3. 眼.球半径比 / 眼.球心后退比（仅使用非 fit_gaze 的已知视线视图）
   → 4. calibrate_gaze 视线反解（2-DoF 固定距离 或 3-DoF 含双眼汇聚）
   → 5. 眼.虹膜立体角（对端向量残差，平移不变）
   → 6. 眼睑分步（闭合角 → 上/下睑中性角 → 上/下睑随动比）
```

#### 7 条防耦合硬红线（触发即返回 `COUPLING_VIOLATION`）

1. 裸头字段与 `发.*` 不得同轮混调。
2. 使用 `crown` 试算 `头.半轴[1]` 时不得同时调 `头.颅顶`。
3. `头.眼窝` 与 `眼.球半径比` / `眼.球心后退比` 不得同轮放开。
4. `眼.外眦退深比` 与 `头.外眦` / `头.内眦` / `头.眼窝` / `眼.球半径比` / `眼.球心后退比` 不得同轮放开。
5. `眼.上睑随动比` / `眼.下睑随动比` 与对应中性切面角不得同轮放开。
6. `眼.睑褶` 与 `眼.上睑切面角` / `眼.上睑随动比` 不得同轮放开。
7. 开启 `fit_gaze` 的视图不得参与 `头.眼窝` / `眼.球半径比` / `眼.球心后退比` 求解。

#### 公开原创合成校准示例（星岚 / StarMist）

详见 [docs/examples/synthetic_character_calibration/README.md](examples/synthetic_character_calibration/README.md)。

```powershell
# 一键运行全闭环示例（copy → 3轮 fit_check/fit_solve/dna_patch → compare → audit → atlas → 全格式导出）
.\.venv\Scripts\python.exe -X utf8 docs\examples\synthetic_character_calibration\run_example.py --out .work\example_check
```

#### 量取 JSON 核心结构与 CLI 分步命令

```json
{
  "views": [
    {
      "size": [960, 1200],
      "scene": {
        "version": 1,
        "model": "头像",
        "pose": { "头": { "position": [0, 0, 0] }, "颈": { "rotation": [0, 0, 0] } },
        "camera": { "lens": "平行", "yaw": 18, "target": [0, -0.1, 0], "extent": 1.5 },
        "gaze": {}
      },
      "fit_gaze": { "distance": 25 },
      "observed": {
        "右虹膜心": [498.1971, 550.8355, 0.2],
        "右虹膜左": [470.4433, 550.9561, 0.2],
        "右虹膜右": [527.9299, 550.9561, 0.2]
      },
      "check": { "右虹膜上": [499.2992, 521.7538] }
    }
  ],
  "adjust": { "眼.虹膜立体角": 0.15 }
}
```

可选项：`"image": "refs/front.png"`（EXIF 转正后尺寸须与 `size` 一致，配合 `--render-overlay` 与 `--allow-ref-dir` 输出叠图）、`"crown": { "outer": [x,y], "inward": [dx,dy], "range_px": [lo,hi], "basis": "...", "sigma_px": 5.0 }`、`"fit_gaze": true | { "distance": 25 } | { "vergence": false }`。

```powershell
$ws = "D:\LoomCast\.work\cli_example"
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli dna copy 基础女 星岚示例 --workspace $ws
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli fit check docs\examples\synthetic_character_calibration\step1_jaw_and_nose.json --dna 星岚示例 --out-name step1_check --workspace $ws
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli fit solve docs\examples\synthetic_character_calibration\step1_jaw_and_nose.json --dna 星岚示例 --out-name step1_solve --workspace $ws
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli fit gaze docs\examples\synthetic_character_calibration\step3_gaze_iris.json --dna 星岚示例 --out-name step3_gaze --distance 25 --workspace $ws
```

`fit_check` / `fit_solve` / `fit_gaze` 均**不自动修改磁盘 DNA**。核验后通过以下方式安全写回：悬浮窗校准面板「写入副本」、MCP 工具 `dna_patch(name=..., changes=result["suggested_patches"])`，或 Python `loomcast.services.dna_patch`：

```powershell
.\.venv\Scripts\python.exe -X utf8 -c "import json; from loomcast.workspace import Workspace; from loomcast.services import dna_patch; ws = Workspace(r'D:\LoomCast\.work\cli_example'); rep = json.loads((ws.reports_dir/'step1_solve'/'report.json').read_text(encoding='utf-8')); patches = [{'key': k, 'expected_before': v['before'], 'after': v['after']} for k, v in rep['changes'].items()]; print(dna_patch(ws, '星岚示例', patches))"
```

叠图 PNG 额外图例（`crown` 头顶发厚标示）：橙圈 `#f4a42d`（推断区间线段）、蓝圈 `#2461c8`（投影帽顶）、青方 `#00cbd4`（外发点）、紫方 `#7f4bee`（投影颅根）、橙红方 `#ff5533`（投影发顶）。

</details>

---

## 第 6 章：更多懒人进阶玩法（全部都能一句话让 AI 搞定）

下面的功能平时在菜单里看不到入口，但只要对 AI Agent 说一句话就能立刻帮你做好：

### 1. 生成一份断网也能看的「头颈骨点图谱网页」（Atlas）

想搞清楚 95 个头颈骨点各自在哪里、或者对比你校准出来的角色和 `基础女` 到底差了多少？

> **💬 发给 AI Agent 的一句话**
>
> 请帮我生成一份离线交互式 HTML 头颈定位图谱，对比「基础女」和我的角色副本「我的角色A」（如果还没建副本就对比「基础女」和「基础男」），保存好之后直接用浏览器帮我打开它。

生成后的单个网页保存在 **`workspace/atlas/<名字>.html`**，以后断网双击也能看。

### 2. 一键批量导出多角度参考包（正面 / 3/4 侧 / 正侧面 / 俯视 / 仰视）

画设定集或练动态时，让 AI 一次帮你出齐一套：

> **💬 发给 AI Agent 的一句话**
>
> 请用「基础女」（或我的角色副本名）批量导出 5 个角度的头像参考图包：正面、3/4 侧脸、正侧面、俯视、仰视，每个角度都导出 4 个拆分 SVG 和一份 4 层 PSD，完成后帮我打开输出文件夹。

所有文件都会整整齐齐地存放在 **`workspace/projections/`** 里，绝对不会互相覆盖。

### 3. 给软件做个全面体检（跑一遍官方合成示例）

刚装好或者更新版本后，想确认全部核心功能都正常？

> **💬 发给 AI Agent 的一句话**
>
> 请帮我运行 LoomCast 自带的原创合成角色校准示例（`docs/examples/synthetic_character_calibration/run_example.py`），输出到 `.work/example_check`，跑完后用大白话告诉我各项检查是不是全部通过、生成了哪些文件。

### 4. 备份或换电脑迁移你的角色和预设

你所有的心血（专属角色 DNA 副本、收藏的视角预设、导出的辅助线、界面设置）**全部集中在 `workspace` 这一个文件夹里**：
- 绿色便携版默认在：`%LOCALAPPDATA%\LoomCast\workspace\`
- 源码版默认在：`LoomCast\workspace\`

换新电脑或重装系统前，只需发这一句：

> **💬 发给 AI Agent 的一句话**
>
> 请帮我找到我当前 LoomCast 的个人存档文件夹（`workspace`），把里面的 `dna` 和 `presets` 打包备份到一个带今天日期的 zip 压缩包放到桌面，方便我备份或换电脑使用。

<details>
<summary>🔧 给 AI 或进阶玩家看的技术参考（常用 CLI 批处理命令，不懂可完全忽略）</summary>

退出码约定：`0` 成功 · `2` 结构化 `LoomCastError` JSON（输出到 `stderr`） · `1` 其他未分类异常。

```powershell
# 初始化默认场景 JSON
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli scene init --model 头像 --lens 两点 --width 960 --height 1200 --out scene_demo.json --workspace workspace

# 编译投影并导出多格式（formats 可选 ir svg_layered svg_split psd png；加 --paper 输出纸底）
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli project --dna 基础女 --model 头像 --lens 广角 --size 1200 1500 --name quick_wide --formats ir svg_layered svg_split psd png --workspace workspace

# DNA 列表、校验、复制、同镜对比、全字段敏感性审计
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli dna list --workspace workspace
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli dna validate 基础女 --workspace workspace
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli dna copy 基础女 角色A --description "初版测试" --workspace workspace
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli dna compare 基础女 角色A --scene workspace\scene_demo.json --size 960 1200 --workspace workspace
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli dna audit 角色A --details --workspace workspace

# 预设管理
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli preset list --workspace workspace
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli preset save 低机位仰拍 --scope camera_only --data-file my_camera.json --pinned --overwrite --workspace workspace
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli preset delete 低机位仰拍 --workspace workspace

# 生成离线单文件交互式 HTML 头颈定位图谱
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli atlas --out-name head_neck_atlas --workspace workspace
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli atlas --dna 基础女 --compare 角色A --out-name compare_atlas --workspace workspace
```

`project` 还支持 `--view-profile`（`minimal_sketch` / `head_planes` / `eye_study` / `landmarks_only` / `perspective_grid` / `full_structure`）、`--occlusion-mode`（`full` / `dim_occluded` / `visible_only`）、`--measure-visibility`、`--scale 2`。

</details>

---

## 第 7 章：遇到卡壳怎么办？（常见小状况自救 + 一句话找 AI 修）

### 7.1 最常见的 7 个小状况秒解

1. **开了「鼠标穿透叠图」（`Ctrl + Shift + O`），结果点不到小窗口了怎么办？**  
   别慌，窗口没坏！直接再按一次键盘 **`Ctrl + Shift + O`**，就立刻恢复可以点了。

2. **切换到 `平行` 或 `等距` 镜头后，`等效焦距 (35mm)` 滑杆变灰拖不动了？**  
   完全正常！正交镜头没有透视畸变和焦距概念，这时候用下面的 **`取景范围 Extent`** 滑杆或鼠标滚轮来缩放就行；切回 `两点` / `广角` / `长焦` 会自动亮起来。

3. **拖进 CSP 只有 1 个图层，或者拖进 Photoshop 变成了「智能对象」？**  
   - **CSP**：右键点 **`⤢ 拖出`** 把手，改选 **`4 个拆分 SVG`** 后再全选拖入，就能得到 4 个独立矢量层。  
   - **Photoshop**：不要往已有画布上拖，改成点菜单 **「文件 → 打开」** 直接打开 `guides.psd`（如果已经是智能对象，双击那个图层缩略图也能进入分层）。

4. **线条密密麻麻看得眼花？**  
   按 **`Tab`** 打开右侧控制台 → 切到 **`图层`** 页 → 点 **`极简起稿`**，画面瞬间清清爽爽！还可以点 **`弱化遮挡`** 或 **`仅可见`** 把背面线条藏起来。

5. **AI 说连不上悬浮窗（提示 `headless`），没看到小人偶跟着动？**  
   最常见原因是：悬浮窗没开着，或者 AI 配的 `workspace` 存档路径跟悬浮窗打开的不是同一个。直接把下面这句发给 AI：

   > **💬 发给 AI Agent 的一句话（排查联动失败）**
   >
   > 我的 LoomCast 悬浮窗和 MCP 好像没连上，返回的是 `headless`。请帮我检查：① 悬浮窗有没有开启本地 IPC（没误加 `--no-ipc`）；② `workspace/.stage_ipc.json` 存不存在；③ MCP 配置的 `--workspace` 和悬浮窗是不是同一个文件夹。找到原因后直接帮我修好并重测。

6. **点「试算」时弹出警告说参数冲突/防耦合？**  
   这是软件在**保护你**，防止把互相影响的部位（比如“眼窝位置”和“眼球大小”）混在一起乱拧导致算崩。按提示换一个**推荐下拉框**里的分组，分两轮依次试算就行。

7. **我怕手滑把内置的 `基础女` / `基础男` 改坏了怎么办？**  
   完全不用怕！软件底层锁死了它们为**只读**，谁都改不坏；你所有改动都只能写进自己的副本。

### 7.2 弹出看不懂的英文报错？直接复制给 AI 帮修

如果屏幕或 AI 里冒出一大串看不懂的英文报错代码，**你完全不需要读懂它**——直接整段复制下来，配上下面这句发给 AI Agent：

> **💬 发给 AI Agent 的一句话（万能排错）**
>
> 我在使用 LoomCast 时遇到了下面这个报错，我完全不懂技术，请用大白话告诉我发生了什么、如果是设置或环境问题请直接帮我修好，再教我下一步怎么继续：
>
> （把报错内容粘贴在这里）

<details>
<summary>🔧 给 AI 或进阶玩家看的技术参考（6 类结构化错误码与测试约定，不懂可完全忽略）</summary>

| 错误码 | 常见触发原因 | 处理方式 |
|---|---|---|
| `VALIDATION_ERROR` | 字段缺失、类型/数值越界、截面 `y` 未严格递增、图片与 `size` 尺寸不符 | 按返回体 `message` / `hint` / `details` 修正输入 |
| `COUPLING_VIOLATION` | 触发第 5 章的 7 条防耦合硬红线 | 拆到不同轮次拟合，或移除开启 `fit_gaze` 的视图 |
| `ILL_CONDITIONED_FIT` | SVD 奇异值过小、单视图强解深度耦合量或缺少多视角约束 | 增加独立视角、冻结弱观测参数或缩小 `adjust` 幅度 |
| `CONFLICT_OR_EXISTS` | 导出/报告目录已存在、`expected_before` 冲突或 `expected_revision` 过期 | 换新输出名；或先 `dna_get` / `stage_get` 回读最新状态再提交 |
| `READONLY_BUILTIN` | 尝试改写内置 `基础女` / `基础男` | 先执行 `dna_copy` 创建工作区副本 |
| `SANDBOX_VIOLATION` | 路径含 `..`/符号链接、越界读取工作区外文件、HTTP MCP 绑定非回环地址 | 移入 `--workspace` 或加 `--allow-ref-dir`；HTTP `--host` 仅设 `127.0.0.1` / `localhost` / `::1` |

运行全量测试（Windows PowerShell 5.1，若 `%TEMP%` 权限受限请指定 `--basetemp=.work/pytest-tmp`）：

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -X utf8 -m pytest --basetemp=.work/pytest-tmp -v
```

</details>

---

## 延伸阅读

- 一页纸速查版（给画师放在手边随时看）：[画师使用指南（ARTIST_GUIDE.md）](ARTIST_GUIDE.md)
- 内置角色模板与你衍生角色的授权说明：[DNA 授权说明（DNA_LICENSE.md）](DNA_LICENSE.md)
- 公开原创角色校准完整案例（星岚 / StarMist）：[合成角色校准示例](examples/synthetic_character_calibration/README.md)
