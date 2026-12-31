# LoomCast development log

This log records deliveries, decisions, defects, measurements and outstanding manual checks by milestone. Historical counts and dependency decisions describe the release in which they were recorded. See the [product design](PRD.md) for the current scope.

The original checkout was `D:\LoomCast` on 64-bit Windows 11 with Python 3.14.6 in `.venv`. If the default temporary directory is unavailable, choose an empty test directory under the ignored `.work/` tree. For automated GUI checks, run from the source root.

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -X utf8 -m pytest --basetemp=.work\pytest-tmp -v
```

## v0.4.4 · Three guide layers, mouth corners and language support · 2026-12-31

- The canvas, keyboard, drag handle, SVG, PSD and PNG paths use Perspective, Structure and Planes, with nine pens. Older full presets and projections skip the retired marker layer and pens on read. Optional paper stays underneath.
- Calibration, reports and AI queries retain anchors. A yellow ring indicates the selected mouth corner and the viewport reserves space for the panels. Old ambiguous measurements need a side per view. Conflicts require a choice and canceling keeps the original draft.
- Both check and fit summaries include comparable `register` counts and the largest alignment error. The public sample reports 18.24 px at `RightTragus` in view 2. These points evaluate registration independently of the fit.
- The [public workflow](../.github/workflows/public-regression.yml) covers both templates, all three StarMist passes, both mouth corners, all 14 cameras and three-layer export. A separate parity suite uses the historical reference project. Windows builds verify `geometry/calibration.json` inside the bundle.
- The two read-only templates are `base_female` and `base_male`. Each has 226 English node identifiers. The Python and native readers accept older Chinese names in known schema fields, reject duplicate aliases and leave artist-entered names and notes intact. Geometry comparisons cover template assemblies, projected anchors, visibility and stroke paths.
- English and Simplified Chinese UI labels are separate from serialized data. Use `Ctrl+Shift+L` or the toolbar switch. Both Windows hosts share the workspace language setting and preserve open drafts. The CLI, MCP help, offline atlas, skill and reference material use English. The project and example READMEs include both languages.

## v0.4.3 · Fourteen camera presets · 2026-12-31

- `StageManager._apply_delta_to_scene_locked` and native `Controls::orbit` now use `lens_angles` in `controls.json` to set default yaw and pitch and clear roll, retaining `target` and `extent`. The defect affected nine standard 34° perspective presets and switching between orthographic and isometric cameras.
- Selecting the same preset after orbiting restores its defaults. At this release Qt used `textActivated` and Win32 used `Window::choose`. Version 0.4.4 uses the activated item index so translated text never determines the camera identifier.
- State and UI regressions cover all 14 presets and reselection. `LoomCast.exe --inspect-controls` was compared with Python state.

## v0.4.2 · Illustrated guide, fitting skill and hair interval · 2026-12-30

- The [illustrated site](https://iifaneo.github.io/LoomCast/) on `gh-pages` combined `TUTORIAL.md` and `ARTIST_GUIDE.md`. It covers gestures, controls, export by application, head and neck fitting and MCP commands.
- Added `.agents/skills/fit-head-neck-dna/` and its mirror in `src/loomcast/assets/skills/fit-head-neck-dna/`. The server reached 23 tools, 13 resources and four prompts. Five `loomcast://guides/*` resources expose the fitting specification. `calibrate_head_neck_workflow` freezes underconstrained values when a side view is missing.
- Added adjustment presets for `Head.EyeSocket`, `Eye.ClosedPlaneAngle`, both lid follow ratios, `Eye.LidCrease`, `Head.SemiAxes[1]`, neck width and depth and `Hair.CrownVolume[1]`. The editor and handoff path validate, round-trip and summarize optional `crown` measurements.

## v0.4.1 · Windows bundle and installers · 2026-12-30

The Windows x64 package brought together `LoomCast.exe`, `LoomCastEditor.exe` and `loomcast-cli.exe` with a shared workspace and local IPC. MCP detects the sibling canvas. Added `install.ps1`, `install.sh` and `loomcast-cli doctor` with standard `mcpServers` output.

## v0.4.0 · Lightweight canvas and banded export · 2026-12-30

The native Windows canvas handles frequent camera, pose, layer, calibration and export operations. It shares the workspace, drafts, revision and connection with the full editor. Python interfaces remain available with accelerated and pure Python geometry implementations.

