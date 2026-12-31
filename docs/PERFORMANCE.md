# LoomCast 0.4.0 performance and compatibility

> Historical report from December 30, 2026, Windows 11 x64. The measurements below describe the 0.4.0 portable `LoomCast.exe`. Version 0.4.4 uses three guide layers. Earlier layer counts and import results document the previous release.

The memory goal was a working set no greater than 10% of the previous version on the same machine and scene. Normal startup, routine orbiting and export, and the large transparent window met that goal. The full editor, standalone Python services and system dialogs have separate costs.

## Normal window launch

The tests launched each main executable directly without diagnostic switches. The default window measured 930 × 1140 physical pixels. The large window measured 1920 × 1440 pixels with transparency and Controls enabled. Values are medians across runs in MiB. The working set measures resident physical pages. The Windows peak counter, sampled just before exit, covers startup, interaction, export and subsequent idle time.

| Scenario | 0.3.0 | 0.4.0 | Share of previous working set |
| --- | ---: | ---: | ---: |
| Default window, idle | 172.742 | 11.723 | 6.79% |
| Default window, highest sample during orbit | 177.242 | 11.895 | 6.71% |
| Default window, lifetime peak | 194.449 | 15.086 | 7.76% |
| After default export | 177.664 | 12.512 | 7.04% |
| Large transparent window, idle | 184.266 | 13.547 | 7.35% |
| Large window, lifetime peak including 4800 × 6000 export | 621.840 | 16.914 | 2.72% |
| After large export | 198.020 | 14.375 | 7.26% |

- Five alternating launches per version tested the default window. The new idle range was 11.660–11.812 MiB and the peak range was 15.062–15.168 MiB. Idle private commit fell from 115.930 to 3.699 MiB and peak commit from 169.184 to 6.609 MiB. Committed and resident memory measure different things.
- Each run made 48 incremental camera adjustments, checked revisions and exported layered SVG, split SVG, PSD and PNG. Each version also ran three large-window trials, adjusting the left eye and jaw, dimming hidden lines and exporting at 4× with paper. Checks covered every color channel, alpha, names, visibility and composite images for four- and five-layer PSDs.
- During earlier concurrent computation tests, five default-window runs measured 185.773 → 12.391 MiB idle and 207.961 → 15.422 MiB peak. Three large-window runs peaked at 634.934 → 17.137 MiB. The table uses all runs of a complete retest after background computation ended.

## Interaction time

| Operation | 0.3.0 ms | 0.4.0 ms | Speedup |
| --- | ---: | ---: | ---: |
| Normal startup until visible with local API ready | 1000.658 | 74.645 | 13.41× |
| Default window, all four formats | 449.712 | 42.168 | 10.66× |
| Large transparent window startup | 1011.640 | 79.010 | 12.80× |
| 4800 × 6000 with paper, four formats | 6188.262 | 276.340 | 22.39× |
| One orbit step and state readback | 31.708 | 2.383 | 13.31× |
| One pan step and state readback | 31.929 | 2.380 | 13.42× |

Real window messages drove each step. The driver read the revision and camera before continuing. Each operation ran five times with 64 steps per run. The table reports the median of those five medians. All 640 camera states matched. These times include local communication and readback. They cannot be used to infer screen refresh rate. The new renderer can combine draws during a burst of 48 adjustments.

## Panels, reference images and stability

These targeted tests moved the window offscreen so the portable canvas could report the last drawn revision, card count and other diagnostics. Samples compare matching logical sizes and content. The first table covers regular launches.

| Scenario | 0.3.0 MiB | 0.4.0 MiB |
| --- | ---: | ---: |
| Controls open | 209.199 | 13.305 |
| 500 preset cards | 309.781 | 14.012 |
| Orbit, transparent 620 × 760 | 216.027 | 12.426 |
| Orbit, transparent 1280 × 960 | 225.230 | 13.035 |
| Orbit, transparent 1920 × 1080 | 243.711 | 13.195 |
| Transparent 4800 × 6000, all four formats | 550.875 | 15.449 |

Calibration retains the original dimensions and coordinates. It decodes a window-sized preview and retains the active view only. The portable multi-view test loaded 16 images at 4096 × 4096 across JPEG, PNG, BMP and WebP. The process tree reached a sampled 20.223 MiB during large-image work and ended at 14.371 MiB after closing the panel.

Both standalone Python/Qt editors ran on the same computer with 16 distinct synthetic 4096 × 4096 images per format. Each format started in a separate process. The tests switched views repeatedly, verified original coordinates and used the same accelerators as the portable builds.

| Format | Old peak MiB | New peak MiB | After closing, old / new MiB |
| --- | ---: | ---: | ---: |
| JPEG | 1315.434 | 99.074 | 1123.480 / 89.492 |
| PNG | 1315.891 | 94.145 | 1123.938 / 90.398 |
| BMP | 1315.457 | 94.438 | 1123.301 / 90.797 |
| WebP | 1443.969 | 92.496 | 1123.934 / 89.543 |

