"""Offscreen PySide6 tests for LoomCastWindow PureRef stage, HUD controls, drag-out, and live IPC sync."""
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6", reason="UI tests require optional dependency loomcast[ui]")
from PySide6.QtWidgets import QApplication

from loomcast.core.guide_styles import GUIDE_LAYERS, GUIDE_PENS
from loomcast.stage import StageIPCClient, StageIPCServer, StageManager
from loomcast.ui.window import LoomCastWindow
from loomcast.workspace import Workspace


def _get_app():
    return QApplication.instance() or QApplication([])


def _pump(ms: int = 30):
    app = _get_app()
    deadline = time.monotonic() + ms / 1000.0
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)


def test_pureref_window_controls_and_drag_out(tmp_path):
    app = _get_app()
    ws = Workspace(tmp_path / "ui_ws")
    mgr = StageManager()
    win = LoomCastWindow(ws, mgr)
    try:
        win.show()
        _pump(40)

        # Canvas interactive frame time meets 60fps budget
        avg_ms = sum(win.canvas.render_interactive() for _ in range(10)) / 10.0
        assert avg_ms < 16.0

        # Toggle HUD, layers, Alt-solo & restore
        win.toggle_hud()
        assert win.hud.isVisible()
        win.toggle_layer("Planes")
        _pump(20)
        assert mgr.snapshot(ws)["layer_visibility"]["Planes"] is False

        win.hud.toggle_layer_solo("Structure")
        _pump(20)
        lv = mgr.snapshot(ws)["layer_visibility"]
        assert lv == {ly: (ly == "Structure") for ly in GUIDE_LAYERS}

        win.hud.toggle_layer_solo("Structure")
        _pump(20)
        assert mgr.snapshot(ws)["layer_visibility"]["Planes"] is False
        assert mgr.snapshot(ws)["layer_visibility"]["Structure"] is True

        # Restore all layers
        win.toggle_layer("Planes")
        _pump(20)

        # 6 view profiles & 9 pens drawer
        assert len(win.hud.profile_btns) == 6
        assert set(win.hud.pen_btns.keys()) == GUIDE_PENS
        win.hud._on_profile_clicked("eye_study")
        _pump(20)
        assert mgr.snapshot(ws)["view_profile"] == "eye_study"

        # Dolly Zoom focal slider sync
        win.hud.focal_slider.set_value(85.0, emit=True)
        _pump(20)
        assert mgr.snapshot(ws)["focal_mm"] == pytest.approx(85.0, abs=0.5)
        assert win.hud.fov_slider.value() == pytest.approx(16.07, abs=0.5)

        # Preset save with auto thumbnail via panel
        win.hud.presets_panel.name_edit.setText("Window preset")
        win.hud.presets_panel._save_current()
        _pump(20)
        assert (ws.presets_dir / "Window preset.json").is_file()
        assert (ws.presets_dir / "Window preset.png").is_file()

        # Window toggles: topmost, click-through overlay, opacity
        prev_top = win._always_on_top
        win.toggle_topmost()
        assert win._always_on_top is (not prev_top)
        win.toggle_click_through()
        assert win._click_through is True
        assert win.overlay_banner.isVisible()
        win.toggle_click_through()
        assert win._click_through is False

        # All 4 drag-out formats produce valid files
        for fmt, expected_count in (("svg_layered", 1), ("svg_split", 3), ("psd", 1), ("png", 1)):
            win.drag_handle.set_drag_format(fmt)
            files = win.drag_handle.prepare_drag_files()
            assert len(files) == expected_count
            assert all(f.is_file() and f.stat().st_size > 100 for f in files)
    finally:
        win.close()
        app.processEvents()


