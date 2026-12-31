"""Compare the real desktop process trees with identical saved presets and thumbnails."""
import argparse
import ctypes as ct
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

from loomcast.services.presets_service import preset_save
from loomcast.stage.ipc import StageIPCClient
from loomcast.stage.state import StageManager
from loomcast.workspace import Workspace
from portable_ipc import find_window, post, wait_for
from windows_session import Session, editor_window, gallery_count


def exercise(exe, ws, native, count):
    (ws.root / ".ui_settings.json").write_text(json.dumps({
        "geometry": [-20000, -20000, 620, 760], "hud_visible": True,
        "background_mode": "gray", "always_on_top": False,
    }), encoding="utf-8")
    args = [str(exe), "--workspace", str(ws.root)]
    if native:
        args.extend(["--offscreen-stage", "--inspect-presets"])
    session = Session()
    start = time.perf_counter()
    proc = subprocess.Popen(args, env={**os.environ, "QT_QPA_PLATFORM": "windows"})
    session.start(proc)
    try:
        client = StageIPCClient(ws, timeout=30)
        wait_for(client.is_alive, 60)
        hwnd = wait_for(lambda: find_window(proc.pid) if native else editor_window(set(session.pids())), 60)
        assert client.stage_get()["scene"]["model"] == "portrait"
        if native:
            wait_for(lambda: gallery_count(hwnd) == count, 60)
        ready = 1000 * (time.perf_counter() - start)
        session.phase = "cards"
        time.sleep(1)
        assert client.stage_get()["revision"] == 2
        post(hwnd, 0x10)
        assert proc.wait(timeout=30) == 0
        wait_for(lambda: not session.pids(), 10)
        return dict(ready_ms=round(ready, 3), phases=session.samples)
    finally:
        session.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("reference", type=Path)
    cli.add_argument("current", type=Path)
    cli.add_argument("--repeats", type=int, default=3)
    cli.add_argument("--count", type=int, default=500)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    out = dict(count=args.count, reference=[], current=[])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-gallery-") as tmp:
        ws = Workspace(Path(tmp).resolve())
        stage = StageManager()
        thumb = stage.render_thumbnail_bytes(ws)
        for i in range(args.count):
            scope = ("full", "camera_only", "camera_and_pose")[i % 3]
            preset_save(ws, f"Thumbnail {i:04d}", scope, stage.extract_preset_data(scope),
                        pinned=i % 10 == 0, thumbnail_bytes=thumb)
        for repeat in range(args.repeats):
            order = ("current", "reference") if repeat % 2 else ("reference", "current")
            for name in order:
                result = exercise(getattr(args, name).resolve(strict=True), ws, name == "current", args.count)
                print(name, result, flush=True)
                out[name].append(result)
        out["rss_median_mib"] = {k: statistics.median(r["phases"]["cards"]["rss"] for r in out[k])
                                 for k in ("reference", "current")}
        args.out.write_text(json.dumps(out, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
