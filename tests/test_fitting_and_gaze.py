"""v0.3 tests: 5 core fitting parity cases vs D:\\AI-painting, 7 anti-coupling rules, overlays, and offline HTML atlas."""
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re
import sys

from PIL import Image
import pytest

from legacy_reference import canonical, legacy

from loomcast.core.dna import OPTIONAL_NODES, load_builtin_dna
from loomcast.core.eyes import SOLID_ANGLE
from loomcast.core.lids import LID_ANGLES, LID_CONTROLS
from loomcast.errors import (
    CONFLICT_OR_EXISTS,
    COUPLING_VIOLATION,
    ILL_CONDITIONED_FIT,
    SANDBOX_VIOLATION,
    VALIDATION_ERROR,
    LoomCastError,
)
from loomcast.render.atlas_exporter import ATLAS_ANGLES, archive_fields, glossary, portrait
from loomcast.services import fit_check, fit_core, fit_gaze, fit_solve, generate_atlas, prepare_views, project_views
from loomcast.workspace import Workspace

AI_PAINTING_ROOT = Path(r"D:\AI-painting")
SKILL_DIR = AI_PAINTING_ROOT / ".agents" / "skills" / "fit-head-neck-dna"
DEPTH, UPPER, LOWER = LID_CONTROLS
CONFIG = dict(version=1, dpi=144, review_every=4)


def _load_source_fit():
    if not SKILL_DIR.is_dir():
        pytest.skip("D:\\AI-painting fit-head-neck-dna skill not found")
    src = str(AI_PAINTING_ROOT)
    if src not in sys.path:
        sys.path.insert(0, src)
    spec = spec_from_file_location("ai_painting_fit_ref", SKILL_DIR / "scripts" / "fit.py")
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _view(yaw=0, pitch_target=0, opening=1, gaze=None):
    scene = dict(
        version=1,
        model="portrait",
        pose={"Head": {"position": [0, 0, 0]}, "Neck": {"rotation": [0, 0, 0]}},
        camera=dict(lens="orthographic", yaw=yaw, target=[0, -0.1, 0], extent=1.5),
        gaze={"target": [0, pitch_target, 3.7]} if gaze is None else gaze,
        expression={"RightEyeOpenness": opening},
    )
    return dict(size=[960, 1200], scene=scene, observed={"Glabella": [480, 491, 1]})


def _observe(dna, row, *names, sigma=0.03):
    ws_dummy = Workspace(Path.cwd() / ".work" / "dummy_obs_ws")
    pins = project_views(dna, prepare_views(ws_dummy, [row]))[0]["anchors"]
    row["observed"] = {name: [*pins[name]["screen"], sigma] for name in names}
    for name in names:
        assert pins[name]["in_frame"] and not pins[name]["blocked_by"], f"Simulated point is hidden · {name}"
    return row


def _legacy_archive():
    dna = load_builtin_dna("base_female")
    for key in OPTIONAL_NODES:
        del dna["nodes"][key]
    for key in LID_ANGLES:
        del dna["nodes"][key]
    dna["nodes"].update({
        "Eye.UpperLidPeak": [0.47, 0.203, 0.084],
        "Eye.LowerLidLow": [0.56, -0.112, 0.067],
        "Eye.ClosedPoint": [0.51, -0.04, 0.07],
    })
    return dna


def _load_doc_cases():
    if not SKILL_DIR.is_dir():
        pytest.skip("D:\\AI-painting skill docs not found")
    meas_text = (SKILL_DIR / "references" / "measurements.md").read_text(encoding="utf-8")
    eyes_text = (SKILL_DIR / "references" / "eyes.md").read_text(encoding="utf-8")
    meas_cases = [json.loads(b) for b in re.findall(r"```json\s*(.*?)\s*```", meas_text, re.S)]
    eyes_cases = [json.loads(b) for b in re.findall(r"```json\s*(.*?)\s*```", eyes_text, re.S)]
    return canonical(meas_cases), canonical(eyes_cases)


