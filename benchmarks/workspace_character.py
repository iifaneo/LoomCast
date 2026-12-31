"""Round-trip real workspace characters, hot reload and compare every exported artifact."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from controls import equal
from loomcast.errors import LoomCastError
from loomcast.services.dna_service import dna_copy, dna_patch, resolve_dna
from loomcast.stage.ipc import StageIPCClient
from loomcast.stage.state import StageManager
from loomcast.workspace import Workspace
from portable_export import compare_exports
from portable_ipc import find_window, post, wait_for
from windows_session import Session, finish_frame, frame


def exercise(exe, root, model, complex_rig=False):
    ws, old = Workspace(root / "Current"), Workspace(root / "Legacy")
    name = "StarMist trial-2"
    for workspace in (ws, old):
        workspace.root.mkdir()
        dna_copy(workspace, "base_female", name)
        nodes = resolve_dna(workspace, name)[0]["nodes"]
        dna_patch(workspace, name, [
            {"key": "Head.JawAngle", "expected_before": nodes["Head.JawAngle"], "after": [110., -.63, .029]},
            {"key": "Head.NoseTip", "expected_before": nodes["Head.NoseTip"], "after": [0., -.36, .25]},
            {"key": "Head.Glabella", "expected_before": nodes["Head.Glabella"],
             "after": [0., nodes["Head.Glabella"][1] + .014, nodes["Head.Glabella"][2]]},
        ])
        if complex_rig:
            dna_patch(workspace, name, [{"key": "Head.SemiAxes", "expected_before": nodes["Head.SemiAxes"],
                                          "after": [v*1.013 for v in nodes["Head.SemiAxes"]]}])
    reference = StageManager(dna=name, model=model)
    reference.set_state(old, background_mode="gray", source="ui", update_anchor=False)
    client = StageIPCClient(ws, timeout=30)
    session = Session()
    proc = subprocess.Popen([str(exe), "--workspace", str(ws.root), "--offscreen-stage", "--dna", name,
                             "--model", model], env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    try:
        session.start(proc)
        hwnd = wait_for(lambda: find_window(proc.pid), 30)
        wait_for(client.is_alive, 30)
        wait_for(lambda: session.pids() == [proc.pid])
        assert not list(ws.root.glob(".canvas-*.tmp"))
        equal(reference.snapshot(), client.stage_get())
        discovery = (ws.root / ".stage_ipc.json").read_bytes()
        if not complex_rig:
            assert session.samples["startup"]["processes"] == 1, session.samples
        session.phase = "orbit"
        for n in range(24):
            delta = {"yaw": -.75, "pitch": .25}
            if n == 12:
                if model == "hand":
                    delta.update(detail_marks=["FingerPad", "Nails"])
                else:
                    delta.update(left_eye_open=.45, jaw_angle=8.25, head_rot=[4.25, 7., -3.5],
                                 gaze_mode="camera", detail_marks=["Lips", "NoseAndEar", "Eyelids"])
                    if model == "portrait":
                        delta["neck_rot"] = [3., 1.5, -4.]
                delta.update(occlusion_mode="dim_occluded")
            ref = reference.adjust(old, delta)
            reply = client.stage_adjust(delta)
            equal(ref, reply)
        finish_frame(hwnd, reply["revision"])
        session.phase = "landmarks"
        before = client.stage_get(include_landmarks=True)
        equal(reference.snapshot(old, include_landmarks=True), before)
        session.phase = "export"
        options = dict(out_name="Workspace check", formats=["ir", "svg_layered", "svg_split", "psd", "png"])
        actual = client.stage_export(**options)
        time.sleep(.15)
        session.phase = "after"
        assert not list(ws.root.glob(".canvas-*.tmp"))
        layers = compare_exports(reference.export_current(old, **options), actual)
        if model == "portrait":
            count = frame(hwnd, True)
            session.phase = "reload"
            for workspace in (old, ws):
                dna_patch(workspace, name, [{"key": "Head.NoseTip", "expected_before": [0., -.36, .25],
                                              "after": [0., -.36, .269]}])
            wait_for(lambda: frame(hwnd, True) > count, 12)
            wait_for(lambda: session.pids() == [proc.pid] and not list(ws.root.glob(".canvas-*.tmp")), 35)
            if not complex_rig:
                assert session.samples["reload"]["processes"] == 1
            session.phase = "refreshed"
            after = client.stage_get(include_landmarks=True)
            assert before["revision"] == after["revision"] and before != after
            equal(reference.snapshot(old, include_landmarks=True), after)
            assert (ws.root / ".stage_ipc.json").read_bytes() == discovery
            delta = {"jaw_angle": -3., "left_eye_open": .95}
            equal(reference.adjust(old, delta, source="ui"), client.stage_adjust(delta, source="ui"))
            post(hwnd, 0x100, ord("R"))
            expected = reference.reset_to_anchor(old)
            wait_for(lambda: client.stage_get()["revision"] == expected["revision"])
            equal(expected, client.stage_get())
            finish_frame(hwnd, expected["revision"])
            time.sleep(.25)
            session.phase = "switch"
            for target in ("base_female", name):
                actual = client.stage_set(dna=target, occlusion_mode="full")
                equal(reference.set_state(old, dna=target, occlusion_mode="full"), actual)
                finish_frame(hwnd, actual["revision"])
                wait_for(lambda: session.pids() == [proc.pid], 20)
                equal(reference.snapshot(old, include_landmarks=True), client.stage_get(include_landmarks=True))
            if not complex_rig:
                session.phase = "invalid"
                path = ws.dna_dir / (name + ".json")
                previous = path.read_bytes()
                unchanged = client.stage_get()
                for field in ("references", "nodes"):
                    broken = json.loads(previous)
                    if field == "nodes":
                        broken[field]["Head.NoseTip"][0] = False
                    else:
                        broken[field] = ["\u3000\u2002"]
                    path.write_text(json.dumps(broken, ensure_ascii=False), encoding="utf-8")
                    try:
                        client.stage_export(out_name="Stale value forbidden", formats=["png"])
                    except LoomCastError as exc:
                        assert exc.code == "VALIDATION_ERROR" and ("references" in str(exc) or "Head.NoseTip" in str(exc)), exc
                    else:
                        raise AssertionError("Export used an invalid character")
                    wait_for(lambda: session.pids() == [proc.pid] and not list(ws.root.glob(".canvas-*.tmp")), 20)
                    assert not (ws.projections_dir / "Stale value forbidden").exists()
                    equal(unchanged, client.stage_get())
                count = frame(hwnd, True)
                path.write_bytes(previous + b" ")
                session.phase = "repair"
                wait_for(lambda: frame(hwnd, True) > count, 8)
                equal(reference.snapshot(old, include_landmarks=True), client.stage_get(include_landmarks=True))
                assert (ws.root / ".stage_ipc.json").read_bytes() == discovery
        post(hwnd, 0x10)
        assert proc.wait(timeout=10) == 0
        assert not list(ws.root.glob(".canvas-*.tmp"))
        assert not (ws.root / ".stage_ipc.json").exists()
        for key in ("orbit", "landmarks", "export", "after"):
            assert session.samples[key]["processes"] == 1, (key, session.samples)
        return {"model": model, "layers": layers, "phases": session.samples}
    finally:
        session.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("exe", type=Path)
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--models", nargs="+", default=["portrait", "hand", "half_body", "full_body"])
    cli.add_argument("--complex", action="store_true", help="Change the entire underlying head shape")
    args = cli.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    reports = []
    for model in args.models:
        with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-custom-") as directory:
            report = exercise(args.exe.resolve(strict=True), Path(directory).resolve(), model, args.complex)
            reports.append(report)
            print(model, {k: v["rss"] for k, v in report["phases"].items()}, flush=True)
            args.out.write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
