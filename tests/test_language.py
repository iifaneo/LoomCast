"""English archives and a reversible language choice across both desktop hosts."""
from copy import deepcopy
import json
import os
from pathlib import Path
import re
from string import Formatter

import pytest

from loomcast.core import identifiers
from loomcast.core.dna import ASSETS_DIR, builtin_catalog, load_builtin_dna
from loomcast.core.guide_styles import GUIDE_LAYERS, GUIDE_PENS, current_display_settings
from loomcast.core.space import ANGLES
from loomcast.errors import LoomCastError, READONLY_BUILTIN
from loomcast.localization import CATALOG_DIR, display_name, label, message, preferred_language
from loomcast.services import dna_copy, dna_get, dna_patch, dna_validate, fit_solve
from loomcast.stage.calculation import format_summary
from loomcast.stage.calibration_options import ADJUST_PRESETS, COMMON_LANDMARKS
from loomcast.stage.state import StageManager
from loomcast.workspace import Workspace

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "docs" / "examples" / "synthetic_character_calibration"
NAMES = identifiers.localized_names()
HAN = re.compile(r"[\u3400-\u9fff]")


def test_all_builtin_nodes_are_english_and_old_archives_still_validate(tmp_path):
    assert set(builtin_catalog()) == {"base_female", "base_male"}
    for name in builtin_catalog():
        data = load_builtin_dna(name)
        assert len(data["nodes"]) == 226
        assert data["character"] == name and data == load_builtin_dna(NAMES[name])
        assert not HAN.search(json.dumps(data, ensure_ascii=False))
        assert all(key.isascii() and key in NAMES for key in data["nodes"])
        legacy = {**data, "character": NAMES[name], "calibration": NAMES["uncalibrated"],
                  "nodes": {NAMES[key]: value for key, value in data["nodes"].items()}}
        saved = deepcopy(legacy)
        result = dna_validate(Workspace(tmp_path), data=legacy)
        assert result["valid"] and result["name"] == name and result["field_count"] == 226
        assert identifiers.archive(legacy) == data and legacy == saved
        legacy["nodes"]["Head.JawAngle"] = data["nodes"]["Head.JawAngle"]
        bad = dna_validate(Workspace(tmp_path), data=legacy)
        assert not bad["valid"] and "Duplicate identifier" in bad["errors"][0]


def test_aliases_are_schema_bound_and_preserve_artist_text(tmp_path):
    ws = Workspace(tmp_path)
    # A valid artist-chosen name can also happen to be the old label for a point.
    artist = NAMES["LeftMouthCorner"]
    archive = load_builtin_dna("base_male")
    archive.update(character=artist, description=artist, references=[artist + ".png"])
    archive["nodes"] = {NAMES[k]: v for k, v in archive["nodes"].items()}
    file = ws.dna_dir / (artist + ".json")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(archive, ensure_ascii=False), encoding="utf-8")
    before = file.read_bytes()
    record = dna_get(ws, artist, keys=[NAMES["Head.JawAngle"]])
    assert record["character"] == record["description"] == artist
    assert record["references"] == archive["references"] and list(record["nodes"]) == ["Head.JawAngle"]
    assert file.read_bytes() == before
    new = dna_copy(ws, NAMES["base_female"], "Studio")
    assert new["source"] == "base_female" and not HAN.search(Path(new["path"]).read_text("utf-8"))
    for reserved in (NAMES["base_female"], "base_male"):
        with pytest.raises(LoomCastError) as error:
            dna_copy(ws, artist, reserved)
        assert error.value.code == READONLY_BUILTIN
    assert identifiers.identifier(NAMES["Head.Section"] + "[2][1]") == "Head.Section[2][1]"
    assert identifiers.identifier(NAMES["Head"] + NAMES["Section"] + "[3]" + NAMES["LeftEnd"]) == "HeadSection[3]LeftEnd"
    assert identifiers.identifier(artist + " file.png") == artist + " file.png"


def test_legacy_layer_commands_use_the_same_three_layers(tmp_path):
    manager, ws = StageManager(), Workspace(tmp_path)
    delta = {"hide_layers": [NAMES["Perspective"], NAMES["Planes"]]}
    original = deepcopy(delta)
    hidden = manager.adjust(ws, delta)
    assert delta == original
    assert hidden["layer_visibility"] == {"Perspective": False, "Structure": True, "Planes": False}
    shown = manager.adjust(ws, {"show_layers": [NAMES["Planes"], "Perspective"]})
    assert shown["layer_visibility"] == {key: True for key in GUIDE_LAYERS}


