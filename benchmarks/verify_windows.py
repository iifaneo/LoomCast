"""Run repeatable Windows acceptance suites in new, isolated workspaces.

Run from the checkout with the dev, ui and build extras installed. --source
is the previous checkout's src directory. It is a trusted Python package,
not a release workspace or a folder containing a user's drawings.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "benchmarks"
SUITES = ("desktop", "behavior", "accuracy", "integration")


def tasks(args):
    new, old = args.exe, args.reference
    # An explicit environment per subprocess prevents a previous version
    # from leaking into a test that needs the current SDK.
    if "desktop" in args.suite:
        yield "normal", False, "windows_desktop", old, new, "--repeats", 5
        yield "large", False, "windows_desktop", old, new, "--large", "--repeats", 3
        yield "ses", False, "windows_session", old, new, "--repeats", 5
        yield "wexp", True, "windows_export", old, new, "--repeats", 3
        yield "gallery", True, "windows_gallery", old, new, "--repeats", 3, "--count", 500
        for w, h in ((620, 760), (1280, 960), (1920, 1080)):
            yield (f"transparent-{w}", False, "windows_session", old, new, "--mode", "session",
                   "--background", "transparent", "--size", w, h, "--repeats", 3)
        yield "startup", False, "windows", old, new, "--repeats", 5
        yield "gestures", False, "windows_gesture", old, new, "--steps", 64, "--repeats", 5
        yield "stress", False, "windows_stress", new, "--batches", 40, "--edits", 250, "--exports", 3
        yield "stress-long", False, "windows_stress", new, "--batches", 140, "--edits", 250, "--exports", 3
    if "behavior" in args.suite:
        yield "upgrade", True, "windows_upgrade", old, new
        yield "shortcuts", False, "windows_shortcuts", new
        yield "dialogs", False, "windows_dialogs", new
        yield "trial", True, "portable_trial", new
        yield "custom", True, "workspace_character", new
        yield "complex", True, "workspace_character", new, "--complex"
        yield "background", True, "background_export", new
        yield "handoff", False, "handoff", new, "--drop"
        yield "cal", True, "portable_calibration", new, "--count", 16
        yield "gaze-panel", True, "gaze_panel", new
        yield "portable", True, "portable", new, "--all", "--repeats", 3
        yield "scene", False, "portable_scene", new, "--all"
        yield "panel", False, "panel", new
        yield "ipc", False, "portable_ipc", new
        yield "controls", True, "controls", new, "--extra", 180
        yield "controls-new", False, "controls", new, "--extra", 200
        yield "quick", True, "quick_export", new, "--compat"
        yield "presets", True, "presets", new, "--ipc-save", "--count", 500
        yield "wide", True, "portable_export", new, "--size", 1229, 847, "--ids", 0, 1, 112, 118
        if args.serial:
            yield "pixels", False, "windows_pixels", args.serial, new
    if "accuracy" in args.suite:
        # Independent workspaces and deterministic per-index input let slower
        # machines run the reference solver in smaller, disjoint groups.
        presets = ("--presets", 1, 5, 0, -1, 101, 105)
        if args.jobs > 1:
            for i in range(args.jobs):
                start = 80*i//args.jobs
                count = 80*(i+1)//args.jobs - start
                yield f"fit-{i}", True, "portable_fitting", new, "--start", start, "--count", count, *presets
        for mode in ("full", "dim_occluded", "visible_only"):
            yield "export-" + mode, True, "portable_export", new, "--all", "--mode", mode
        if args.jobs == 1:
            yield "fit", True, "portable_fitting", new, "--count", 80, *presets
        yield "gaze", True, "portable_gaze", new, "--count", 192
    if "integration" in args.suite:
        yield "mcp-old", False, "mcp_transport", "--source", args.source
        yield "mcp", False, "mcp_transport", "--exe", new
        if args.krita:
            yield "krita", True, "windows_krita", new, args.krita


def existing(s):
    return Path(s).resolve(strict=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("reference", type=existing, help="0.3 desktop executable")
    cli.add_argument("exe", type=existing, help="0.4 desktop executable in the complete staged package")
    cli.add_argument("--source", required=True, type=existing, help="0.3 source directory containing loomcast")
    cli.add_argument("--out", type=Path, required=True, help="new directory for measurements and logs")
    cli.add_argument("--suite", choices=SUITES, nargs="+", default=SUITES)
    cli.add_argument("--jobs", type=int, choices=range(1, 9), default=1,
                     help="independent reference checks in parallel, only with --suite accuracy")
    cli.add_argument("--serial", type=existing, help="optional 0.4 single-threaded desktop baseline for pixel checks")
    cli.add_argument("--krita", type=existing, help="optional absolute path to kritarunner.com")
    args = cli.parse_args()
    if sys.platform != "win32":
        cli.error("Desktop qualification requires Windows")
    if sys.flags.optimize or os.environ.get("PYTHONOPTIMIZE"):
        cli.error("Test assertions must be enabled")
    if args.jobs != 1 and args.suite != ["accuracy"]:
        cli.error("Use --jobs only with --suite accuracy to keep desktop measurements isolated")
    if not (args.source / "loomcast/__init__.py").is_file():
        cli.error("Point --source at the previous src directory")
    if not args.reference.is_file() or not args.exe.is_file() or args.exe.samefile(args.reference):
        cli.error("Two different desktop executables are required")
    os.environ.pop("LOOMCAST_DESKTOP_EXE", None)
    os.environ.pop("LOOMCAST_WORKSPACE", None)
    env = dict(os.environ, PYTHONUTF8="1", QT_QPA_PLATFORM="offscreen")
    current = os.pathsep.join(filter(None, (str(ROOT / "src"), env.get("PYTHONPATH", ""))))
    env["PYTHONPATH"] = current
    subprocess.run([sys.executable, str(ROOT / "packaging/release.py"), "verify", str(args.exe.parent)],
                   cwd=ROOT, env=env, check=True)
    out = args.out.resolve()
    out.mkdir(exist_ok=False, parents=True)
    summary = {}

    def run_task(name, legacy, script, *options):
        target = out / (name + ".json")
        log = out / (name + ".log")
        command = [sys.executable, "-X", "utf8", HERE / (script + ".py"), *options, "--out", target]
        child = dict(env, PYTHONPATH=str(args.source) if legacy else current,
                     LOOMCAST_REQUIRE_NATIVE="0" if legacy else "1")
        print("Running", name, flush=True)
        start = perf_counter()
        with log.open("xb") as stream:
            result = subprocess.run(list(map(str, command)), stdout=stream, stderr=subprocess.STDOUT,
                                    cwd=ROOT, env=child, check=False)
        status = "pass" if result.returncode == 0 and target.is_file() else "fail"
        elapsed = round(perf_counter()-start, 3)
        print(name, status, elapsed, flush=True)
        return name, dict(status=status, seconds=elapsed, exit_code=result.returncode)

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pending = [pool.submit(run_task, *task) for task in tasks(args)]
        for future in as_completed(pending):
            name, result = future.result()
            summary[name] = result
            (out / "status.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    if args.jobs > 1 and all(summary[f"fit-{i}"]["status"] == "pass" for i in range(args.jobs)):
        cases = []
        for i in range(args.jobs):
            part = json.loads((out / f"fit-{i}.json").read_bytes())
            if part["failures"]:
                raise AssertionError(part["failures"])
            cases.extend(part["cases"])
        expected = [(n, p) for n in range(80) for p in (1, 5, 0, -1, 101, 105)]
        if [(c["index"], c["preset"]) for c in cases] != expected:
            raise AssertionError("Incomplete or overlapping calibration cases")
        (out / "fit.json").write_text(json.dumps(dict(cases=cases, failures=[]), indent=2), encoding="utf-8")
    failures = [name for name, result in summary.items() if result["status"] != "pass"]
    print(len(summary), "checks,", len(failures), "failures", *failures)
    return bool(failures)


if __name__ == "__main__":
    raise SystemExit(main())
