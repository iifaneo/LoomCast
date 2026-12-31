"""In-window visual calibration mode: reference underlay, camera registration, pin picking, and trial fit."""
from copy import deepcopy
import json
from math import hypot
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ..core import identifiers
from ..core.dna import builtin_catalog
from ..core.space import scalar, vector
from ..core.validation import fingerprint, keys, read_json, write_json
from ..errors import LoomCastError
from ..services.dna_service import dna_copy, dna_patch, resolve_dna
from ..stage.calculation import calculate, format_summary, view_payload
from ..stage.calibration_options import ADJUST_PRESETS, COMMON_LANDMARKS, POINT_GROUPS, resolve_legacy_corners
from ..stage.state import StageManager
from ..workspace import Workspace
from .i18n import add_choices, caption, display, language, notice, placeholder, refresh_choices, select, selection, tr
from .canvas import GuideCanvas
from .references import load_reference, reference_size


def _validate_crown(crown: Any, w: int, h: int, view_idx: int) -> dict[str, Any]:
    if not isinstance(crown, dict):
        raise ValueError(f"View {view_idx} requires crown to be a JSON object")
    keys(crown, {"outer", "inward", "range_px", "basis", "sigma_px"})
    x, y = vector(crown["outer"], 2)
    dx, dy = vector(crown["inward"], 2)
    lo, hi = vector(crown["range_px"], 2)
    if (
        not 0 <= x < w
        or not 0 <= y < h
        or hypot(dx, dy) < 1e-10
        or not 0 <= lo <= hi
    ):
        raise ValueError(f"View {view_idx} has an invalid hair thickness interval, inward direction or outer hair point")
    if "sigma_px" in crown and (
        scalar(crown["sigma_px"]) <= 0
        or not isinstance(crown.get("basis"), str)
        or not crown["basis"].strip()
    ):
        raise ValueError("Head height fitting requires positive sigma_px and an independent hair thickness estimate in basis")
    return deepcopy(crown)


