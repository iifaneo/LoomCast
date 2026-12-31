"""Numerical parity tests against D:\\AI-painting, zero-coupling check, and audit baseline."""
from math import dist
from pathlib import Path
import sys
import pytest

from legacy_reference import canonical, legacy

from loomcast.core import builtin_catalog, compile_projection, load_builtin_dna, make_scene
from loomcast.core.details import available
from loomcast.services import dna_audit
from loomcast.workspace import Workspace

AI_PAINTING_ROOT = Path(r"D:\AI-painting")


def test_zero_krita_and_qt_coupling():
    import subprocess

    # Verify in a clean subprocess so pytest collection of test_ui_pureref_stage.py
    # does not pollute sys.modules with PySide6.
    code = (
        "import importlib, sys\n"
        "for mod in ('loomcast.core', 'loomcast.render', 'loomcast.services', 'loomcast.stage', 'loomcast.mcp_server', 'loomcast.cli'):\n"
        "    importlib.import_module(mod)\n"
        "assert not any(n == 'PySide6' or n.startswith('PySide6.') for n in sys.modules), 'PySide6 imported'\n"
        "assert not any(n == 'bridge' or n.startswith('bridge.') for n in sys.modules), 'bridge imported'\n"
    )
    subprocess.run([sys.executable, "-X", "utf8", "-c", code], check=True)


def _load_source_compiler():
    """Import D:\\AI-painting's drawing.workflow in-process only for parity checks."""
    if not AI_PAINTING_ROOT.is_dir():
        pytest.skip("D:\\AI-painting not found")
    src = str(AI_PAINTING_ROOT)
    if src not in sys.path:
        sys.path.insert(0, src)
    from bridge.ai_painting_bridge.layers import LAYOUT
    from drawing.dna import load_dna as src_load_dna
    from drawing.workflow import compile_plan as src_compile_plan
    return LAYOUT, src_load_dna, src_compile_plan


@pytest.mark.parametrize("character", ["base_female", "base_male"])
@pytest.mark.parametrize("model", ["portrait", "hand", "half_body", "full_body"])
@pytest.mark.parametrize("lens", ["two_point", "orthographic", "fisheye", "low_angle"])
def test_projection_parity_with_ai_painting(character, model, lens):
    layout, src_load_dna, src_compile_plan = _load_source_compiler()
    width, height = 960, 1200
    scene = make_scene(model, lens, width, height)
    scene["detail_marks"] = available(model)
    if model != "hand":
        scene["gaze"] = {}
        scene["expression"] = {"LeftEyeOpenness": 0.4, "RightEyeOpenness": 1.0}
        scene["pose"]["Jaw"] = {"rotation": [10, 0, 0]}

    cfg = dict(version=1, width=width, height=height, dpi=144, review_every=4, layout=layout)
    src_dna = src_load_dna(legacy(character))
    src_plan, src_snap = src_compile_plan(cfg, legacy(scene), src_dna, measure_visibility=True)
    src_plan, src_snap = canonical(src_plan), canonical(src_snap)

    lc_dna = load_builtin_dna(character)
    lc_ir, lc_snap = compile_projection(width, height, scene, lc_dna, measure_visibility=True)

    src_anchors = src_snap["projection"]["anchors"]
    lc_anchors = lc_snap["projection"]["anchors"]
    assert set(src_anchors.keys()) == set(lc_anchors.keys())

    for key in src_anchors:
        sa, la = src_anchors[key], lc_anchors[key]
        assert sa["in_frame"] == la["in_frame"], f"{key} in_frame mismatch"
        assert sa["blocked_by"] == la["blocked_by"], f"{key} blocked_by mismatch"
        assert abs(sa["depth"] - la["depth"]) < 1e-9, f"{key} depth mismatch"
        if sa["screen"] is None:
            assert la["screen"] is None
        else:
            err = dist(sa["screen"], la["screen"])
            assert err < 1e-6, f"{key} screen error {err} px >= 1e-6"

    src_strokes = [
        (s["layer"], s["note"], [[p[0], p[1]] for p in s["points"]])
        for s in src_plan["steps"]
        if s["op"] == "stroke" and s["layer"] != "Markers"  # Retired in v0.4.4.
    ]
    lc_strokes = [(s["layer"], s["part"], s["points"]) for s in lc_ir["strokes"]]
    assert len(src_strokes) == len(lc_strokes)
    for idx, (ss, ls) in enumerate(zip(src_strokes, lc_strokes)):
        assert ss[0] == ls[0] and ss[1] == ls[1], f"stroke {idx} metadata mismatch"
        assert len(ss[2]) == len(ls[2]), f"stroke {idx} ({ss[1]}) vertex count mismatch"
        for p0, p1 in zip(ss[2], ls[2]):
            assert dist(p0, p1) < 1e-4, f"stroke {idx} ({ss[1]}) point mismatch {p0} vs {p1}"


@pytest.mark.parametrize("character", ["base_female", "base_male"])
def test_builtin_dna_audit_zero_unverified(tmp_path, character):
    assert character in builtin_catalog()
    ws = Workspace(tmp_path / "ws")
    res = dna_audit(ws, character)
    assert res["fields"] == 226
    assert res["unverified"] == [], f"Unverified fields for {character}: {res['unverified']}"