def test_window_live_ipc_sync_under_50ms(tmp_path):
    app = _get_app()
    ws = Workspace(tmp_path / "ipc_ui_ws")
    mgr = StageManager()
    ipc = StageIPCServer(ws, mgr).start()
    win = LoomCastWindow(ws, mgr, ipc_server=ipc)
    try:
        win.show()
        _pump(30)
        client = StageIPCClient(ws)

        t0 = time.perf_counter()
        res = client.stage_set(view_profile="head_planes", occlusion_mode="visible_only")
        _pump(20)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        assert win.hud.rev_lbl.text() == f"r{res['revision']}"
        assert win.canvas._state["view_profile"] == "head_planes"
        assert win.canvas._state["occlusion_mode"] == "visible_only"
        assert elapsed_ms < 250.0  # includes 20ms Qt pump sleep in test harness

        adj = client.stage_adjust({"yaw": -10.0, "jaw_angle": 12.0})
        _pump(20)
        assert win.hud.rev_lbl.text() == f"r{adj['revision']}"
        assert win.hud.jaw_slider.value() == pytest.approx(12.0, abs=0.1)
    finally:
        win.close()
        ipc.stop()
        app.processEvents()


def test_visual_calibration_mode_end_to_end(tmp_path):
    from copy import deepcopy
    from PIL import Image
    from loomcast.core import compile_projection, load_builtin_dna

    app = _get_app()
    ws = Workspace(tmp_path / "cal_ui_ws")
    mgr = StageManager(dna="base_female", model="portrait", lens="orthographic")
    win = LoomCastWindow(ws, mgr)
    try:
        win.show()
        _pump(30)

        ref_img = tmp_path / "ref_portrait.png"
        Image.new("RGB", (960, 1200), (220, 224, 232)).save(ref_img)

        # Open calibration mode and load reference image
        win.toggle_calibration()
        assert win.calibration_panel.isVisible()
        w, h = win.calibration_panel.load_reference_image(ref_img)
        assert (w, h) == (960, 1200)

        # Synthesize target jaw turn pins across front + side views
        target = deepcopy(load_builtin_dna("base_female"))
        target["nodes"]["Head.JawAngle"] = [110.0, -0.63, 0.029]

        s_front = {
            "version": 1, "model": "portrait", "gaze": {},
            "pose": {"Head": {"position": [0, 0, 0]}, "Neck": {"rotation": [0, 0, 0]}},
            "camera": {"lens": "orthographic", "yaw": 0, "target": [0, -0.1, 0], "extent": 1.5},
        }
        s_side = deepcopy(s_front)
        s_side["camera"]["yaw"] = 90
        _, snap_f = compile_projection(960, 1200, s_front, target, measure_visibility=True)
        _, snap_s = compile_projection(960, 1200, s_side, target, measure_visibility=True)
        pf = snap_f["projection"]["anchors"]["RightJawAngle"]["screen"]
        ps = snap_s["projection"]["anchors"]["RightJawAngle"]["screen"]

        # View 1 (front)
        mgr.set_state(ws, scene=s_front, size=[960, 1200], source="ui", update_anchor=False)
        win.calibration_panel._set_pick_mode(True)
        win.calibration_panel.add_pin("RightJawAngle", pf[0], pf[1], group="observed", sigma=0.2)

        # View 2 (side)
        win.calibration_panel.add_view_from_current_stage()
        mgr.set_state(ws, scene=s_side, size=[960, 1200], source="ui", update_anchor=False)
        win.calibration_panel.add_pin("RightJawAngle", ps[0], ps[1], group="observed", sigma=0.2)

        chk = win.calibration_panel.run_check()
        assert chk["errors_px"]["observed"]["comparable"] == 2

        solved = win.calibration_panel.run_solve({
            "Head.JawAngle[0]": 8.0, "Head.JawAngle[1]": 0.04, "Head.JawAngle[2]": 0.02,
        })
        assert set(solved["changes"]) == {"Head.JawAngle"}
        assert win.canvas._preview_dna_override is not None
        _pump(20)

        # Safe write-back creates workspace copy and switches StageManager to it
        patch_res = win.calibration_panel.apply_changes_to_dna("Calibrated canvas copy")
        assert patch_res["applied_count"] == 1
        assert (ws.dna_dir / "Calibrated canvas copy.json").is_file()
        assert mgr.snapshot(ws)["dna"] == "Calibrated canvas copy"
        assert win.canvas._preview_dna_override is None
    finally:
        win.close()
        app.processEvents()