def _assert_reports_close(lc_report: dict, src_report: dict, tol: float = 1e-6):
    assert set(lc_report["changes"].keys()) == set(src_report["changes"].keys())
    for k in lc_report["changes"]:
        a = lc_report["changes"][k]["after"]
        b = src_report["changes"][k]["after"]
        if isinstance(a, list):
            for av, bv in zip(a, b, strict=True):
                assert abs(av - bv) < tol, f"{k}: {a} vs {b}"
        else:
            assert abs(a - b) < tol, f"{k}: {a} vs {b}"
    for i, (lv, sv) in enumerate(zip(lc_report["views"], src_report["views"], strict=True), 1):
        assert lv["points"].keys() == sv["points"].keys()
        for name in lv["points"]:
            la, sa = lv["points"][name]["after_px"], sv["points"][name]["after_px"]
            if sa is None:
                assert la is None
            else:
                assert abs(la - sa) < tol, f"view {i} {name}: {la} vs {sa}"


# ── 5 Core Parity Cases vs D:\AI-painting ─────────────────────────────────

def test_parity_5_core_fitting_cases(tmp_path):
    src_fit = _load_source_fit()
    meas_cases, eyes_cases = _load_doc_cases()
    ws = Workspace(tmp_path / "ws")
    base = load_builtin_dna("base_female")

    def reference(case, adjust):
        views = src_fit.views_for(legacy(case["views"]), SKILL_DIR, CONFIG, None)
        return canonical(src_fit.fit(legacy(base), list(views), legacy(adjust)))

    # 1. Jaw turn 3-view (with estimated CheekSplit excluded)
    jaw = next(c for c in meas_cases if "Head.JawAngle[0]" in c.get("adjust", {}))
    jaw_with_est = deepcopy(jaw)
    jaw_with_est["views"][1]["observed"]["RightCheekSplit"] = [100, 200, 0.01]
    lc_jaw = fit_core(base, prepare_views(ws, jaw_with_est["views"]), jaw_with_est["adjust"])
    src_jaw = reference(jaw_with_est, jaw_with_est["adjust"])
    _assert_reports_close(lc_jaw, src_jaw)
    assert lc_jaw["views"][1]["points"]["RightCheekSplit"]["excluded_before"] == "Estimated projection"
    assert not lc_jaw["views"][1]["points"]["RightCheekSplit"]["used"]

    # 2. Eye globe & iris 3-view (known gaze)
    eye_case = next(c for c in eyes_cases if "Eye.RadiusRatio" in c.get("adjust", {}))
    lc_eye = fit_core(base, prepare_views(ws, eye_case["views"]), eye_case["adjust"])
    src_eye = reference(eye_case, eye_case["adjust"])
    _assert_reports_close(lc_eye, src_eye)

    # 3. Unknown gaze + iris chained fit
    gaze_case = next(c for c in eyes_cases if any(v.get("fit_gaze") for v in c["views"]))
    lc_gaze = fit_core(base, prepare_views(ws, gaze_case["views"]), gaze_case["adjust"])
    src_gaze = reference(gaze_case, gaze_case["adjust"])
    _assert_reports_close(lc_gaze, src_gaze)
    assert lc_gaze["gaze_calibration"][0]["fitted"]
    for a, b in zip(lc_gaze["gaze_calibration"][0]["after"]["target"], src_gaze["gaze_calibration"][0]["after"]["target"]):
        assert abs(a - b) < 1e-6

    # 4. Orthographic neck cross-section fit
    neck_case = next(c for c in meas_cases if "Neck.SemiAxes[0]" in c.get("adjust", {}))
    lc_neck = fit_core(base, prepare_views(ws, neck_case["views"]), neck_case["adjust"])
    src_neck = reference(neck_case, neck_case["adjust"])
    _assert_reports_close(lc_neck, src_neck)

    # 5. Scalp thickness interval head-height fit
    head_case = next(c for c in meas_cases if "Head.OuterCanthus[0]" in c.get("adjust", {}))
    crown_case = deepcopy(head_case)
    crown_case["views"][0]["crown"]["basis"] = "Estimated from inner hair contour"
    crown_case["views"][0]["crown"]["sigma_px"] = 6.0
    crown_adjust = {"Head.SemiAxes[1]": 0.08}
    lc_crown = fit_core(base, prepare_views(ws, crown_case["views"]), crown_adjust)
    src_crown = reference(crown_case, crown_adjust)
    _assert_reports_close(lc_crown, src_crown)


# ── Binocular 3-DoF Gaze Inversion ────────────────────────────────────────

