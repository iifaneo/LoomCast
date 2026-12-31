"""Tests for StageManager, Dolly Zoom, IPC security/latency, zero-Qt decoupling, and 60fps WorldGuideCache."""
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

import pytest

from loomcast.core.dna import load_builtin_dna
from loomcast.core.projection import WorldGuideCache
from loomcast.core.scene import camera_settings, make_scene
from loomcast.core.space import focal_mm_to_fov, fov_to_focal_mm
from loomcast.errors import CONFLICT_OR_EXISTS, VALIDATION_ERROR, LoomCastError
from loomcast.services import preset_get, preset_save, preset_update
from loomcast.stage import (
    StageIPCClient,
    StageIPCServer,
    StageManager,
    normalize_orbit_camera,
)
from loomcast.workspace import Workspace


def test_stage_dolly_zoom_and_focal_conversion(tmp_path):
    ws = Workspace(tmp_path / "ws")
    mgr = StageManager()
    s0 = mgr.snapshot(ws)
    assert s0["revision"] == 1
    assert s0["lock_subject_size"] is True
    assert s0["focal_mm"] == pytest.approx(fov_to_focal_mm(34.0), abs=0.05)

    # Change focal_mm with Dolly Zoom locked -> no explicit distance stored
    s1 = mgr.adjust(ws, {"focal_mm": 85.0}, expected_revision=1)
    assert s1["revision"] == 2
    assert s1["scene"]["camera"].get("distance") is None
    assert s1["scene"]["camera"]["fov"] == pytest.approx(focal_mm_to_fov(85.0), abs=0.01)

    # Toggle Dolly Zoom OFF -> distance populated to keep framing continuous
    s2 = mgr.set_state(ws, lock_subject_size=False, expected_revision=2)
    assert s2["lock_subject_size"] is False
    dist_off = s2["scene"]["camera"]["distance"]
    assert dist_off > 0

    # Change focal_mm while unlocked -> distance stays fixed
    s3 = mgr.adjust(ws, {"focal_mm": 24.0})
    assert s3["scene"]["camera"]["distance"] == pytest.approx(dist_off, abs=1e-4)

    # Toggle back ON -> extent recalculated, distance cleared
    s4 = mgr.set_state(ws, lock_subject_size=True)
    assert s4["scene"]["camera"].get("distance") is None
    assert s4["scene"]["camera"]["extent"] > s3["scene"]["camera"]["extent"]

    # Optimistic lock conflict
    with pytest.raises(LoomCastError) as exc_info:
        mgr.adjust(ws, {"yaw": 5.0}, expected_revision=1)
    assert exc_info.value.code == CONFLICT_OR_EXISTS
    assert exc_info.value.details["current_revision"] == s4["revision"]


