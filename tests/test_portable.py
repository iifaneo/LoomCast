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
    anchor = manager.set_state(ws, pen_visibility={"背线": False, "眼角": False},
                               layer_opacity={"定位": .66}, background_mode="checker")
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
    ws = Workspace(tmp_path / "空 格 🎨")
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
    w.hud.toggle_layer_solo("结构")
    w.hud.tabs.setCurrentIndex(3)
    w.hud.presets_panel.name_edit.setText("草稿名字")
    w.hud.presets_panel.desc_edit.setText("只存在会话里")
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
    path = tmp_path / "私有底图.png"
    Image.new("RGB", (800, 960), "#ec5d33").save(path)
    panel.load_reference_image(path)
    panel.add_pin("鼻尖", 155.5, 7, sigma=0.8)
    panel.add_pin("左眼角", 0, 18, group="check")
    panel.pins_list.setCurrentRow(1)
    panel.sigma_spin.setValue(2.4)
    panel.ref_op_slider.setValue(36)
    panel.dest_edit.setText("名字输入一半")
    panel.adjust_edit.setPlainText('{"未完成":')
    panel.pin_name_combo.setCurrentText("手写点")
    w.toggle_calibration()
    assert not w.has_active_panels() and not panel._image_cache and w.canvas._ref_image is None
    saved = json.loads(encode(collect(w)))
    w = editor(w)
    assert w._hud is None and w._calibration_panel is None and w._export_bar is None
    assert collect(w) == saved
    w = editor(w)
    text = (w.workspace.root / ".ui_settings.json").read_text("utf-8")
    assert not any(s in text for s in ("草稿名字", "私有底图", "名字输入一半", "手写点"))
    w.toggle_calibration()
    assert w.canvas._ref_image is not None and w.canvas._ref_opacity == .36
    assert w.calibration_panel.dest_edit.text() == "名字输入一半"
    assert w.canvas._calibration_pins["鼻尖"]["xy"] == (155.5, 7)
    w.toggle_calibration()
    w.toggle_hud()
    w.toggle_export_bar()
    assert collect(w) == saved
    w.hud.toggle_layer_solo("结构")
    assert all(w.manager.snapshot()["layer_visibility"].values())
    Image.new("RGB", (800, 800)).save(path)
    w.toggle_calibration()
    assert w.canvas._ref_image is None
    assert w.calibration_panel._current_view()["size"] == [800, 960]
    assert "鼻尖" in w.canvas._calibration_pins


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
    assert w.calibration_panel.apply_changes_to_dna("恢复后写入")["applied_count"] > 0