def test_fit_gaze_binocular_vergence_and_check_ignores_gaze(tmp_path):
    ws = Workspace(tmp_path / "ws")
    base = load_builtin_dna("base_female")
    true_target = [2.5, -0.4, 14.0]
    row_true = _view(yaw=12, gaze={"target": true_target})
    _observe(base, row_true, "LeftIrisCenter", "RightIrisCenter", sigma=0.2)
    row_input = deepcopy(row_true)
    row_input["scene"]["gaze"] = {}

    chk = fit_check(ws, "base_female", [{**row_input, "fit_gaze": True}], "gaze_chk")
    assert chk["gaze_calibration"] == []
    assert chk["gaze_after"] == []

    res = fit_gaze(ws, "base_female", [row_input], "gaze_3dof", vergence=True)
    assert res["gaze_calibration"][0]["fitted"] is True
    assert res["gaze_calibration"][0]["vergence_fitted"] is True
    assert res["errors_px"]["used"]["max_after_px"]["error"] < 0.2


# ── 7 Anti-Coupling Hard Red Lines (COUPLING_VIOLATION) ───────────────────

def test_seven_coupling_red_lines(tmp_path):
    ws = Workspace(tmp_path / "ws")
    base = load_builtin_dna("base_female")
    views = prepare_views(ws, [_view(yaw=30)])

    # Rule 1: bare head + hair mixed
    with pytest.raises(LoomCastError) as exc:
        fit_core(base, views, {"Head.NoseTip[2]": 0.05, "Hair.CrownVolume[1]": 0.04})
    assert exc.value.code == COUPLING_VIOLATION

    # Rule 2: crown sigma_px + Head.SemiAxes[1] + Head.Crown
    v_crown = prepare_views(ws, [{
        **_view(yaw=0),
        "crown": {"outer": [480, 69], "inward": [0, 1], "range_px": [50, 62], "basis": "ref", "sigma_px": 5},
    }])
    with pytest.raises(LoomCastError) as exc:
        fit_core(base, v_crown, {"Head.SemiAxes[1]": 0.05, "Head.Crown[1]": 0.02})
    assert exc.value.code == COUPLING_VIOLATION

    # Rule 3: Head.EyeSocket + Eye.RadiusRatio / Eye.RecessionRatio
    for peer in ("Eye.RadiusRatio", "Eye.RecessionRatio"):
        with pytest.raises(LoomCastError) as exc:
            fit_core(base, views, {"Head.EyeSocket[1]": 0.02, peer: 0.05})
        assert exc.value.code == COUPLING_VIOLATION

    # Rule 4: Eye.OuterCanthusDepthRatio + Head.OuterCanthus / Head.InnerCanthus / Head.EyeSocket / Eye.RadiusRatio / Eye.RecessionRatio
    for peer in ("Head.OuterCanthus[0]", "Head.InnerCanthus[0]", "Head.EyeSocket[1]", "Eye.RadiusRatio", "Eye.RecessionRatio"):
        with pytest.raises(LoomCastError) as exc:
            fit_core(base, views, {DEPTH: 0.2, peer: 0.03})
        assert exc.value.code == COUPLING_VIOLATION

    # Rule 5: Eye.UpperLidFollowRatio + Eye.UpperLidPlaneAngle / LowerLid pair
    for ctrl, ang in ((UPPER, LID_ANGLES[0]), (LOWER, LID_ANGLES[1])):
        with pytest.raises(LoomCastError) as exc:
            fit_core(base, views, {ctrl: 0.2, ang: 4.0})
        assert exc.value.code == COUPLING_VIOLATION

    # Rule 6: Eye.LidCrease + Eye.UpperLidPlaneAngle / Eye.UpperLidFollowRatio
    for peer in (LID_ANGLES[0], UPPER):
        with pytest.raises(LoomCastError) as exc:
            fit_core(base, views, {"Eye.LidCrease[1]": 0.04, peer: 0.2})
        assert exc.value.code == COUPLING_VIOLATION

    # Rule 7: fit_gaze views cannot solve Head.EyeSocket or Eye.RadiusRatio / Eye.RecessionRatio
    row_gaze = _observe(base, _view(yaw=20), "RightIrisCenter", sigma=0.2)
    row_gaze["fit_gaze"] = True
    v_gaze = prepare_views(ws, [row_gaze])
    with pytest.raises(LoomCastError) as exc:
        fit_core(base, v_gaze, {"Head.EyeSocket[0]": 2.0})
    assert exc.value.code == COUPLING_VIOLATION

    with pytest.raises(LoomCastError) as exc:
        fit_core(base, v_gaze, {"Eye.RadiusRatio": 0.1})
    assert exc.value.code == COUPLING_VIOLATION