def test_stage_adjust_deltas_presets_and_reset(tmp_path):
    ws = Workspace(tmp_path / "ws")
    mgr = StageManager()
    s1 = mgr.adjust(
        ws,
        {
            "yaw": 12.0,
            "pitch": -15.0,
            "roll": 5.0,
            "jaw_angle": 10.0,
            "head_rot": [3.0, -5.0, 2.0],
            "neck_rot": [1.0, 2.0, 0.0],
            "left_eye_open": 0.4,
            "right_eye_open": 0.8,
            "gaze_mode": "camera",
            "gaze_offset": [0.5, 0.2, 2.5],
            "view_profile": "eye_study",
            "hide_layers": ["Planes"],
            "occlusion_mode": "dim_occluded",
            "detail_marks": ["Eyelids", "Lips"],
        },
        source="mcp",
    )
    assert s1["scene"]["camera"]["yaw"] == pytest.approx(44.0, abs=0.01)
    assert s1["scene"]["camera"]["pitch"] == pytest.approx(-15.0, abs=0.01)
    assert s1["scene"]["pose"]["Jaw"]["rotation"][0] == pytest.approx(10.0, abs=0.01)
    assert s1["scene"]["expression"]["LeftEyeOpenness"] == pytest.approx(0.4, abs=0.01)
    assert s1["layer_visibility"]["Planes"] is False
    assert s1["view_profile"] == "eye_study"
    assert s1["occlusion_mode"] == "dim_occluded"
    assert s1["scene"]["detail_marks"] == ["Eyelids", "Lips"]

    # Save 3 scopes and verify preset_update rename/pin
    for scope in ("camera_only", "camera_and_pose", "full"):
        thumb = mgr.render_thumbnail_bytes(ws)
        preset_save(ws, f"p_{scope}", scope, mgr.extract_preset_data(scope), thumbnail_bytes=thumb)

    updated = preset_update(ws, "p_full", new_name="Main preset", pinned=True, description="Test")
    assert updated["name"] == "Main preset"
    assert updated["pinned"] is True
    assert updated["thumbnail_path"] is not None

    # Mutate stage manually, then reset to anchor ('mcp')
    mgr.adjust(ws, {"yaw": 40.0}, source="ui")
    reset_state = mgr.reset_to_anchor(ws)
    assert reset_state["scene"]["camera"]["yaw"] == pytest.approx(44.0, abs=0.01)

    # Apply camera_only preset after changing DNA
    mgr.set_state(ws, dna="base_male", source="ui")
    cam_only = preset_get(ws, "p_camera_only")
    applied = mgr.apply_preset(ws, cam_only)
    assert applied["dna"] == "base_male"  # preserved by camera_only
    assert applied["scene"]["camera"]["yaw"] == pytest.approx(44.0, abs=0.01)

    # Apply full preset restores DNA too
    applied_full = mgr.apply_preset(ws, preset_get(ws, "Main preset"))
    assert applied_full["dna"] == "base_female"

    # Ortho lens rejects focal_mm
    mgr.adjust(ws, {"lens": "orthographic"})
    with pytest.raises(LoomCastError) as exc_info:
        mgr.adjust(ws, {"focal_mm": 50.0})
    assert exc_info.value.code == VALIDATION_ERROR


def test_ipc_security_latency_and_crud(tmp_path):
    ws = Workspace(tmp_path / "ws")
    mgr = StageManager()
    server = StageIPCServer(ws, mgr).start()
    try:
        # Unauthorized request must return 401
        opener = build_opener(ProxyHandler({}))
        req = Request(server.url + "/health", method="GET")
        with pytest.raises(HTTPError) as exc:
            opener.open(req, timeout=2.0)
        assert exc.value.code == 401

        client = StageIPCClient(ws)
        assert client.is_alive()

        t0 = time.perf_counter()
        s1 = client.stage_set(view_profile="head_planes", occlusion_mode="dim_occluded")
        dt_ms = (time.perf_counter() - t0) * 1000.0
        assert s1["view_profile"] == "head_planes"
        assert dt_ms < 500.0  # first request may include Windows socket warmup

        # Measure steady-state push latency (< 50 ms budget)
        times = []
        for i in range(5):
            ts = time.perf_counter()
            client.stage_adjust({"yaw": 2.0})
            times.append((time.perf_counter() - ts) * 1000.0)
        assert sum(times) / len(times) < 50.0

        saved = client.preset_save(name="IPC preset", scope="full", overwrite=True)
        assert saved["thumbnail_path"] is not None
        applied = client.preset_apply("IPC preset")
        assert applied["source"] == "preset"

        exported = client.stage_export(formats=["svg_layered", "psd"], out_name="ipc_out")
        assert "svg_layered" in exported["artifacts"] and "psd" in exported["artifacts"]

        with pytest.raises(LoomCastError) as conflict:
            client.stage_adjust({"yaw": 1.0}, expected_revision=1)
        assert conflict.value.code == CONFLICT_OR_EXISTS
    finally:
        server.stop()
    assert not server.discovery_path.exists()


