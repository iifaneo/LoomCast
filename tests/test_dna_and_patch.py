"""Tests for DNA CRUD, legacy migration, optimistic locking, sandbox, compare, presets, and FOV math."""
from copy import deepcopy
import math
import pytest

from loomcast.core import (
    NODE_NAMES,
    OPTIONAL_NODES,
    builtin_catalog,
    focal_mm_to_fov,
    fov_to_focal_mm,
    load_builtin_dna,
    make_scene,
)
from loomcast.errors import CONFLICT_OR_EXISTS, READONLY_BUILTIN, SANDBOX_VIOLATION, VALIDATION_ERROR, LoomCastError
from loomcast.services import (
    dna_compare,
    dna_copy,
    dna_get,
    dna_list,
    dna_patch,
    dna_validate,
    preset_delete,
    preset_get,
    preset_list,
    preset_save,
)
from loomcast.workspace import Workspace


def test_builtin_dna_schema_counts():
    assert set(builtin_catalog()) >= {"base_female", "base_male"}
    assert len(NODE_NAMES) == 223
    assert len(OPTIONAL_NODES) == 3
    for name in ("base_female", "base_male"):
        dna = load_builtin_dna(name)
        assert len(dna["nodes"]) == 226


def test_fov_focal_mm_roundtrip():
    for mm in (16.0, 24.0, 35.0, 50.0, 85.0, 135.0):
        fov = focal_mm_to_fov(mm)
        assert math.isclose(fov_to_focal_mm(fov), mm, rel_tol=1e-9)
    assert round(focal_mm_to_fov(16.0), 1) == 73.7
    assert round(focal_mm_to_fov(50.0), 1) == 27.0


def test_dna_validate_and_legacy_migration(tmp_path):
    ws = Workspace(tmp_path / "ws")
    ok = dna_validate(ws, name="base_female")
    assert ok["valid"] is True
    assert ok["field_count"] == 226
    assert ok["required_count"] == 223
    assert ok["optional_count"] == 3

    # Build a legacy DNA inline copy using retired Eye.IrisRadiusRatio & Head.JawCorner
    legacy = deepcopy(load_builtin_dna("base_female"))
    r = legacy["nodes"]["Eye.RadiusRatio"]
    legacy["nodes"].pop("Eye.IrisSolidAngle")
    legacy["nodes"]["Eye.IrisRadiusRatio"] = r * 0.45
    legacy["nodes"]["Head.JawCorner"] = [0, 0, 0]
    res = dna_validate(ws, data=legacy)
    assert res["valid"] is True
    assert "converted:Eye.IrisRadiusRatio->Eye.IrisSolidAngle" in res["migrated_keys"]
    assert "removed:Head.JawCorner" in res["migrated_keys"]
    assert res["warnings"]

    # Invalid DNA
    bad = deepcopy(load_builtin_dna("base_female"))
    bad["nodes"]["Head.SemiAxes"][0] = -1.0
    res_bad = dna_validate(ws, data=bad)
    assert res_bad["valid"] is False
    assert res_bad["errors"]


def test_dna_copy_patch_optimistic_lock_and_readonly(tmp_path):
    ws = Workspace(tmp_path / "ws")

    # Readonly builtin rejected
    with pytest.raises(LoomCastError) as exc_ro:
        dna_patch(ws, "base_female", [{"key": "Head.SideCut", "expected_before": 0.7, "after": 0.72}])
    assert exc_ro.value.code == READONLY_BUILTIN

    with pytest.raises(LoomCastError) as exc_cov:
        dna_copy(ws, "base_female", "base_male")
    assert exc_cov.value.code == READONLY_BUILTIN

    # Copy succeeds and resets calibration
    copied = dna_copy(ws, "base_female", "Azure")
    assert copied["name"] == "Azure"
    assert copied["calibration"] == "uncalibrated"

    items = dna_list(ws)
    assert any(i["name"] == "Azure" and i["source"] == "workspace" for i in items)

    cur = dna_get(ws, "Azure", keys=["Head.SemiAxes", "Head.SideCut"])
    assert cur["returned_fields"] == 2
    old_half = cur["nodes"]["Head.SemiAxes"]
    new_half = [old_half[0] * 1.05, old_half[1], old_half[2]]

    # Conflict on stale expected_before
    with pytest.raises(LoomCastError) as exc_cf:
        dna_patch(ws, "Azure", [{"key": "Head.SemiAxes", "expected_before": [1, 1, 1], "after": new_half}])
    assert exc_cf.value.code == CONFLICT_OR_EXISTS

    # Constraint violation leaves file unchanged
    with pytest.raises(LoomCastError) as exc_val:
        dna_patch(ws, "Azure", [{"key": "Head.SemiAxes", "expected_before": old_half, "after": [-1, 1, 1]}])
    assert exc_val.value.code == VALIDATION_ERROR
    assert dna_get(ws, "Azure", keys=["Head.SemiAxes"])["nodes"]["Head.SemiAxes"] == old_half

    # Valid patch writes atomically
    patched = dna_patch(
        ws,
        "Azure",
        [{"key": "Head.SemiAxes", "expected_before": old_half, "after": new_half}],
        description="Widen cheeks by 5%",
    )
    assert patched["applied_count"] == 1
    assert dna_get(ws, "Azure", keys=["Head.SemiAxes"])["nodes"]["Head.SemiAxes"] == new_half

    # Compare base_female with Azure
    scene = make_scene("portrait", "two_point", 960, 1200)
    cmp = dna_compare(ws, "base_female", "Azure", scene, [960, 1200])
    assert cmp["node_changes"] == ["Head.SemiAxes"]
    assert cmp["landmarks"]
    assert cmp["landmarks"][0]["shift_px"] > 0


