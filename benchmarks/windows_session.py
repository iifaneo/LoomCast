"""Sample the sum of the working sets of every process in an isolated desktop session.

Only processes in the test's private Windows Job Object are observed or closed.
Shared DLL pages may be counted twice. Phase values are *sampled* working sets,
not sums of asynchronous process high-water marks. Timings include IPC calls.
"""
import argparse
import ctypes as ct
from ctypes import wintypes as wt
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import threading
import time

from loomcast.stage.ipc import StageIPCClient
from loomcast.workspace import Workspace
from portable_ipc import find_window, post, wait_for
from windows import measure


class Processes(ct.Structure):
    _fields_ = [("assigned", wt.DWORD), ("count", wt.DWORD), ("pids", ct.c_size_t * 64)]


class Session:
    def __init__(self):
        self.kernel = kernel = ct.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.restype = wt.HANDLE
        self.job = wt.HANDLE(kernel.CreateJobObjectW(None, None))
        if not self.job:
            raise ct.WinError(ct.get_last_error())
        self.running = False
        self.phase = "startup"
        self.samples = {}
        self.error = None

    def pids(self):
        group = Processes()
        if not self.kernel.QueryInformationJobObject(self.job, 3, ct.byref(group), ct.sizeof(group), None):
            raise ct.WinError(ct.get_last_error())
        return list(group.pids[:group.count])

    def start(self, process):
        if not self.kernel.AssignProcessToJobObject(self.job, wt.HANDLE(int(process._handle))):
            raise ct.WinError(ct.get_last_error())
        self.running = True
        self.worker = threading.Thread(target=self.observe, daemon=True)
        self.worker.start()

    def observe(self):
        try:
            while self.running:
                label = self.phase
                current = []
                for pid in self.pids():
                    try:
                        current.append(measure(pid))
                    except OSError:
                        if pid in self.pids():
                            raise
                if current:
                    data = self.samples.setdefault(label, {"count": 0, "processes": 0, "rss": 0, "private": 0})
                    data["count"] += 1
                    data["processes"] = max(data["processes"], len(current))
                    for key in ("rss", "private"):
                        value = round(sum(item[key] for item in current), 3)
                        data[key] = max(data[key], value)
                        data["last_" + key] = value
                time.sleep(.012)
        except Exception as exc:
            self.error = exc

    def close(self):
        if self.running:
            self.running = False
            self.worker.join()
        if self.pids():
            self.kernel.TerminateJobObject(self.job, 1)
        self.kernel.CloseHandle(self.job)
        if self.error:
            raise self.error


def editor_window(pids):
    user = ct.WinDLL("user32")
    user.FindWindowExW.restype = wt.HWND
    hwnd = wt.HWND()
    while True:
        hwnd = wt.HWND(user.FindWindowExW(None, hwnd, None, "LoomCast"))
        if not hwnd:
            return None
        pid = wt.DWORD()
        user.GetWindowThreadProcessId(hwnd, ct.byref(pid))
        if pid.value in pids and user.IsWindowVisible(hwnd):
            return hwnd


def frame(hwnd, count=False):
    """Last presented revision or the number of frames, without triggering a paint."""
    result = ct.c_size_t()
    if not ct.windll.user32.SendMessageTimeoutW(hwnd, 0x8000 + 27, int(count), 0, 2, 3000, ct.byref(result)):
        raise TimeoutError("Resident canvas stopped responding")
    return result.value


def gallery_count(hwnd, filtered=False):
    """Number of fully loaded cards. -1 while the background scan is pending."""
    result = ct.c_ssize_t()
    if not ct.windll.user32.SendMessageTimeoutW(hwnd, 0x8000 + 27, 3 if filtered else 2, 0, 2, 3000,
                                               ct.byref(result)):
        raise TimeoutError("Preset scan blocked the canvas")
    return result.value


def finish_frame(hwnd, revision):
    start = time.perf_counter()
    while frame(hwnd) != revision:
        if time.perf_counter() - start > 3:
            raise AssertionError(f"Last frame did not reach revision {revision}")
        time.sleep(.001)
    return round(1000 * (time.perf_counter() - start), 3)


