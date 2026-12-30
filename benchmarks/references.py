"""Measure a 16-view calibration in fresh Qt processes using identical local images."""
import argparse
import gc
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from memory import memory


def run(root, suffix, count):
    from PySide6.QtWidgets import QApplication
    from loomcast.stage.ipc import StageIPCServer
    from loomcast.stage.state import StageManager
    from loomcast.ui.window import LoomCastWindow
    from loomcast.workspace import Workspace
    app = QApplication([])
    with tempfile.TemporaryDirectory(dir=root, prefix="ws-") as tmp:
        ws = Workspace(tmp)
        manager = StageManager()
        server = StageIPCServer(ws, manager).start()
        window = LoomCastWindow(ws, manager, ipc_server=server)
        try:
            window.show()
            for _ in range(4):
                app.processEvents()
            gc.collect()
            samples = {"idle": memory()}
            start = time.perf_counter()
            window.toggle_calibration()
            panel = window.calibration_panel
            for i in range(count):
                if i:
                    panel.add_view_from_current_stage()
                dims = panel.load_reference_image(root / f"{i}.{suffix}")
                assert dims == (4096, 4096)
                app.processEvents()
                if i in (0, count//2-1, count-1):
                    samples[f"view_{i+1}"] = memory()
            for i in (0, count-1):
                panel.select_view(i)
                app.processEvents()
                assert list(manager.snapshot(ws)["size"]) == [4096, 4096]
                assert window.canvas._ref_image is not None
            samples["end"] = memory()
            duration = time.perf_counter() - start
            window.toggle_calibration()
            app.processEvents()
            gc.collect()
            samples["panel_closed"] = memory()
            return {"seconds": duration, "mib": samples}
        finally:
            window.close()
            server.stop()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("reference", type=Path)
    cli.add_argument("current", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--count", type=int, default=16)
    cli.add_argument("--formats", nargs="+", choices=("jpg", "png", "bmp", "webp"),
                     default=["jpg", "png", "bmp", "webp"])
    cli.add_argument("--child", type=str, help=argparse.SUPPRESS)
    args = cli.parse_args()
    if args.child:
        print(json.dumps(run(args.out, args.child, args.count)))
        return
    from PIL import Image
    args.out.parent.mkdir(parents=True, exist_ok=True)
    results = {"image_pixels": [4096, 4096], "count": args.count, "cases": {}}
    for suffix in args.formats:
        with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-references-") as tmp:
            for i in range(args.count):
                mode = "RGBA" if suffix == "png" else "RGB"
                with Image.new(mode, (4096, 4096), (50+i*9, 90, 125)) as image:
                    image.paste((100, 70, 130), (109, 320, 2700, 3330))
                    image.save(Path(tmp) / f"{i}.{suffix}", quality=90, compress_level=1)
            case = results["cases"][suffix] = {}
            for key in ("reference", "current"):
                source = getattr(args, key).resolve(strict=True)
                env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(source)}
                cmd = [sys.executable, "-X", "utf8", __file__, str(args.reference), str(args.current),
                       "--out", tmp, "--count", str(args.count), "--child", suffix]
                result = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, check=True)
                case[key] = json.loads(result.stdout)
                print(suffix, key, case[key]["mib"]["end"]["peak"], round(case[key]["seconds"], 3), flush=True)
                args.out.write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