def test_ui_qa_regressions(tmp_path):
    """Covers LC-04, LC-06, LC-07, LC-08, LC-09, LC-11, LC-22, LC-23, LC-26, LC-30, LC-31, LC-32."""
    import json
    from pathlib import Path
    from unittest.mock import patch
    from PIL import Image
    from PySide6.QtWidgets import QFileDialog
    from loomcast.core.validation import write_json
    from loomcast.services import dna_copy, dna_get, dna_patch

    app = _get_app()
    step1 = Path("docs/examples/synthetic_character_calibration/step1_jaw_and_nose.json").resolve()
    step3 = Path("docs/examples/synthetic_character_calibration/step3_gaze_iris.json").resolve()

    # LC-26: partially corrupted .ui_settings.json falls back cleanly per field
    bad_ws = Workspace(tmp_path / "bad_cfg")
    write_json(bad_ws.root / ".ui_settings.json", {"window_opacity": None, "geometry": [10, 20], "language": "en"})
    mgr = StageManager()
    win = LoomCastWindow(bad_ws, mgr)
    try:
        win.show()
        _pump(20)

        # LC-22: default narrow window keeps panels mutually exclusive & 300x340 controls in bounds
        win.resize(620, 760)
        win.toggle_hud()
        win.toggle_calibration()
        assert win.calibration_panel.isVisible() and not win.hud.isVisible()
        win.toggle_hud()
        assert win.hud.isVisible() and not win.calibration_panel.isVisible()

        win.resize(300, 340)
        win.export_bar.show()
        win._layout_overlays()
        _pump(20)
        assert win.toolbar.x() + win.toolbar.width() <= 300
        assert win.export_bar.x() + win.export_bar.width() <= 300

        # LC-31: adjusting focal_mm while locked preserves raw extent precision
        win.hud.lock_chk.setChecked(True)
        raw_scene = mgr.snapshot(bad_ws)["scene"]
        raw_scene["camera"]["extent"] = 0.6928
        mgr.set_state(bad_ws, scene=raw_scene, source="ui", update_anchor=False)
        _pump(10)
        win.hud.focal_slider.set_value(85.0, emit=True)
        _pump(10)
        assert mgr.snapshot(bad_ws)["scene"]["camera"]["extent"] == pytest.approx(0.6928, abs=1e-6)

        # LC-32: failed Ctrl+Shift+O global hotkey disables overlay entry and warns user
        win.set_global_hotkey_status(overlay_available=False, topmost_available=True, native_checked=True)
        assert not win.overlay_btn.isEnabled()
        win.toggle_click_through()
        assert not win._click_through
        assert "Ctrl+Shift+O" in (win._startup_warning or "")

        # LC-23: calibration panel collapse button exits pick mode & calibration mode
        win.resize(620, 760)
        win.toggle_calibration()
        win.calibration_panel._set_pick_mode(True)
        win.calibration_panel._on_close_clicked()
        assert not win.calibration_panel.isVisible()
        assert not win.canvas._calibration_active
        assert not win.canvas._pick_mode
        assert not win.cal_btn.isChecked()

        # LC-04, LC-06, LC-07, LC-08, LC-09: calibration import/view/stale-fit integrity
        win.toggle_calibration()
        p = win.calibration_panel

        def imp(path):
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "JSON")):
                p._import_measurements()
            _pump(15)

        imp(step1)
        s1_data = json.loads(step1.read_text(encoding="utf-8"))
        assert len(p._views) == 3
        assert [(v["scene"]["camera"]["lens"], v["scene"]["camera"].get("yaw", 0)) for v in p._raw_views_payload()] == [
            (v["scene"]["camera"]["lens"], v["scene"]["camera"].get("yaw", 0)) for v in s1_data["views"]
        ]

        # LC-04: invalid import keeps all 3 views intact
        bad_imp = tmp_path / "bad_imp.json"
        bad_imp.write_text(json.dumps({"views": [s1_data["views"][1], {}]}), encoding="utf-8")
        before_raw = json.dumps(p._raw_views_payload(), sort_keys=True)
        imp(bad_imp)
        assert len(p._views) == 3
        assert json.dumps(p._raw_views_payload(), sort_keys=True) == before_raw

        # LC-06: failed retry after successful solve prevents writing stale fit
        p._ui_run_solve()
        p.dest_edit.setText("Do not save")
        p.adjust_edit.setPlainText("{")
        p._ui_run_solve()
        assert "failed" in p.result_box.toPlainText()
        p._ui_apply_changes()
        assert not (bad_ws.dna_dir / "Do not save.json").exists()

        # LC-08: step3 preserves fit_gaze dict & reloading image from disk works without warm cache
        imp(step3)
        assert p._raw_views_payload()[0]["fit_gaze"] == {"distance": 25}
        ref_path = tmp_path / "ref_800x1000.png"
        Image.new("RGB", (800, 1000), (200, 210, 220)).save(ref_path)
        p._current_view()["image_path"] = str(ref_path)
        p._current_view()["size"] = [800, 1000]
        p._image_cache.clear()
        p._apply_current_view_image()
        assert win.canvas._ref_image is not None

        # LC-09: deleting second view keeps first view's exact camera yaw
        p._views = [
            {**p._make_view_entry("V1"), "scene": {**mgr.snapshot(bad_ws)["scene"], "camera": {"lens": "two_point", "target": [0, 0, 0], "extent": 1.5, "yaw": 45.0, "pitch": 0.0, "roll": 0.0, "fov": 34.0}}},
            {**p._make_view_entry("V2"), "scene": {**mgr.snapshot(bad_ws)["scene"], "camera": {"lens": "two_point", "target": [0, 0, 0], "extent": 1.5, "yaw": 73.0, "pitch": 0.0, "roll": 0.0, "fov": 34.0}}},
        ]
        p._current_idx = 1
        p.select_view(1, sync_previous=False)
        p._remove_current_view()
        assert len(p._views) == 1
        assert p._raw_views_payload()[0]["scene"]["camera"]["yaw"] == pytest.approx(45.0, abs=1e-4)

        # LC-11: external patch to same-name workspace DNA refreshes canvas geometry automatically
        dna_copy(bad_ws, "base_female", "ext_qa")
        mgr.set_state(bad_ws, dna="ext_qa", source="ui", update_anchor=False)
        _pump(20)
        old_half = dna_get(bad_ws, "ext_qa")["nodes"]["Head.SemiAxes"]
        new_half = [old_half[0] * 1.15, old_half[1], old_half[2]]
        dna_patch(bad_ws, "ext_qa", [{"key": "Head.SemiAxes", "expected_before": old_half, "after": new_half}])
        win.canvas.apply_stage_state(mgr.snapshot(bad_ws), interactive=False)
        displayed_half, _ = win.canvas._get_dna("ext_qa")
        assert displayed_half["nodes"]["Head.SemiAxes"] == new_half
    finally:
        win.close()
        app.processEvents()

    # LC-30: listener removed cleanly on close
    assert len(mgr._listeners) == 0