def test_zero_qt_in_headless_modules():
    res = subprocess.run(
        [
            sys.executable,
            "-X",
            "utf8",
            "-c",
            (
                "import sys, loomcast.core.projection, loomcast.services, loomcast.render, loomcast.stage; "
                "assert 'PySide6' not in sys.modules, 'PySide6 leaked into headless imports'"
            ),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert res.returncode == 0


def test_world_guide_cache_meets_60fps_budget():
    dna = load_builtin_dna("base_female")
    scene = make_scene("portrait", "two_point", 960, 1200)
    scene["camera"] = normalize_orbit_camera(scene["camera"])
    cache = WorldGuideCache.build(960, 1200, scene, dna)
    cams = [
        camera_settings({**scene, "camera": {**scene["camera"], "yaw": 32 + i * 3, "pitch": -10 + i}}, {"width": 960, "height": 1200})
        for i in range(25)
    ]
    t0 = time.perf_counter()
    for c in cams:
        ir = cache.project(c, 960, 1200)
        assert len(ir["strokes"]) > 20
    avg_ms = (time.perf_counter() - t0) / len(cams) * 1000.0
    assert avg_ms < 16.0, f"WorldGuideCache avg frame time {avg_ms:.2f}ms exceeds 16ms 60fps budget"


def test_eye_cache_parity_and_fast_settle(tmp_path):
    from loomcast.render import render_png

    dna = load_builtin_dna("base_female")
    size = (640, 800)
    # LC-10: straight, fixed target, and look-at-camera all match cold rebuild after orbiting
    for gaze in (None, {}, {"target": [0.4, 0.2, 4.0]}):
        scene = make_scene("portrait", "two_point", *size)
        if gaze is not None:
            scene["gaze"] = gaze
        old = WorldGuideCache.build(*size, scene, dna)
        for yaw in (32, 0, -28):
            scene_t = make_scene("portrait", "two_point", *size)
            if gaze is not None:
                scene_t["gaze"] = gaze
            scene_t["camera"]["yaw"] = yaw
            fresh = WorldGuideCache.build(*size, scene_t, dna)
            cam = camera_settings(scene_t, {"width": size[0], "height": size[1]})
            left = render_png(old.project(cam, *size)).tobytes()
            right = render_png(fresh.project(cam, *size)).tobytes()
            assert left == right, f"gaze={gaze} yaw={yaw}: warm cache diverged from cold build"

    # LC-19: cached occlusion settle runs well under 100ms
    scene = make_scene("portrait", "two_point", 960, 1200)
    cache = WorldGuideCache.build(960, 1200, scene, dna)
    cam = camera_settings(scene, {"width": 960, "height": 1200})
    t0 = time.perf_counter()
    settled = cache.project(cam, 960, 1200, occlusion_mode="dim_occluded")
    settle_ms = (time.perf_counter() - t0) * 1000.0
    assert any(s["occluded"] for s in settled["strokes"])
    assert settle_ms < 100.0, f"Cached settle took {settle_ms:.1f}ms (>100ms budget)"


def test_stage_concurrency_validation_and_presets(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    ws = Workspace(tmp_path / "stage_qa")
    mgr = StageManager()

    # LC-14: concurrent unversioned adjust keeps all 6 increments
    start_yaw = mgr.snapshot(ws)["scene"]["camera"]["yaw"]
    bar = Barrier(6, timeout=10)

    def bump(_):
        bar.wait()
        return mgr.adjust(ws, {"yaw": 1.0})

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(bump, range(6)))
    assert mgr.snapshot(ws)["scene"]["camera"]["yaw"] == pytest.approx(start_yaw + 6.0, abs=1e-4)

    # LC-15: invalid pose, gaze inside eyeball, and misspelled delta keys are rejected without bumping revision
    rev0 = mgr.snapshot(ws)["revision"]
    bad_scene = mgr.snapshot(ws)["scene"]
    bad_scene["pose"]["Head"]["rotation"] = [10.0]
    with pytest.raises(LoomCastError) as exc_pose:
        mgr.set_state(ws, scene=bad_scene)
    assert exc_pose.value.code == VALIDATION_ERROR
    assert mgr.snapshot(ws)["revision"] == rev0

    bad_gaze = mgr.snapshot(ws)["scene"]
    bad_gaze["gaze"] = {"target": [0.0, 0.0, 0.0]}
    with pytest.raises(LoomCastError) as exc_gaze:
        mgr.set_state(ws, scene=bad_gaze)
    assert exc_gaze.value.code == VALIDATION_ERROR
    assert mgr.snapshot(ws)["revision"] == rev0

    with pytest.raises(LoomCastError) as exc_typo:
        mgr.adjust(ws, {"ywa": 10.0})
    assert exc_typo.value.code == VALIDATION_ERROR
    assert mgr.snapshot(ws)["revision"] == rev0

    # LC-24: overwrite preserves description & pinned when unspecified
    preset_save(ws, "keep_meta", "full", mgr.extract_preset_data("full"), description="Important note", pinned=True)
    mgr.adjust(ws, {"yaw": 15.0})
    over = preset_save(ws, "keep_meta", "full", mgr.extract_preset_data("full"), overwrite=True)
    assert over["description"] == "Important note"
    assert over["pinned"] is True

    # LC-25: corrupted preset file does not break preset_list or stage adjustments
    (ws.presets_dir / "broken.json").write_text("{corrupt", encoding="utf-8")
    from loomcast.services import preset_list
    plist = preset_list(ws)
    assert any(p["name"] == "keep_meta" and not p.get("corrupted") for p in plist)
    assert any(p["name"] == "broken" and p.get("corrupted") for p in plist)
    yaw_before = mgr.snapshot(ws)["scene"]["camera"]["yaw"]
    adj_ok = mgr.adjust(ws, {"yaw": 1.0})
    assert adj_ok["scene"]["camera"]["yaw"] == pytest.approx(yaw_before + 1.0, abs=1e-4)


def test_stage_adjust_all_14_lens_presets(tmp_path):
    from loomcast.core.space import ANGLES

    ws = Workspace(tmp_path / "lens_ws")
    mgr = StageManager()
    assert len(ANGLES) == 14

    base_target = [0.25, -0.15, 0.3]
    base_extent = 2.1
    perturbed = {
        "lens": "two_point",
        "target": base_target,
        "extent": base_extent,
        "yaw": 63.5,
        "pitch": -22.0,
        "roll": 14.5,
        "fov": 52.0,
    }
    scene = mgr.snapshot(ws)["scene"]
    scene["camera"] = perturbed
    mgr.set_state(ws, scene=scene, lock_subject_size=True, source="ui")

    expected_fov = {"fisheye": 118.0, "wide": 78.0, "telephoto": 16.0}
    for name, (yaw0, pitch0) in ANGLES.items():
        # Re-perturb before each preset switch to ensure every switch resets yaw/pitch/roll.
        s = mgr.snapshot(ws)["scene"]
        s["camera"] = dict(perturbed)
        mgr.set_state(ws, scene=s, lock_subject_size=True, source="ui")

        res = mgr.adjust(ws, {"lens": name}, source="ui")
        cam = res["scene"]["camera"]
        assert cam["lens"] == name
        assert cam["yaw"] == pytest.approx(yaw0, abs=1e-9)
        assert cam["pitch"] == pytest.approx(pitch0, abs=1e-9)
        assert cam["roll"] == pytest.approx(0.0, abs=1e-9)
        assert cam["target"] == base_target
        assert cam["extent"] == pytest.approx(base_extent, abs=1e-9)
        if name in ("orthographic", "isometric"):
            assert "fov" not in cam
            assert "distance" not in cam
        else:
            assert cam["fov"] == pytest.approx(expected_fov.get(name, 34.0), abs=1e-9)
            assert "distance" not in cam

    # Combined delta: lens preset defaults applied first, then relative deltas overlaid.
    combined = mgr.adjust(ws, {"lens": "low_angle", "yaw": 20.0}, source="mcp")
    assert combined["scene"]["camera"]["lens"] == "low_angle"
    assert combined["scene"]["camera"]["yaw"] == pytest.approx(20.0, abs=1e-9)
    assert combined["scene"]["camera"]["pitch"] == pytest.approx(-32.0, abs=1e-9)
    assert combined["scene"]["camera"]["roll"] == pytest.approx(0.0, abs=1e-9)

    # Unlocked Dolly Zoom mode recomputes distance cleanly on preset switch.
    mgr.set_state(ws, lock_subject_size=False, source="ui")
    unlocked = mgr.adjust(ws, {"lens": "wide"}, source="ui")
    ucam = unlocked["scene"]["camera"]
    assert ucam["yaw"] == pytest.approx(17.0, abs=1e-9)
    assert ucam["pitch"] == pytest.approx(12.0, abs=1e-9)
    assert ucam["roll"] == pytest.approx(0.0, abs=1e-9)
    assert ucam["fov"] == pytest.approx(78.0, abs=1e-9)
    assert ucam["distance"] > 0

    ortho_unlocked = mgr.adjust(ws, {"lens": "isometric"}, source="ui")
    ocam = ortho_unlocked["scene"]["camera"]
    assert ocam["yaw"] == pytest.approx(45.0, abs=1e-9)
    assert ocam["pitch"] == pytest.approx(ANGLES["isometric"][1], abs=1e-9)
    assert "fov" not in ocam
    assert "distance" not in ocam