Each stress batch made 250 camera or expression edits, used all three occlusion modes, toggled Controls and exported three times. Tests compared medians of batches 4–6 with the final three. Growth limits were 3 MiB working set, 2 MiB private commit, five process handles and two each of GDI and USER objects.

A development build grew by 3.019 MiB in private commit after 10,000 adjustments. The fix lets the Windows heap manager reclaim free blocks during idle time after export. It leaves the process working set under system control and retains the original limits.

| Edits | Exports | Peak MiB | Final MiB | Working set change MiB | Private commit change MiB | Handles / GDI / USER change |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10000 | 120 | 17.957 | 14.551 | +0.043 | -0.004 | +1 / 0 / 0 |
| 35000 | 420 | 18.387 | 14.480 | +0.011 | -0.074 | +1 / 0 / 0 |
| 100000 | 1200 | 19.047 | 15.004 | +0.324 | +0.133 | +1 / 0 / 0 |

The first two rows are from the second desktop retest. The latter half of the 35,000-edit run overlapped old-version cases. The 100,000-edit run overlapped other functional checks. All three checked output files, final frames, revisions, process exit, local connection records and temporary files. Finite stress tests cannot establish leak-free behavior for arbitrarily long sessions.

## Additional memory costs

- During normal window tests the Chinese input dialog and host reached a combined 45.145 MiB. The system file picker reached 138.219 MiB. Closing the dialogs left one process, measured at 15.195 MiB. Shell extensions and input methods affect these readings.
- A changed complex rig can start a calculation process on load or refresh. The four model types reached 57.672 MiB. Orbiting and export then continued on the lightweight canvas.
- Full-editor operations load Python and Qt. Two round trips reached a process-tree peak of 244.625 MiB. The final reading after the second return was 15.246 MiB. Checks covered draft text, references, reset point, connection and edits.
- The standalone Python MCP server started over stdio dropped from 80.715 to 66.000 MiB. Include this separate process when measuring a connected session.
- Without a native canvas configuration, `loomcast ui` and `loomcast-ui` open Qt. A 300-step orbit test in standalone Python/Qt peaked at 92.918 → 83.121 MiB. On Windows, set `LOOMCAST_DESKTOP_EXE` to the absolute path of a trusted `LoomCast.exe` to start the lightweight canvas from the CLI or MCP.

## Python computation and export

One interpreter and measurement script compared the original source with the new accelerated source. The table reports medians of five runs, or 31 for cached orbit. All tests except fitting and the full workflow had one warm-up. Individual 1200 × 1500 format tests exclude projection preparation. Full export includes projection, writing files and the intermediate representation (IR).

| Operation | 0.3.0 ms | 0.4.0 ms | Speedup |
| --- | ---: | ---: | ---: |
| Cached orbit | 8.212 | 0.883 | 9.30× |
| Refined occlusion after movement | 122.239 | 9.649 | 12.67× |
| Portrait projection with visibility | 133.867 | 32.983 | 4.06× |
| Full-body projection with visibility | 315.047 | 46.210 | 6.82× |
| Dimmed occlusion projection | 178.083 | 17.471 | 10.19× |
| Single SVG | 4.442 | 1.833 | 2.42× |
| Split SVG | 6.264 | 6.251 | 1.00× |
| PSD | 234.723 | 39.344 | 5.97× |
| RGBA image generation | 175.607 | 27.128 | 6.47× |
| PNG | 225.335 | 29.407 | 7.66× |
| Full export with IR | 738.803 | 249.810 | 2.96× |
| Jaw and nose fit | 7176.677 | 437.629 | 16.40× |
| Full StarMist workflow | 59952.343 | 5779.118 | 10.37× |

StarMist includes three fitting passes, overlays, character copy updates, a field audit, an atlas and multi-format export. Split SVG time barely changed. Small images, Python services and the full editor saw some improvements below 10×.

Individual process peak working sets for 1200 × 1500 were 67.340 → 32.590 MiB for PSD and 69.656 → 31.867 MiB for PNG. At 4800 × 6000, PSD measured 375.305 → 35.402 MiB, PNG 413.551 → 34.918 MiB and full export 419.797 → 36.676 MiB. Writing bands avoids retaining a full bitmap for every layer.

## Functional verification

