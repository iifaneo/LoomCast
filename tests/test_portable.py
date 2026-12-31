"""Cross-process stage state, including transient controls and malformed input."""
import io
import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from loomcast.stage.portable import HEADER, MAGIC, MAX_META, encode, read_request, write_packet
from loomcast.stage.state import StageManager
from loomcast.workspace import Workspace


def packet(raw):
    return HEADER.pack(MAGIC, len(raw), 0) + raw


@pytest.mark.parametrize("data", [
    b"", b"LC04", HEADER.pack(b"LC03", 2, 0) + b"{}",
    HEADER.pack(MAGIC, MAX_META + 1, 0), HEADER.pack(MAGIC, 2, 1) + b"{}",
    packet(b"[]"), packet(b"{}")[:-1], packet(b"{}") + b"x", packet(b"\xff"),
    packet(b'{"a":1e400}'), packet(b'{"a":NaN}'), packet(b'{"a":"\\udfff"}'),
    packet(b'{"x":' + b"[" * 65 + b"]" * 65 + b"}"),
])
def test_reject_broken_request(data):
    with pytest.raises(ValueError):
        read_request(io.BytesIO(data))


def test_packet_limits_and_manual_pen_reset(tmp_path):
    ws = Workspace(tmp_path)
    manager = StageManager()
    anchor = manager.set_state(ws, pen_visibility={"BackLines": False, "EyeOpening": False},
                               layer_opacity={"Planes": .66}, background_mode="checker")
    assert anchor["view_profile"] is None
    manager.adjust(ws, {"yaw": 13, "view_profile": "eye_study"}, source="ui")
    stream = io.BytesIO()
    write_packet(stream, manager.session())
    stream.seek(0)
    resumed = StageManager.resume(ws, **read_request(stream))
    assert resumed.session() == manager.session()
    reset = resumed.reset_to_anchor(ws)
    for key, val in anchor.items():
        if key not in ("revision", "updated_at", "source"):
            assert reset[key] == val
    assert reset["revision"] == anchor["revision"] + 2
    with pytest.raises(ValueError):
        write_packet(io.BytesIO(), {"oversize": "x" * MAX_META})
    with pytest.raises(ValueError):
        write_packet(io.BytesIO(), {"opacity": float("nan")})


