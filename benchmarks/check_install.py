"""Test an installed Windows wheel and an unpacked portable release together.

Run with an isolated interpreter, e.g. venv/Scripts/python -I benchmarks/check_install.py <exe>.
The installed wheel must have its ui extra. Use --no-qt for a headless wheel.
"""
import argparse
from importlib import metadata, util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("desktop", type=Path)
    parser.add_argument("--no-qt", action="store_true")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if not sys.flags.isolated or not __debug__ or sys.platform != "win32":
        parser.error("Use a Windows virtual environment with python -I and assertions enabled.")
    import loomcast
    from loomcast import _native
    assert metadata.version("loomcast") == loomcast.__version__
    for module in (loomcast, _native):
        assert Path(module.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    assert bool(util.find_spec("PySide6")) != args.no_qt
    dist = args.desktop.resolve(strict=True)
    editor = dist.with_name("LoomCastEditor.exe")
    example = dist.parent / "docs/examples/synthetic_character_calibration/run_example.py"
    if not example.is_file():
        raise FileNotFoundError(f"Bundled tutorial example is missing: {example}")
    scripts = Path(sys.executable).parent
    commands = [scripts / (name + ".exe") for name in ("loomcast", "loomcast-ui", "loomcast-mcp")]
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("LOOMCAST_", "PYTHON", "QT_"))}
    env.update(PYTHONUTF8="1", PYTHONNOUSERSITE="1", QT_QPA_PLATFORM="offscreen")
    checks = []
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="Installation check ü-") as tmp:
        folder = Path(tmp).resolve()

        def run(label, *cmd, timeout=60):
            result = subprocess.run(cmd, check=True, cwd=folder, env=env, timeout=timeout,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
            checks.append(label)
            print(label, "ok", flush=True)
            return result.stdout
        for command in commands:
            if not args.no_qt or command != commands[1]:
                run(command.name + " help", command, "--help")
        for name, command in (("canvas", dist), ("editor", editor)):
            run(name, command, "--workspace", folder / name, "--smoke-test-exit")

        for native in (False, True):
            if native:
                env["LOOMCAST_DESKTOP_EXE"] = str(dist)
            elif args.no_qt:
                continue
            for command in ([commands[0], "ui"], [commands[1]]):
                label = ("native-" if native else "qt-") + command[0].stem
                run(label, *command, "--smoke-test-exit", "--workspace", folder / label,
                    "--model", "half_body", "--dna", "base_male", "--lens", "orthographic")

        run("list", commands[0], "dna", "list", "--workspace", folder / "Command line")
        run("atlas", commands[0], "atlas", "--out-name", "Smoke test", "--workspace", folder / "Command line")
        assert (folder / "Command line/atlas/Smoke test.html").stat().st_size > 10000
        sample = json.loads(run("example", sys.executable, "-X", "utf8", example,
                                "--out", folder / "Synthetic character", timeout=240))
        assert not sample["audit_unverified"]
        assert Path(sample["atlas_path"]).stat().st_size > 10000
        out = Path(sample["export_dir"])
        assert all((out / ("guides." + ext)).stat().st_size > 0 for ext in ("svg", "png", "psd"))
        assert len(list((out / "layers").glob("*.svg"))) == 3
        for name in (".stage_ipc.json", "canvas-error.json", "*.tmp"):
            assert not list(folder.rglob(name)), name
    report = dict(version=loomcast.__version__, qt=not args.no_qt, checks=checks,
                  max_error_px=[sample[f"step{i}_max_check_px"]["error"] for i in range(1, 4)])
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