class CalibrationPanel(QFrame):
    """Left-side floating frosted-glass panel driving interactive head/neck DNA calibration."""

    toastRequested = Signal(str)
    dnaUpdated = Signal(str)
    closeRequested = Signal()

    def __init__(self, workspace: Workspace, manager: StageManager, canvas: GuideCanvas, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        self.manager = manager
        self.canvas = canvas
        self.setObjectName("FloatingPanel")
        self.setFixedWidth(324)

        self._views: list[dict[str, Any]] = []
        self._suggestion = ""
        self._current_idx = 0
        self._image_cache: dict[str, QImage] = {}
        self._preview_bounds = None
        self._reload_timer = QTimer(self)
        self._reload_timer.setSingleShot(True)
        self._reload_timer.setInterval(120)
        self._reload_timer.timeout.connect(self._apply_current_view_image)
        self.canvas.viewportResized.connect(self._schedule_underlay)
        self._last_result: dict | None = None
        self._last_fit_sig: tuple[str, str, str, str] | None = None
        self._candidate_dna: dict | None = None
        self._crown_error: str | None = None
        self._syncing = False

        self._views.append(self._make_view_entry("View 1"))
        self._build_ui()
        self.canvas.canvasPointPicked.connect(self._on_canvas_point_picked)
        self._refresh_view_combo()
        self._refresh_pins_list()
        self._suggest_dest_name()
        self.hide()

    def refresh_language(self) -> None:
        refresh_choices(self.pin_name_combo)
        refresh_choices(self.pin_group_combo, names=True)
        refresh_choices(self.adjust_preset_combo)
        for index, view in enumerate(self._views):
            self.view_combo.setItemText(index, self._view_label(view))
        row = self.pins_list.currentRow()
        self._refresh_pins_list()
        self.pins_list.setCurrentRow(row)
        self.canvas.set_landmark(selection(self.pin_name_combo))
        if self._last_result:
            self.result_box.setPlainText(format_summary(self._last_result, language(self)))
        elif self.result_box.property("sourceError"):
            self.result_box.setPlainText(notice(self, self.result_box.property("sourceError")))

    def _show_error(self, source: str) -> None:
        self.result_box.setProperty("sourceError", source)
        self.result_box.setPlainText(notice(self, source))

    def _make_view_entry(self, name: str) -> dict[str, Any]:
        snap = self.manager.snapshot(self.workspace)
        scene = deepcopy(snap["scene"])
        if scene.get("model") != "portrait":
            scene = {
                "version": 1,
                "model": "portrait",
                "pose": {"Head": {"position": [0, 0, 0]}, "Neck": {"rotation": [0, 0, 0]}},
                "camera": {"lens": "orthographic", "target": [0, -0.1, 0], "extent": 1.5},
                "gaze": {},
            }
        return {
            "name": name,
            "image_path": None,
            "size": [int(snap["size"][0]), int(snap["size"][1])],
            "scene": scene,
            "observed": {},
            "register": {},
            "check": {},
            "fit_gaze": False,
        }

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(6)

        hdr = QHBoxLayout()
        title = caption(QLabel("Reference calibration"))
        title.setStyleSheet("font-weight: 700; color: #FFFFFF;")
        close_btn = caption(QPushButton("Close"))
        close_btn.setFixedHeight(22)
        close_btn.clicked.connect(self._on_close_clicked)
        hdr.addWidget(title)
        hdr.addStretch(1)
        hdr.addWidget(close_btn)
        outer.addLayout(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(2, 2, 4, 4)
        lay.setSpacing(7)

        # Card 1: View & Reference Image
        c1 = QFrame()
        c1.setObjectName("SectionCard")
        c1l = QVBoxLayout(c1)
        c1l.setContentsMargins(8, 8, 8, 8)
        c1l.setSpacing(5)
        lbl1 = caption(QLabel("Views and references"))
        lbl1.setObjectName("SectionTitle")
        c1l.addWidget(lbl1)

        vrow = QHBoxLayout()
        self.view_combo = QComboBox()
        self.view_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.view_combo.currentIndexChanged.connect(self._on_view_combo_changed)
        add_v_btn = caption(QPushButton("+ View"))
        add_v_btn.clicked.connect(self.add_view_from_current_stage)
        del_v_btn = caption(QPushButton("Delete"))
        del_v_btn.clicked.connect(self._remove_current_view)
        vrow.addWidget(self.view_combo, 1)
        vrow.addWidget(add_v_btn)
        vrow.addWidget(del_v_btn)
        c1l.addLayout(vrow)

        irow = QHBoxLayout()
        load_btn = caption(QPushButton("Load image…"))
        load_btn.clicked.connect(self._browse_image)
        clr_btn = caption(QPushButton("Clear image"))
        clr_btn.clicked.connect(self._clear_image)
        irow.addWidget(load_btn, 1)
        irow.addWidget(clr_btn)
        c1l.addLayout(irow)

        op_row = QHBoxLayout()
        self.ref_vis_chk = caption(QCheckBox("Show image"))
        self.ref_vis_chk.setChecked(True)
        self.ref_vis_chk.toggled.connect(self._on_ref_visual_changed)
        self.ref_op_slider = QSlider(Qt.Orientation.Horizontal)
        self.ref_op_slider.setRange(0, 100)
        self.ref_op_slider.setValue(55)
        self.ref_op_slider.valueChanged.connect(self._on_ref_visual_changed)
        self.ref_op_lbl = QLabel("55%")
        self.ref_op_lbl.setFixedWidth(34)
        self.ref_op_lbl.setObjectName("MutedText")
        op_row.addWidget(self.ref_vis_chk)
        op_row.addWidget(self.ref_op_slider, 1)
        op_row.addWidget(self.ref_op_lbl)
        c1l.addLayout(op_row)

        mrow = QHBoxLayout()
        self.reg_mode_btn = caption(QPushButton("Align camera"))
        self.reg_mode_btn.setCheckable(True)
        self.reg_mode_btn.setChecked(True)
        self.reg_mode_btn.clicked.connect(lambda: self._set_pick_mode(False))
        self.pick_mode_btn = caption(QPushButton("Mark points"))
        self.pick_mode_btn.setCheckable(True)
        self.pick_mode_btn.clicked.connect(lambda: self._set_pick_mode(True))
        mrow.addWidget(self.reg_mode_btn)
        mrow.addWidget(self.pick_mode_btn)
        c1l.addLayout(mrow)

        self.fit_gaze_chk = caption(QCheckBox("Solve gaze for this view (fit_gaze)"))
        self.fit_gaze_chk.toggled.connect(self._on_fit_gaze_toggled)
        c1l.addWidget(self.fit_gaze_chk)

        crown_lbl = caption(QLabel("Hair thickness · crown (optional JSON)"))
        crown_lbl.setObjectName("MutedText")
        c1l.addWidget(crown_lbl)
        self.crown_edit = QPlainTextEdit()
        self.crown_edit.setFixedHeight(44)
        self.crown_edit.setPlaceholderText('{"outer":[480,69],"inward":[0,1],"range_px":[50,62]}')
        self.crown_edit.textChanged.connect(self._on_crown_changed)
        c1l.addWidget(self.crown_edit)
        lay.addWidget(c1)

        # Card 2: Landmark Picking
        c2 = QFrame()
        c2.setObjectName("SectionCard")
        c2l = QVBoxLayout(c2)
        c2l.setContentsMargins(8, 8, 8, 8)
        c2l.setSpacing(5)
        lbl2 = caption(QLabel("Click the canvas to record pixels"))
        lbl2.setObjectName("SectionTitle")
        c2l.addWidget(lbl2)

        pg = QGridLayout()
        pg.setSpacing(4)
        pg.setColumnStretch(1, 1)
        pg.addWidget(caption(QLabel("Point")), 0, 0)
        self.pin_name_combo = QComboBox()
        self.pin_name_combo.setEditable(True)
        add_choices(self.pin_name_combo, COMMON_LANDMARKS)
        self.pin_name_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.pin_name_combo.currentTextChanged.connect(lambda _: self.canvas.set_landmark(selection(self.pin_name_combo)))
        pg.addWidget(self.pin_name_combo, 0, 1, 1, 3)

        pg.addWidget(caption(QLabel("Group")), 1, 0)
        self.pin_group_combo = QComboBox()
        add_choices(self.pin_group_combo, POINT_GROUPS)
        pg.addWidget(self.pin_group_combo, 1, 1)
        pg.addWidget(caption(QLabel("σ px")), 1, 2)
        self.sigma_spin = QDoubleSpinBox()
        self.sigma_spin.setRange(0.05, 20.0)
        self.sigma_spin.setSingleStep(0.1)
        self.sigma_spin.setValue(1.5)
        self.sigma_spin.setFixedWidth(82)
        pg.addWidget(self.sigma_spin, 1, 3)
        c2l.addLayout(pg)

        self.landmark_hint = QLabel()
        self.landmark_hint.setTextFormat(Qt.TextFormat.PlainText)
        self.landmark_hint.setWordWrap(True)
        self.landmark_hint.setObjectName("MutedText")
        c2l.addWidget(self.landmark_hint)
        self.canvas.landmarkHintChanged.connect(self.landmark_hint.setText)
        self.canvas.set_landmark(selection(self.pin_name_combo))

        self.pins_list = QListWidget()
        self.pins_list.setMaximumHeight(110)
        c2l.addWidget(self.pins_list)

        prow = QHBoxLayout()
        del_p_btn = caption(QPushButton("Remove point"))
        del_p_btn.clicked.connect(self._remove_selected_pin)
        clr_p_btn = caption(QPushButton("Clear view"))
        clr_p_btn.clicked.connect(self._clear_current_pins)
        prow.addWidget(del_p_btn)
        prow.addWidget(clr_p_btn)
        c2l.addLayout(prow)
        lay.addWidget(c2)

        # Card 3: Trial Fit & Safe Write-Back
        c3 = QFrame()
        c3.setObjectName("SectionCard")
        c3l = QVBoxLayout(c3)
        c3l.setContentsMargins(8, 8, 8, 8)
        c3l.setSpacing(5)
        lbl3 = caption(QLabel("Trial fit and save"))
        lbl3.setObjectName("SectionTitle")
        c3l.addWidget(lbl3)

        self.adjust_preset_combo = QComboBox()
        self.adjust_preset_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        add_choices(self.adjust_preset_combo, [*ADJUST_PRESETS, "Custom adjust JSON"])
        self.adjust_preset_combo.currentIndexChanged.connect(
            lambda _: self._on_adjust_preset_changed(selection(self.adjust_preset_combo)))
        c3l.addWidget(self.adjust_preset_combo)

        self.adjust_edit = QPlainTextEdit()
        self.adjust_edit.setFixedHeight(58)
        self.adjust_edit.setPlainText("{}")
        self.adjust_edit.textChanged.connect(self._on_inputs_changed)
        c3l.addWidget(self.adjust_edit)

        brow = QHBoxLayout()
        chk_btn = caption(QPushButton("Check"))
        chk_btn.clicked.connect(self._ui_run_check)
        solve_btn = caption(QPushButton("Trial fit"))
        solve_btn.setObjectName("PrimaryBtn")
        solve_btn.clicked.connect(self._ui_run_solve)
        gaze_btn = caption(QPushButton("Solve gaze"))
        gaze_btn.clicked.connect(self._ui_run_gaze)
        brow.addWidget(chk_btn)
        brow.addWidget(solve_btn)
        brow.addWidget(gaze_btn)
        c3l.addLayout(brow)

        self.preview_chk = caption(QCheckBox("Preview fitted guides"))
        self.preview_chk.setChecked(True)
        self.preview_chk.toggled.connect(self._update_canvas_preview)
        c3l.addWidget(self.preview_chk)

        self.result_box = QPlainTextEdit()
        self.result_box.setReadOnly(True)
        self.result_box.setFixedHeight(98)
        placeholder(self.result_box, "Errors, suggested changes and warnings will appear here.")
        c3l.addWidget(self.result_box)

        wrow = QHBoxLayout()
        self.dest_edit = QLineEdit()
        placeholder(self.dest_edit, "Workspace DNA copy name")
        apply_btn = caption(QPushButton("Save copy"))
        apply_btn.clicked.connect(self._ui_apply_changes)
        wrow.addWidget(self.dest_edit, 1)
        wrow.addWidget(apply_btn)
        c3l.addLayout(wrow)

        iorow = QHBoxLayout()
        exp_m_btn = caption(QPushButton("Export JSON"))
        exp_m_btn.clicked.connect(self._export_measurements)
        imp_m_btn = caption(QPushButton("Import JSON"))
        imp_m_btn.clicked.connect(self._import_measurements)
        iorow.addWidget(exp_m_btn)
        iorow.addWidget(imp_m_btn)
        c3l.addLayout(iorow)
        lay.addWidget(c3)

        lay.addStretch(1)
        body.setStyleSheet("QPlainTextEdit, QListWidget { background: #171b24; border: 1px solid #354050; }")
        scroll.setWidget(body)
        body.setAutoFillBackground(False)
        outer.addWidget(scroll, 1)

    # ── Helpers & State Sync ──────────────────────────────────────────────

    def _current_view(self) -> dict[str, Any]:
        return self._views[self._current_idx]

    def _sync_current_scene_from_stage(self) -> None:
        snap = self.manager.snapshot(self.workspace)
        view = self._current_view()
        if snap["scene"].get("model") == "portrait":
            view["scene"] = deepcopy(snap["scene"])
            view["size"] = [int(snap["size"][0]), int(snap["size"][1])]

    def _suggest_dest_name(self) -> None:
        cur = self.manager.snapshot(self.workspace)["dna"]
        if self.dest_edit.text() == self._suggestion:
            self._suggestion = f"{cur}_calibrated" if cur in builtin_catalog() else cur
            self.dest_edit.setText(self._suggestion)

    def _view_label(self, v: dict[str, Any]) -> str:
        n_pins = len(v["observed"]) + len(v["register"]) + len(v["check"])
        tag = tr(self, " [image]") if v.get("image_path") else ""
        if v.get("crown") is not None:
            tag += tr(self, " [crown]")
        name = v["name"]
        if name.startswith("View ") and name[5:].isdecimal():
            name = notice(self, name)
        return f"{name}{tag} ({n_pins} {tr(self, 'pts')})"

    def _refresh_view_combo(self) -> None:
        self._syncing = True
        self.view_combo.clear()
        for v in self._views:
            self.view_combo.addItem(self._view_label(v))
        self.view_combo.setCurrentIndex(self._current_idx)
        cur = self._current_view()
        self.fit_gaze_chk.setChecked(bool(cur.get("fit_gaze")))
        if self._crown_error is None:
            crown_val = cur.get("crown")
            self.crown_edit.setPlainText(
                json.dumps(crown_val, ensure_ascii=False) if crown_val is not None else ""
            )
        self._syncing = False

    def _push_pins_to_canvas(self) -> None:
        v = self._current_view()
        pins: dict[str, dict] = {}
        for name, val in v["observed"].items():
            pins[name] = {"xy": (val[0], val[1]), "group": "observed", "sigma": val[2]}
        for name, val in v["register"].items():
            pins[name] = {"xy": (val[0], val[1]), "group": "register", "sigma": None}
        for name, val in v["check"].items():
            pins[name] = {"xy": (val[0], val[1]), "group": "check", "sigma": None}
        self.canvas.set_calibration_pins(pins)

    def _refresh_pins_list(self) -> None:
        self.pins_list.clear()
        v = self._current_view()
        for grp in ("observed", "register", "check"):
            for name, val in v[grp].items():
                text = f"[{display(self, grp)}] {tr(self, name)} ({val[0]:.1f}, {val[1]:.1f})"
                if grp == "observed":
                    text += f" σ={val[2]:.2f}"
                self.pins_list.addItem(text)
                item = self.pins_list.item(self.pins_list.count() - 1)
                item.setData(Qt.ItemDataRole.UserRole, name)
                item.setToolTip(name)
        self._push_pins_to_canvas()

    def _update_canvas_preview(self) -> None:
        if not self.preview_chk.isChecked() or self._last_result is None:
            self.canvas.set_calibration_preview(None, None)
            return
        report = self._last_result.get("report")
        pts = None
        if report and self._current_idx < len(report["views"]):
            pts = report["views"][self._current_idx]["points"]
        self.canvas.set_calibration_preview(pts, self._candidate_dna)

    def _invalidate_fit_result(self) -> None:
        had_state = (
            self._last_result is not None
            or self._last_fit_sig is not None
            or self._candidate_dna is not None
        )
        self._last_result = None
        self._last_fit_sig = None
        self._candidate_dna = None
        if had_state:
            self._update_canvas_preview()

    def _on_inputs_changed(self) -> None:
        if self._syncing:
            return
        self._invalidate_fit_result()

    def _on_close_clicked(self) -> None:
        self.set_active(False)
        self.closeRequested.emit()

    def _current_fit_signature(self, dna_name: str, adjust: dict[str, Any] | None = None) -> tuple[str, str, str, str]:
        dna_data, _ = resolve_dna(self.workspace, dna_name)
        if adjust is None:
            adjust = identifiers.keyed(json.loads(self.adjust_edit.toPlainText().strip() or "{}"))
        return (
            dna_name,
            fingerprint(dna_data),
            fingerprint(self._raw_views_payload()),
            fingerprint(adjust),
        )

    def _raw_views_payload(self) -> list[dict]:
        if self._crown_error is not None:
            raise ValueError(self._crown_error)
        self._sync_current_scene_from_stage()
        return view_payload(self._views)

    # ── Public Programmatic API ───────────────────────────────────────────

    def set_active(self, active: bool) -> None:
        self.setVisible(active)
        if not active:
            self._set_pick_mode(False)
        self.canvas.set_calibration_active(active)
        if active:
            self._suggest_dest_name()
            self._apply_current_view_image()
            self._push_pins_to_canvas()
            self._update_canvas_preview()
            self.raise_()
        else:
            self._reload_timer.stop()
            self._image_cache.clear()
            self.canvas.set_reference_image(None)
            self.canvas.set_calibration_preview(None, None)

    def _viewport_pixels(self):
        dpr = self.canvas.devicePixelRatioF()
        return tuple(max(1, round(v * dpr)) for v in (self.canvas.width(), self.canvas.height()))

    def _schedule_underlay(self):
        if self.isVisible() and self._current_view().get("image_path"):
            self._reload_timer.start()

    def load_reference_image(self, path: str | Path) -> tuple[int, int]:
        p = Path(path).resolve()
        bounds = self._viewport_pixels()
        qimg, (w, h) = load_reference(p, bounds)
        v = self._current_view()
        snap = self.manager.snapshot(self.workspace)
        scene = deepcopy(snap["scene"])
        if scene.get("model") != "portrait":
            scene = v["scene"]
        self.manager.set_state(self.workspace, size=[w, h], scene=scene, source="ui", update_anchor=False)
        self._image_cache = {str(p): qimg}
        self._preview_bounds = bounds
        v["image_path"] = str(p)
        v["size"] = [w, h]
        self._invalidate_fit_result()
        self.canvas.set_reference_image(
            qimg,
            opacity=self.ref_op_slider.value() / 100.0,
            visible=self.ref_vis_chk.isChecked(),
        )
        self._refresh_view_combo()
        self.toastRequested.emit(f"Loaded {p.name} ({w}×{h})")
        return w, h

    def add_view_from_current_stage(self) -> int:
        self._sync_current_scene_from_stage()
        new_view = self._make_view_entry(f"View {len(self._views) + 1}")
        self._views.append(new_view)
        self._current_idx = len(self._views) - 1
        self._invalidate_fit_result()
        self._refresh_view_combo()
        self._apply_current_view_image()
        self._refresh_pins_list()
        self._update_canvas_preview()
        return self._current_idx

    def select_view(self, index: int, *, sync_previous: bool = True) -> None:
        if not (0 <= index < len(self._views)):
            return
        if sync_previous:
            self._sync_current_scene_from_stage()
        self._current_idx = index
        self._crown_error = None
        v = self._current_view()
        self.manager.set_state(
            self.workspace,
            scene=deepcopy(v["scene"]),
            size=list(v["size"]),
            source="ui",
            update_anchor=False,
        )
        self._refresh_view_combo()
        self._apply_current_view_image()
        self._refresh_pins_list()
        self._update_canvas_preview()

    def add_pin(
        self,
        name: str,
        x: float,
        y: float,
        *,
        group: str = "observed",
        sigma: float = 1.5,
    ) -> None:
        clean = name.strip()
        if not clean:
            return
        v = self._current_view()
        for g in ("observed", "register", "check"):
            v[g].pop(clean, None)
        if group == "observed":
            v["observed"][clean] = [round(float(x), 3), round(float(y), 3), round(float(sigma), 3)]
        else:
            v[group][clean] = [round(float(x), 3), round(float(y), 3)]
        self._invalidate_fit_result()
        self._refresh_view_combo()
        self._refresh_pins_list()

    def remove_pin(self, name: str) -> None:
        v = self._current_view()
        for g in ("observed", "register", "check"):
            v[g].pop(name, None)
        self._invalidate_fit_result()
        self._refresh_view_combo()
        self._refresh_pins_list()

    def _run_trial(self, tool, *, save_report=False, **kwargs):
        self._invalidate_fit_result()
        if self._crown_error is not None:
            raise ValueError(self._crown_error)
        self._sync_current_scene_from_stage()
        trial = calculate(self.workspace, self.manager, self._views, self._current_idx,
                          tool, save_report=save_report, **kwargs)
        self.result_box.setProperty("sourceError", None)
        self._last_result = trial["last_result"]
        self._last_fit_sig = trial["signature"]
        self._candidate_dna = trial["candidate"]
        self.result_box.setPlainText(format_summary(self._last_result, language(self)))
        self._update_canvas_preview()
        return self._last_result

    def run_check(self, *, save_report: bool = False) -> dict:
        return self._run_trial("check", save_report=save_report)

    def run_solve(self, adjust: dict[str, float] | None = None, *, save_report: bool = False) -> dict:
        return self._run_trial("solve", adjust=adjust, text=self.adjust_edit.toPlainText(), save_report=save_report)

    def run_gaze(
        self,
        *,
        distance: float | None = None,
        vergence: bool | None = None,
        save_report: bool = False,
    ) -> dict:
        return self._run_trial("gaze", distance=distance, vergence=vergence, save_report=save_report)

    def apply_changes_to_dna(self, dest_name: str | None = None) -> dict:
        if not self._last_result or not self._last_result.get("suggested_patches"):
            raise ValueError("Run a trial fit to get suggested changes before saving")
        cur_dna = self.manager.snapshot(self.workspace)["dna"]
        if self._last_fit_sig is not None:
            try:
                cur_sig = self._current_fit_signature(cur_dna)
            except Exception as exc:
                self._invalidate_fit_result()
                raise ValueError(f"Inputs have changed and cannot be verified. Run another trial fit. {exc}") from exc
            if cur_sig != self._last_fit_sig:
                # Allow programmatic run_solve(adjust_dict) when text box still holds "{}" by checking views + dna.
                if cur_sig[:3] != self._last_fit_sig[:3]:
                    self._invalidate_fit_result()
                    raise ValueError("Character, views or points have changed. Run another trial fit")
        target = (dest_name if dest_name is not None else self.dest_edit.text()).strip()
        if not target:
            raise ValueError("Enter the name of the target workspace DNA copy")
        if cur_dna in builtin_catalog():
            ws_target = self.workspace.dna_dir / f"{target}.json"
            if not ws_target.is_file():
                dna_copy(self.workspace, cur_dna, target, description=f"Created from {cur_dna} by stage calibration")
        elif target != cur_dna and not (self.workspace.dna_dir / f"{target}.json").is_file():
            dna_copy(self.workspace, cur_dna, target, description=f"Copied and calibrated from {cur_dna}")

        patch_res = dna_patch(self.workspace, target, self._last_result["suggested_patches"])
        self._candidate_dna = None
        self._last_result = None
        self._last_fit_sig = None
        self.canvas.invalidate_dna_cache()
        self.canvas.set_calibration_preview(None, None)
        self.manager.set_state(self.workspace, dna=target, source="ui", update_anchor=True)
        self.dnaUpdated.emit(target)
        self.toastRequested.emit(f"Saved {patch_res['applied_count']} changes to {target}")
        return patch_res

    # ── UI Slots ──────────────────────────────────────────────────────────

    def _apply_current_view_image(self) -> None:
        img_path = self._current_view().get("image_path")
        qimg = None
        bounds = self._viewport_pixels()
        if img_path:
            if bounds == self._preview_bounds:
                qimg = self._image_cache.get(img_path)
            if qimg is None:
                p = Path(img_path)
                if p.is_file():
                    try:
                        qimg, size = load_reference(p, bounds)
                        if list(size) != self._current_view()["size"]:
                            raise ValueError("Image dimensions changed. Check the points and reload the image")
                    except Exception as exc:
                        self.toastRequested.emit(f"Cannot display reference. {exc}")
                        qimg = None
                else:
                    self.toastRequested.emit(f"Reference image {p.name} was not found")
        self._image_cache = {img_path: qimg} if qimg is not None else {}
        self._preview_bounds = bounds
        self.canvas.set_reference_image(
            qimg,
            opacity=self.ref_op_slider.value() / 100.0,
            visible=self.ref_vis_chk.isChecked(),
        )

    def _on_view_combo_changed(self, idx: int) -> None:
        if self._syncing or idx < 0:
            return
        self.select_view(idx)

    def _remove_current_view(self) -> None:
        if len(self._views) <= 1:
            self.toastRequested.emit("Keep at least one calibration view")
            return
        self._views.pop(self._current_idx)
        self._current_idx = max(0, min(self._current_idx, len(self._views) - 1))
        self._invalidate_fit_result()
        self.select_view(self._current_idx, sync_previous=False)

    def _browse_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr(self, "Select reference image"),
            "",
            tr(self, "Images (*.png *.jpg *.jpeg *.webp *.bmp)"),
        )
        if path:
            try:
                self.load_reference_image(path)
            except Exception as exc:
                self.toastRequested.emit(f"Cannot load reference. {exc}")

    def _clear_image(self) -> None:
        self._current_view()["image_path"] = None
        self._image_cache.clear()
        self._invalidate_fit_result()
        self.canvas.set_reference_image(None)
        self._refresh_view_combo()

    def _on_ref_visual_changed(self) -> None:
        pct = self.ref_op_slider.value()
        self.ref_op_lbl.setText(f"{pct}%")
        self.canvas.set_reference_image(
            self.canvas._ref_image,
            opacity=pct / 100.0,
            visible=self.ref_vis_chk.isChecked(),
        )

    def _set_pick_mode(self, enabled: bool) -> None:
        self.reg_mode_btn.setChecked(not enabled)
        self.pick_mode_btn.setChecked(enabled)
        self.canvas.set_pick_mode(enabled)

    def _on_fit_gaze_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        v = self._current_view()
        if checked:
            saved = v.pop("_saved_fit_gaze", None)
            v["fit_gaze"] = deepcopy(saved) if isinstance(saved, dict) else True
        else:
            if isinstance(v.get("fit_gaze"), dict):
                v["_saved_fit_gaze"] = deepcopy(v["fit_gaze"])
            v["fit_gaze"] = False
        self._invalidate_fit_result()

    def _on_crown_changed(self) -> None:
        if self._syncing:
            return
        v = self._current_view()
        raw = self.crown_edit.toPlainText().strip()
        if not raw:
            v.pop("crown", None)
            self._crown_error = None
            self.view_combo.setItemText(self._current_idx, self._view_label(v))
            self._invalidate_fit_result()
            return
        try:
            parsed = json.loads(raw)
            validated = _validate_crown(parsed, v["size"][0], v["size"][1], self._current_idx + 1)
        except Exception as exc:
            self._crown_error = f"Invalid crown settings. {exc}"
            self._invalidate_fit_result()
            return
        v["crown"] = validated
        self._crown_error = None
        self.view_combo.setItemText(self._current_idx, self._view_label(v))
        self._invalidate_fit_result()

    def _on_canvas_point_picked(self, x: float, y: float) -> None:
        name = selection(self.pin_name_combo)
        group = selection(self.pin_group_combo)
        sigma = float(self.sigma_spin.value())
        if not name:
            self.toastRequested.emit("Choose or enter a landmark first")
            return
        if name == "MouthCorner":
            self.toastRequested.emit("Choose LeftMouthCorner or RightMouthCorner")
            return
        self.add_pin(name, x, y, group=group, sigma=sigma)
        self.toastRequested.emit(f"Marked {tr(self, name)} ({x:.1f}, {y:.1f})")

    def _remove_selected_pin(self) -> None:
        item = self.pins_list.currentItem()
        if item is None:
            return
        self.remove_pin(item.data(Qt.ItemDataRole.UserRole))

    def _clear_current_pins(self) -> None:
        v = self._current_view()
        v["observed"].clear()
        v["register"].clear()
        v["check"].clear()
        self._invalidate_fit_result()
        self._refresh_view_combo()
        self._refresh_pins_list()

    def _on_adjust_preset_changed(self, text: str) -> None:
        if text in ADJUST_PRESETS:
            self.adjust_edit.setPlainText(json.dumps(ADJUST_PRESETS[text], ensure_ascii=False))

    def _ui_run_check(self) -> None:
        try:
            self.run_check()
        except Exception as exc:
            msg = exc.message if isinstance(exc, LoomCastError) else str(exc)
            self._show_error(f"Check failed. {msg}")
            self.toastRequested.emit(msg)

    def _ui_run_solve(self) -> None:
        try:
            self.run_solve()
        except Exception as exc:
            msg = exc.message if isinstance(exc, LoomCastError) else str(exc)
            self._show_error(f"Trial fit failed. {msg}")
            self.toastRequested.emit(msg)

    def _ui_run_gaze(self) -> None:
        try:
            self.run_gaze()
        except Exception as exc:
            msg = exc.message if isinstance(exc, LoomCastError) else str(exc)
            self._show_error(f"Gaze solve failed. {msg}")
            self.toastRequested.emit(msg)

    def _ui_apply_changes(self) -> None:
        try:
            self.apply_changes_to_dna()
        except Exception as exc:
            msg = exc.message if isinstance(exc, LoomCastError) else str(exc)
            self.toastRequested.emit(f"Save failed. {msg}")

    def _export_measurements(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr(self, "Export measurements"), "measurements.json", "JSON (*.json)")
        if not path:
            return
        try:
            adjust = identifiers.keyed(json.loads(self.adjust_edit.toPlainText().strip() or "{}"))
            write_json(path, {"views": self._raw_views_payload(), "adjust": adjust})
            self.toastRequested.emit(f"Exported measurements to {Path(path).name}")
        except Exception as exc:
            self.toastRequested.emit(f"Export failed. {exc}")

    def _ask_corner(self, title, question, options):
        box = QMessageBox(self)
        box.setWindowTitle(tr(self, "Legacy measurements · Choose mouth side"))
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(notice(self, title))
        box.setInformativeText(notice(self, question))
        buttons = {box.addButton(notice(self, tr(self, text)), QMessageBox.ButtonRole.ActionRole): text for text in options}
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        cancel.setText(tr(self, "Cancel import"))
        box.setEscapeButton(cancel)
        box.setDefaultButton(cancel)
        box.exec()
        return buttons.get(box.clickedButton())

    def _import_measurements(self, path=None) -> None:
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, tr(self, "Import measurements"), "", "JSON (*.json)")
        if not path:
            return
        try:
            data = identifiers.settings(read_json(path))
            if not isinstance(data, dict):
                raise ValueError("Measurements must be a JSON object")
            raw_views = data.get("views")
            if not isinstance(raw_views, list) or not raw_views:
                raise ValueError("Measurements require a nonempty views array")
            parsed_adjust = None
            if "adjust" in data:
                if not isinstance(data["adjust"], dict):
                    raise ValueError("adjust must be a JSON object")
                parsed_adjust = data["adjust"]

            parsed_views: list[dict[str, Any]] = []
            base_dir = Path(path).resolve().parent
            # Validate without replacing a working draft or changing the live camera.
            current = self.manager.snapshot(self.workspace)
            validator = StageManager(dna=current["dna"])
            for i, row in enumerate(raw_views, 1):
                if not isinstance(row, dict):
                    raise ValueError(f"View {i} must be a JSON object")
                if "scene" not in row or not isinstance(row["scene"], dict):
                    raise ValueError(f"View {i} needs a scene object")
                img = row.get("image")
                img_path = None
                img_size: tuple[int, int] | None = None
                if img is not None:
                    if not isinstance(img, str):
                        raise ValueError(f"View {i} image must be a path string")
                    p = Path(img)
                    if not p.is_absolute():
                        p = base_dir / p
                    if p.is_file():
                        img_path = str(p.resolve())
                        if "size" not in row:
                            img_size = reference_size(img_path)
                raw_size = row.get("size", list(img_size) if img_size else [960, 1200])
                if (
                    not isinstance(raw_size, (list, tuple))
                    or len(raw_size) != 2
                    or any(type(v) is not int or v <= 0 for v in raw_size)
                ):
                    raise ValueError(f"View {i} needs two positive integers for size [width, height]")
                w_v, h_v = int(raw_size[0]), int(raw_size[1])
                scene = deepcopy(row["scene"])
                validated = validator.set_state(
                    self.workspace, scene=scene, size=[w_v, h_v], lock_subject_size=current["lock_subject_size"]
                )
                # Expand omitted orbit angles even for views not selected yet.
                camera = scene["camera"]
                if "lens" in camera:
                    for key in ("yaw", "pitch", "roll", "fov"):
                        if key in validated["scene"]["camera"]:
                            camera.setdefault(key, validated["scene"]["camera"][key])
                seen = set()
                for grp in POINT_GROUPS:
                    pins = row.get(grp, {})
                    if not isinstance(pins, dict):
                        raise ValueError(f"View {i} needs an object for {grp}")
                    for name, xy in pins.items():
                        if not name.strip() or name in seen:
                            raise ValueError(f"Missing or duplicate point name {name} in view {i}")
                        seen.add(name)
                        coords = vector(xy, 3 if grp == "observed" else 2)
                        if grp == "observed" and coords[2] <= 0:
                            raise ValueError(f"View {i} requires positive measurement uncertainty for {name}")
                fg = row.get("fit_gaze", False)
                if not isinstance(fg, (bool, dict)):
                    raise ValueError(f"View {i} fit_gaze must be a boolean or an object")
                crown_raw = row.get("crown")
                validated_crown = (
                    _validate_crown(crown_raw, w_v, h_v, i) if crown_raw is not None else None
                )
                entry: dict[str, Any] = {
                    "name": f"View {i}",
                    "image_path": img_path,
                    "size": [w_v, h_v],
                    "scene": scene,
                    "observed": deepcopy(row.get("observed", {})),
                    "register": deepcopy(row.get("register", {})),
                    "check": deepcopy(row.get("check", {})),
                    "fit_gaze": deepcopy(fg),
                }
                if validated_crown is not None:
                    entry["crown"] = validated_crown
                parsed_views.append(entry)

            if not resolve_legacy_corners(parsed_views, self._ask_corner):
                self.toastRequested.emit("Import canceled. Draft unchanged")
                return
            # Commit only after the entire file validates cleanly.
            self._views = parsed_views
            self._crown_error = None
            self._invalidate_fit_result()
            if parsed_adjust is not None:
                self._syncing = True
                try:
                    self.adjust_edit.setPlainText(json.dumps(parsed_adjust, ensure_ascii=False))
                    select(self.adjust_preset_combo, "Custom adjust JSON")
                finally:
                    self._syncing = False
            self._current_idx = 0
            self.select_view(0, sync_previous=False)
            self.toastRequested.emit(f"Imported {len(self._views)} views")
        except Exception as exc:
            self.toastRequested.emit(f"Import failed. {exc}")