def test(exe, directory, native, mode, size=(620, 760), background='gray'):
    ws = Workspace(directory)
    hud = mode == "hud"
    (ws.root / ".ui_settings.json").write_text(json.dumps({
        "geometry": [-20000, -20000, *size], "always_on_top": False,
        "background_mode": background, "hud_visible": hud,
    }), encoding="utf-8")
    session = Session()
    args = [str(exe), "--workspace", str(ws.root)]
    if native:
        args.append("--offscreen-stage")
    process = subprocess.Popen(args, env={**os.environ, "QT_QPA_PLATFORM": "windows"})
    client = StageIPCClient(ws, timeout=30)
    timings = {}
    try:
        session.start(process)
        wait_for(client.is_alive, 30)
        root = wait_for(lambda: find_window(process.pid)) if native else None
        if not native:
            editor = wait_for(lambda: editor_window(set(session.pids())), 30)
        time.sleep(.55)
        if hud:
            session.phase = "hud"
            time.sleep(1)
            if native:
                assert len(session.pids()) == 1
                dpi = ct.windll.user32.GetDpiForWindow(root)/96
                # Click the size lock. This also verifies the panel really opened.
                point = (round(458*dpi) << 16) + round(440*dpi)
                post(root, 0x201, 1, point)
                post(root, 0x202, 0, point)
                wait_for(lambda: not client.stage_get()["lock_subject_size"], 3)
        else:
            session.phase = "orbit"
            latency = []
            if native:
                before = frame(root, True)
            burst = time.perf_counter()
            for i in range(48):
                start = time.perf_counter()
                state = client.stage_adjust({"yaw": .65, "pitch": -.15})
                latency.append(1000 * (time.perf_counter() - start))
            timings["orbit_48_ms"] = round(1000 * (time.perf_counter() - burst), 3)
            assert state["revision"] == 50
            if native:
                timings["last_frame_wait_ms"] = finish_frame(root, 50)
                timings["orbit_frames"] = frame(root, True) - before
                assert timings["orbit_frames"] >= 1
            timings["orbit_median_ms"] = round(statistics.median(latency), 3)
            time.sleep(.45)
            session.phase = "expression"
            start = time.perf_counter()
            state = client.stage_adjust({"left_eye_open": .4, "jaw_angle": 4.75})
            timings["cold_expression_ms"] = round(1000 * (time.perf_counter()-start), 3)
            if native:
                timings["expression_frame_wait_ms"] = finish_frame(root, state["revision"])
            assert state["scene"]["expression"]["LeftEyeOpenness"] == .4
            time.sleep(.4)
            session.phase = "export"
            start = time.perf_counter()
            result = client.stage_export(out_name="Session test")
            timings["export_ms"] = round(1000 * (time.perf_counter()-start), 3)
            assert result["revision"] == state["revision"]
            assert (ws.projections_dir / "Session test/guides.psd").is_file()
            if native:
                wait_for(lambda: len(session.pids()) == 1 and ct.windll.user32.IsWindowVisible(root), 30)
            else:
                time.sleep(3.1)
            assert client.stage_get() == state
            session.phase = "after"
            time.sleep(.8)
        session.phase = "close"
        post(root if native else editor, 0x10)
        assert process.wait(timeout=15) == 0
        wait_for(lambda: not session.pids())
        assert not list(ws.root.glob(".canvas-*.tmp"))
        assert not (ws.root / ".stage_ipc.json").exists()
    finally:
        session.close()
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)
    return {"phases_mib": session.samples, "timings": timings}


def main():
    ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("reference", type=Path)
    cli.add_argument("current", type=Path)
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--repeats", type=int, default=3)
    cli.add_argument("--size", type=int, nargs=2, metavar=("WIDTH", "HEIGHT"), default=[620, 760])
    cli.add_argument("--background", choices=("gray", "transparent", "checker"), default="gray")
    cli.add_argument("--mode", choices=("hud", "session", "all"), default="all")
    args = cli.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    data = {}
    for mode in (("session", "hud") if args.mode == "all" else [args.mode]):
        for _ in range(args.repeats):
            for key in ("reference", "current"):
                exe = getattr(args, key).resolve(strict=True)
                with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-session-") as tmp:
                    report = test(exe, tmp, key == "current", mode, args.size, args.background)
                    report.update(size=args.size, background=args.background)
                data.setdefault(mode, {}).setdefault(key, []).append(report)
                print(mode, key, {k: v["rss"] for k, v in report["phases_mib"].items()}, report["timings"], flush=True)
                args.out.write_text(json.dumps(data, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
