"""Drive the real Win32/Qt handoff, including revision conflicts and return to the canvas."""
import argparse
import ctypes as ct
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from loomcast.errors import CONFLICT_OR_EXISTS, LoomCastError
from loomcast.stage.ipc import StageIPCClient
from loomcast.workspace import Workspace


def wait_for(probe, seconds=15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if value := probe():
            return value
        time.sleep(.05)
    raise TimeoutError("Timed out waiting for the portable window")


def find_window(pid):
    user = ct.WinDLL("user32")
    ref = ct.c_void_p()
    user.FindWindowExW.restype = ct.c_void_p
    while True:
        handle = user.FindWindowExW(None, ref, "LoomCastStage", None)
        if not handle:
            return
        ref = ct.c_void_p(handle)
        owner = ct.c_ulong()
        user.GetWindowThreadProcessId(ref, ct.byref(owner))
        if owner.value == pid:
            return ref


def post(hwnd, msg, w=0, param=0):
    if not ct.windll.user32.PostMessageW(hwnd, msg, w, param):
        raise ct.WinError()


def run(exe, directory, log):
    ws = Workspace(directory)
    client = StageIPCClient(ws, timeout=15)
    path = ws.root / ".stage_ipc.json"
    p = subprocess.Popen([str(exe), "--workspace", str(ws.root), "--offscreen-stage"],
                         env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    hwnd = None
    try:
        wait_for(client.is_alive)
        initial = json.loads(path.read_bytes())
        hwnd = wait_for(lambda: find_window(p.pid))
        assert initial["pid"] == p.pid and initial["host"] == "127.0.0.1"
        base = client.stage_get()
        assert base["revision"] == 2
        print("started", p.pid, "native", base["scene"]["model"], flush=True)
        assert not StageIPCClient(ws, ipc_spec=f"127.0.0.1:{initial['port']}|invalid").is_alive()
        post(hwnd, 0x100, ord("2"))
        wait_for(lambda: client.stage_get()["revision"] == base["revision"] + 1)
        assert not client.stage_get()["layer_visibility"]["Structure"]
        post(hwnd, 0x100, ord("R"))
        wait_for(lambda: client.stage_get()["revision"] == base["revision"] + 2)
        assert client.stage_get()["layer_visibility"]["Structure"]
        post(hwnd, 0x201, 1, (280 << 16) + 200)
        post(hwnd, 0x200, 1, (300 << 16) + 260)
        post(hwnd, 0x202, 0, (300 << 16) + 260)
        rev = base["revision"] + 3
        wait_for(lambda: client.stage_get()["revision"] == rev)
        prior = client.stage_get()
        assert prior["scene"]["camera"]["yaw"] != base["scene"]["camera"]["yaw"]
        start = time.monotonic()
        adjusted = client.stage_adjust({"yaw": 15.0, "left_eye_open": .47, "jaw_angle": 5.0},
                                       expected_revision=rev)
        log["cold_adjust_ms"] = (time.monotonic() - start)*1000
        print("adjust", log, adjusted["revision"], flush=True)
        assert adjusted["revision"] == rev + 1 and adjusted["scene"]["expression"]["LeftEyeOpenness"] == .47
        assert adjusted["scene"]["pose"]["Jaw"]["rotation"][0] == 5.0
        try:
            client.stage_adjust({"pitch": -5}, expected_revision=rev)
        except LoomCastError as exc:
            assert exc.code == CONFLICT_OR_EXISTS
        else:
            raise AssertionError("stale revision accepted")
        assert client.stage_get(include_landmarks=True)["landmark_count"] > 0
        with ThreadPoolExecutor(max_workers=6) as pool:
            states = list(pool.map(lambda _: StageIPCClient(ws).stage_get(), range(12)))
        assert all(item == adjusted for item in states)
        saved = client.preset_save(name="Round trip", scope="camera_only")
        print("saved preset", saved["name"], flush=True)
        client.stage_adjust({"roll": 13})
        restored = client.preset_apply("Round trip")
        assert restored["scene"]["camera"]["roll"] == adjusted["scene"]["camera"]["roll"]
        result = client.stage_export(out_name="All formats")
        assert result["revision"] == restored["revision"]
        for name in ("guides.psd", "guides.svg", "guides.png"):
            assert (ws.projections_dir / "All formats" / name).stat().st_size > 100
        log["editor_revision"] = restored["revision"]
        print("waiting for return", flush=True)
        wait_for(lambda: ct.windll.user32.IsWindowVisible(hwnd) and not list(ws.root.glob(".canvas-*.tmp")))
        assert initial == json.loads(path.read_bytes())
        after = client.stage_get()
        assert after == restored, (after, restored)
        post(hwnd, 0x100, ord("R"))
        wait_for(lambda: client.stage_get()["revision"] == restored["revision"]+1)
        assert client.stage_get()["scene"] == restored["scene"]
        assert client.stage_get(include_landmarks=True)["landmark_count"] > 0
        wait_for(lambda: ct.windll.user32.IsWindowVisible(hwnd) and not list(ws.root.glob(".canvas-*.tmp")))
        assert client.stage_get()["scene"] == restored["scene"]
        log["passed"] = True
    finally:
        if p.poll() is None:
            if hwnd and ct.windll.user32.IsWindowVisible(hwnd):
                post(hwnd, 0x10)
            try:
                p.wait(1)
            except subprocess.TimeoutExpired:
                # The editor is offscreen. Close only this isolated test's process tree.
                subprocess.run(["taskkill", "/T", "/PID", str(p.pid), "/F"], check=False)
                p.wait(timeout=5)
        print("stopped", p.returncode, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    log = {}
    with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-ipc-") as tmp:
        run(args.exe.resolve(), tmp, log)
    args.out.write_text(json.dumps(log, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
