"""Isolated Windows measurements. PeakWorkingSetSize includes shared DLLs.

Run every workload in a new interpreter, without trimming working sets, and
measure both the whole process and the growth since the pre-operation sample.
"""
import argparse
import ctypes as ct
import gc
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time

CASES = ("window", "references", "fit", "portrait", "psd", "png", "large_psd", "large_png", "large_bundle")
ROOT = Path(__file__).resolve().parents[1]


def memory():
    class Counters(ct.Structure):
        _fields_ = [("cb", ct.c_ulong), ("faults", ct.c_ulong)] + [
            (name, ct.c_size_t) for name in (
                "peak", "rss", "pp", "p", "np", "n", "pagefile", "peak_commit", "private"
            )
        ]
    info = Counters()
    info.cb = ct.sizeof(info)
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    if not kernel.K32GetProcessMemoryInfo(ct.c_void_p(-1), ct.byref(info), info.cb):
        raise ct.WinError(ct.get_last_error())
    return {k: round(getattr(info, k) / (1024 * 1024), 3) for k in ("rss", "peak", "private", "peak_commit")}


def child(case, directory):
    from loomcast.core import load_builtin_dna, compile_projection, make_scene
    from loomcast.workspace import Workspace

    ws = Workspace(directory / case)
    w, h = 1200, 1500
    head = make_scene("portrait", "two_point", w, h)
    head.update(detail_marks=["Eyelids", "Lips", "NoseAndEar"], gaze={})
    dna = load_builtin_dna("base_female")
    samples = {}
    if case in ("window", "references"):
        from PySide6.QtWidgets import QApplication
        from loomcast.stage.ipc import StageIPCServer
        from loomcast.stage.state import StageManager
        from loomcast.ui.window import LoomCastWindow
        app = QApplication([])
        manager = StageManager()
        server = StageIPCServer(ws, manager).start()
        window = LoomCastWindow(ws, manager, ipc_server=server)
        window.show()
        for _ in range(4):
            app.processEvents()
        gc.collect()
        samples["idle"] = memory()
        start = time.perf_counter()
        try:
            if case == "window":
                camera = manager.snapshot(ws)["scene"]["camera"]
                for i in range(300):
                    window.canvas.render_interactive({**camera, "yaw": i * .25 - 36})
                    app.processEvents()
                    if i in (49, 149, 299):
                        samples[f"frame_{i+1}"] = memory()
            else:
                window.toggle_calibration()
                panel = window.calibration_panel
                for i in range(16):
                    if i:
                        panel.add_view_from_current_stage()
                    panel.load_reference_image(directory / f"reference-{i}.jpg")
                    app.processEvents()
                    if i in (0, 7, 15):
                        samples[f"image_{i+1}"] = memory()
                panel.select_view(0)
                app.processEvents()
            samples["end"] = memory()
            elapsed = time.perf_counter() - start
        finally:
            window.close()
            server.stop()
    else:
        if case == "fit":
            from loomcast.services import fit_core, prepare_views
            root = ROOT / "docs" / "examples" / "synthetic_character_calibration"
            config = json.loads((root / "step1_jaw_and_nose.json").read_text(encoding="utf-8"))
            views = prepare_views(ws, config["views"])
            def run():
                return fit_core(dna, views, config["adjust"])
        elif case == "portrait":
            def run():
                return compile_projection(w, h, head, dna, measure_visibility=True)
        elif case == "large_bundle":
            from loomcast.services import project_guides
            def run():
                return project_guides(ws, "base_female", head, [w, h], "bundle", scale=4)
        else:
            from loomcast.render import export_png, export_psd
            ir, _ = compile_projection(w, h, head, dna)
            ext = case.split("_")[-1]
            fn = export_psd if ext == "psd" else export_png
            def run():
                return fn(ir, directory / f"guides.{ext}", scale=4 if case.startswith("large") else 1)
        gc.collect()
        samples["idle"] = memory()
        start = time.perf_counter()
        result = run()
        elapsed = time.perf_counter() - start
        samples["end"] = memory()
        if not result:
            raise RuntimeError("Empty result")
    return {"seconds": elapsed, "mib": samples,
            "peak_growth_mib": round(samples["end"]["peak"] - samples["idle"]["peak"], 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=CASES)
    parser.add_argument("--child", choices=CASES, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Windows process counters required")
    if args.source:
        sys.path.insert(0, str(args.source.resolve()))
    if args.child:
        print(json.dumps(child(args.child, args.out)))
        return
    import loomcast
    if args.source and not Path(loomcast.__file__).resolve().is_relative_to(args.source.resolve()):
        raise RuntimeError("wrong checkout loaded")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    results = {}
    meta = {"version": loomcast.__version__, "python": platform.python_version(), "os": platform.platform(),
            "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), "results": results}
    with tempfile.TemporaryDirectory(prefix="lc-ram-", dir=args.out.parent) as tmp:
        if "references" in args.cases:
            from PIL import Image
            for i in range(16):
                with Image.new("RGB", (4096, 4096), (40+i*10, 92, 120)) as im:
                    im.save(Path(tmp) / f"reference-{i}.jpg", quality=90)
        for case in args.cases:
            cmd = [sys.executable, "-X", "utf8", __file__, "--child", case, "--out", tmp]
            if args.source:
                cmd.extend(["--source", str(args.source)])
            process = subprocess.run(cmd, stdout=subprocess.PIPE, check=True,
                                     env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
            results[case] = json.loads(process.stdout)
            print(case, results[case], flush=True)
            args.out.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
