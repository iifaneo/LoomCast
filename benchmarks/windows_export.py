"""Read RSS of the whole desktop job while producing the same high-resolution files."""
import argparse
import ctypes as ct
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

from loomcast.stage.ipc import StageIPCClient
from loomcast.workspace import Workspace
from portable_export import compare_exports
from portable_ipc import find_window, post, wait_for
from windows_session import Session, editor_window


def exercise(exe, root, native, size, scale, formats, transparent):
    root.mkdir()
    ws = Workspace(root)
    settings = {"geometry": [-20000, -20000, 620, 760], "hud_visible": False,
                "background_mode": "gray", "always_on_top": False}
    (root / ".ui_settings.json").write_text(json.dumps(settings), encoding="utf-8")
    args = [str(exe), "--workspace", str(root)]
    if native:
        args.append("--offscreen-stage")
    session = Session()
    proc = subprocess.Popen(args, env={**os.environ, "QT_QPA_PLATFORM": "windows"})
    session.start(proc)
    try:
        client = StageIPCClient(ws, timeout=45)
        wait_for(client.is_alive, 40)
        hwnd = wait_for(lambda: find_window(proc.pid) if native else editor_window(set(session.pids())), 30)
        state = client.stage_set(size=size)
        assert state["size"] == size
        time.sleep(.5)
        session.phase = "export"
        payload = dict(scale=scale, out_name="Print", transparent=transparent, formats=formats)
        start = time.perf_counter()
        result = client._request("POST", "/stage/export", payload, timeout=180)["result"]
        elapsed = (time.perf_counter()-start)*1000
        assert result["revision"] == state["revision"]
        wait_for(lambda: len(session.pids()) == 1 and not list(root.glob(".canvas-*.tmp")), 30)
        session.phase = "after"
        time.sleep(.35)
        assert client.stage_get() == state
        session.phase = "close"
        post(hwnd, 0x10)
        assert proc.wait(timeout=20) == 0
        wait_for(lambda: not session.pids())
        return dict(ms=round(elapsed, 3), phases=session.samples), result
    finally:
        session.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("current", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--size", type=int, nargs=2, default=[1200, 1500])
    parser.add_argument("--scale", type=int, default=4)
    parser.add_argument("--formats", nargs="+", default=["svg_layered", "svg_split", "psd", "png"])
    parser.add_argument("--paper", action="store_true")
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    out = dict(size=args.size, scale=args.scale, formats=args.formats, paper=args.paper,
               reference=[], current=[], verified=[])
    for i in range(args.repeats):
        files = {}
        with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-export-") as wd:
            for name in (("current", "reference") if i % 2 else ("reference", "current")):
                timings, files[name] = exercise(getattr(args, name).resolve(strict=True), Path(wd).resolve()/name,
                                                name == "current", args.size, args.scale,
                                                args.formats, not args.paper)
                out[name].append(timings)
                print(name, timings["ms"], timings["phases"]["export"], flush=True)
            # The comparison happens after both jobs have exited and never
            # affects their sampled working sets or measured latency.
            layers = compare_exports(files["reference"], files["current"])
            out["verified"].append(dict(layers=layers, projection_hash=files["reference"]["projection_hash"]))
        for label in ["ms", "rss", "private"]:
            out[label+"_median"] = {k: statistics.median(
                r["ms"] if label == "ms" else r["phases"]["export"][label] for r in out[k]
            ) for k in ("reference", "current")}
        args.out.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(out["ms_median"], out["rss_median"])


if __name__ == "__main__":
    main()
