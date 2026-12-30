"""Compare every camera step in a real Win32 drag on a separate desktop.

Every move is addressed to a test-owned window. Read back each revision
before sending the next event, so a coalesced burst cannot pass as a drag.
The timed interval includes dispatch and the local state query. This is not
a measurement of display v-sync or GPU presentation.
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
import win32con as con
import win32event
import win32gui
import win32process
import win32service

from controls import equal
from loomcast.stage.ipc import StageIPCClient
from loomcast.workspace import Workspace
from portable_ipc import wait_for
from windows import measure
from windows_session import Session, editor_window


def exercise(exe, ws, desktop, steps):
    info = win32process.STARTUPINFO()
    info.lpDesktop = desktop
    env = {**os.environ, "LOOMCAST_WORKSPACE": str(ws.root), "QT_QPA_PLATFORM": "windows"}
    process, thread, pid, _ = win32process.CreateProcess(
        str(exe), subprocess.list2cmdline([str(exe)]), None, None, False,
        con.CREATE_UNICODE_ENVIRONMENT, env, str(exe.parent), info)
    thread.Close()
    job = Session()
    client = StageIPCClient(ws, timeout=6)
    cameras = []
    report = {}
    try:
        job.start(SimpleNamespace(_handle=process))
        wait_for(client.is_alive, 40)
        hwnd = wait_for(lambda: editor_window(set(job.pids())), 20)
        dpi = ct.windll.user32.GetDpiForWindow(hwnd) / 96.
        time.sleep(.6)
        state = client.stage_get()

        def send(msg, flag, dx=0, dy=0):
            point = round((370+dy)*dpi) << 16 | round((312+dx)*dpi)
            result = ct.c_size_t()
            if not ct.windll.user32.SendMessageTimeoutW(hwnd, msg, flag, point, 2, 5000, ct.byref(result)):
                raise TimeoutError("Canvas blocked during drag")

        for name, down, up, flag in (
            ("orbit", con.WM_LBUTTONDOWN, con.WM_LBUTTONUP, con.MK_LBUTTON),
            ("pan", con.WM_MBUTTONDOWN, con.WM_MBUTTONUP, con.MK_MBUTTON),
        ):
            job.phase = name
            send(down, flag)
            measures, queries = [], []
            for i in range(steps):
                t = (i + 1) % 64
                dx = 2*(t if t <= 32 else 64-t)
                dy = 2*((i//5) % 9)
                before = state
                start = time.perf_counter()
                send(con.WM_MOUSEMOVE, flag, dx, dy)
                query = time.perf_counter()
                # Qt queues input for its next event loop pass. Wait for the
                # exact revision instead of reading the previous camera or
                # counting a second move with the first still in flight.
                state = client.stage_get()
                while state["revision"] == before["revision"] and time.perf_counter()-start < 3:
                    time.sleep(.001)
                    state = client.stage_get()
                finish = time.perf_counter()
                old, new = before["scene"]["camera"], state["scene"]["camera"]
                assert state["revision"] == before["revision"] + 1, (name, i, before["revision"], state["revision"], old, new)
                assert old != new
                if name == "orbit":
                    assert old["yaw"] != new["yaw"]
                else:
                    assert old["target"] != new["target"]
                cameras.append(new)
                measures.append(round((finish-start)*1000, 4))
                queries.append(round((finish-query)*1000, 4))
            send(up, 0, dx, dy)
            time.sleep(.35)
            equal(state, client.stage_get())
            report[name] = dict(median_ms=statistics.median(measures),
                                query_median_ms=statistics.median(queries),
                                p95_ms=sorted(measures)[int(.95*steps)], samples_ms=measures,
                                memory_mib=measure(pid))
        assert all(v["processes"] == 1 for v in job.samples.values())
        win32gui.PostMessage(hwnd.value, con.WM_CLOSE, 0, 0)
        assert win32event.WaitForSingleObject(process, 15000) == win32event.WAIT_OBJECT_0
        assert win32process.GetExitCodeProcess(process) == 0
        wait_for(lambda: not job.pids())
        return report, cameras
    finally:
        job.close()
        process.Close()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("reference", type=Path)
    cli.add_argument("current", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--repeats", type=int, default=3)
    cli.add_argument("--steps", type=int, default=64)
    args = cli.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    name = "LoomCastPointer_" + uuid.uuid4().hex
    original = win32service.GetThreadDesktop(win32api.GetCurrentThreadId())
    desktop = win32service.CreateDesktop(name, 0, con.GENERIC_ALL, None)
    rows = dict(reference=[], current=[], matched=0)
    try:
        desktop.SetThreadDesktop()
        ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
        for n in range(args.repeats):
            trace = {}
            for label in (("current", "reference") if n % 2 else ("reference", "current")):
                exe = getattr(args, label).resolve(strict=True)
                with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-pointer-") as tmp:
                    row, trace[label] = exercise(exe, Workspace(Path(tmp).resolve()), name, args.steps)
                    print(label, {k: v["median_ms"] for k, v in row.items()}, flush=True)
                    rows[label].append(row)
            equal(trace["reference"], trace["current"])
            rows["matched"] += len(trace["current"])
            args.out.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    finally:
        original.SetThreadDesktop()
        desktop.CloseDesktop()


if __name__ == "__main__":
    main()
