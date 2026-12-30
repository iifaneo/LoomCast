# 原创合成角色校准案例：星岚（StarMist）

本示例是一份**完全公开、不含任何私有资产或真人照片**的可复现多视角校准教程。它从只读内置模板 `基础女` 复制出工作区副本 `星岚示例`，分三轮遵守 **7 条防耦合红线** 完成从量取到导出的全闭环：

1. `step1_jaw_and_nose.json`：正面 + 侧面拟合 `头.下颌角` 与 `头.鼻尖[2]`，斜侧 40° 留出验证。
2. `step2_eyes.json`：仅使用**视线已知**视图拟合 `眼.球半径比` 与 `眼.球心后退比`，第三角度留出验证。
3. `step3_gaze_iris.json`：使用 `fit_gaze: {"distance": 25}` 串联反解未知视线方向与 `眼.虹膜立体角`，留出 `右虹膜上` 复核。

## 一键复现

本例需要安装 LoomCast 的 Python 包。使用 Windows 便携版时，可在另一个目录安装随版本提供的 Python wheel，然后在解压后的便携版根目录执行下列命令。输出目录应为空或尚未创建。

```powershell
python -X utf8 docs\examples\synthetic_character_calibration\run_example.py --out "$env:LOCALAPPDATA\LoomCast\StarMist"
```

已在源码仓库中安装依赖时，可使用项目的虚拟环境。

```powershell
# 在仓库根目录执行
.\.venv\Scripts\python.exe -X utf8 docs\examples\synthetic_character_calibration\run_example.py --out .work\example_check
```

脚本会依次执行：

1. `dna_copy("基础女", "星岚示例")`
2. `fit_check` → `fit_solve` → `dna_patch`（第 1、2、3 轮）
3. `dna_compare("基础女", "星岚示例")` 核对节点改动与锚点位移
4. `dna_audit("星岚示例")` 断言 `unverified == []`
5. `generate_atlas` 生成离线交互式 HTML 定位图谱
6. `project_guides` 导出全套 5 种产物（`ir` / `svg_layered` / `svg_split` / `psd` / `png`）

## 逐步 CLI 复现

```powershell
$ws = ".work\cli_example"
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli dna copy 基础女 星岚示例 --workspace $ws
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli fit solve docs\examples\synthetic_character_calibration\step1_jaw_and_nose.json --dna 星岚示例 --out-name step1 --workspace $ws
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli atlas --dna 基础女 --compare 星岚示例 --out-name starmist_atlas --workspace $ws
```

## 模拟目标真值

| 参数 | 内置 `基础女` | `星岚示例` 目标 |
|---|---:|---:|
| `头.下颌角` | 模板默认值 | `[110.0, -0.63, 0.029]` |
| `头.鼻尖[2]` | 模板默认值 | `+0.03` |
| `眼.球半径比` | `0.55` | `0.60` |
| `眼.球心后退比` | `0.43` | `0.46` |
| `眼.虹膜立体角` | `≈ 0.3661 sr` | `0.44 sr` |
| `step3` 视线目标 | 未知 (`{}`) | `[3.5, 0.5, 25]` |
