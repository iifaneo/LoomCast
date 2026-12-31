"""Repeat edits, view changes and exports and check the private desktop job for resource growth."""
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
from portable_ipc import find_window, post, wait_for
from windows import measure
from windows_session import Session, finish_frame, frame


def resources(proc):
    h = ct.c_void_p(int(proc._handle))
    handles = ct.c_ulong()
    if not ct.windll.kernel32.GetProcessHandleCount(h, ct.byref(handles)):
        raise ct.WinError()
    return dict(**measure(proc.pid), handles=handles.value,
                gdi=ct.windll.user32.GetGuiResources(h, 0), user=ct.windll.user32.GetGuiResources(h, 1))


def run(exe, path, batches, edits, exports):
    job = Session()
    ws = Workspace(path)
    (path / ".ui_settings.json").write_text(json.dumps(dict(
        geometry=[-20000, -20000, 620, 760], always_on_top=False, background_mode="transparent"
    )), encoding="utf-8")
    client = StageIPCClient(ws, timeout=30)
    proc = subprocess.Popen([str(exe), "--workspace", str(path), "--offscreen-stage"],
                            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    try:
        job.start(proc)
        hwnd = wait_for(lambda: find_window(proc.pid), 30)
        wait_for(client.is_alive, 30)
        first = client.stage_get()
        revision = first["revision"]
        start_frame = frame(hwnd, True)
        samples = []
        for i in range(batches):
            job.phase = "warmup" if i < 3 else "editing"
            for j in range(edits):
                delta = {"yaw": .7 if j % 2 else -.7, "pitch": .2 if j % 2 else -.2}
                if not j % 25:
                    delta.update(left_eye_open=(j % 9 + 1) / 10, jaw_angle=1 if (j//25) % 2 == 0 else -1)
                changed = client.stage_adjust(delta, expected_revision=revision)
                revision += 1
                assert changed["revision"] == revision
                if j % 12 == 0:
                    finish_frame(hwnd, revision)
            for mode in ("dim_occluded", "visible_only", "full"):
                data = client.stage_set(occlusion_mode=mode, expected_revision=revision)
                revision += 1
                assert data["revision"] == revision
                finish_frame(hwnd, revision)
            # Opening and closing the HUD exercises the text masks and GDI allocations.
            for _ in range(2):
                count = frame(hwnd, True)
                post(hwnd, 0x100, 9)
                wait_for(lambda: frame(hwnd, True) > count)
            job.phase = "exports"
            for k in range(exports):
                name = f"Batch {i}-{k}"
                record = client.stage_export(out_name=name, transparent=(k % 2 == 0))
                assert record["revision"] == revision
                directory = ws.projections_dir / name
                assert all((directory / item).is_file() for item in
                           ("guides.svg", "guides.png", "guides.psd", "positions.json"))
            client.close()
            time.sleep(.18)
            assert job.pids() == [proc.pid] and proc.poll() is None
            snapshot = resources(proc)
            samples.append(snapshot)
            print(i+1, snapshot, flush=True)
        assert client.stage_get()["revision"] == revision
        assert not list(path.rglob("*.tmp")) and not list(ws.projections_dir.glob(".staging_*"))
        total_frames = frame(hwnd, True) - start_frame
        assert total_frames >= batches * (edits // 12 + 3)
        post(hwnd, 0x10)
        assert proc.wait(timeout=12) == 0 and not (path / ".stage_ipc.json").exists()
        assert all(phase["processes"] == 1 for phase in job.samples.values())
        assert not list(path.rglob("*.tmp"))
        growth = {}
        for key, maximum in {"handles": 5, "gdi": 2, "user": 2, "rss": 3, "private": 2}.items():
            initial = statistics.median(r[key] for r in samples[3:6])
            settled = statistics.median(r[key] for r in samples[-3:])
            growth[key] = round(settled-initial, 3)
            assert growth[key] <= maximum, (key, growth)
        return dict(adjustments=batches*edits, exports=batches*exports, frames=total_frames, growth=growth,
                    samples=samples, phases=job.samples)
    finally:
        job.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--batches", type=int, default=30)
    parser.add_argument("--edits", type=int, default=200)
    parser.add_argument("--exports", type=int, default=2)
    args = parser.parse_args()
    if args.batches < 9 or args.edits < 1 or args.exports < 1:
        parser.error("Need at least 9 batches, 1 edit and 1 export")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-stress-") as tmp:
        report = run(args.exe.resolve(strict=True), Path(tmp).resolve(), args.batches, args.edits, args.exports)
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(report["adjustments"], report["exports"], report["growth"])


if __name__ == "__main__":
    main()