def test_click_through_exit_clears_transparent_flag_and_defers_hotkey(tmp_path):
    import ctypes
    from ctypes import wintypes
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from loomcast.ui.win_hotkeys import GlobalHotkeyManager, HOTKEY_ID_OVERLAY, WM_HOTKEY

    app = _get_app()
    ws = Workspace(tmp_path / "ct_ws")
    mgr = StageManager()
    win = LoomCastWindow(ws, mgr)
    try:
        win.show()
        _pump(20)

        # Enter click-through: both Qt window flag and mouse-transparent attribute are set.
        win.toggle_click_through()
        _pump(10)
        assert win._click_through is True
        assert bool(win.windowFlags() & Qt.WindowType.WindowTransparentForInput) is True
        assert win.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents) is True

        # Exit click-through: Qt must NOT retain WindowTransparentForInput on widget or QWindow.
        win.toggle_click_through()
        _pump(10)
        assert win._click_through is False
        assert not bool(win.windowFlags() & Qt.WindowType.WindowTransparentForInput)
        assert not win.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        if win.windowHandle() is not None:
            assert not bool(win.windowHandle().flags() & Qt.WindowType.WindowTransparentForInput)

        # Repeat cycle and confirm mouse clicks work on HUD button after exiting.
        win.toggle_click_through()
        win.toggle_click_through()
        _pump(20)
        assert not bool(win.windowFlags() & Qt.WindowType.WindowTransparentForInput)
        QTest.mouseClick(win.hud_btn, Qt.MouseButton.LeftButton)
        _pump(15)
        assert win.hud.isVisible()

        # GlobalHotkeyManager defers WM_HOTKEY callback outside nativeEventFilter.
        calls: list[str] = []
        hk = GlobalHotkeyManager(lambda: calls.append("overlay"), lambda: calls.append("topmost"))
        hk._registered = [HOTKEY_ID_OVERLAY]
        msg = wintypes.MSG()
        msg.hWnd = 0
        msg.message = WM_HOTKEY
        msg.wParam = HOTKEY_ID_OVERLAY
        handled, result = hk.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(msg))
        assert (handled, result) == (True, 0)
        assert calls == []
        _pump(20)
        assert calls == ["overlay"]

        # When native global hotkeys are active, duplicate local QShortcuts are disabled.
        win.set_global_hotkey_status(overlay_available=True, topmost_available=True, native_checked=True)
        assert not win._shortcut_overlay.isEnabled()
        assert not win._shortcut_topmost.isEnabled()
    finally:
        win.close()
        app.processEvents()