- All 73 preserved 0.3.0 tests passed against the new packaged components. Their cases overlap with the new tests and are counted only once.
- The accelerated Python 3.14 build passed 206 tests. Six other environments each passed 200 and skipped six accelerator-only checks. These covered pure Python 3.10 through 3.14 plus minimum dependencies on Python 3.10.22 with NumPy 1.24.0, Pillow 10.0.0, PySide6 6.6.0 and MCP 1.30.0.
- Vector IR matched for 112 standard combinations and 1,200 seeded random scenes, 1,312 total. Both templates were checked across 226 fields each. Cached reprojection covered 98 combinations and 658,433 points.
- Native canvas checks covered 112 built-in combinations, 3,719,485 projected points across 476 additional scenarios and corrupt geometry files. Parallel and serial builds matched on all 269,801,616 pixels across four backgrounds, six panels and six sizes, or 144 cases.
- Exports covered 136 cases per occlusion mode, 408 total, plus four landscape cases. Checks compared the file set, projection summaries, coordinates, decoded PNGs, SVG bytes and PSD channels and layers. Numeric tolerances were `1e-8` absolute or `1e-10` relative. Of 480 fitting trials, 464 matched and both versions rejected the same 15 ill-conditioned inputs and one invalid input. The 192 gaze tests covered 219 views including unsolvable observations. Reports matched field by field.
- Real windows exercised gestures, controls, quick export, presets, reference images, marking, fitting, gaze, write conflicts, character changes, background exports, process handoff and reconnection. All 24 desktop composition color and hit-target checks passed. MCP tests covered stdio, local HTTP, headless and linked use, authentication and discovery of 23 tools, nine resources and four prompts in 0.4.0.
- Six launches alternated versions on one synthetic workspace to check old characters, preset round trips, settings, custom ports and IPC disabled. A close request could be lost during cleanup after a save reply. Repeating the sequence after the fix confirmed immediate exit and intact presets. Other checks covered four window shapes, always on top, click-through, shortcut conflicts, zoom, layers and opacity limits.
- A Windows Python MCP 1.30.0 client launched and reused a window, changed state and exported. Closing stdio terminated child processes launched by that client. A separately launched canvas stayed usable after disconnect.
- Krita 5.3.4.1 imported 13 files per version in isolated profiles. Re-rendering, PSD layers and hidden state, SVG groups and PNG passed. Clipboard and drag tests checked image data, files and drag objects. Manual drops in Photoshop, Clip Studio Paint and Procreate, manual Chinese IME candidate selection, other systems and other hardware were outside that run.

## Reproducing the historical measurements

The 0.3.0 baseline was a working copy including the edits present before the rewrite. Its executable SHA-256 starts with `b4231f66e9685329`. The 0.4.0 executable starts with `96fcad3183991f7a`. The source distribution's `benchmarks/results` retains full hashes, environment, grouped results and samples. Display labels in the historical JSON use today's English terminology. The numeric observations and recorded hashes have been preserved.

The host ran Windows 11 x64 build 26300 on an Intel Core i5-1340P at 150% scaling (144 DPI), with Python 3.14.6, NumPy 2.6.0, Pillow 13.0.0 and PySide6 6.12.1. Both versions used temporary workspaces and matching actions. Normal launches ran on a separate Windows desktop without switching the user's screen. The test verified window visibility and size, then waited 750 ms after API readiness to sample idle memory. Load, file caches and storage affect timing.

Windows Job Objects grouped processes. Sampling summed their working sets about every 12 ms. Shared pages can count twice and brief peaks can be missed. Normal-launch tests also required exactly one process and recorded its OS peak. Figures exclude the driver, compositor, GPU memory, file cache and third-party drawing applications.

For the historical commands below, use the 0.4.0 source root, install `.[dev,ui,build]` and build the native extensions. Update `$old` and `$oldApp` to the saved baseline source and executable. Use a fresh output directory and close other heavy tasks before measuring.

```powershell
$py = ".\.venv\Scripts\python.exe"
$old = ".\.work\perf-v030\src"
$oldApp = ".\.work\package-v030\bin\LoomCast\LoomCast.exe"
$app = ".\dist\LoomCast-0.4.0-win-x64\LoomCast.exe"
$env:PYTHONUTF8 = "1"
$env:QT_QPA_PLATFORM = "offscreen"
$env:PYTHONPATH = (Resolve-Path .\src).Path
& $py packaging\release.py verify (Split-Path -Parent $app)
& $py -m pytest tests -q --basetemp .work\pytest-report
& $py benchmarks\verify_windows.py $oldApp $app --source $old --out .work\desktop-check --suite desktop
& $py benchmarks\desktop_report.py .work\desktop-check --out .work\desktop-summary.json
& $py benchmarks\windows_stress.py $app --batches 400 --edits 250 --exports 3 --out .work\long.json
& $py benchmarks\verify_windows.py $oldApp $app --source $old --out .work\feature-check --suite behavior accuracy integration
& $py benchmarks\parity.py $old --source src --extra 1200 --audit --out .work\parity-check.json
& $py benchmarks\cache_parity.py $old
& $py benchmarks\run.py --source $old --repeats 5 --out .work\before.json
& $py benchmarks\run.py --source src --repeats 5 --out .work\after.json
& $py benchmarks\memory.py --source $old --out .work\ram-before.json
& $py benchmarks\memory.py --source src --out .work\ram-after.json
& $py benchmarks\references.py $old src --out .work\references.json
```

The verifier accepts `--krita` with a path to `kritarunner.com` or `--serial` with a path to the serial 0.4 comparison build. Supply those tools separately. Check an installed Windows wheel with `python -I benchmarks\check_install.py <executable> --out .work\install.json`. A source build without libwebp uses Pillow for WebP, which can change memory use.
