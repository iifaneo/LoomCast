"""Compare portable calibration reports, signatures and preview lines to Python.

Use the previous release on PYTHONPATH for an independent reference. Desktop
performance is measured elsewhere. Output comparisons here include every point
in the preview and every field in the report, including warnings and exclusions.
"""
import argparse
from copy import deepcopy
import json
import math
from pathlib import Path
import random
import statistics
import tempfile
import time

import numpy as np

from loomcast.core import ANGLES, compile_projection, load_builtin_dna
from loomcast.core.projection import WorldGuideCache
from loomcast.core.scene import camera_settings
from loomcast.core.validation import fingerprint
from loomcast.errors import LoomCastError
from loomcast.services.fitting_service import fit_check, fit_solve
from loomcast.stage.state import StageManager
from loomcast.ui.calibration import ADJUST_PRESETS, COMMON_LANDMARKS
from loomcast.workspace import Workspace
from portable import run
from portable_export import equal


def make_views(ws, n, preset):
    rng = random.Random(13657 + n * 86 + preset)
    # 101 and 105 exercise custom, reordered subsets of the two head presets.
    custom = preset in (101, 105)
    if custom:
        preset -= 100
    name = ("base_female", "base_male")[n % 2]
    target = load_builtin_dna(name)
    change = None
    if preset >= 0:
        change = list(ADJUST_PRESETS.values())[preset]
        if custom:
            names = list(change)
            rng.shuffle(names)
            change = {key: change[key] * rng.choice([.25, .55, .75, 1.]) for key in names[:1+n % len(names)]}
        for key, span in change.items():
            scale = rng.uniform(-.85, .85) if n % 7 != 5 else 1.3
            node, _, index = key.partition("[")
            if index:
                target["nodes"][node][int(index[:-1])] += span * scale
            else:
                target["nodes"][node] += span * scale
    views, payload = [], []
    count = (3 if n % 4 == 1 else 1) if preset <= 0 else 2 + int(n % 3 == 2)
    for j in range(count):
        lens = list(ANGLES)[(n // 2 + j) % len(ANGLES)] if preset < 1 or j >= 2 else ("orthographic", "two_point")[n % 2]
        manager = StageManager(dna=name, lens=lens)
        if preset < 1:
            if count > 1 or n >= 28:
                manager.adjust(ws, {"yaw": rng.uniform(-65, 65), "pitch": rng.uniform(-30, 30),
                                    "head_rot": [6., 4., 2.], "jaw_angle": rng.uniform(0, 20),
                                    "left_eye_open": rng.choice([.3, 0., 1.]), "right_eye_open": 1.,
                                    "gaze_mode": "camera"})
        else:
            cam = manager.snapshot()["scene"]["camera"]
            yaw = (3., 79., -64.)[j] + rng.uniform(-5., 5.)
            manager.adjust(ws, {"yaw": yaw - cam["yaw"], "pitch": rng.uniform(-6, 8) - cam["pitch"],
                                "roll": rng.uniform(-10, 10), "gaze_mode": "camera",
                                "jaw_angle": 0. if n % 4 < 2 else rng.uniform(1, 20),
                                "head_rot": [3.5, -2.5, 3.] if n % 5 else [0., 0., 0.],
                                "left_eye_open": .7 if n % 4 else 1.})
        state = manager.snapshot()
        scene, size = state["scene"], state["size"]
        _, snap = compile_projection(*size, scene, target, measure_visibility=True)
        anchors = snap["projection"]["anchors"]
        v = dict(scene=scene, size=size, observed={}, register={}, check={}, fit_gaze=preset < 0)
        if preset <= 0:
            for k in (list(anchors) if n % 3 == 0 else COMMON_LANDMARKS):
                if k not in anchors:
                    continue
                g = rng.choice(["observed", "observed", "observed", "register", "check"])
                v[g][k] = [rng.randint(20, size[0]-2), rng.randint(8, size[1]-2)] + ([1.5] if g == "observed" else [])
        else:
            labels = ["RightJawAngle", "LeftJawAngle"] if preset == 1 else ["NoseTip", "Glabella"]
            names = labels if not n % 3 else list(dict.fromkeys(labels + COMMON_LANDMARKS + ["RightCheekSplit"]))
            for k in names:
                if k not in anchors or not anchors[k]["in_frame"]:
                    continue
                point = anchors[k]["screen"]
                g = "observed" if k in labels else rng.choice(["register", "observed", "check"])
                xy = [min(max(round(t + rng.uniform(-.15, .15), 3), 0.), size[i] - 1.) for i, t in enumerate(point)]
                v[g][k] = xy + ([.2 if k in labels else 1.5] if g == "observed" else [])
        views.append(dict(v, image_path=None))
        payload.append({k: v[k] for k in ("size", "scene", "observed", "register", "check", "fit_gaze") if v[k]})
    req = {"state": state, "views": views}
    if change is not None:
        req["adjust"] = change
    return req, payload


def check_preview(actual, state, dna):
    w, h = state["size"]
    scene = state["scene"]
    model = WorldGuideCache.build(w, h, scene, dna)
    cam = camera_settings(scene, {"width": w, "height": h})
    lines = model.project(cam, w, h)["strokes"]
    assert len(lines) == len(actual)
    total, maximum = 0, 0.
    for line, got in zip(lines, actual, strict=True):
        assert (line["layer"], line["pen"]) == (got["layer"], got["pen"])
        assert len(line["points"]) == len(got["points"]), line["part"]
        delta = float(np.max(np.abs(np.asarray(line["points"]) - np.asarray(got["points"]))))
        assert math.isfinite(delta) and delta <= 1.e-8, (line["part"], delta)
        maximum = max(maximum, delta)
        total += len(line["points"])
    return total, maximum


def verify(exe, tmp, n, preset):
    ws = Workspace(tmp)
    request, payload = make_views(ws, n, preset)
    state = request["state"]
    adjust = request.get("adjust")
    name = state["dna"]
    path = tmp / "inspect-trial.json"
    path.write_text(json.dumps(request, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    run(exe, tmp, "--inspect-trial")
    data = json.loads((tmp / "trial-result.json").read_bytes())
    start = time.perf_counter()
    try:
        if preset >= 0:
            expected = fit_solve(ws, name, payload, adjust, "ui_solve", write_output=False)
        else:
            expected = fit_check(ws, name, payload, "ui_check", write_output=False)
    except LoomCastError as exc:
        if data["accepted"]:
            raise AssertionError(("accepted invalid sample", exc.code)) from exc
        return {"rejected": exc.code}
    elapsed = (time.perf_counter()-start) * 1000
    assert data["accepted"], "unexpected fallback"
    equal(json.loads(json.dumps(expected)), data["result"])
    vertices, delta = 0, 0.
    if preset >= 0:
        original = load_builtin_dna(name)
        signature = [name, fingerprint(original), fingerprint(payload), fingerprint(adjust)]
        assert data["signature"] == signature, "trial signature"
        if expected["changes"]:
            candidate = deepcopy(original)
            for k, v in expected["changes"].items():
                candidate["nodes"][k] = v["after"]
            equal(candidate, data["candidate"], "candidate")
            # Exact input for geometry. Solver tolerances were tested above.
            vertices, delta = check_preview(data["strokes"], state, data["candidate"])
        else:
            assert data["candidate"] is None and "strokes" not in data
    return dict(vertices=vertices, max_delta=delta, reference_ms=elapsed, trial_ms=data["ms"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--count", type=int, default=6)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--presets", type=int, nargs="+", default=[-1, 0, 1, 5])
    args = parser.parse_args()
    exe = args.exe.resolve(strict=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    log = {"cases": [], "failures": []}
    for n in range(args.start, args.start + args.count):
        for preset in args.presets:
            with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-fit-") as root:
                try:
                    result = verify(exe, Path(root).resolve(), n, preset)
                    log["cases"].append({"index": n, "preset": preset, **result})
                except Exception as exc:
                    failure = [n, preset, str(exc)[:230]]
                    print("failed", failure, flush=True)
                    log["failures"].append(failure)
            args.out.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
        if (n+1) % 10 == 0:
            print("through", n, "failures", len(log["failures"]), flush=True)
    valid = [c for c in log["cases"] if "rejected" not in c]
    if valid:
        print(len(valid), "trials", sum(c["vertices"] for c in valid), "vertices, median ms",
              *(round(statistics.median(c[key] for c in valid), 3) for key in ("reference_ms", "trial_ms")))
    print(len(log["failures"]), "failures")
    return bool(log["failures"] or not valid)


if __name__ == "__main__":
    raise SystemExit(main())
