"""Compare moving, cached and transferred stage geometry with the desktop reference.

The expected cache is constructed from the *final* pose, never the LC04 packet.
Also reject invalid, truncated or extended transfers in separate processes.
"""
import argparse
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import struct
import subprocess
import tempfile

import numpy as np

from loomcast.core import ANGLES, builtin_catalog, load_builtin_dna
from loomcast.core.details import available
from loomcast.core.projection import WorldGuideCache
from loomcast.core.scene import camera_settings
from loomcast.stage.portable import HEADER, RECORD, canvas_geometry, encode, write_packet
from loomcast.stage.state import StageManager
from loomcast.workspace import Workspace
from portable import run


def serialize(manager, dna):
    data = BytesIO()
    write_packet(data, manager.session(), canvas_geometry(manager.snapshot(), dna))
    return data.getvalue()


def check(exe, tmp, dna_name, model, lens, index, mode):
    ws = Workspace(tmp)
    mgr = StageManager(dna=dna_name, model=model, lens=lens)
    mgr.set_state(ws, background_mode="gray", source="ui", update_anchor=False)
    dna = load_builtin_dna(dna_name)
    visibility = mode in ("dim_occluded", "visible_only")
    if mode in ("motion", "pose") or visibility:
        delta = {"jaw_angle": (4.75, 21, 12.5, 45)[index % 4],
                 "left_eye_open": (0., .2, 1.)[index % 3],
                 "right_eye_open": (.84, 0., 1., .002)[index % 4],
                 "gaze_mode": ("camera", "straight", "target")[index % 3]}
        updates = [{"left_eye_open": 0, "right_eye_open": 0., "jaw_angle": 16.5},
                   {"jaw_angle": -18., "left_eye_open": .65, "gaze_mode": "camera"},
                   {"yaw": -14.75, "pitch": 6.225, "roll": -7.5}, delta]
        if mode == "pose" or visibility:
            delta["detail_marks"] = available(model)[::1 if index%2 else -1]
            delta["head_rot"] = [(index*13 % 57)-28.5, (index*7 % 61)-30.5, (index*11 % 39)-19]
            if model == "portrait":
                delta["neck_rot"] = [-19.5+index%40, 14.3, -12.5]
            if index % 5 == 0:
                delta.pop("jaw_angle")
        if visibility:
            if model == "hand":
                updates = [{"yaw": -8.7, "roll": 8.75, "pitch": 5.25, "detail_marks": available(model)}]
            if mode == "visible_only" and index % 2 == 0:
                updates = []
            updates.append({"occlusion_mode": mode})
        for update in updates:
            mgr.adjust(ws, update)
        (tmp / "inspect-update.json").write_bytes(encode(updates))
        run(exe, tmp, "--inspect-controls", "--dna", dna_name, "--model", model, "--lens", lens)
    else:
        updates = {"left_eye_open": (0., .24, 1.)[index % 3], "right_eye_open": .7,
                   "gaze_mode": ("camera", "straight", "target")[index % 3],
                   "head_rot": [4., 10.3, -9.6], "jaw_angle": 13.75, "detail_marks": available(model),
                   "yaw": -8.7, "roll": 8.75, "pitch": 5.25}
        if model == "portrait":
            updates["neck_rot"] = [-2., 3.5, 1.]
        mgr.adjust(ws, updates)
        (tmp / "test-scene.lcg").write_bytes(serialize(mgr, dna))
        run(exe, tmp, "--inspect-scene")
    data = json.loads((tmp / "canvas-inspect.json").read_bytes())
    expected = mgr.snapshot()
    actual = data["state"]
    for state in (expected, actual):
        state.pop("updated_at")
    if actual != expected:
        raise AssertionError({k: [expected[k], actual.get(k)] for k in expected if actual.get(k) != expected[k]})
    scene = expected["scene"]
    w, h = expected["size"]
    cache = WorldGuideCache.build(w, h, scene, dna)
    cam = camera_settings(scene, {"width": w, "height": h})
    strokes = cache.project(cam, w, h, occlusion_mode=expected["occlusion_mode"])["strokes"]
    points = 0
    peak = 0.
    for j, (a, b) in enumerate(zip(strokes, data["strokes"], strict=True)):
        if bool(a.get("occluded")) != bool(b.get("occluded")):
            raise AssertionError((j, a["part"], "occlusion flag", a.get("occluded"), b.get("occluded")))
        if a["layer"] != b["layer"] or a["pen"] != b["pen"] or len(a["points"]) != len(b["points"]):
            raise AssertionError((j, a["part"], a["pen"], b["pen"], len(a["points"]), len(b["points"])))
        error = float(np.max(np.abs(np.asarray(a["points"])-np.asarray(b["points"]))))
        if not error <= 1.e-8:
            raise AssertionError((j, a["part"], error))
        peak = max(peak, error)
        points += len(a["points"])
    return points, peak