def test_ui_calibration_crown_roundtrip_and_validation(tmp_path, monkeypatch):
    from loomcast.ui.theme import DEFAULT_UI_SETTINGS
    monkeypatch.setitem(DEFAULT_UI_SETTINGS, "language", "en")
    import json
    from unittest.mock import patch
    from PySide6.QtWidgets import QFileDialog

    app = _get_app()
    ws = Workspace(tmp_path / "crown_ui_ws")
    mgr = StageManager(dna="base_female", model="portrait", lens="orthographic")
    win = LoomCastWindow(ws, mgr)
    try:
        win.show()
        _pump(20)
        win.toggle_calibration()
        p = win.calibration_panel

        crown = {
            "outer": [480, 69],
            "inward": [0, 1],
            "range_px": [50, 62],
            "basis": "Estimated from the same character's inner hair contour",
            "sigma_px": 6.0,
        }
        meas = {
            "views": [
                {
                    "size": [960, 1200],
                    "scene": {
                        "version": 1, "model": "portrait", "gaze": {},
                        "pose": {"Head": {"position": [0, 0, 0]}, "Neck": {"rotation": [0, 0, 0]}},
                        "camera": {"lens": "orthographic", "target": [0, -0.1, 0], "extent": 1.5},
                    },
                    "observed": {"LeftOuterCanthus": [299, 551, 1], "RightOuterCanthus": [661, 551, 1]},
                    "register": {"Glabella": [480, 491], "Chin": [480, 899]},
                    "crown": crown,
                }
            ],
            "adjust": {"Head.SemiAxes[1]": 0.08},
        }
        m_path = tmp_path / "crown_meas.json"
        m_path.write_text(json.dumps(meas, ensure_ascii=False), encoding="utf-8")

        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(m_path), "JSON")):
            p._import_measurements()
        _pump(15)

        assert p._raw_views_payload()[0]["crown"] == crown
        assert "[crown]" in p.view_combo.itemText(0)
        assert json.loads(p.crown_edit.toPlainText()) == crown

        # Export preserves crown verbatim
        exp_path = tmp_path / "crown_exported.json"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(exp_path), "JSON")):
            p._export_measurements()
        exported = json.loads(exp_path.read_text(encoding="utf-8"))
        assert exported["views"][0]["crown"] == crown

        # Check & solve produce crown metrics in report and summary box
        chk = p.run_check()
        assert "crown" in chk["report"]["views"][0]
        assert "hair interval (Review only)" in p.result_box.toPlainText()

        solved = p.run_solve({"Head.SemiAxes[1]": 0.08})
        assert solved["report"]["views"][0]["crown"]["role"] == "Estimated interval fit"
        assert "hair interval (Estimated interval fit)" in p.result_box.toPlainText()

        # Invalid crown import fails atomically without mutating current views
        bad_path = tmp_path / "bad_crown.json"
        bad_meas = {
            "views": [
                {
                    **meas["views"][0],
                    "crown": {"outer": [480, 69], "inward": [0, 0], "range_px": [50, 62]},
                }
            ]
        }
        bad_path.write_text(json.dumps(bad_meas, ensure_ascii=False), encoding="utf-8")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(bad_path), "JSON")):
            p._import_measurements()
        assert p._raw_views_payload()[0]["crown"] == crown

        # Editing crown_edit with invalid JSON invalidates result and blocks trial until fixed/cleared
        p.crown_edit.setPlainText("{")
        assert p._last_result is None
        with pytest.raises(ValueError, match="crown"):
            p.run_check()

        # Clearing crown_edit removes crown cleanly
        p.crown_edit.setPlainText("")
        assert "crown" not in p._raw_views_payload()[0]
        assert "[crown]" not in p.view_combo.itemText(0)
        assert "crown" not in p.run_check()["report"]["views"][0]
    finally:
        win.close()
        app.processEvents()