@pytest.fixture
def editor(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from loomcast.ui.window import LoomCastWindow
    from loomcast.ui.drafts import collect

    app = QApplication.instance() or QApplication([])
    ws = Workspace(tmp_path / "Sp ace 🎨")
    windows = []

    def open_window(previous=None):
        if previous is None:
            window = LoomCastWindow(ws, StageManager())
        else:
            drafts = json.loads(encode(collect(previous)))
            session = json.loads(encode(previous.manager.session()))
            settings = dict(previous._settings, hud_visible=False)
            previous.close()
            window = LoomCastWindow(ws, StageManager.resume(ws, **session),
                                    resumed_settings=settings, resumed_drafts=drafts)
        windows.append(window)
        window.show()
        app.processEvents()
        return window

    yield open_window
    for window in windows:
        window.close()
    app.processEvents()


def test_stale_notification_ignored(editor):
    window = editor()
    prev = window.manager.snapshot()
    newest = window.manager.adjust(window.workspace, {"yaw": 30})
    window._on_stage_updated(newest)
    window._on_stage_updated(prev)
    assert window.canvas._state == newest


def test_unfinished_drafts_do_not_pin_editor_or_leak_into_settings(editor, tmp_path):
    from loomcast.ui.drafts import collect

    w = editor()
    w.toggle_hud()
    w.hud.link_eyes_chk.setChecked(False)
    w.hud.pen_toggle_btn.setChecked(True)
    w.hud.toggle_layer_solo("Structure")
    w.hud.tabs.setCurrentIndex(3)
    w.hud.presets_panel.name_edit.setText("Draft name")
    w.hud.presets_panel.desc_edit.setText("Only in this session")
    w.hud.presets_panel.filter_combo.setCurrentIndex(1)
    w.hud.presets_panel.pinned_chk.setChecked(True)
    w.toggle_hud()
    w.toggle_export_bar()
    w.export_bar.fmt_checks["psd"].setChecked(False)
    w.export_bar.scale_combo.setCurrentIndex(1)
    w.export_bar.transparent_chk.setChecked(False)
    w.toggle_export_bar()
    w.toggle_calibration()
    panel = w.calibration_panel
    panel.add_view_from_current_stage()
    path = tmp_path / "Private reference.png"
    Image.new("RGB", (800, 960), "#ec5d33").save(path)
    panel.load_reference_image(path)
    panel.add_pin("NoseTip", 155.5, 7, sigma=0.8)
    panel.add_pin("LeftEyeCorners", 0, 18, group="check")
    panel.pins_list.setCurrentRow(1)
    panel.sigma_spin.setValue(2.4)
    panel.ref_op_slider.setValue(36)
    panel.dest_edit.setText("Half-finished name")
    panel.adjust_edit.setPlainText('{"unfinished":')
    panel.pin_name_combo.setCurrentText("Custom point")
    w.toggle_calibration()
    assert not w.has_active_panels() and not panel._image_cache and w.canvas._ref_image is None
    saved = json.loads(encode(collect(w)))
    w = editor(w)
    assert w._hud is None and w._calibration_panel is None and w._export_bar is None
    assert collect(w) == saved
    w = editor(w)
    text = (w.workspace.root / ".ui_settings.json").read_text("utf-8")
    assert not any(s in text for s in ("Draft name", "Private reference", "Half-finished name", "Custom point"))
    w.toggle_calibration()
    assert w.canvas._ref_image is not None and w.canvas._ref_opacity == .36
    assert w.calibration_panel.dest_edit.text() == "Half-finished name"
    assert w.canvas._calibration_pins["NoseTip"]["xy"] == (155.5, 7)
    w.toggle_calibration()
    w.toggle_hud()
    w.toggle_export_bar()
    assert collect(w) == saved
    w.hud.toggle_layer_solo("Structure")
    assert all(w.manager.snapshot()["layer_visibility"].values())
    Image.new("RGB", (800, 800)).save(path)
    w.toggle_calibration()
    assert w.canvas._ref_image is None
    assert w.calibration_panel._current_view()["size"] == [800, 960]
    assert "NoseTip" in w.canvas._calibration_pins


def test_fit_roundtrip_keeps_preview_and_verified_writeback(editor):
    from PySide6.QtWidgets import QFileDialog

    w = editor()
    w.toggle_calibration()
    path = Path("docs/examples/synthetic_character_calibration/step1_jaw_and_nose.json").resolve()
    with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "JSON")):
        w.calibration_panel._import_measurements()
    w.calibration_panel.run_solve()
    sig = w.calibration_panel._last_fit_sig
    preview = w.canvas._preview_dna_override
    assert sig is not None and preview
    w.toggle_calibration()
    assert w.canvas._preview_dna_override is None
    w = editor(w)
    w.toggle_calibration()
    assert w.calibration_panel._last_fit_sig == sig
    assert w.canvas._preview_dna_override == preview
    assert w.calibration_panel.apply_changes_to_dna("Write after restore")["applied_count"] > 0


@pytest.mark.parametrize("group", ["observed", "register", "check"])
@pytest.mark.parametrize("side", ["LeftMouthCorner", "RightMouthCorner"])
def test_legacy_mouth_corner_roundtrip(editor, tmp_path, group, side):
    from PySide6.QtWidgets import QFileDialog
    from loomcast.stage.calculation import view_payload

    w = editor()
    w.toggle_calibration()
    panel = w.calibration_panel
    view = view_payload(panel._views)[0]
    view["scene"]["camera"].update(yaw=0, pitch=0)
    values = [457.123456789, 653.987654321] + ([.123456] if group == "observed" else [])
    view[group] = {"MouthCorner": values}
    old, out = tmp_path / "old.json", tmp_path / "new.json"
    original = encode({"views": [view]})
    old.write_bytes(original)
    with patch.object(panel, "_ask_corner", return_value=side) as ask:
        panel._import_measurements(old)
        ask.assert_called_once()
    assert panel._current_view()[group] == {side: values}
    with patch.object(QFileDialog, "getSaveFileName", return_value=(str(out), "JSON")):
        panel._export_measurements()
    assert json.loads(out.read_bytes())["views"][0][group] == {side: values}
    panel._clear_current_pins()
    panel._import_measurements(out)
    assert panel._current_view()[group] == {side: values}
    assert panel.run_check()["errors_px"][group]["comparable"] == 1
    assert old.read_bytes() == original