Tests used real windows, historical files and isolated installations. Across five normal launches the median idle working set dropped from 172.742 to 11.723 MiB. The median peak in a session exporting 4800 × 6000 with paper fell from 621.840 to 16.914 MiB. The editor, dialogs and standalone services add memory. See the [measurement methods and results](PERFORMANCE.md).

## First three milestones · 2026-12-29

The core and four export formats landed in v0.1, the independent floating stage, live MCP and Windows package in v0.2, and fitting, gaze, overlays, the offline atlas, calibration, HTTP and release preparation in v0.3. Automated test totals progressed from 49 to 58 to 67.

## v0.3 · Fitting, visual calibration and release preparation · 2026-12-29

### Delivery

1. **Multi-view fitting and overlays.** `services/fitting_service.py` and `render/overlay_renderer.py` brought over six stages of bounded, damped Gauss–Newton fitting. Geometry precedes outer canthus depth, eye radius and recession, gaze, iris solid angle and individual eyelid passes. Fitting runs independently of the former bridge, Krita and Qt. Seven coupling safeguards return `COUPLING_VIOLATION`. SVD rank deficiency and out-of-range probes return `ILL_CONDITIONED_FIT`. `workspace.resolve_ref_file()` limits image and scene paths and reports `SANDBOX_VIOLATION`. The Pillow overlay functions `render_fit_overlay` and `export_fit_overlays` apply EXIF orientation, check dimensions before creating report directories and write atomically.
2. **Offline atlas.** `assets/atlas/atlas.html`, `render/atlas_exporter.py` and `services/atlas_service.py` generate one self-contained HTML file with 95 head and neck fields, four angles, separate open and closed projections, read-only legacy support and escaped `<` characters. The defaults compare the two built-ins.
3. **MCP and CLI.** Added `fit_check`, `fit_solve`, `fit_gaze` and `generate_atlas` to reach 23 tools, nine resources and four prompts in this release. Added loopback Streamable HTTP on `127.0.0.1`, `localhost` or `::1` with constant-time bearer comparison and automatic `.mcp_http.json` creation and cleanup. CLI commands included `loomcast fit check|solve|gaze`, `loomcast atlas` and `loomcast mcp --transport streamable-http`.
4. **Calibration.** The left panel in `ui/calibration.py`, `canvas.py` and `window.py` opens from the toolbar or `Ctrl+Shift+C`. It accepts dropped PNG, JPEG, WebP and BMP references, translucent previews, camera registration, `observed`, `register` and `check` groups, checks, trial fitting and gaze recovery. Candidate DNA stays in memory until `dna_copy` and `dna_patch` commit to a workspace copy with optimistic locking.
5. **Distribution.** Version 0.3.0 updated MIT metadata, classifiers, keywords and URLs in `pyproject.toml` and retained a headless `uvx` entry. Added [LICENSE](../LICENSE), [DNA terms](DNA_LICENSE.md), the later consolidated artist guide, [bilingual README](../README.md), [English entry](../README.en.md) and [StarMist](examples/synthetic_character_calibration/README.md) with synthetic public data only. The Windows build under `dist\LoomCast` was 143.3 MB, included no `Qt6WebEngine*` DLLs and exited with status 0 on `--smoke-test-exit`.

### Fixes and verification

- `test_streamable_http_loopback_and_auth` received HTTP 200 after authentication but no SSE body. The ASGI test double sent `http.disconnect` immediately after the request. An `asyncio.Event` now waits for `send()` with `more_body=False` before disconnecting. The corrected test found `LoomCast` and passed in 1.16 s.
- PowerShell 5.1 stripped quotes from an inline `python -c` command during example generation. The generator moved to `.work/gen_example.py` and its output was verified.
- `test_parity_5_core_fitting_cases` matched the historical `fit.py` within `1e-6` for the three-view jaw, three-view eyeball and iris, chained unknown gaze, orthographic neck sections and hair interval head height. `test_seven_coupling_red_lines` triggered all seven coupling errors. Ill-conditioned geometry and out-of-bounds paths returned their respective error codes.
- The [example runner](examples/synthetic_character_calibration/run_example.py) exited 0. The worst holdout residual progressed from 8.921 px through 0.0006, 0.0005 and 0.0022 px. The audit had no unverified fields. Outputs included `starmist_atlas.html` and all five artifact types.
- The initial run had 66 passes and the single ASGI failure. The corrected total was 67, including headless import isolation, the MCP contract and end-to-end offscreen calibration. `packaging\build_portable.ps1` exited 0.

