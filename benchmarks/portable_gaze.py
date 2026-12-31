"""Compare independent native gaze trials to the original Python fitter."""
import argparse
import json
from pathlib import Path
import random
import statistics
import tempfile
import time

from loomcast.core import compile_projection, load_builtin_dna
from loomcast.services.fitting_service import fit_gaze
from loomcast.stage.state import StageManager
from loomcast.workspace import Workspace
from portable import run
from portable_export import equal


def fixture(ws, n):
    rng = random.Random(34531 + n)
    name = ("base_female", "base_male")[n % 2]
    dna = load_builtin_dna(name)
    views, payload = [], []
    for j in range(2 if n % 7 == 5 else 1):
        lens = ("orthographic", "two_point", "fisheye", "telephoto")[(n // 2 + j) % 4]
        manager = StageManager(dna=name, lens=lens)
        cam = manager.snapshot()["scene"]["camera"]
        manager.adjust(ws, dict(yaw=rng.uniform(-22, 22)-cam["yaw"], pitch=rng.uniform(-7, 7)-cam["pitch"],
                                roll=rng.uniform(-9, 9), head_rot=[rng.uniform(-2, 2), rng.uniform(-3, 3), 1.0],
                                gaze_mode="camera" if n % 3 else "straight",
                                left_eye_open=.83 if n % 5 else 1., jaw_angle=rng.uniform(0, 10)))
        state = manager.snapshot()
        scene, size = state["scene"], state["size"]
        target = [rng.uniform(-.6, .6), rng.uniform(-.15, .2), rng.uniform(2, 9)]
        _, snap = compile_projection(*size, {**scene, "gaze": {"target": target}}, dna, measure_visibility=True)
        pins = snap["projection"]["anchors"]
        observed = {}
        for index, side in enumerate(("Left", "Right")):
            if n % 4 == index:
                continue
            label = side + "IrisCenter"
            x, y = pins[label]["screen"]
            observed[label] = [round(x, 2), round(y+rng.uniform(-.1, .1), 2), .25]
        if n % 11 == 10:
            observed = {"RightIrisCenter": [2, 2, .25]}
        if n % 13 == 11:
            observed = {"NoseTip": [*pins["NoseTip"]["screen"], .3]}
        if n % 6 == 4:
            for label in ("RightIrisRight", "RightIrisLeft", "LeftUpperLidPeak", "RightOuterCanthus", "NoseTip"):
                observed[label] = [*pins[label]["screen"], .3]
        view = dict(scene=scene, size=size, observed=observed, register={}, check={}, fit_gaze=False)
        if n % 3 == 2:
            view["check"] = {"Glabella": [250., 490.]}
        payload.append(view)
        views.append(dict(**view, image_path=None))
    return state, views, payload


def test(exe, folder, n, debug=False):
    ws = Workspace(folder)
    state, views, payload = fixture(ws, n)
    (folder / "inspect-trial.json").write_text(json.dumps(dict(state=state, views=views, gaze=True)),
                                               encoding="utf-8")
    run(exe, folder, "--inspect-trial")
    actual = json.loads((folder / "trial-result.json").read_bytes())
    start = time.perf_counter()
    expected = fit_gaze(ws, state["dna"], payload, "trial", write_output=False)
    ms = (time.perf_counter()-start)*1000
    ok = all(g["fitted"] for g in expected["gaze_calibration"])
    if not actual["accepted"]:
        return {"deferred": True, "valid": ok}
    if debug:
        (folder.parent / "gaze-sample.json").write_text(
            json.dumps([expected, actual["result"]], ensure_ascii=False, indent=2), encoding="utf-8")
    assert all(a["fitted"] == b["fitted"] for a, b in zip(expected["gaze_calibration"],
               actual["result"]["gaze_calibration"], strict=True))
    equal(json.loads(json.dumps(expected)), actual["result"])
    return {"deferred": False, "valid": ok, "views": len(views), "reference_ms": round(ms, 3),
            "native_ms": round(actual["ms"], 3), "stereo": expected["gaze_calibration"][0].get("vergence_fitted")}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("exe", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--count", type=int, default=24)
    cli.add_argument("--start", type=int, default=0)
    cli.add_argument("--debug", action="store_true")
    args = cli.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    results, failures = [], []
    for n in range(args.start, args.start+args.count):
        with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-gaze-") as tmp:
            try:
                row = test(args.exe.resolve(strict=True), Path(tmp).resolve(), n, args.debug)
                results.append(dict(n=n, **row))
            except Exception as exc:
                failures.append([n, str(exc)[:220]])
                print("FAIL", failures[-1], flush=True)
        args.out.write_text(json.dumps(dict(cases=results, failures=failures), ensure_ascii=False, indent=2),
                            encoding="utf-8")
    valid = [r for r in results if not r["deferred"]]
    if valid:
        print(len(valid), "accepted,", len(results)-len(valid), "deferred, medians",
              *(round(statistics.median(r[k] for r in valid), 3) for k in ("reference_ms", "native_ms")))
    return bool(failures or not valid)


if __name__ == "__main__":
    raise SystemExit(main())