def test_legacy_conflict_cancel_and_explicit_choices(editor, tmp_path):
    from copy import deepcopy
    from loomcast.stage.calculation import view_payload

    w = editor()
    w.toggle_calibration()
    panel = w.calibration_panel
    panel.add_pin("Glabella", 400, 300)
    original = deepcopy(panel._views)
    original_state = w.manager.snapshot()
    view = view_payload(original)[0]
    view["observed"]["MouthCorner"] = [400, 500, .45555]
    view["check"] = {"RightMouthCorner": [600, 500]}
    path = tmp_path / "old.json"
    path.write_bytes(encode({"views": [view, view]}))
    for answers in ([None], ["RightMouthCorner", None], ["LeftMouthCorner", "RightMouthCorner", None]):
        with patch.object(panel, "_ask_corner", side_effect=answers):
            panel._import_measurements(path)
        assert panel._views == original and w.manager.snapshot() == original_state
    with patch.object(panel, "_ask_corner", side_effect=["RightMouthCorner", "Keep imported corner", "RightMouthCorner", "Keep existing RightMouthCorner"]):
        panel._import_measurements(path)
    first, second = panel._views
    assert first["observed"]["RightMouthCorner"] == [400, 500, .45555] and not first["check"]
    assert second["check"] == {"RightMouthCorner": [600, 500]} and "RightMouthCorner" not in second["observed"]
    assert all("MouthCorner" not in v["observed"] for v in panel._views)


def test_qt_selection_overlay_and_three_side_view_summaries(editor):
    from loomcast.stage.calculation import format_summary

    w = editor()
    if w.ui_language != "en":
        w.toggle_language()
    w.toggle_calibration()
    panel = w.calibration_panel
    folder = Path(__file__).resolve().parents[1] / "docs/examples/synthetic_character_calibration"
    for filename in ("step1_jaw_and_nose", "step1_yaw86", "step1_yaw86_register"):
        panel._import_measurements(folder / (filename + ".json"))
        assert len(panel._views) == 3
        assert all({"yaw", "pitch", "roll"} <= v["scene"]["camera"].keys() for v in panel._views)
        for operation in (panel.run_check, panel.run_solve):
            result = operation()
            summary = panel.result_box.toPlainText()
            assert summary == format_summary(result)
            assert result["errors_px"] == result["report"]["errors_px"]
            assert ("Registration 5/5 · View 2 · RightTragus off by 18.24 px" in summary) == filename.endswith("_register")
    panel.preview_chk.setChecked(False)
    w.canvas.apply_stage_state(w.manager.snapshot())
    panel.pin_name_combo.setCurrentText("LeftMouthCorner")
    left = w.canvas._landmark_xy
    panel.pin_name_combo.setCurrentText("RightMouthCorner")
    right = w.canvas._landmark_xy
    assert left and right and left[0] != right[0] and "mirror" in panel.landmark_hint.text()
    assert all(stroke["layer"] != "Markers" for stroke in w.canvas._current_ir["strokes"])
    for width in (620, 1060):
        w.resize(width, 760)
        if width == 1060:
            w.toggle_hud()
        scale, ox, oy, *_ = w.canvas._viewport_transform()
        for xy in (left, right):
            x = ox + scale * xy[0]
            assert panel.geometry().right() + 10 < x < w.width() - 10
            if width == 1060:
                assert x + 10 < w.hud.geometry().left()
    w.toggle_calibration()
    assert w.canvas.contentsRect() == w.canvas.rect()
    assert w.canvas._landmark_xy is None