## v0.2 · Floating stage, live link and portable trial · 2026-12-29

| Commit | Delivery |
| --- | --- |
| `1b02574` | WorldGuideCache, StageManager, authenticated IPC, local commands and clipboard |
| `82a60ca` | 19 MCP tools, live stage synchronization and CLI UI |
| `8212566` | PySide6 floating stage, controls and drag-out |
| `e2c7a89` | Windows PyInstaller spec, build script and artist guide |
| `9c287fd` | Stage, parser, offscreen UI and live MCP tests |

### Delivery and decisions

- `core/projection.py` added `WorldGuideCache` and the optional `Projector(record_world=True)` path. It packed world coordinates for non-perspective polylines and markers. Orbit changes recomputed perspective lines and one batched `project_many()` call. Non-interactive `compile_projection` kept v0.1 numerical behavior.
- `stage/state.py` added thread-safe `StageManager`, `revision` and `expected_revision` checks, 12–200 mm equivalent focal length and FOV conversion, continuous subject-size locking during dolly zoom, incremental `stage_adjust`, three preset scopes, reset points and thumbnails.
- `stage/ipc.py` bound HTTP only to `127.0.0.1`, issued random bearer tokens, returned 401 for unauthorized requests and maintained `.stage_ipc.json`. `StageIPCClient` used `build_opener(ProxyHandler({}))` so local traffic went directly to the loopback interface.
- The historical `nl_parser.py` used `camera_vocabulary.json` for local Chinese and English commands without an API key. It covered absolute framing, relative pan, pitch and dolly, focal length, expression, gaze, profiles, occlusion, layer isolation and window actions. `clipboard.py` used `QGuiApplication.clipboard()` with PNG and QImage when available, and `win32clipboard` with PNG and `CF_DIB` for headless Windows.
- `preset_update` synchronized renaming, starring, notes and thumbnails. `stage_get`, `stage_set`, `stage_adjust`, `stage_export` and `preset_apply` brought MCP to 19 tools. `preset_save(source="stage")` captured the current view and thumbnail. A headless manager handled sessions without a live window. The CLI added `loomcast ui` and `--stage-ipc` with lazy Qt imports.
- `window.py` and `win_hotkeys.py` implemented a frameless window, always on top (`Ctrl+Shift+T`), opacity (`Ctrl+wheel`), global click-through recovery (`Ctrl+Shift+O`), queued `ipcStateUpdated` signals and remembered geometry. `canvas.py` used antialiased QPainter drawing, a 120 ms settle pass, mouse gestures, eight-way resize and edge snapping.
- The original Controls panel offered Shift-drag precision at 0.1×, camera angles and 35 mm dolly zoom, six view profiles, four layers with opacity and Alt-click isolation, 12 pens, three occlusion modes, head, neck, jaw, eye openness, a gaze pad and preset thumbnails. That release had a `Ctrl+K` command bar, a `Ctrl+E` export bar and four drag formats. Current controls are listed in the [README](../README.md).
- The 143.1 MB Windows trial included the launcher, usage guide and workspace under `dist\LoomCast`. `loomcast.spec`, `entry_ui.py` and `build_portable.ps1` packaged PySide6-Essentials 6.12.1. Excluding WebEngine, PDF and unused Qt modules kept `Qt6WebEngine*` DLLs out of the bundle.
- Initial profiling averaged 99.47 ms per interactive frame (77.47–136.41 ms). Rebuilding cross sections and rig geometry in `solids.at`, `construction.world`, `planes.*` and `neck.world` dominated the cost. The cache cost 120.71 ms to build when DNA, model, pose, expression or gaze changed. Reprojecting 83 portrait polylines and 24 markers averaged 5.90 ms against a 16 ms target. The reference `dim_occluded` pass took 272.41 ms and ran asynchronously after 120 ms of inactivity.

### Fixes and verification