def test_patch_of_legacy_copy_keeps_notes_and_writes_english_nodes(tmp_path):
    ws = Workspace(tmp_path)
    original = load_builtin_dna("base_female")
    name = "Sketch"
    note = NAMES["Head.JawAngle"]
    path = ws.dna_dir / (name + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    data = dict(original, character=name, calibration=NAMES["uncalibrated"], description=note,
                nodes={NAMES[k]: v for k, v in original["nodes"].items()})
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    before = original["nodes"]["Head.JawAngle"]
    after = [before[0] + 0.01, *before[1:]]
    change = {"key": note, "expected_before": before, "after": after}
    dna_patch(ws, name, [change], calibration=NAMES["calibrated"], references=[note])
    result = json.loads(path.read_bytes())
    assert result["description"] == note and result["references"] == [note]
    assert result["calibration"] == "calibrated"
    assert result["nodes"] == {**original["nodes"], "Head.JawAngle": after}
    saved = path.read_bytes()
    with pytest.raises(LoomCastError):
        dna_patch(ws, name, [change])
    assert path.read_bytes() == saved and load_builtin_dna("base_female") == original


def test_legacy_guide_state_and_layers_are_canonical():
    old = dict(dna=NAMES["base_female"], scene={"model": NAMES["portrait"], "camera": {"lens": NAMES["two_point"]}},
               layer_visibility={NAMES["Markers"]: True, NAMES["Planes"]: False},
               layer_opacity={NAMES["Markers"]: 0.1, NAMES["Perspective"]: 0.2},
               pen_visibility={NAMES["EyeCorners"]: True, NAMES["DetailMarkers"]: True, NAMES["BonePoints"]: False})
    before = deepcopy(old)
    now = current_display_settings(old)
    assert old == before
    assert now == dict(dna="base_female", scene={"model": "portrait", "camera": {"lens": "two_point"}},
                       layer_visibility={"Planes": False}, layer_opacity={"Perspective": 0.2},
                       pen_visibility={"BonePoints": False})
    old["layer_visibility"]["Planes"] = True
    with pytest.raises(ValueError, match="Duplicate identifier"):
        current_display_settings(old)
    ir = {"layers": [NAMES[k] for k in (*GUIDE_LAYERS, "Markers")],
          "strokes": [{"layer": NAMES["Markers"]}, {"layer": NAMES["Planes"], "pen": NAMES["Planes"]}]}
    converted = identifiers.guide_ir(ir)
    assert converted == {"layers": list(GUIDE_LAYERS), "strokes": [{"layer": "Planes", "pen": "Planes"}]}
    assert len(ir["strokes"]) == 2


def test_legacy_measurements_give_the_same_report_without_writing(tmp_path):
    sample = json.loads((EXAMPLES / "step1_yaw86_register.json").read_bytes())
    old = deepcopy(sample)
    for view in old["views"]:
        scene = view["scene"]
        scene["model"] = NAMES[scene["model"]]
        scene["camera"]["lens"] = NAMES[scene["camera"]["lens"]]
        if "pose" in scene:
            scene["pose"] = {NAMES[key]: value for key, value in scene["pose"].items()}
        for group in ("observed", "register", "check"):
            if group in view:
                view[group] = {NAMES[key]: value for key, value in view[group].items()}
    old["adjust"] = {NAMES[key.split("[")[0]] + "[" + key.split("[")[1]: value
                     for key, value in sample["adjust"].items()}
    before = deepcopy(old)
    ws = Workspace(tmp_path)
    a = fit_solve(ws, NAMES["base_female"], old["views"], old["adjust"], "legacy", write_output=False)
    b = fit_solve(ws, "base_female", sample["views"], sample["adjust"], "current", write_output=False)
    assert old == before and a["changes"] == b["changes"] and a["errors_px"] == b["errors_px"]
    assert a["source"] == "base_female"
    assert "View 2 · RightTragus off by 18.24 px" in format_summary(a)
    assert NAMES["RightTragus"] in format_summary(a, "zh") and "18.24 px" in format_summary(a, "zh")
    assert not list(ws.dna_dir.glob("*.json"))


@pytest.mark.parametrize("locale,expected", [("zh_CN", "zh"), ("zh-Hant-TW", "zh"), ("en_GB", "en"),
                                             ("fr_FR", "en"), ("", "en")])
def test_startup_language(locale, expected):
    assert preferred_language(None, locale) == preferred_language("auto", locale) == expected
    assert preferred_language("zh", locale) == "zh"
    assert preferred_language("en", locale) == "en"


def test_language_catalogs_cover_controls_and_keep_slots():
    for key in (*GUIDE_LAYERS, *GUIDE_PENS, *COMMON_LANDMARKS, *ANGLES, *ADJUST_PRESETS,
                "portrait", "hand", "half_body", "full_body", "base_female", "base_male"):
        assert HAN.search(label(key, "zh")), key
        assert not HAN.search(display_name(key, "en")), key
    messages = json.loads((CATALOG_DIR / "zh_messages.json").read_bytes())
    for source, translated in messages.items():
        def slots(template):
            return {int(field) for _, field, _, _ in Formatter().parse(template) if field is not None}
        assert slots(source) == slots(translated), source
    assert message("View of London", "zh") == "View of London"
    assert message("Saved preset “Camera”", "zh").count("Camera") == 1
    assert message("Loaded reference Camera.png", "zh").endswith("Camera.png")
    assert "LeftMouthCorner" not in message("Keep existing LeftMouthCorner", "zh")
    assert message("Check failed. Unknown landmark. Check the anchor name", "zh").isascii() is False


def test_english_assets_and_skill_mirror():
    for root in (ASSETS_DIR / "dna", ASSETS_DIR / "schema", ASSETS_DIR / "guides", ASSETS_DIR / "skills",
                 ASSETS_DIR / "atlas", EXAMPLES):
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix not in (".md", ".html", ".json", ".py", ".yaml"):
                continue
            assert path.name.isascii()
            if path.name != "README.md":
                assert not HAN.search(path.read_text("utf-8")), path
    folder = ASSETS_DIR / "skills" / "fit-head-neck-dna"
    for file in folder.rglob("*.md"):
        relative = file.relative_to(folder)
        assert file.read_bytes() == (ROOT / ".agents" / "skills" / folder.name / relative).read_bytes()


def test_editor_switch_keeps_drafts_selection_and_fit(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from loomcast.ui.i18n import select, selection
    from loomcast.ui.theme import load_ui_settings, save_ui_settings
    from loomcast.ui.window import LoomCastWindow

    app = QApplication.instance() or QApplication([])
    ws = Workspace(tmp_path)
    save_ui_settings(ws, {"language": "en", "geometry": [0, 0, 980, 900]})
    manager = StageManager()
    win = LoomCastWindow(ws, manager)
    try:
        win.show()
        win.toggle_hud()
        win.toggle_calibration()
        win.toggle_export_bar()
        app.processEvents()
        panel, hud = win.calibration_panel, win.hud
        panel._import_measurements(EXAMPLES / "step1_yaw86_register.json")
        select(panel.pin_name_combo, "LeftMouthCorner")
        select(panel.pin_group_combo, "register")
        hud.tabs.setCurrentIndex(2)
        presets = hud.presets_panel
        presets.name_edit.setText("Camera")
        presets.desc_edit.setText(NAMES["RightMouthCorner"] + " artist note")
        panel.dest_edit.setText("Camera")
        app.processEvents()
        result = panel.run_solve()
        signature, candidate = panel._last_fit_sig, panel._candidate_dna
        assert signature and candidate
        state = manager.snapshot(ws)
        lens = hud.lens_combo.currentData()
        win.language_btn.click()
        app.processEvents()
        assert win.ui_language == "zh" and win.language_btn.text() == "EN"
        assert hud.tabs.currentIndex() == 2 and hud.tabs.tabText(1) == label("Layers", "zh")
        assert hud.lens_combo.currentData() == lens
        assert hud.dna_combo.currentData() == "base_female" and hud.dna_combo.currentText() == NAMES["base_female"]
        assert panel.pin_name_combo.currentText() == NAMES["LeftMouthCorner"]
        assert selection(panel.pin_name_combo) == "LeftMouthCorner"
        assert selection(panel.pin_group_combo) == "register"
        assert panel.result_box.toPlainText() == format_summary(result, "zh")
        assert panel._last_fit_sig == signature and panel._candidate_dna is candidate
        assert manager.snapshot(ws) == state
        assert panel.dest_edit.text() == presets.name_edit.text() == "Camera"
        assert presets.desc_edit.text() == NAMES["RightMouthCorner"] + " artist note"
        assert win.export_bar.fmt_checks["svg_split"].text() == label("Split SVG", "zh")
        panel.pin_name_combo.setEditText("PartlyTyped")
        panel.adjust_edit.setPlainText('{"partial":')
        win.activateWindow()
        app.processEvents()
        QTest.keyClick(win, Qt.Key.Key_L, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        app.processEvents()
        assert win.ui_language == "en"
        assert panel.pin_name_combo.currentText() == "PartlyTyped"
        assert panel.adjust_edit.toPlainText() == '{"partial":'
        assert manager.snapshot(ws) == state
        win.toggle_calibration()
        win.resize(300, 740)
        for mode in ("en", "zh"):
            if mode != win.ui_language:
                win.toggle_language()
            app.processEvents()
            for bar in (win.toolbar, win.export_bar):
                assert bar.geometry().right() < win.width()
            assert not hud.geometry().intersects(win.export_bar.geometry())
        height = hud.height()
        win.export_bar._close_btn.click()
        app.processEvents()
        assert hud.height() > height
    finally:
        win.close()
        app.processEvents()
    assert load_ui_settings(ws)["language"] == "zh"
    reopened = LoomCastWindow(ws, manager)
    try:
        assert reopened.ui_language == "zh" and reopened.language_btn.text() == "EN"
    finally:
        reopened.close()
