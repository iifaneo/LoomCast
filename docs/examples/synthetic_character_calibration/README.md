# StarMist · Synthetic character calibration

[English](#english) · [简体中文](#简体中文)

## English

Use these public, synthetic coordinates to practice calibration without reference images. The example copies the read-only `base_female` template to a workspace character named `StarMist example`. It follows the seven fitting safeguards across three passes.

1. [Jaw and nose](step1_jaw_and_nose.json) fits `Head.JawAngle` and `Head.NoseTip[2]` from front and profile views. A 40° view is held out for checking.
2. [Eyes](step2_eyes.json) fits `Eye.RadiusRatio` and `Eye.RecessionRatio` from views with known gaze. The third angle checks the result.
3. [Gaze and iris](step3_gaze_iris.json) uses `"fit_gaze": {"distance": 25}` to recover the gaze direction and then fits `Eye.IrisSolidAngle`. `RightIrisTop` is held out.

### Compare the side views

Select `base_female`, press `Ctrl+Shift+C` and export any current draft first. Import each file separately and choose **Trial fit**. You can do this in the Windows bundle without saving a character or installing Python. Press `Ctrl+Shift+L` to change languages.

| File | View 2 yaw | Worst holdout error in view 3 | Registration |
| --- | ---: | ---: | --- |
| [step1_jaw_and_nose.json](step1_jaw_and_nose.json) | 90° | 0.001 px | No points supplied |
| [step1_yaw86.json](step1_yaw86.json) | 86° | 8.884 px | No points supplied |
| [step1_yaw86_register.json](step1_yaw86_register.json) | 86° | 8.884 px | 5/5 comparable. `RightTragus` in view 2 is off by 18.24 px |

The five registration points diagnose camera alignment. They leave the fit unchanged. In the third example, change the second view's yaw to 90° and fit again. The worst holdout error returns to about 0.001 px. The correct angle is known here because the data is synthetic. Check framing, expression and point placement on real drawings.

An old `MouthCorner` measurement needs a side. Choose `LeftMouthCorner` or `RightMouthCorner` using the neutral front view on paper. The names stay fixed as the head turns. Check the yellow ring on mirrored images. If the same side already has a point, compare groups, coordinates and uncertainty. Choose the record to keep or cancel to preserve the draft. Save the imported measurements under a new name.

### Run all three passes

The script requires the LoomCast Python package. Windows bundle users can install the matching wheel into a separate Python environment. From the root of the extracted bundle or source checkout, choose a new or empty output folder.

```powershell
python -X utf8 docs\examples\synthetic_character_calibration\run_example.py --out "$env:LOCALAPPDATA\LoomCast\StarMist"
```

With an installed development environment, run this from the repository root.

```powershell
.\.venv\Scripts\python.exe -X utf8 docs\examples\synthetic_character_calibration\run_example.py --out .work\example_check
```

The script calls `dna_copy`, runs `fit_check` for the baseline, then repeats `fit_solve` and `dna_patch` for the three passes. Each holdout error must be below 0.5 px. It compares the copy with the template using `dna_compare` and requires `dna_audit` to return `unverified == []`. Finally it creates an offline HTML atlas and exports `ir`, `svg_layered`, `svg_split`, `psd` and `png`. The drawing has three guide layers.

### Inspect one pass from the CLI

The commands below create a copy, propose edits and generate a comparison atlas. The solve command leaves the copy unchanged until a patch is applied. Use the full script above to apply and verify all three passes.

```powershell
$ws = ".work\cli_example"
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli dna copy base_female "StarMist example" --workspace $ws
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli fit solve docs\examples\synthetic_character_calibration\step1_jaw_and_nose.json --dna "StarMist example" --out-name step1 --workspace $ws
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli atlas --dna base_female --compare "StarMist example" --out-name starmist_atlas --workspace $ws
```

### Synthetic targets

| Parameter | `base_female` | Target |
| --- | --- | --- |
| `Head.JawAngle` | Template value | `[110.0, -0.63, 0.029]` |
| `Head.NoseTip[2]` | Template value | Add `0.03` |
| `Eye.RadiusRatio` | `0.55` | `0.60` |
| `Eye.RecessionRatio` | `0.43` | `0.46` |
| `Eye.IrisSolidAngle` | About `0.3661 sr` | `0.44 sr` |
| Pass 3 gaze target | Unknown, `{}` | `[3.5, 0.5, 25]` |

## 简体中文

星岚（StarMist）是公开的合成角色示例，只需要坐标，无需照片或私有素材。脚本从只读模板 `base_female` 复制出 `StarMist example`，遵守七条防耦合约束，分三轮校准。

1. [下颌与鼻尖](step1_jaw_and_nose.json)用正面和侧面拟合 `Head.JawAngle` 与 `Head.NoseTip[2]`，用 40° 斜侧视图留出验证。
2. [眼球](step2_eyes.json)只用视线已知的视图拟合 `Eye.RadiusRatio` 和 `Eye.RecessionRatio`，用第三个角度复核。
3. [视线与虹膜](step3_gaze_iris.json)通过 `"fit_gaze": {"distance": 25}` 反解视线，再拟合 `Eye.IrisSolidAngle`，留出右虹膜上缘 `RightIrisTop` 复核。

### 对照侧脸

选择基础女 `base_female`，按 `Ctrl+Shift+C` 打开校准。有草稿先导出，再逐个导入下列文件并点「试算」。Windows 便携版可直接操作，无需写入角色。`Ctrl+Shift+L` 切换界面语言。

| 文件 | 第 2 张侧脸 | 第 3 张最大留出误差 | 镜头对齐 |
| --- | ---: | ---: | --- |
| [step1_jaw_and_nose.json](step1_jaw_and_nose.json) | 90° | 0.001 px | 未提供 |
| [step1_yaw86.json](step1_yaw86.json) | 86° | 8.884 px | 未提供 |
| [step1_yaw86_register.json](step1_yaw86_register.json) | 86° | 8.884 px | 5/5，第 2 张右耳屏偏 18.24 px |

第三份多了五个对齐点，只检查镜头，不改变拟合结果。把第 2 张的转角从 86° 调回 90° 再次试算，最大留出误差应回到约 0.001 px。合成样例的角度已知，真实画稿还需核对镜头、表情和标点。

导入旧「嘴角」时，按中性正面画纸方向选择左嘴角 `LeftMouthCorner` 或右嘴角 `RightMouthCorner`。转头后点名不变，镜像图需核对黄圈。同侧已有点时，核对分组、坐标和读数误差后再选择保留哪项。取消会保留原草稿，确认后建议另存。

### 复现完整流程

先安装 LoomCast Python 包。便携版用户可在独立 Python 环境安装同版本的 wheel。按[三轮校准命令](#run-all-three-passes)运行脚本，选择新建或空的输出目录。脚本复制角色、检查基线，执行三轮求解和补丁，要求每轮留出误差低于 0.5 px。随后对比节点与锚点，检查 `unverified == []`，生成离线图谱和五类输出。

[单轮命令](#inspect-one-pass-from-the-cli)只生成修改建议和对照图谱。要把三轮结果写入示例副本，请运行完整脚本。[合成目标表](#synthetic-targets)列出了各字段的起点和目标值，其中鼻尖的 `0.03` 是相对增量。