def invalid_packets():
    mgr = StageManager()
    raw = serialize(mgr, load_builtin_dna(mgr.snapshot()["dna"]))
    magic, size, count = HEADER.unpack_from(raw)
    start = HEADER.size + size
    meta = json.loads(raw[HEADER.size:start])
    yield "header", raw[:4]
    yield "magic", b"LC03" + raw[4:]
    yield "excessive metadata", HEADER.pack(magic, 5_000_000, count) + raw[HEADER.size:]
    yield "excessive records", HEADER.pack(magic, size, 20000) + raw[HEADER.size:]
    yield "truncated", raw[:-1]
    yield "trailing", raw + b"x"
    for field, update in [("layer", 3), ("pen", 255), ("kind", 6), ("reserved", 1)]:
        loc = start+4+("layer", "pen", "kind", "reserved").index(field)
        yield field, raw[:loc]+bytes([update])+raw[loc+1:]
    yield "excessive vertices", raw[:start]+struct.pack("<I", 1_000_001)+raw[start+4:]
    yield "nan", raw[:start+8]+struct.pack("<d", float("nan"))+raw[start+16:]
    pos = start
    for _ in range(count):
        length, _, _, kind, _ = RECORD.unpack_from(raw, pos)
        if kind == 4:
            offset = pos + RECORD.size + 24
            yield "sphere radius", raw[:offset] + struct.pack("<d", -1.) + raw[offset+8:]
            break
        pos += RECORD.size + length*24
    else:
        raise AssertionError("no eye contour to test")
    for label, key, value in (
        ("bad stroke", "strokes", [count]*9),
        ("bad stroke count", "strokes", [-1]*8),
        ("bad radius", "radius", 0.),
        ("duplicate side", "side", meta["motion"][1]["side"]),
        ("bad angle", "angles", [1., 0., .5, 2.]),
        ("bad gain", "gain", [0., 15.]),
    ):
        change = deepcopy(meta)
        change["motion"][0][key] = value
        encoded = encode(change)
        yield label, HEADER.pack(magic, len(encoded), count) + encoded + raw[start:]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("exe", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--all", action="store_true")
    modes = ("motion", "pose", "transfer", "dim_occluded", "visible_only")
    cli.add_argument("--mode", choices=(*modes, "all", "visibility"), default="all")
    args = cli.parse_args()
    exe = args.exe.resolve(strict=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    report = {"checked": 0, "points": 0, "max_error_px": 0., "rejected": [], "failures": []}

    def save():
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    for mode in modes if args.mode == "all" else modes[3:] if args.mode == "visibility" else [args.mode]:
        models = ["portrait", "half_body", "full_body"]
        if mode in modes[3:]:
            models.append("hand")
        cases = [(d, m, lens) for d in builtin_catalog() for m in models for lens in ANGLES]
        for idx, case in enumerate(cases if args.all else cases[::9]):
            try:
                with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-scene-") as tmp:
                    n, err = check(exe, Path(tmp), *case, idx, mode)
                report["points"] += n
                report["max_error_px"] = max(report["max_error_px"], err)
            except Exception as exc:
                problem = [mode, idx, *case, str(exc)]
                report["failures"].append(problem)
                print(problem, flush=True)
            report["checked"] += 1
            if report["checked"] % 12 == 0:
                print("checked", report["checked"], "failures", len(report["failures"]), flush=True)
            save()
    for label, packet in invalid_packets():
        with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-packet-") as tmp:
            root = Path(tmp)
            (root / "test-scene.lcg").write_bytes(packet)
            result = subprocess.run([str(exe), "--workspace", str(root), "--inspect-scene"], timeout=8)
            if result.returncode != 1 or not (root / "canvas-error.json").is_file() or (root / "canvas.bgra").exists():
                report["failures"].append(["invalid", label, result.returncode])
            else:
                report["rejected"].append(label)
        save()
    print(report["points"], "points", len(report["rejected"]), "invalid packets rejected",
          len(report["failures"]), "failures")
    return bool(report["failures"])


if __name__ == "__main__":
    raise SystemExit(main())
