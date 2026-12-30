"""Exercise the real gaze button, including validation, reload and reset."""
import argparse
import ctypes as ct
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from handoff import click
from loomcast.services.fitting_service import fit_gaze
from loomcast.stage.ipc import StageIPCClient
from loomcast.workspace import Workspace
from portable_export import equal
from portable_gaze import fixture
from portable_ipc import find_window, post, wait_for
from windows_session import Session, finish_frame


def exercise(exe, root):
    ws = Workspace(root)
    client = StageIPCClient(ws, timeout=20)
    settings = dict(geometry=[-20000, -20000, 1060, 920], hud_visible=False,
                    background_mode="gray", always_on_top=False)
    (root / ".ui_settings.json").write_text(json.dumps(settings), encoding="utf-8")
    proc = subprocess.Popen([str(exe), "--workspace", str(root), "--offscreen-stage", "--inspect-calibration"],
                            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    session = Session()
    session.start(proc)
    try:
        hwnd = wait_for(lambda: find_window(proc.pid))
        wait_for(client.is_alive)
        initial = client.stage_get()
        discovery = root / ".stage_ipc.json"
        identity = discovery.read_bytes()
        path = root / "inspect-pins.json"

        def draft():
            path.unlink(missing_ok=True)
            post(hwnd, 0x8000 + 26)
            wait_for(path.is_file, 6)
            return json.loads(path.read_bytes())

        checks = []
        for n, label in [(0, "single"), (2, "stereo"), (12, "two views"), (10, "invalid")]:
            state, views, payload = fixture(ws, n)
            expected = fit_gaze(ws, state["dna"], payload, "reference", write_output=False)
            session.phase = "prepare"
            (root / "measurements.json").write_text(json.dumps({"views": payload}), encoding="utf-8")
            rev = client.stage_get()["revision"]
            click(hwnd, 59, 485)
            wait_for(lambda: client.stage_get()["revision"] == rev+1)
            loaded = draft()
            assert len(loaded["views"]) == len(views)
            session.phase = label
            click(hwnd, 263, 448)
            wait_for(lambda: client.stage_get()["revision"] == rev+2, 30)
            wait_for(lambda: session.pids() == [proc.pid] and not list(root.glob(".canvas-*.tmp")), 30)
            finish_frame(hwnd, rev+2)
            time.sleep(.18)
            actual = draft()
            assert discovery.read_bytes() == identity
            equal(json.loads(json.dumps(expected)), actual["last_result"])
            assert actual["signature"] is None and actual["candidate"] is None
            for idx, row in enumerate(expected["gaze_after"]):
                equal(row["gaze"], actual["views"][idx]["scene"].get("gaze"))
            equal(expected["gaze_after"][0]["gaze"], client.stage_get()["scene"].get("gaze"))
            assert session.samples[label]["processes"] == 1, session.samples[label]
            if label != "invalid":
                assert all(g["fitted"] for g in expected["gaze_calibration"])
            else:
                assert not any(g["fitted"] for g in expected["gaze_calibration"])
            checks.append(label)
            print(label, session.samples[label], flush=True)
        session.phase = "reset"
        post(hwnd, 0x100, ord("R"))
        wait_for(lambda: client.stage_get()["revision"] == rev+3)
        equal(initial["scene"], client.stage_get()["scene"])
        post(hwnd, 0x10)
        assert proc.wait(12) == 0 and not discovery.exists()
        return dict(checks=checks, phases=session.samples)
    finally:
        session.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("exe", type=Path)
    cli.add_argument("--out", required=True, type=Path)
    args = cli.parse_args()
    ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    args.out.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-gaze-panel-") as tmp:
        result = exercise(args.exe.resolve(strict=True), Path(tmp).resolve())
        args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
