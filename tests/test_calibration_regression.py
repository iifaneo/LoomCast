"""Public regressions. No private artwork, sibling repositories or network required."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

import pytest

from loomcast.core import GUIDE_LAYERS, compile_projection, load_builtin_dna
from loomcast.core.details import available
from loomcast.errors import LoomCastError
from loomcast.services import fit_check, fit_solve
from loomcast.stage.calculation import format_summary, landmark_hint
from loomcast.stage.calibration_options import COMMON_LANDMARKS, MOUTH_CORNERS
from loomcast.stage.portable import validate_calibration_catalog
from loomcast.stage.state import StageManager
from loomcast.workspace import Workspace


EXAMPLES = Path(__file__).resolve().parents[1] / "docs/examples/synthetic_character_calibration"


def sample(name="step1_jaw_and_nose"):
    return json.loads((EXAMPLES / (name + ".json")).read_bytes())


@pytest.mark.parametrize("character", ["base_female", "base_male"])
@pytest.mark.parametrize("details", [[], available("portrait")], ids=["plain", "details"])
def test_menu_and_measurement_anchors_are_independent_of_drawing_layers(tmp_path, character, details):
    dna = load_builtin_dna(character)
    view = sample()["views"][0]
    view["scene"]["detail_marks"] = details
    ir, snapshot = compile_projection(*view["size"], view["scene"], dna, measure_visibility=True)
    pins = snapshot["projection"]["anchors"]
    assert GUIDE_LAYERS == ("Perspective", "Structure", "Planes")
    assert ir["layers"] == list(GUIDE_LAYERS)
    assert {s["layer"] for s in ir["strokes"]} == set(GUIDE_LAYERS)
    assert not {s["pen"] for s in ir["strokes"]} & {"Markers", "DetailMarkers", "EyeCorners"}
    assert "MouthCorner" not in COMMON_LANDMARKS and set(MOUTH_CORNERS) <= set(COMMON_LANDMARKS)
    assert not set(COMMON_LANDMARKS).difference(pins)
    view["check"] = {key: list(pins[key]["screen"]) for key in MOUTH_CORNERS}
    assert view["check"]["LeftMouthCorner"][0] < view["check"]["RightMouthCorner"][0]
    result = fit_check(Workspace(tmp_path), character, [view], "corners", write_output=False)
    assert result["errors_px"]["check"]["comparable"] == 2
    assert result["errors_px"]["check"]["max_after_px"]["error"] < 1e-7
    for name in MOUTH_CORNERS:
        xy, hint = landmark_hint(dna, view["scene"], view["size"], name)
        assert xy == pytest.approx(view["check"][name])
        assert "front" in hint and "mirror" in hint


def test_catalog_rejects_legacy_name_and_service_explains_selection(tmp_path):
    catalog = tmp_path / "calibration.json"
    catalog.write_text(json.dumps({"landmarks": COMMON_LANDMARKS}), encoding="utf-8")
    validate_calibration_catalog(tmp_path)
    catalog.write_text(json.dumps({"landmarks": [*COMMON_LANDMARKS, "MouthCorner"]}), encoding="utf-8")
    with pytest.raises(ValueError, match="Calibration menu"):
        validate_calibration_catalog(tmp_path)
    view = sample()["views"][0]
    view["check"] = {"MouthCorner": [422, 700]}
    with pytest.raises(LoomCastError, match="LeftMouthCorner or RightMouthCorner"):
        fit_check(Workspace(tmp_path), "base_female", [view], "legacy", write_output=False)


def test_hidden_unknown_and_reference_only_are_distinct(tmp_path):
    dna = load_builtin_dna("base_female")
    front, side, _ = sample()["views"]
    assert "Unknown landmark" in landmark_hint(dna, front["scene"], front["size"], "Unknown")[1]
    assert "Reference only" in landmark_hint(dna, front["scene"], front["size"], "LeftEarRoot")[1]
    for yaw, far in [(90, "LeftMouthCorner"), (-90, "RightMouthCorner")]:
        side["scene"]["camera"]["yaw"] = yaw
        assert "Occluded" in landmark_hint(dna, side["scene"], side["size"], far)[1]
        side["register"] = {far: [480, 680]}
        res = fit_check(Workspace(tmp_path), "base_female", [side], "blocked", write_output=False)
        assert res["errors_px"]["register"]["comparable"] == 0
        assert "Registration 0/1 · No comparable points" in format_summary(res)


def test_old_full_preset_drops_only_retired_settings(tmp_path):
    manager = StageManager()
    data = manager.extract_preset_data("full")
    data["layer_visibility"].update(Markers=True, Structure=False)
    data["layer_opacity"].update(Markers=0.9, Planes=0.42)
    data["pen_visibility"].update(Markers=False, EyeCorners=True, DetailMarkers=False, Guides=False)
    original = deepcopy(data)
    result = manager.apply_preset(Workspace(tmp_path), {"scope": "full", "data": data})
    assert data == original
    assert result["layer_visibility"] == {"Perspective": True, "Structure": False, "Planes": True}
    assert result["layer_opacity"] == {"Perspective": 1.0, "Structure": 1.0, "Planes": 0.42}
    assert len(result["pen_visibility"]) == 9 and not result["pen_visibility"]["Guides"]
    data["layer_visibility"]["Unknown"] = True
    with pytest.raises(LoomCastError, match="Unknown layer"):
        manager.apply_preset(Workspace(tmp_path), {"scope": "full", "data": data})


def test_starmist_three_rounds_and_transparent_export(tmp_path):
    template = load_builtin_dna("base_female")
    workflow = runpy.run_path(str(EXAMPLES / "run_example.py"))["run_workflow"]
    result = workflow(tmp_path / "isolated")
    assert not result["audit_unverified"]
    assert all(result[f"step{step}_max_check_px"]["error"] < 0.5 for step in (1, 2, 3))
    assert load_builtin_dna("base_female") == template
    layers = Path(result["export_dir"]) / "layers"
    assert sorted(path.name for path in layers.glob("*.svg")) == ["01-Perspective.svg", "02-Structure.svg", "03-Planes.svg"]


@pytest.mark.parametrize("filename,error", [
    ("step1_jaw_and_nose", 0.0006),
    ("step1_yaw86", 8.8836),
    ("step1_yaw86_register", 8.8836),
])
def test_public_side_views_and_unchanged_fit(tmp_path, filename, error):
    data = sample(filename)
    ws = Workspace(tmp_path)
    result = fit_solve(ws, "base_female", data["views"], data["adjust"], "sample", write_output=False)
    stats = result["errors_px"]
    assert stats == result["report"]["errors_px"]
    assert stats["check"]["max_after_px"]["error"] == pytest.approx(error, abs=.0001)
    assert stats["used"]["comparable"] == 3
    if filename.endswith("_register"):
        assert "Registration 5/5 · View 2 · RightTragus off by 18.24 px" in format_summary(result)
        assert stats["register"]["max_after_px"]["error"] == pytest.approx(18.2383, abs=.0001)
        data["views"][1]["scene"]["camera"]["yaw"] = 90
        fixed = fit_solve(ws, "base_female", data["views"], data["adjust"], "fixed", write_output=False)
        assert fixed["errors_px"]["register"]["max_after_px"]["error"] < .0001
        assert fixed["errors_px"]["check"]["max_after_px"]["error"] < .001
    else:
        assert "Registration" not in format_summary(result)
    assert not list(ws.dna_dir.glob("*.json"))
