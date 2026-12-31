"""Compare the resident window with the reference Python StageManager, one revision at a time."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPResponse
import json
import math
from pathlib import Path
import random
import socket
import statistics
import subprocess
import tempfile
import time

from loomcast.core.guide_styles import GUIDE_LAYERS, VIEW_PROFILES
from loomcast.core.space import ANGLES
from loomcast.errors import CONFLICT_OR_EXISTS, LoomCastError
from loomcast.stage.ipc import StageIPCClient
from loomcast.stage.state import StageManager
from loomcast.workspace import Workspace
from portable_ipc import find_window, post, wait_for
from windows import measure


def equal(expected, actual, field=""):
    if isinstance(expected, dict):
        assert expected.keys() == actual.keys(), (field, expected.keys() ^ actual.keys())
        for k, v in expected.items():
            if k != "updated_at":
                equal(v, actual[k], field + "." + k)
    elif isinstance(expected, list):
        for a, b in zip(expected, actual, strict=True):
            equal(a, b, field)
    elif isinstance(expected, float):
        assert math.isclose(expected, actual, rel_tol=1e-12, abs_tol=1e-12), (field, expected, actual)
    else:
        assert expected == actual, (field, expected, actual)


def fragmented_update(ws, client, expected):
    info = json.loads((ws.root / ".stage_ipc.json").read_bytes())
    data = json.dumps({"delta": {"yaw": -7.5, "hide_layers": ["Perspective"]}},
                      ensure_ascii=False).encode("utf-8")
    header = (
        "POST /stage/adjust HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        f"authorization: Bearer {info['token']}\r\nContent-Length: {len(data)}\r\n\r\n"
    ).encode("ascii")
    with socket.create_connection(("127.0.0.1", info["port"]), 5) as conn:
        for chunk in (header[:8], header[8:], data[:-3]):
            conn.sendall(chunk)
            time.sleep(.025)
            equal(expected.snapshot(), client.stage_get())
        conn.sendall(data[-3:])
        with HTTPResponse(conn) as resp:
            resp.begin()
            assert resp.status == 200
            equal(expected.adjust(ws, json.loads(data)["delta"]), json.loads(resp.read())["result"])


def drive(exe, ws, extra):
    expected = StageManager()
    expected.set_state(ws, background_mode="gray", source="ui", update_anchor=False)
    client = StageIPCClient(ws, timeout=5)
    proc = subprocess.Popen([str(exe), "--workspace", str(ws.root), "--offscreen-stage"])
    hwnd = None
    timings = []
    try:
        hwnd = wait_for(lambda: find_window(proc.pid))
        wait_for(client.is_alive)
        equal(expected.snapshot(), client.stage_get())
        idle = measure(proc.pid)

        def step(data, *, adjust=True, source="mcp"):
            rev = expected.snapshot()["revision"]
            t = time.perf_counter()
            if adjust:
                actual = client.stage_adjust(data, source=source, expected_revision=rev)
            else:
                actual = client.stage_set(**data, source=source, expected_revision=rev)
            timings.append((time.perf_counter()-t)*1000)
            if adjust:
                result = expected.adjust(ws, data, source=source)
            else:
                result = expected.set_state(ws, **data, source=source)
            equal(result, actual, str(data))
            assert not list(ws.root.glob(".canvas-*.tmp")), "Unexpected editor attachment"
            assert json.loads((ws.root / ".stage_ipc.json").read_bytes())["pid"] == proc.pid

        step({"yaw": 180 - expected.snapshot()["camera_summary"]["yaw"], "roll": -180, "pitch": 180})
        step({"pitch": -180, "yaw": -540, "roll": 540})
        step({"fov": 9.5, "focal_mm": 38.5, "extent": .125, "target_delta": [-.1, .00235, -.037]})
        step({"left_eye_open": .37, "right_eye_open": .9, "gaze_mode": "camera"})
        step({"gaze_mode": "target", "gaze_offset": [.1, -.15, .5]})
        step({"gaze_mode": "straight", "right_eye_open": 1.0})
        step({"jaw_angle": 10.12356, "left_eye_open": 0, "right_eye_open": 0, "gaze_mode": "camera"})
        step({"jaw_angle": 45, "right_eye_open": .3})
        step({"jaw_angle": -80, "left_eye_open": .7, "gaze_mode": "straight"})
        step({"head_rot": [5., 2., 1.], "neck_rot": [-2.75, .3, 4.2], "jaw_angle": 14.})
        step({"detail_marks": ["Lips", "NoseAndEar", "Eyelids", "HairVolume", "Nails"]})
        step({"detail_marks": []})
        step({"dna": "base_male"})
        step({"model": "half_body", "detail_marks": ["GarmentEdges", "hand"]})
        step({"model": "full_body", "jaw_angle": 14.5, "head_rot": [-8., 16., -9.]})
        step({"model": "hand", "detail_marks": ["Nails", "FingerPad"]}, source="ui")
        rev = expected.snapshot()["revision"]
        post(hwnd, 0x100, ord("R"))
        wait_for(lambda: client.stage_get()["revision"] == rev + 1)
        equal(expected.reset_to_anchor(ws), client.stage_get())
        step({"model": "portrait", "dna": "base_female", "left_eye_open": .5, "right_eye_open": .7})
        step({"show_layers": ["Structure", "Planes"], "hide_layers": ["Planes"], "layer_opacity": {"Perspective": .4}})
        step({"stroke_scale": .5, "layer_visibility": {"Perspective": False}, "pen_visibility": {"Guides": False},
              "export_preset": "png", "background_mode": "transparent"}, adjust=False)
        for profile in VIEW_PROFILES:
            step({"view_profile": profile, "stroke_scale": 2.5, "background_mode": "gray"})
        for lens in ANGLES:
            step({"lens": lens, "lock_subject_size": False, "yaw": -212.375})
            step({"lens": lens})  # Reselect after orbiting, including orthographic lenses.
            if lens not in ("orthographic", "isometric"):
                step({"distance": .012, "fov": .25})
            step({"lock_subject_size": True, "extent_scale": 1.05})
        step({"yaw": 3.25, "left_eye_open": 0., "jaw_angle": 17.5, "gaze_mode": "camera",
              "head_rot": [-5.1, 12.75, 2.5], "neck_rot": [8., -10., 0.]}, source="ui")
        rev = expected.snapshot()["revision"]
        post(hwnd, 0x100, ord("R"))
        wait_for(lambda: client.stage_get()["revision"] == rev + 1)
        equal(expected.reset_to_anchor(ws), client.stage_get())
        rng = random.Random(619)
        for _ in range(extra):
            step({"yaw": rng.uniform(-360, 360), "pitch": rng.uniform(-85, 85),
                  "roll": rng.uniform(-360, 360), "extent_scale": rng.uniform(.97, 1.03),
                  "layer_opacity": {rng.choice(GUIDE_LAYERS): rng.random()}})
        fragmented_update(ws, client, expected)
        rev = expected.snapshot()["revision"]

        def competing_write(_):
            try:
                return StageIPCClient(ws).stage_adjust({"pitch": 1.5}, expected_revision=rev)
            except LoomCastError as e:
                assert e.code == CONFLICT_OR_EXISTS and e.details["current_revision"] == rev+1
                return None

        with ThreadPoolExecutor(8) as pool:
            replies = list(pool.map(competing_write, range(8)))
        assert replies.count(None) == 7
        equal(expected.adjust(ws, {"pitch": 1.5}), client.stage_get())
        return {"requests": len(timings), "conflicts": 7, "fragmented": True, "idle_mib": idle,
                "final_mib": measure(proc.pid), "median_ms": statistics.median(timings),
                "p95_ms": statistics.quantiles(timings, n=20)[18], "first_ms": timings[0]}
    finally:
        if proc.poll() is None and hwnd:
            post(hwnd, 0x10)
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=5)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("exe", type=Path)
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--extra", type=int, default=128)
    args = cli.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-controls-") as directory:
        result = drive(args.exe.resolve(strict=True), Workspace(directory), args.extra)
    print(result)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
