"""Edit a live window during a 4x export and request close during a second one."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from controls import equal
from loomcast.stage.ipc import StageIPCClient
from loomcast.stage.state import StageManager
from loomcast.workspace import Workspace
from portable_export import compare_exports
from portable_ipc import find_window, post, wait_for
from windows_session import Session, finish_frame


def test(exe, root):
    ws, old = Workspace(root / "new"), Workspace(root / "ref")
    ws.root.mkdir()
    old.root.mkdir()
    expected = StageManager()
    expected.set_state(old, background_mode="gray", source="ui", update_anchor=False)
    client = StageIPCClient(ws, timeout=25)
    session = Session()
    proc = subprocess.Popen([str(exe), "--workspace", str(ws.root), "--offscreen-stage"],
                            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    session.start(proc)
    try:
        hwnd = wait_for(lambda: find_window(proc.pid))
        wait_for(client.is_alive)
        initial = client.stage_get()
        equal(expected.snapshot(), initial)
        first = dict(scale=4, out_name="First draft", formats=["psd", "png", "svg_layered", "svg_split", "ir"])
        last = dict(scale=4, out_name="Second draft", formats=["psd", "png"], transparent=False)
        def export(payload):
            return StageIPCClient(ws)._request("POST", "/stage/export", payload, timeout=90)["result"]
        with ThreadPoolExecutor(1) as pool:
            session.phase = "editing"
            future = pool.submit(export, first)
            wait_for(lambda: list(ws.projections_dir.glob(".staging_*/positions.json")))
            latency = []
            for _ in range(5):
                start = time.perf_counter()
                actual = client.stage_adjust({"yaw": 1.25, "jaw_angle": .5})
                latency.append(round(1000 * (time.perf_counter()-start), 3))
            assert actual["revision"] == initial["revision"] + 5
            finish_frame(hwnd, actual["revision"])
            assert not future.done(), "the UI waited for the entire file"
            assert not (ws.projections_dir / first["out_name"]).exists()
            result = future.result(100)
            assert result["revision"] == initial["revision"]
            assert client.stage_get() == actual
            assert not list(ws.projections_dir.glob(".staging_*"))
            session.phase = "closing"
            future = pool.submit(export, last)
            wait_for(lambda: list(ws.projections_dir.glob(".staging_*/positions.json")))
            post(hwnd, 0x10)
            second = future.result(100)
            assert second["revision"] == actual["revision"]
            assert proc.wait(timeout=10) == 0
        wait_for(lambda: not session.pids())
        assert not (ws.root / ".stage_ipc.json").exists()
        assert not list(ws.root.rglob("*.tmp")) and not list(ws.projections_dir.glob(".staging_*"))
        layers = [compare_exports(expected.export_current(old, **first), result)]
        for _ in latency:
            expected.adjust(old, {"yaw": 1.25, "jaw_angle": .5})
        equal(expected.snapshot(), actual)
        layers.append(compare_exports(expected.export_current(old, **last), second))
        return dict(layers=layers, edits_ms=latency, phases=session.samples)
    finally:
        session.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-print-") as directory:
        data = test(args.exe.resolve(strict=True), Path(directory).resolve())
        print(data)
        args.out.write_text(json.dumps(data, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