# ── Ill-Conditioned, Optional Defaults, Legacy, Overlay, Sandbox ──────────

def test_ill_conditioned_fit_error(tmp_path):
    ws = Workspace(tmp_path / "ws")
    base = load_builtin_dna("base_female")
    row = _observe(base, _view(yaw=0), "NoseTip", sigma=0.5)
    with pytest.raises(LoomCastError) as exc:
        fit_solve(ws, "base_female", [row], {"Head.NoseTip[2]": 0.08}, "ill_nose")
    assert exc.value.code == ILL_CONDITIONED_FIT


def test_omitted_optional_controls_and_legacy_archive(tmp_path):
    ws = Workspace(tmp_path / "ws")
    minimal = load_builtin_dna("base_female")
    for k in OPTIONAL_NODES:
        del minimal["nodes"][k]
    target = deepcopy(minimal)
    target["nodes"][DEPTH] = 0.79
    row = _observe(target, _view(yaw=32, pitch_target=-0.9), "RightOuterCanthus")
    report = fit_core(minimal, prepare_views(ws, [row]), {DEPTH: 0.3})
    assert set(report["changes"]) == {DEPTH}
    assert report["changes"][DEPTH]["before"] is None
    assert report["changes"][DEPTH]["effective_before"] == 1.0
    assert abs(report["changes"][DEPTH]["after"] - 0.79) < 1e-4

    legacy = _legacy_archive()
    rep_leg = fit_core(legacy, prepare_views(ws, [_view()]), {})
    assert rep_leg["eye_calibration"]["after"]["model"] == "legacy"
    assert rep_leg["eye_calibration"]["after"]["solid_angle_sr"] == legacy["nodes"][SOLID_ANGLE]
    with pytest.raises(LoomCastError) as exc:
        fit_core(legacy, prepare_views(ws, [_view()]), {LID_ANGLES[0]: 2.0})
    assert exc.value.code == VALIDATION_ERROR


def test_overlay_rendering_and_ref_dir_sandbox(tmp_path):
    outside_dir = tmp_path / "outside_refs"
    outside_dir.mkdir()
    img_path = outside_dir / "ref.png"
    Image.new("RGB", (960, 1200), (245, 245, 245)).save(img_path)

    ws_blocked = Workspace(tmp_path / "ws_blocked")
    row = {**_view(), "image": str(img_path)}
    with pytest.raises(LoomCastError) as exc:
        fit_check(ws_blocked, "base_female", [row], "blocked_run", render_overlay=True)
    assert exc.value.code == SANDBOX_VIOLATION

    ws_ok = Workspace(tmp_path / "ws_ok", allow_ref_dirs=[outside_dir])
    res = fit_check(ws_ok, "base_female", [row], "allowed_run", render_overlay=True)
    assert len(res["overlays"]) == 1
    out_png = Path(res["overlays"][0]["path"])
    assert out_png.is_file()
    assert out_png.read_bytes() != img_path.read_bytes()

    # Mismatched image size fails before creating report dir
    bad_img = outside_dir / "bad.png"
    Image.new("RGB", (100, 100), "white").save(bad_img)
    with pytest.raises(LoomCastError) as exc:
        fit_check(ws_ok, "base_female", [{**_view(), "image": str(bad_img)}], "bad_size_run", render_overlay=True)
    assert exc.value.code == VALIDATION_ERROR
    assert not (ws_ok.reports_dir / "bad_size_run").exists()


# ── Offline Interactive HTML Landmark Atlas ───────────────────────────────