1. PySide6 6.12 lacks `WA_TransparentForInput`. Use `WA_TransparentForMouseEvents` and, on the Windows platform plugin, `WS_EX_LAYERED | WS_EX_TRANSPARENT`.
2. Qt test collection populated `sys.modules` before `test_zero_krita_and_qt_coupling`. Moving the headless import check to a clean subprocess isolated core, rendering, services, stage, MCP and CLI imports from UI tests.
3. Pointing PyInstaller directly at `ui/app.py` broke relative imports. The `packaging/entry_ui.py` wrapper imports `loomcast.ui.app.main` with package context.
4. A gaze test placed the target inside the eye. Changing `gaze_offset` from `[0.5, 0.2, 0.0]` to `[0.5, 0.2, 2.5]` gave the test a valid forward point.

All 58 tests passed in 69.34 s. Headless imports excluded Krita and Qt. The portable build and smoke test exited 0. The source version was 0.2.0 in both `pyproject.toml` and `src/loomcast/__init__.py`. The working tree was clean, with `dist/`, `build/` and `.work/` ignored.

## v0.1 · Core and multi-format export · 2026-12-29

| Commit | Delivery |
| --- | --- |
| `1a231c4` | Repository, packaging and product baseline |
| `1ff0462` | Geometry kernel, DNA and bundled assets |
| `1404eb8` | Layered and split SVG, RGBA PSD and PNG |
| `655e811` | Workspace boundaries, character, preset, projection, comparison and audit services |
| `38a062d` | stdio MCP server, camera vocabulary and CLI |
| `5cd0f48` | Parity, DNA, SVG, PSD and MCP contract tests |

The pure Python kernel was extracted from `D:\AI-painting` and separated from the bridge, Krita and Qt. It validated 223 required and three optional fields, upgraded old records in memory and supported four models, 14 camera presets, eight detail groups, independent eye openness and common fixation. This initial release had four layers, twelve pens, six profiles and three occlusion modes.

`guides.svg` contained four Inkscape-compatible named groups. The four equal-sized files under `layers/` supported separate Clip Studio vector layers. The Python PSD writer emitted named RGBA layers with UTF-16BE `luni` names and PackBits RLE. PNG supported transparency, paper, `box` and `zoom` regions, anchor labels and a color key. Workspace checks rejected traversal, symlinks and junctions. Services handled DNA inspection, validation, copies, optimistic patches, comparison and audits, presets, scene initialization, projection, export and previews. MCP started with 14 tools, nine read-only or dynamic resources including the camera vocabulary and four prompts.

All 49 tests passed using `--basetemp=.work\pytest-tmp` because the default temporary folder was restricted. Both templates and all four models matched the historical project within `1e-6 px` under two-point, orthographic, fisheye and low-angle cameras. Each audit had zero unverified fields. `psd-tools` verified structure and names, and the export budget test passed.

## Outstanding manual checks from earlier milestones

The following list records the original trial plan. Automated Windows and Krita checks are documented separately in [Performance](PERFORMANCE.md).

| Host | Files | Manual evidence to record |
| --- | --- | --- |
| Clip Studio Paint | `layers/*.svg`, `guides.svg`, `guides.psd` | Version, direct open and drop into an existing document |
| Photoshop | `guides.psd`, `guides.svg` | Version, direct open and drop into an existing document |
| Krita | `guides.svg`, `guides.psd` | Version, direct open and drop into an existing document |

- Check cold launch under 1.5 s and resident memory under 120 MB on a clean Windows machine without Python.
- Verify mouse and pen pass-through and recovery on a physical desktop. Check fine adjustments, dolly zoom, thumbnails and dragging to drawing software. The original v0.2 checklist also included its command bar.
- Observe the complete request, manual adjustment, AI readback, refinement and export sequence with a live MCP session. The original refresh target was under 50 ms.
- Record onboarding time, composition speed, readability and reuse with artists as described in [section 7.4](PRD.md#74-artist-usability). Obtain permission for a real drawing example comparing cameras and profiles.
- Exercise reference drop, point placement and copy writeback via `Ctrl+Shift+C`. Revisit a Japanese README if readers request it.

### Earlier proposal for a sculpting editor

The original v0.4 proposal described semantic sliders for eye size and roundness, midface length, cheek fullness, chin shape and apparent age. It also proposed single-view dragging with depth constrained by strong priors using `fitting_service`. This proposal remains separate from the shipped canvas and fitting tools.
