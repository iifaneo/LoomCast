"""Compare actual portable IPC exports with an independent reference checkout.

Run with PYTHONPATH pointing at the reference source. Only temporary workspaces
are used. The complete Job Object, including a fallback process, is sampled.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import time

from PIL import Image
from psd_tools import PSDImage

from loomcast import __version__
from loomcast.core import ANGLES, builtin_catalog
from loomcast.stage.ipc import StageIPCClient
from loomcast.stage.state import StageManager
from loomcast.workspace import Workspace

from portable_ipc import find_window, post, wait_for
from windows_session import Session


def equal(a, b, path=""):
    if isinstance(a, dict):
        assert isinstance(b, dict) and a.keys() == b.keys(), (path, list(a.keys() ^ b.keys())[:5])
        for k in a:
            equal(a[k], b[k], path + "." + k)
    elif isinstance(a, (list, tuple)):
        assert len(a) == len(b), (path, len(a), len(b))
        for i, (x, y) in enumerate(zip(a, b)):
            equal(x, y, f"{path}[{i}]")
    elif type(a) in (float, int):
        assert type(b) in (float, int) and math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-8), (path, a, b)
    else:
        assert type(a) is type(b) and a == b, (path, str(a)[:80], str(b)[:80])


def compare_image(a, b):
    assert (a.mode, a.size) == (b.mode, b.size)
    assert a.tobytes() == b.tobytes(), (a.mode, a.size, "pixel mismatch")


def compare_psd(left, right):
    a, b = PSDImage.open(left), PSDImage.open(right)
    assert (a.size, a.depth, len(a)) == (b.size, b.depth, len(b))
    compare_image(a.topil(), b.topil())
    for x, y in zip(a, b):
        for k in ("bbox", "name", "opacity", "visible", "blend_mode"):
            assert getattr(x, k) == getattr(y, k), (k, x.name, y.name)
        if x.width and x.height:
            compare_image(x.topil(), y.topil())
            # topil can discard colour under alpha zero. Check original channel bytes too.
            for channel in (-1, 0, 1, 2):
                compare_image(x.topil(channel), y.topil(channel))
    return len(a)


def compare_exports(reference, current):
    for key in ("name", "dna", "size", "occlusion_mode", "view_profile", "counts", "face_summary",
                "projection_hash", "revision"):
        equal(reference[key], current[key], key)
    lhs = Path(reference["out_dir"])
    rhs = Path(current["out_dir"])
    names = {p.relative_to(lhs) for p in lhs.rglob("*") if p.is_file()}
    assert names == {p.relative_to(rhs) for p in rhs.rglob("*") if p.is_file()}
    assert reference["artifacts"].keys() == current["artifacts"].keys()
    for group in current["artifacts"].values():
        for entry in group.get("files", [group]):
            p = Path(entry["path"])
            assert p.relative_to(rhs) in names and hashlib.sha256(p.read_bytes()).hexdigest() == entry["sha256"]
    layers = 0
    for name in sorted(names):
        a, b = lhs/name, rhs/name
        if name.suffix == ".json":
            equal(json.loads(a.read_bytes()), json.loads(b.read_bytes()), name.name)
        elif name.suffix == ".psd":
            layers = compare_psd(a, b)
        elif name.suffix == ".png":
            with Image.open(a) as x, Image.open(b) as y:
                compare_image(x, y)
        else:
            assert a.read_bytes() == b.read_bytes(), str(name)
    return layers


def drive(exe, root, dna, model, lens, variant, mode, size=None):
    ws = Workspace(root / "New")
    old = Workspace(root / "Baseline")
    ws.root.mkdir()
    old.root.mkdir()
    expected = StageManager(dna=dna, model=model, lens=lens)
    expected.set_state(old, background_mode="gray", source="ui", update_anchor=False)
    session = Session()
    client = StageIPCClient(ws, timeout=25)
    args = [str(exe), "--workspace", str(ws.root), "--dna", dna,
            "--model", model, "--lens", lens, "--offscreen-stage"]
    process = subprocess.Popen(args, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    try:
        session.start(process)
        hwnd = wait_for(lambda: find_window(process.pid))
        wait_for(client.is_alive)
        if size:
            client.stage_set(size=size)
            expected.set_state(old, size=size)
        if mode != "full":
            client.stage_adjust({"occlusion_mode": mode})
            expected.adjust(old, {"occlusion_mode": mode})
        if variant:
            params = {"yaw": -13.75, "pitch": 12.5, "roll": 2.375,
                      "hide_layers": ["Planes"], "layer_opacity": {"Structure": .57}, "stroke_scale": 1.375,
                      "pen_visibility": {"BackLines": False}}
            if model != "hand":
                params.update(left_eye_open=0., right_eye_open=.35, jaw_angle=6.5,
                              detail_marks=["Lips", "Eyelids", "NoseAndEar"], head_rot=[5., -7.5, 8.2],
                              gaze_mode="camera")
                if model == "portrait":
                    params["neck_rot"] = [-6., 4., 2.]
            else:
                params["detail_marks"] = ["Nails", "FingerPad"]
            client.stage_adjust(params)
            expected.adjust(old, params)
        session.phase = "landmarks"
        state = client.stage_get(include_landmarks=True)
        baseline = expected.snapshot(old, include_landmarks=True)
        state.pop("updated_at")
        baseline.pop("updated_at")
        equal(baseline, state, "state")
        options = dict(out_name="Export test", scale=2 if variant else 1, transparent=not variant,
                       formats=["ir", "svg_layered", "svg_split", "psd", "png"])
        session.phase = "export"
        start = time.perf_counter()
        actual = client.stage_export(**options)
        ms = (time.perf_counter()-start)*1000
        wait_for(lambda: len(session.pids()) == 1 and not list(ws.root.glob(".canvas-*.tmp")), 30)
        session.phase = "return"
        assert client.stage_get()["revision"] == actual["revision"]
        assert not list(ws.projections_dir.glob(".staging_*")) and not list(ws.projections_dir.rglob("*.tmp"))
        post(hwnd, 0x10)
        assert process.wait(15) == 0
        wait_for(lambda: not session.pids())
        result = expected.export_current(old, **options)
        layers = compare_exports(result, actual)
        return {"ms": round(ms, 3), "layers": layers, "peak_mib": session.samples["export"]["rss"],
                "processes": session.samples["export"]["processes"], "hash": actual["projection_hash"]}
    finally:
        session.close()
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("exe", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--all", action="store_true")
    cli.add_argument("--ids", nargs="+", type=int)
    cli.add_argument("--size", type=int, nargs=2, metavar=("WIDTH", "HEIGHT"))
    cli.add_argument("--mode", choices=("full", "dim_occluded", "visible_only"), default="full")
    args = cli.parse_args()
    args.out.parent.mkdir(exist_ok=True, parents=True)
    cases = [(dna, model, lens, False) for dna in builtin_catalog() for model in ("portrait", "hand", "half_body", "full_body")
             for lens in ANGLES]
    cases += [(dna, model, lens, True) for dna in builtin_catalog() for model in ("portrait", "hand", "half_body", "full_body")
              for lens in ("two_point", "low_angle", "fisheye")]
    record = {"reference_version": __version__, "mode": args.mode, "size": args.size, "passed": [], "failed": []}
    ids = args.ids if args.ids else (range(len(cases)) if args.all else [1, 8, 15, 32, 47, 66, 110, 112, 115, 118, 121])
    for i in ids:
        case = cases[i]
        with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-print-") as tmp:
            try:
                item = drive(args.exe.resolve(strict=True), Path(tmp), *case, args.mode, args.size)
            except Exception as exc:
                entry = {"index": i, "case": case, "error": str(exc)[:220]}
                record["failed"].append(entry)
                print("FAIL", entry, flush=True)
            else:
                record["passed"].append({"index": i, "case": case, **item})
                print("OK", i, *case, item["ms"], item["peak_mib"], item["processes"], flush=True)
        args.out.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    print(len(record["passed"]), "passed,", len(record["failed"]), "failed", flush=True)
    return bool(record["failed"])


if __name__ == "__main__":
    raise SystemExit(main())