def test_atlas_exporter_and_service(tmp_path):
    ws = Workspace(tmp_path / "atlas_ws")
    res = generate_atlas(ws, out_name="default_atlas")
    html_path = Path(res["path"])
    assert html_path.is_file()
    assert res["characters"] == ["base_female", "base_male"]
    assert res["field_count"] == 95
    assert set(res["angles"]) == set(ATLAS_ANGLES.keys())
    text = html_path.read_text(encoding="utf-8")
    assert "<!--projection-data-->" not in text
    assert "Krita" not in text

    # Duplicate out_name rejected with CONFLICT_OR_EXISTS
    with pytest.raises(LoomCastError) as exc:
        generate_atlas(ws, out_name="default_atlas")
    assert exc.value.code == CONFLICT_OR_EXISTS

    # Verify ear-block layer & color + closed-eye pin parity directly from portrait()
    fields, levels, _ = glossary()
    data = portrait(load_builtin_dna("base_female"), fields, levels)
    side_paths = data["views"]["Profile"]["paths"]
    for side in ("Left", "Right"):
        assert [(layer, color) for key, layer, _, color, *_ in side_paths if key == side + "EarBlock"] == [
            ("Planes", "#DC5413")
        ]
    for angle, opened in data["views"].items():
        closed = data["closed"][angle]
        for side in ("Left", "Right"):
            assert closed["eyes"][side]["openness"] == 0
            for suffix in ("UpperLidPeak", "LowerLidLow"):
                assert closed["pins"][side + suffix][:2] == closed["pins"][side + "ClosedPoint"][:2]

    # Legacy archive works read-only
    legacy = _legacy_archive()
    leg_fields = archive_fields(fields, legacy["nodes"])
    leg_data = portrait(legacy, leg_fields, levels)
    assert leg_data["legacy"] is True


def test_bundled_fitting_skill_mirror_and_examples(tmp_path):
    root = Path(__file__).resolve().parents[1]
    assets_skill = root / "src" / "loomcast" / "assets" / "skills" / "fit-head-neck-dna"
    mirror_skill = root / ".agents" / "skills" / "fit-head-neck-dna"
    atlas_landmarks = root / "src" / "loomcast" / "assets" / "atlas" / "landmarks.md"

    rel_files = (
        "SKILL.md",
        "references/fitting.md",
        "references/eyes.md",
        "references/measurements.md",
        "references/landmarks.md",
    )
    forbidden = (
        "paint.ps1", "projects/", "project.json", "dna_local", "Krita", "bridge/",
        "library/README", "books read", "books plate", "Head and hand sketches", "Jaw angle and cheek planes.png",
        "drawing/dna.py", "drawing/lids.py", "drawing/eyes.py", "drawing/aperture.py",
        "drawing/guides/", "drawing/models.py", "drawing/neck.py", "drawing/node_fields.json",
        r"D:\AI-painting", "codex-primary-runtime",
    )

    for rel in rel_files:
        p_asset = assets_skill / rel
        p_mirror = mirror_skill / rel
        assert p_asset.is_file(), f"Missing {p_asset}"
        assert p_mirror.is_file(), f"Missing {p_mirror}"
        assert p_asset.read_bytes() == p_mirror.read_bytes(), f"Mirror mismatch: {rel}"
        text = p_asset.read_text(encoding="utf-8")
        assert "\x07" not in text and "\x0c" not in text
        for tok in forbidden:
            assert tok not in text, f"Forbidden legacy token {tok!r} in {rel}"

    # All headings and table rows in skill landmarks.md match atlas/landmarks.md
    def _structure_lines(path: Path) -> list[str]:
        return [
            line for line in path.read_text(encoding="utf-8").splitlines()
            if line.startswith("## ") or line.startswith("| ")
        ]

    assert _structure_lines(assets_skill / "references" / "landmarks.md") == _structure_lines(atlas_landmarks)

    # Every embedded JSON simulation example in eyes.md & measurements.md runs through fit_core
    ws = Workspace(tmp_path / "skill_examples_ws")
    base = load_builtin_dna("base_female")
    total_examples = 0
    for md_rel in ("references/eyes.md", "references/measurements.md"):
        md_text = (assets_skill / md_rel).read_text(encoding="utf-8")
        blocks = re.findall(r"```json\s*(.*?)\s*```", md_text, re.S)
        assert blocks, f"No JSON blocks found in {md_rel}"
        for raw in blocks:
            case = json.loads(raw)
            res = fit_core(base, prepare_views(ws, case["views"]), case.get("adjust", {}))
            assert "errors_px" in res
            total_examples += 1
    assert total_examples == 5
