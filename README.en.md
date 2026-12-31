# LoomCast

[中文文档](README.md) · [Online Illustrated Guide (ZH)](https://iifaneo.github.io/LoomCast/) · [DNA License (ZH)](docs/DNA_LICENSE.md) · [MIT License](LICENSE)

> **Online Illustrated Guide (ZH)**: https://iifaneo.github.io/LoomCast/

LoomCast is a cross-software 3D character construction guide engine, multi-layer vector/PSD exporter, PureRef-style floating reference stage, **AI-assisted multi-view DNA fitting engine**, and live-linked MCP server.

## One-Sentence Install (All Features Included)

No edition matrix, no Python setup on Windows, and no manual environment variables. Tell your AI Agent (Cursor, Trae, Windsurf, Antigravity, Claude Code, etc.):

> **Install LoomCast from GitHub for me**

### One-Liner Install Commands

- **Windows x64 (All-in-One bundle, no Python required)** — downloads and verifies SHA-256, installs to `%LOCALAPPDATA%\LoomCast\app`, adds to `PATH`, creates shortcuts, runs `doctor`, and prints ready-to-paste MCP JSON:
  ```powershell
  irm https://raw.githubusercontent.com/iifaneo/LoomCast/main/install.ps1 | iex
  ```
- **macOS / Linux (All-in-One Python package: UI + CLI + MCP)**:
  ```bash
  curl -fsSL https://raw.githubusercontent.com/iifaneo/LoomCast/main/install.sh | bash
  ```

### Agent Checklist (3 Steps)

1. Run the one-liner for the current OS.
2. Register the `mcpServers.loomcast` JSON printed by the installer (or by `loomcast-cli doctor` / `loomcast doctor`) into the current Agent/IDE MCP configuration.
3. Confirm ready (or call `stage_set(auto_launch=true)` to open the floating stage and verify live sync).

## Everything in One Unified Package

All components share a single default workspace out of the box (Windows: `%LOCALAPPDATA%\LoomCast\workspace`; macOS/Linux: `~/.loomcast/workspace`):

- **Native Windows floating canvas (`LoomCast.exe`)**: 11.7 MiB idle working set, 75ms startup; frameless, always-on-top (`Ctrl+Shift+T`), opacity (`Ctrl+Wheel`), click-through overlay (`Ctrl+Shift+O`), HUD (`Tab`), visual calibration (`Ctrl+Shift+C`), quick export (`Ctrl+E`), and native Drag-Out handle.
- **On-demand Qt full editor (`LoomCastEditor.exe`)**: Seamlessly handles complex fits, custom lenses, and updates to existing character copies, returning to the lightweight canvas when panels close and the scene is compatible.
- **Built-in CLI & offline landmark atlas (`loomcast-cli.exe` / `loomcast`)**: `doctor` health check and MCP config output, `dna` management/audit, `project` multi-layer export, `fit` multi-view solver, and `atlas` single-file HTML head/neck landmark atlas.
- **Live-linked MCP Server v0.4.3 (23 Tools / 13 Resources / 4 Prompts)**: Supports `stdio` and loopback-only Bearer-token `streamable-http`. Bundled MCP auto-detects the sibling `LoomCast.exe` and shares the default workspace and local IPC (`127.0.0.1` + Bearer token) without setting `LOOMCAST_DESKTOP_EXE`.
  - *Note*: Some Windows MCP clients terminate child processes they auto-launched on disconnect. To keep the canvas open after disconnecting, launch `LoomCast.exe` separately first.
- **Four First-Class Exporters (`loomcast.render`)**: `guides.svg` (4-layer named vector SVG), `layers/01-透视.svg` ~ `04-定位.svg` (split SVGs for CSP), `guides.psd` (4-layer RGBA PSD with PackBits RLE), and `guides.png` (transparent/paper, zoom crop, labels & legend).
- **Multi-View DNA Fitting Engine & Bundled Fitting Skill**: 6-stage bounded damped Gauss-Newton solver enforcing 7 anti-coupling red lines (`COUPLING_VIOLATION`), SVD ill-conditioning checks (`ILL_CONDITIONED_FIT`), and 2/3-DoF gaze inversion (`fit_gaze`), paired with the standalone Agent Skill (`.agents/skills/fit-head-neck-dna/`) and 5 `loomcast://guides/*` MCP resources (`head-neck-spec`, `fitting-workflow`, `fitting-methodology`, `eye-fitting`, `measurements-and-reports`).

See [docs/PERFORMANCE.md](docs/PERFORMANCE.md) for measured memory and latency results.

## Developers / Building from Source

```powershell
# Editable install (now includes PySide6-Essentials, CLI, MCP, and build tools)
.\.venv\Scripts\python.exe -m pip install -e ".[dev,build]"

# Run full test suite
$env:QT_QPA_PLATFORM="offscreen"
.\.venv\Scripts\python.exe -X utf8 -m pytest --basetemp=.work/pytest-tmp -v

# Build the Windows x64 All-in-One bundle (requires VS 2022 C++ tools & Windows SDK)
# Outputs dist\LoomCast-0.4.3-win-x64\, ZIP, and SHA-256 file
.\packaging\build_portable.ps1

# Test installer locally without modifying PATH or shortcuts
.\install.ps1 -LocalZip .\dist\LoomCast-0.4.3-win-x64.zip -InstallDir .work\test-install\app -NoPath -NoShortcut

# Run the synthetic calibration example (StarMist / 星岚)
.\.venv\Scripts\python.exe -X utf8 docs\examples\synthetic_character_calibration\run_example.py --out .work\example_check
```

Optional environment variables: `LOOMCAST_WORKSPACE` (override default workspace), `LOOMCAST_DESKTOP_EXE` (explicit absolute path to `LoomCast.exe`), `LOOMCAST_PURE_PYTHON=1` (skip C++ extension build), `LOOMCAST_REQUIRE_NATIVE=1` (require native accelerator).

## License

Code is licensed under the [MIT License](LICENSE). Bundled desktop UI dynamically links `PySide6-Essentials` (LGPLv3). See [docs/DNA_LICENSE.md](docs/DNA_LICENSE.md) for built-in and derived DNA template terms.