def test_sandbox_violation_protection(tmp_path):
    ws = Workspace(tmp_path / "ws")
    with pytest.raises(LoomCastError) as exc:
        ws.safe_path("..", "escape.json")
    assert exc.value.code == SANDBOX_VIOLATION

    outside = tmp_path / "secret.png"
    outside.write_bytes(b"secret")
    with pytest.raises(LoomCastError) as exc_ref:
        ws.resolve_ref_file(str(outside))
    assert exc_ref.value.code == SANDBOX_VIOLATION

    allowed_dir = tmp_path / "refs"
    allowed_dir.mkdir()
    ref_file = allowed_dir / "ref.png"
    ref_file.write_bytes(b"ok")
    ws_ref = Workspace(tmp_path / "ws", allow_ref_dirs=[allowed_dir])
    assert ws_ref.resolve_ref_file(str(ref_file)) == ref_file.resolve()


def test_presets_crud(tmp_path):
    ws = Workspace(tmp_path / "ws")
    cam_data = {"camera": {"lens": "wide", "yaw": 35, "pitch": -15, "fov": 65}}
    saved = preset_save(ws, "Dynamic low angle", "camera_only", cam_data, description="Test preset", pinned=True)
    assert saved["name"] == "Dynamic low angle"
    assert saved["pinned"] is True

    with pytest.raises(LoomCastError) as exc_dup:
        preset_save(ws, "Dynamic low angle", "camera_only", cam_data)
    assert exc_dup.value.code == CONFLICT_OR_EXISTS

    scene = make_scene("portrait", "two_point", 960, 1200)
    preset_save(ws, "Full setup", "full", {"dna": "base_female", "scene": scene})
    preset_save(ws, "Upper body pose", "camera_and_pose", {"camera": scene["camera"], "pose": scene["pose"]})

    all_items = preset_list(ws)
    assert len(all_items) == 3
    assert all_items[0]["name"] == "Dynamic low angle"  # pinned first
    assert len(preset_list(ws, scope="full")) == 1
    assert len(preset_list(ws, pinned_only=True)) == 1
    assert preset_get(ws, "Dynamic low angle")["data"] == cam_data

    # Overwrite works
    preset_save(ws, "Dynamic low angle", "camera_only", {"camera": {"lens": "telephoto", "yaw": 12}}, overwrite=True)
    assert preset_get(ws, "Dynamic low angle")["data"]["camera"]["lens"] == "telephoto"

    deleted = preset_delete(ws, "Dynamic low angle")
    assert deleted["deleted"] is True
    assert len(preset_list(ws)) == 2


def test_dna_patch_concurrent_threads_and_example_safety(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path
    import runpy
    from threading import Barrier

    # LC-01: run_example.py refuses to overwrite or rmtree existing non-empty directory
    target = tmp_path / "existing_out"
    target.mkdir()
    marker = target / "keep.txt"
    marker.write_text("keep", encoding="utf-8")
    ex_main = runpy.run_path(str(Path("docs/examples/synthetic_character_calibration/run_example.py").resolve()))["main"]
    with pytest.raises(FileExistsError):
        ex_main(["--out", str(target)])
    assert marker.read_text(encoding="utf-8") == "keep"

    # LC-03: concurrent dna_patch on same key -> 1 ok + 1 conflict; disjoint keys -> 2 ok and both kept
    ws = Workspace(tmp_path / "conc_ws")
    for disjoint in (False, True):
        name = f"conc_{int(disjoint)}"
        dna_copy(ws, "base_female", name)
        before = dna_get(ws, name)["nodes"]
        keys = ("Head.SemiAxes", "Head.NoseTip" if disjoint else "Head.SemiAxes")
        targets = [[before[k][0] + 0.001 * (i + 1), *before[k][1:]] for i, k in enumerate(keys)]
        bar = Barrier(2, timeout=10)

        def apply(i):
            bar.wait()
            try:
                dna_patch(ws, name, [{"key": keys[i], "expected_before": before[keys[i]], "after": targets[i]}])
                return "ok"
            except LoomCastError as exc:
                return exc.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(apply, (0, 1)))
        saved = dna_get(ws, name)["nodes"]
        if disjoint:
            assert replies == ["ok", "ok"]
            assert saved[keys[0]] == targets[0] and saved[keys[1]] == targets[1]
        else:
            assert sorted(replies) == ["CONFLICT_OR_EXISTS", "ok"]
            winner = replies.index("ok")
            assert saved[keys[0]] == targets[winner]
