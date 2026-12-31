"""Round-trip a synthetic workspace between installed 0.3 and 0.4 binaries.

Run with the older package on PYTHONPATH. All windows use a separate desktop.
No real user data is opened, and no existing settings file is used.
"""
import argparse
from contextlib import contextmanager
import ctypes as ct
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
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

from loomcast.services import dna_copy, preset_get
from loomcast.stage.ipc import StageIPCClient
from loomcast.workspace import Workspace
from portable_export import equal
from portable_ipc import wait_for
from windows import measure
from windows_session import Session, editor_window


@contextmanager
def launch(exe, ws, desktop, *, connected=True, custom=False, expect=None):
    info = win32process.STARTUPINFO()
    info.lpDesktop = desktop
    env = {**os.environ, "QT_QPA_PLATFORM": "windows", "LOOMCAST_WORKSPACE": str(ws.root)}
    env.pop("LOOMCAST_STAGE_IPC", None)
    env.pop("LOOMCAST_DESKTOP_EXE", None)
    args = [str(exe)]
    if custom:
        args.extend(["--dna", "Cross-version character"])
    if connected:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        args.extend(["--port", str(port)])
    else:
        args.append("--no-ipc")
    marker = ws.root / ".stage_ipc.json"
    assert not marker.exists()
    job = Session()
    process, thread, pid, _ = win32process.CreateProcess(
        str(exe), subprocess.list2cmdline(args), None, None, False,
        con.CREATE_UNICODE_ENVIRONMENT, env, str(exe.parent), info)
    thread.Close()
    try:
        job.start(SimpleNamespace(_handle=process))
        hwnd = wait_for(lambda: editor_window(set(job.pids())), 35)
        if connected:
            wait_for(marker.exists)
            endpoint = json.loads(marker.read_bytes())
            assert endpoint["host"] == "127.0.0.1" and endpoint["port"] == port and endpoint["pid"] == pid
            client = StageIPCClient(ws, timeout=10)
            wait_for(client.is_alive)
            yield client
        else:
            time.sleep(.5)
            assert not marker.exists() and job.pids() == [pid]
            win32gui.PostMessage(hwnd.value, con.WM_KEYDOWN, ord("1"), 0)
            time.sleep(.3)
            assert not marker.exists() and win32gui.IsWindowVisible(hwnd.value)
            yield measure(pid)
        def windows():
            current = editor_window(set(job.pids()))
            return dict(process_count=len(job.pids()), original_visible=bool(win32gui.IsWindowVisible(hwnd.value)),
                        original_enabled=bool(win32gui.IsWindowEnabled(hwnd.value)),
                        original_class=win32gui.GetClassName(hwnd.value) if win32gui.IsWindow(hwnd.value) else None,
                        active_class=win32gui.GetClassName(current.value) if current else None)
        before = windows()
        if expect == "resident":
            assert before["process_count"] == 1 and all(x["processes"] == 1 for x in job.samples.values())
        elif expect == "helper":
            assert before["original_visible"] and before["original_enabled"]
            assert before["original_class"] == "LoomCastStage"
            assert max(x["processes"] for x in job.samples.values()) == 2
        win32gui.PostMessage(hwnd.value, con.WM_CLOSE, 0, 0)
        if win32event.WaitForSingleObject(process, 15000) != win32event.WAIT_OBJECT_0:
            raise AssertionError(("close timed out", before, windows()))
        assert win32process.GetExitCodeProcess(process) == 0
        wait_for(lambda: not job.pids())
        assert not marker.exists()
    finally:
        job.close()
        process.Close()


def originals(ws):
    return {p.relative_to(ws.root): sha256(p.read_bytes()).hexdigest()
            for folder in (ws.dna_dir, ws.presets_dir) for p in folder.rglob("*") if p.is_file()}


def exercise(args, ws, desktop):
    ws.root.mkdir(exist_ok=True)
    dna_copy(ws, "base_female", "Cross-version character")
    settings = {"geometry": [40, 50, 720, 600], "always_on_top": False,
                "background_mode": "checker", "window_opacity": .76, "drag_format": "psd",
                "hud_visible": True}
    config = ws.root / ".ui_settings.json"
    config.write_text(json.dumps(settings), encoding="utf-8")
    with launch(args.reference, ws, desktop, custom=True) as old:
        first = old.stage_adjust({"yaw": 13., "pitch": -2., "left_eye_open": .6, "jaw_angle": 4.2})
        assert first["dna"] == "Cross-version character"
        old.preset_save(name="Original 01", description="Legacy favorite", pinned=True, scope="full")
    original = originals(ws)
    assert len(original) >= 3
    with launch(args.current, ws, desktop, expect="resident") as new:
        restored = new.preset_apply("Original 01")
        assert restored["dna"] == first["dna"]
        equal(first["scene"], restored["scene"])
        assert preset_get(ws, "Original 01")["description"] == "Legacy favorite"
        second = new.stage_adjust({"yaw": -6., "roll": 4., "right_eye_open": .4})
        new.preset_save(name="New 02", description="New favorite", pinned=True, scope="full")
    assert originals(ws).items() >= original.items()
    both = originals(ws)
    assert len(both) > len(original)
    with launch(args.reference, ws, desktop) as old:
        restored = old.preset_apply("New 02")
        assert restored["dna"] == second["dna"]
        equal(second["scene"], restored["scene"])
        assert preset_get(ws, "New 02")["description"] == "New favorite"
    with launch(args.current, ws, desktop, connected=False, custom=True) as usage:
        pass
    with launch(args.current, ws, desktop, expect="resident") as new:
        for name, expected in [("Original 01", first), ("New 02", second)]:
            equal(expected["scene"], new.preset_apply(name)["scene"])
    assert originals(ws) == both
    # Supplying a distinct, caller-owned preset payload requires the full
    # validator. Close immediately on acknowledgement, before the helper
    # normally finishes handing the session back to the resident window.
    with launch(args.current, ws, desktop, expect="helper") as new:
        data = {"camera": first["scene"]["camera"], "lock_subject_size": first["lock_subject_size"]}
        new.preset_save(name="Caller 03", scope="camera_only", data=data)
    equal(data, preset_get(ws, "Caller 03")["data"])
    assert originals(ws).items() >= both.items()
    assert not list(ws.root.rglob("*.tmp"))
    final = json.loads(config.read_bytes())
    for key in settings:
        equal(settings[key], final[key], key)
    return {"launches": 6, "fixed_port": 5, "offline_mib": usage, "saved_presets": 3,
            "unchanged_files": len(both), "settings": list(settings),
            "resident_custom_preset": True, "close_after_helper_reply": True}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("reference", type=Path)
    cli.add_argument("current", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    args.reference = args.reference.resolve(strict=True)
    args.current = args.current.resolve(strict=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    name = "LoomCastUpgrade_" + uuid.uuid4().hex
    original = win32service.GetThreadDesktop(win32api.GetCurrentThreadId())
    desktop = win32service.CreateDesktop(name, 0, con.GENERIC_ALL, None)
    try:
        desktop.SetThreadDesktop()
        ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
        with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="Character upgrade-") as tmp:
            report = exercise(args, Workspace(Path(tmp).resolve()), name)
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(report)
    finally:
        original.SetThreadDesktop()
        desktop.CloseDesktop()


if __name__ == "__main__":
    main()
