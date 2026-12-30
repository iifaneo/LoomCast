"""Observe actual packaged processes from outside their address space, without trimming RAM."""
import argparse
import ctypes as ct
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

from portable_ipc import find_window, post, wait_for


class Counters(ct.Structure):
    _fields_ = [("cb", ct.c_ulong), ("faults", ct.c_ulong)] + [
        (name, ct.c_size_t) for name in (
            "peak", "rss", "pp", "p", "np", "n", "pagefile", "peak_commit", "private"
        )
    ]


def measure(pid):
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ct.c_void_p
    handle = ct.c_void_p(kernel.OpenProcess(0x1000 | 0x10, False, pid))
    if not handle:
        raise ct.WinError(ct.get_last_error())
    try:
        info = Counters()
        info.cb = ct.sizeof(info)
        if not kernel.K32GetProcessMemoryInfo(handle, ct.byref(info), info.cb):
            raise ct.WinError(ct.get_last_error())
        return {k: round(getattr(info, k)/1048576, 3) for k in ("peak", "peak_commit", "rss", "private")}
    finally:
        kernel.CloseHandle(handle)


def launch(exe, tmp, *args, qt_platform):
    (tmp / ".ui_settings.json").write_text(json.dumps({
        "geometry": [-20000, -20000, 620, 760], "background_mode": "gray",
    }), encoding="utf-8")
    return subprocess.Popen([str(exe), "--workspace", str(tmp), *args],
                            env={**os.environ, "QT_QPA_PLATFORM": qt_platform})


def first_frame(exe, tmp, native, qt_platform):
    t0 = time.perf_counter()
    process = launch(exe, tmp, "--offscreen-stage" if native else "--smoke-test-exit", qt_platform=qt_platform)
    peak = {}
    ready_ms = None
    try:
        if native:
            hwnd = wait_for(lambda: find_window(process.pid))
        while process.poll() is None:
            elapsed = time.perf_counter()-t0
            if elapsed > 45:
                raise TimeoutError("Timed out in startup test")
            try:
                sample = measure(process.pid)
            except OSError:
                if process.poll() is None:
                    raise
                break
            for key, value in sample.items():
                peak[key] = max(value, peak.get(key, 0))
            if ready_ms is None and (tmp / ".stage_ipc.json").is_file():
                ready_ms = elapsed*1000
            if native and ready_ms is not None and elapsed*1000 > ready_ms + 250:
                post(hwnd, 0x10)
                break
            time.sleep(.005)
        assert not process.wait(10) and ready_ms is not None
        assert not (tmp / ".stage_ipc.json").exists()
        return {"ipc_available_ms": round(ready_ms, 2), **peak}
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("current", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--qt-platform", choices=["windows", "offscreen"], default="windows",
                        help="Use the desktop platform for both releases, or compare against headless Qt.")
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    results = {"reference": [], "current": []}
    for _ in range(args.repeats):
        for key in results:
            exe = getattr(args, key).resolve(strict=True)
            with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
                sample = first_frame(exe, Path(tmp), key == "current", args.qt_platform)
            results[key].append(sample)
            print(key, sample, flush=True)
    medians = {key: {field: statistics.median(row[field] for row in data)
                     for field in data[0]} for key, data in results.items()}
    ratio = medians["current"]["peak"] / medians["reference"]["peak"]
    report = {"qt_platform": args.qt_platform, "mib": results, "medians": medians, "peak_ratio": ratio}
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("peak ratio", ratio)
    return ratio > .1


if __name__ == "__main__":
    raise SystemExit(main())
