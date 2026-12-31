"""Exercise the actual Windows binaries; no Qt platform emulation for the resident window."""
import argparse
import json
from math import isclose
from pathlib import Path
import statistics
import subprocess
import tempfile

import numpy as np
from PIL import Image


def run(exe, tmp, *options):
    process = subprocess.run([str(exe), "--workspace", str(tmp), *options], timeout=60)
    if process.returncode:
        error = tmp / "canvas-error.json"
        if error.exists():
            raise RuntimeError(error.read_text(encoding="utf-8"))
        process.check_returncode()


def inspect(exe, tmp, dna, model, lens, background, sample=None):
    from loomcast.core import load_builtin_dna
    from loomcast.core.projection import WorldGuideCache
    from loomcast.core.scene import camera_settings
    from loomcast.stage.state import StageManager
    from loomcast.workspace import Workspace

    (tmp / ".ui_settings.json").write_text(json.dumps({"background_mode": background}), encoding="utf-8")
    run(exe, tmp, "--inspect-canvas", "--dna", dna, "--model", model, "--lens", lens)
    data = json.loads((tmp / "canvas-inspect.json").read_text(encoding="utf-8"))
    mgr = StageManager(dna=dna, model=model, lens=lens)
    state = mgr.set_state(Workspace(tmp), background_mode=background, source="ui", update_anchor=False)
    state.pop("updated_at")
    actual = data["state"]
    actual.pop("updated_at")
    assert state == actual, (state, actual)
    w, h = state["size"]
    scene = state["scene"]
    cache = WorldGuideCache.build(w, h, scene, load_builtin_dna(dna))
    cam = camera_settings(scene, {"width": w, "height": h})
    strokes = cache.project(cam, w, h)["strokes"]
    assert len(strokes) == len(data["strokes"]), (len(strokes), len(data["strokes"]))
    count = 0
    for i, (a, b) in enumerate(zip(strokes, data["strokes"])):
        assert a["pen"] == b["pen"] and a["layer"] == b["layer"], (i, a["part"])
        assert len(a["points"]) == len(b["points"]), (i, a["part"], len(a["points"]), len(b["points"]))
        for (ax, ay), (bx, by) in zip(a["points"], b["points"]):
            if not isclose(ax, bx, abs_tol=1e-8) or not isclose(ay, by, abs_tol=1e-8):
                raise AssertionError((i, a["part"], ax, ay, bx, by))
            count += 1
    width, height = data["screen"]
    bgra = (tmp / "canvas.bgra").read_bytes()
    img = Image.frombytes("RGBA", (width, height), bgra, "raw", "BGRA")
    rgb = np.asarray(img)[height//4:3*height//4, :, :3]
    # Ensure real coloured, antialiased strokes reach the bitmap.
    assert np.count_nonzero(np.ptp(rgb, axis=-1) > 18) > 50
    if sample:
        img.convert("RGB").save(sample)
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    from loomcast.core import ANGLES, builtin_catalog
    exe = args.exe.resolve()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    log = {"exe": exe.name, "measurements": [], "checked": 0, "vertices": 0, "failures": []}
    for _ in range(args.repeats):
        with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
            run(exe, tmp, "--benchmark-canvas")
            data = json.loads((Path(tmp) / "canvas-benchmark.json").read_text(encoding="utf-8"))
            for key in ("project_ms", "frame_ms"):
                data[key + "_median"] = statistics.median(data[key])
            assert data["ipc"] and len(data["frame_ms"]) == 300
            assert not (Path(tmp) / ".stage_ipc.json").exists()
            log["measurements"].append(data)
            print(data["mib"]["idle"], data["mib"]["end"], data["frame_ms_median"], flush=True)
    cases = [(d, m, lens) for d in builtin_catalog() for m in ("portrait", "hand", "half_body", "full_body") for lens in ANGLES]
    if not args.all:
        cases = cases[1::15]
    for idx, (dna, model, lens) in enumerate(cases):
        with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
            sample = args.out.with_suffix(".png") if idx == 0 else None
            bg = ("gray", "white", "checker", "transparent")[idx % 4]
            try:
                log["vertices"] += inspect(exe, Path(tmp), dna, model, lens, bg, sample)
            except Exception as exc:
                failure = [dna, model, lens, bg, str(exc)]
                log["failures"].append(failure)
                print(failure, flush=True)
            log["checked"] += 1
        args.out.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
        if (idx+1) % 16 == 0:
            print("checked", idx+1, "failures", len(log["failures"]), flush=True)
    print(log["checked"], "cameras,", log["vertices"], "points,", len(log["failures"]), "failures")
    return bool(log["failures"])


if __name__ == "__main__":
    raise SystemExit(main())
