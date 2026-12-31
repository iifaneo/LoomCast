"""Measure both packages with no diagnostic switches and untouched UI defaults.

Use an isolated, never activated test desktop, so normal-positioned windows
cannot steal focus. No global input is sent. The environment redirects each
launch to its own empty workspace and enables the Windows Qt platform.
With --large, pre-load a larger transparent window with the panel on, change
the expression, then export a four-format high-resolution bundle with paper.
"""
import argparse
import ctypes as ct
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time
from types import SimpleNamespace
import uuid

import win32api
import win32con
import win32event
import win32gui
import win32process
import win32service

from loomcast.stage.ipc import StageIPCClient
from loomcast.workspace import Workspace
from portable_ipc import wait_for
from windows import measure
from windows_session import Session, editor_window


def sample(exe, ws, desktop, large=False):
    if large:
        (ws.root / ".ui_settings.json").write_text(json.dumps({
            "geometry": [0, 0, 1280, 960], "hud_visible": True,
            "background_mode": "transparent", "always_on_top": False,
        }), encoding="utf-8")
    client = StageIPCClient(ws, timeout=20)
    job = Session()
    info = win32process.STARTUPINFO()
    info.lpDesktop = desktop
    env = {**os.environ, "LOOMCAST_WORKSPACE": str(ws.root), "QT_QPA_PLATFORM": "windows"}
    started = time.perf_counter()
    process, thread, pid, _ = win32process.CreateProcess(
        str(exe), subprocess.list2cmdline([str(exe)]), None, None, False,
        win32con.CREATE_UNICODE_ENVIRONMENT, env, str(exe.parent), info)
    thread.Close()
    try:
        job.start(SimpleNamespace(_handle=process))
        wait_for(client.is_alive, 40)
        hwnd = wait_for(lambda: editor_window(set(job.pids())), 20)
        ready = (time.perf_counter() - started) * 1000
        time.sleep(.75)
        x, y, r, b = win32gui.GetWindowRect(hwnd.value)
        assert r > x and b > y and win32gui.IsWindowVisible(hwnd.value)
        dpi = ct.windll.user32.GetDpiForWindow(hwnd)
        assert client.stage_get()["revision"] == 2
        idle = measure(pid)
        job.phase = "orbit"
        start = time.perf_counter()
        for i in range(48):
            result = client.stage_adjust({"yaw": .65, "pitch": -.15})
            assert result["revision"] == i+3
        elapsed = (time.perf_counter() - start) * 1000
        time.sleep(.65)
        assert client.stage_get() == result
        if large:
            job.phase = "expression"
            assert result["background_mode"] == "transparent"
            result = client.stage_set(size=[1200, 1500], occlusion_mode="dim_occluded")
            assert result["size"] == [1200, 1500]
            result = client.stage_adjust({"left_eye_open": .4, "jaw_angle": 4.75})
            assert result["scene"]["expression"]["LeftEyeOpenness"] == .4
            time.sleep(.65)
            assert client.stage_get() == result
        job.phase = "export"
        start = time.perf_counter()
        if large:
            exported = client._request("POST", "/stage/export", {
                "out_name": "Default launch", "formats": ["svg_layered", "svg_split", "psd", "png"],
                "scale": 4, "transparent": False,
            }, timeout=180)["result"]
        else:
            exported = client.stage_export(out_name="Default launch")
        export = (time.perf_counter() - start) * 1000
        assert exported["revision"] == result["revision"]
        assert (ws.projections_dir / "Default launch/guides.psd").is_file()
        job.phase = "after"
        time.sleep(.65)
        assert client.stage_get() == result
        end = measure(pid)
        job.phase = "close"
        win32gui.PostMessage(hwnd.value, win32con.WM_CLOSE, 0, 0)
        assert win32event.WaitForSingleObject(process, 15000) == win32event.WAIT_OBJECT_0
        assert win32process.GetExitCodeProcess(process) == 0
        wait_for(lambda: not job.pids())
        assert not (ws.root / ".stage_ipc.json").exists()
        assert all(phase["processes"] == 1 for phase in job.samples.values())
        return dict(client_px=[r-x, b-y], dpi=dpi, ready_ms=round(ready, 3),
                    orbit_48_ms=round(elapsed, 3), export_ms=round(export, 3),
                    idle_mib=idle, final_mib=end, phases_mib=job.samples), exported
    finally:
        job.close()
        process.Close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("current", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--large", action="store_true", help="transparent HUD, 4x export with paper")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    from portable_export import compare_exports
    args.out.parent.mkdir(parents=True, exist_ok=True)
    name = "LoomCastTest_" + uuid.uuid4().hex
    original = win32service.GetThreadDesktop(win32api.GetCurrentThreadId())
    desktop = win32service.CreateDesktop(name, 0, win32con.GENERIC_ALL, None)
    data = {"reference": [], "current": []}
    verified = []
    try:
        desktop.SetThreadDesktop()
        ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
        for i in range(args.repeats):
            with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-launch-") as tmp:
                files = {}
                for label in (("current", "reference") if i % 2 else ("reference", "current")):
                    exe = getattr(args, label).resolve(strict=True)
                    directory = Path(tmp).resolve() / label
                    directory.mkdir()
                    row, files[label] = sample(exe, Workspace(directory), name, args.large)
                    print(label, row["client_px"], row["idle_mib"], row["final_mib"], flush=True)
                    data[label].append(row)
                # Verification is outside each program's measured lifetime.
                layers = compare_exports(files["reference"], files["current"])
                assert layers == (5 if args.large else 4), layers
                verified.append({"layers": layers, "projection_hash": files["reference"]["projection_hash"]})
            assert data["reference"][-1]["client_px"] == data["current"][-1]["client_px"]
            assert data["reference"][-1]["dpi"] == data["current"][-1]["dpi"]
            args.out.write_text(json.dumps(dict(data, verified=verified), indent=2), encoding="utf-8")
    finally:
        original.SetThreadDesktop()
        desktop.CloseDesktop()
    for metric in ("idle_mib", "final_mib"):
        for key in ("peak", "rss"):
            a, b = (statistics.median(row[metric][key] for row in runs) for runs in data.values())
            print(metric, key, a, b, round(b/a, 4))
            assert b <= a*.1


if __name__ == "__main__":
    main()
