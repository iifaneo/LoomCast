# LoomCast

[中文文档](README.md) · [Tutorial (ZH)](docs/TUTORIAL.md) · [Artist Guide (ZH)](docs/ARTIST_GUIDE.md) · [DNA License (ZH)](docs/DNA_LICENSE.md) · [MIT License](LICENSE)

LoomCast is a cross-software 3D character construction guide engine, multi-layer vector/PSD exporter, PureRef-style floating reference stage, **AI-assisted multi-view DNA fitting engine**, and live-linked MCP server.

## Windows portable 0.4.0

Extract the whole `LoomCast-0.4.0-win-x64.zip` into a fresh folder and open **`LoomCast.exe`**. Keep `LoomCastEditor.exe`, `_internal` and `geometry` beside it. Exit the old version before upgrading. The default workspace is `%LOCALAPPDATA%\LoomCast\workspace`. Use `--workspace` or `LOOMCAST_WORKSPACE` to change it.

The Win32 canvas handles everyday drawing, preset cards, reference images and common trial fits. Press `Tab` for controls, `Ctrl+Shift+C` for calibration and `Ctrl+E` to export. Large PNG and PSD files are rendered in strips. Complex fits, custom scenes and updates to existing characters can use the full editor. When the panels are closed and a scene is compatible, the idle editor returns control to the canvas.

The Python commands `loomcast ui` and `loomcast-ui` open the Qt editor by default. On Windows, set `LOOMCAST_DESKTOP_EXE` to launch the portable canvas and exit the launcher. See the [memory measurements and reproduction steps](docs/PERFORMANCE.md) for the scope of the desktop results.

## Highlights in v0.4

- **Python geometry kernel with optional C++ acceleration (`loomcast.core`)**: Headless core with zero GUI or `PySide6` dependencies. Supports Digital Node Archive (223 required + 3 optional fields), 4 models (`头像`, `手部`, `半身`, `全身`) × 14 lens presets, 8 detail-mark groups, eyelid openings, gaze fixation, and a vectorized `WorldGuideCache` for smooth interactive orbiting.
- **Single-viewport floating stage (Windows canvas and optional Qt editor)**:
  - Frameless, always-on-top (`Ctrl+Shift+T`), window opacity (`Ctrl+Wheel`), OS-level click-through overlay (`Ctrl+Shift+O` for quick shape checking), and screen-edge snapping.
  - PureRef mouse gestures, dark HUD (`Tab`), `Yaw`/`Pitch`/`Roll` & 35mm equivalent focal-length `12–200mm` ⇄ `FOV` sliders with **Dolly Zoom (subject-size lock)** enabled by default, 6 view profiles, 4 layer toggles / `Alt`-click solo / opacity sliders, collapsible 12-pen controls, 3 occlusion modes, and preset thumbnail cards.
  - **Visual Calibration Mode (`Ctrl+Shift+C`)**: Drag reference images onto the canvas as translucent underlays, register camera angles interactively, pick `observed`/`register`/`check` landmarks, run trial fits and gaze solves with live in-memory overlays, and safely write approved patches to workspace DNA copies via optimistic locking.
  - Native OS Drag-Out handle and quick export bar (`Ctrl+E`).
- **Multi-View Fitting & Offline Landmark Atlas (`fitting_service` / `overlay_renderer` / `atlas_exporter`)**:
  - 6-stage bounded damped Gauss-Newton solver enforcing 7 hard anti-coupling red lines (`COUPLING_VIOLATION`), SVD ill-conditioning checks (`ILL_CONDITIONED_FIT`), 2/3-DoF gaze inversion (`fit_gaze`), and diagnostic PNG overlays.
  - Standalone single-file offline HTML head/neck landmark atlas (`loomcast atlas` / `generate_atlas`).
- **Four First-Class Exporters (`loomcast.render`)**:
  - `guides.svg` (4-layer named vector SVG) · `layers/01-透视.svg` ~ `04-定位.svg` (split equal-size vector SVGs for Clip Studio Paint) · `guides.psd` (4-layer RGBA PSD with UTF-16BE layer names & PackBits RLE) · `guides.png` (transparent/paper, zoom crop, labels & legend).
- **MCP Server v0.4 (23 Tools / 9 Resources / 4 Prompts)**:
  - Supports default `stdio` and loopback-only Bearer-token `streamable-http`.
  - Syncs live with a running floating stage over `127.0.0.1` token-authenticated IPC. Use the same workspace for both processes.

To let `stage_set(auto_launch=true)` start the Windows canvas, set `LOOMCAST_DESKTOP_EXE` in the MCP host to the absolute path of your trusted `LoomCast.exe`. Both processes must use the same workspace. The Python editor remains the default when this variable is unset.

## Installation & `uvx`

The portable desktop package is self-contained. For the CLI, MCP server or Python API on Windows x64 with CPython 3.14, run `python -m pip install .\loomcast-0.4.0-cp314-cp314-win_amd64.whl` from the wheel directory. Append `[ui]` to the filename to install the standalone Qt editor. Other supported Python versions can install from source.

```powershell
# Editable install (headless core, zero Qt)
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"

# Optional: PureRef floating stage (PySide6-Essentials, zero WebEngine)
.\.venv\Scripts\python.exe -m pip install -e ".[ui]"

# Run headless CLI / MCP directly with uvx
uvx --from . loomcast --help
uvx --from . loomcast-mcp --workspace .\workspace
```

## Quick Start

Some Windows MCP clients close all the processes they started when the session ends. To keep the canvas open after disconnecting, start `LoomCast.exe` separately and connect the client to the same workspace.

```powershell
# Launch the floating stage (with live IPC and Calibration Mode)
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli ui --workspace workspace

# Generate the offline interactive HTML head/neck landmark atlas
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli atlas --out-name head_neck_atlas --workspace workspace

# Run the reproducible synthetic calibration example (StarMist / 星岚)
.\.venv\Scripts\python.exe -X utf8 docs\examples\synthetic_character_calibration\run_example.py --out .work\example_check

# Windows x64 requires Visual Studio 2022 C++ tools and the Windows SDK
.\.venv\Scripts\python.exe -m pip install -e ".[ui,build]"
# Build dist\LoomCast-0.4.0-win-x64\ plus the ZIP archive and SHA-256 file
.\packaging\build_portable.ps1

# Build a source archive and a native wheel for this interpreter with WebP support
.\.venv\Scripts\python.exe packaging\build_sdk.py

# Start MCP server (stdio or loopback Streamable HTTP)
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli mcp --workspace workspace
.\.venv\Scripts\python.exe -X utf8 -m loomcast.cli mcp --transport streamable-http --host 127.0.0.1 --port 8765 --workspace workspace
```

## License

Code is licensed under the [MIT License](LICENSE). Optional desktop UI builds dynamically link `PySide6-Essentials` (LGPLv3). See [docs/DNA_LICENSE.md](docs/DNA_LICENSE.md) for built-in and user-derived DNA template terms.

## Testing

```powershell
# Run full test suite (install .[dev,ui] to include desktop stage tests; .[dev] skips UI tests cleanly)
$env:QT_QPA_PLATFORM="offscreen"
.\.venv\Scripts\python.exe -X utf8 -m pytest --basetemp=.work/pytest-tmp -v
```