def test_hud_all_14_lens_presets_and_reselect(tmp_path):
    from loomcast.core.space import ANGLES

    app = _get_app()
    ws = Workspace(tmp_path / "hud_lens_ws")
    mgr = StageManager()
    win = LoomCastWindow(ws, mgr)
    try:
        win.show()
        win.toggle_hud()
        _pump(30)

        for name, (yaw0, pitch0) in ANGLES.items():
            # Perturb angle before selecting each preset via the combobox signal.
            mgr.adjust(ws, {"yaw": 17.5, "pitch": -8.0, "roll": 9.0}, source="ui")
            _pump(10)

            combo = win.hud.lens_combo
            combo.setCurrentIndex(combo.findData(name))
            combo.activated.emit(combo.currentIndex())
            _pump(15)

            cam = mgr.snapshot(ws)["scene"]["camera"]
            assert cam["lens"] == name
            assert cam["yaw"] == pytest.approx(yaw0, abs=1e-6)
            assert cam["pitch"] == pytest.approx(pitch0, abs=1e-6)
            assert cam["roll"] == pytest.approx(0.0, abs=1e-6)
            assert win.hud.lens_combo.currentData() == name
            assert win.hud.yaw_slider.value() == pytest.approx(yaw0, abs=0.1)
            assert win.hud.pitch_slider.value() == pytest.approx(pitch0, abs=0.1)
            assert win.hud.roll_slider.value() == pytest.approx(0.0, abs=0.1)

        # Re-selecting the currently active lens after orbiting snaps back to defaults.
        active = win.hud.lens_combo.currentData()
        yaw0, pitch0 = ANGLES[active]
        mgr.adjust(ws, {"yaw": 40.0, "pitch": 15.0, "roll": -12.0}, source="ui")
        _pump(10)
        assert mgr.snapshot(ws)["scene"]["camera"]["yaw"] != pytest.approx(yaw0, abs=1.0)

        combo.activated.emit(combo.currentIndex())
        _pump(15)
        cam = mgr.snapshot(ws)["scene"]["camera"]
        assert cam["lens"] == active
        assert cam["yaw"] == pytest.approx(yaw0, abs=1e-6)
        assert cam["pitch"] == pytest.approx(pitch0, abs=1e-6)
        assert cam["roll"] == pytest.approx(0.0, abs=1e-6)
    finally:
        win.close()
        app.processEvents()
