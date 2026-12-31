"""Floating frosted-glass HUD (angles/focal Dolly Zoom, 3 layers + 9 pens, pose, presets, drag-out, export bar)."""
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDrag, QGuiApplication, QPainter, QPen
from PySide6.QtCore import QMimeData
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core.guide_styles import GUIDE_LAYERS, VIEW_PROFILES, load_guide_styles
from ..core.models import KINDS as MODEL_KINDS
from ..core.projection import compile_projection
from ..core.space import ANGLES, focal_mm_to_fov, fov_to_focal_mm
from ..errors import LoomCastError
from ..render.png_renderer import export_png
from ..render.psd_exporter import export_psd
from ..render.svg_exporter import export_layered_svg, export_split_svgs
from ..services.dna_service import dna_list, resolve_dna
from ..stage.state import BACKGROUND_MODES, EXPORT_PRESETS, StageManager, normalize_orbit_camera
from ..workspace import Workspace
from .i18n import add_choices, caption, display, notice, refresh_choices, select, tooltip, tr
from .presets_panel import PresetsPanel

VIEW_PROFILE_LABELS = {
    "minimal_sketch": "Minimal sketch",
    "head_planes": "Head planes",
    "eye_study": "Eye study",
    "landmarks_only": "Bony landmarks",
    "perspective_grid": "Perspective grid",
    "full_structure": "Full structure",
}

OCCLUSION_LABELS = {
    "full": "All lines",
    "dim_occluded": "Dim hidden",
    "visible_only": "Visible only",
}

BG_LABELS = {
    "transparent": "Transparent",
    "white": "White",
    "gray": "Gray",
    "checker": "Checker",
}

DRAG_FORMAT_LABELS = {
    "svg_layered": "Drag SVG",
    "svg_split": "Drag 3 SVGs",
    "psd": "Drag PSD",
    "png": "Drag PNG",
}


class _FineSlider(QSlider):
    """QSlider supporting Shift+drag (0.1x precision) and right-click/double-click reset."""

    resetRequested = Signal()

    def __init__(self, orientation=Qt.Orientation.Horizontal, parent=None):
        super().__init__(orientation, parent)
        self._fine_anchor_x = 0.0
        self._fine_anchor_val = 0

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.resetRequested.emit()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self._fine_anchor_x = event.position().x()
            self._fine_anchor_val = self.value()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton and event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            dx = event.position().x() - self._fine_anchor_x
            span = max(1, self.maximum() - self.minimum())
            width = max(1, self.width())
            # 0.1x sensitivity compared to normal slider travel
            delta = int(round(dx * span / width * 0.1))
            self.setValue(max(self.minimum(), min(self.maximum(), self._fine_anchor_val + delta)))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseDoubleClickEvent(self, event):
        self.resetRequested.emit()
        event.accept()


class _ResetLabel(QLabel):
    doubleClicked = Signal()

    def mouseDoubleClickEvent(self, event):
        self.doubleClicked.emit()
        event.accept()


class PrecisionSlider(QWidget):
    """Label + Shift-fine slider + double-click-editable spinbox + reset on double/right click."""

    valueChanged = Signal(float)
    dragFinished = Signal()

    def __init__(
        self,
        label_text: str,
        low: float,
        high: float,
        default: float,
        *,
        step: float = 0.1,
        decimals: int = 1,
        suffix: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self._low = float(low)
        self._high = float(high)
        self._default = float(default)
        self._scale = int(round(1.0 / step)) if step > 0 else 10
        self._blocking = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        self.label = caption(_ResetLabel(label_text))
        tooltip(self.label, "Double-click the label or right-click the slider to reset. Shift-drag for fine control (0.1×)")
        self.label.doubleClicked.connect(self.reset_value)

        self.spin = QDoubleSpinBox()
        self.spin.setRange(self._low, self._high)
        self.spin.setDecimals(decimals)
        self.spin.setSingleStep(step)
        self.spin.setSuffix(suffix)
        self.spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.spin.setFixedWidth(86)
        self.spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.spin.valueChanged.connect(self._on_spin)

        top.addWidget(self.label)
        top.addStretch(1)
        top.addWidget(self.spin)
        lay.addLayout(top)

        self.slider = _FineSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(int(round(self._low * self._scale)), int(round(self._high * self._scale)))
        self.slider.valueChanged.connect(self._on_slider)
        self.slider.sliderReleased.connect(self.dragFinished.emit)
        self.slider.resetRequested.connect(self.reset_value)
        lay.addWidget(self.slider)

        self.set_value(default, emit=False)

    def value(self) -> float:
        return float(self.spin.value())

    def set_range(self, low: float, high: float) -> None:
        self._low, self._high = float(low), float(high)
        self._blocking = True
        self.spin.setRange(self._low, self._high)
        self.slider.setRange(int(round(self._low * self._scale)), int(round(self._high * self._scale)))
        self._blocking = False

    def set_value(self, val: float, *, emit: bool = False) -> None:
        clamped = max(self._low, min(self._high, float(val)))
        self._blocking = not emit
        self.spin.setValue(clamped)
        self.slider.setValue(int(round(clamped * self._scale)))
        self._blocking = False

    def reset_value(self) -> None:
        self.set_value(self._default, emit=True)
        self.dragFinished.emit()

    def setEnabled(self, enabled: bool) -> None:
        super().setEnabled(enabled)
        self.slider.setEnabled(enabled)
        self.spin.setEnabled(enabled)

    def _on_slider(self, iv: int) -> None:
        if self._blocking:
            return
        fv = iv / self._scale
        self._blocking = True
        self.spin.setValue(fv)
        self._blocking = False
        self.valueChanged.emit(fv)

    def _on_spin(self, fv: float) -> None:
        if self._blocking:
            return
        self._blocking = True
        self.slider.setValue(int(round(fv * self._scale)))
        self._blocking = False
        self.valueChanged.emit(float(fv))
        self.dragFinished.emit()


class GazePad(QWidget):
    """2D XY target pad for manual eye gaze aiming."""

    targetChanged = Signal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(112, 82)
        self._gx = 0.0
        self._gy = 0.0

    def set_xy(self, gx: float, gy: float) -> None:
        self._gx = max(-1.0, min(1.0, float(gx)))
        self._gy = max(-1.0, min(1.0, float(gy)))
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        p.setBrush(QColor(14, 16, 22, 210))
        p.setPen(QPen(QColor(255, 255, 255, 42), 1))
        p.drawRoundedRect(rect, 6, 6)
        cx, cy = rect.center().x(), rect.center().y()
        p.setPen(QPen(QColor(255, 255, 255, 28), 1, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(cx, rect.top() + 4), QPointF(cx, rect.bottom() - 4))
        p.drawLine(QPointF(rect.left() + 4, cy), QPointF(rect.right() - 4, cy))
        px = cx + self._gx * (rect.width() * 0.42)
        py = cy - self._gy * (rect.height() * 0.40)
        p.setBrush(QColor("#4E8DFF"))
        p.setPen(QPen(QColor("#FFFFFF"), 1.5))
        p.drawEllipse(QPointF(px, py), 5.5, 5.5)
        p.end()

    def _emit_from_pos(self, pos: QPointF) -> None:
        if not self.isEnabled():
            return
        nx = (pos.x() - self.width() * 0.5) / (self.width() * 0.42)
        ny = -(pos.y() - self.height() * 0.5) / (self.height() * 0.40)
        self.set_xy(nx, ny)
        self.targetChanged.emit(self._gx, self._gy)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._emit_from_pos(event.position())
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._emit_from_pos(event.position())
            event.accept()


class DragOutHandle(QPushButton):
    """Corner handle initiating native OS QDrag of SVG / split SVGs / PSD / PNG."""

    formatChanged = Signal(str)
    toastRequested = Signal(str)

    def __init__(self, workspace: Workspace, manager: StageManager, drag_format: str = "svg_layered", parent=None):
        super().__init__(parent)
        self.workspace = workspace
        self.manager = manager
        self.setObjectName("DragHandle")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self._drag_format = drag_format if drag_format in EXPORT_PRESETS else "svg_layered"
        self._press_pos = None
        tooltip(self, "Drag into CSP, Photoshop or Krita. Right-click to choose a default format")
        self._update_label()

    @property
    def drag_format(self) -> str:
        return self._drag_format

    def set_drag_format(self, fmt: str) -> None:
        if fmt in EXPORT_PRESETS:
            self._drag_format = fmt
            self._update_label()
            self.formatChanged.emit(fmt)

    def _update_label(self) -> None:
        self.setText("⤢ " + tr(self, DRAG_FORMAT_LABELS[self._drag_format]))

    def prepare_drag_files(self) -> list[Path]:
        """Generate drag-out file(s) matching exact current window state and display filters."""
        state = self.manager.snapshot(self.workspace)
        dna_data, _ = resolve_dna(self.workspace, state["dna"])
        measure_vis = state["occlusion_mode"] != "full"
        ir, _ = compile_projection(
            state["size"][0],
            state["size"][1],
            state["scene"],
            dna_data,
            measure_visibility=measure_vis,
            occlusion_mode=state["occlusion_mode"],
        )
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        out_dir = self.workspace.safe_path(".drag_cache", stamp)
        out_dir.mkdir(parents=True, exist_ok=True)
        fk = dict(
            view_profile=state["view_profile"],
            layer_visibility=state["layer_visibility"],
            pen_visibility=state["pen_visibility"],
            layer_opacity=state["layer_opacity"],
            stroke_scale=state["stroke_scale"],
            occlusion_mode=state["occlusion_mode"],
        )
        fmt = self._drag_format
        if fmt == "svg_layered":
            return [export_layered_svg(ir, out_dir / "guides.svg", transparent=True, **fk)]
        if fmt == "svg_split":
            return export_split_svgs(ir, out_dir / "layers", transparent=True, **fk)
        if fmt == "psd":
            return [export_psd(ir, out_dir / "guides.psd", scale=1, include_paper_bg=False, **fk)]
        return [export_png(ir, out_dir / "guides.png", scale=1, transparent=True, **fk)]

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        labels = {
            "svg_layered": "Layered SVG (guides.svg · Illustrator, Affinity, Inkscape, Figma)",
            "svg_split": "3 SVG files (layers/*.svg · Clip Studio Paint)",
            "psd": "3-layer RGBA PSD (guides.psd · Photoshop, Procreate, Krita)",
            "png": "Transparent PNG (guides.png)",
        }
        for fmt, text in labels.items():
            act = QAction(tr(self, text), menu)
            act.setCheckable(True)
            act.setChecked(fmt == self._drag_format)
            act.triggered.connect(lambda _, f=fmt: self.set_drag_format(f))
            menu.addAction(act)
        menu.exec(event.globalPos())

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (
            event.buttons() & Qt.MouseButton.LeftButton
            and self._press_pos is not None
            and (event.position() - self._press_pos).manhattanLength() >= 6
        ):
            self._press_pos = None
            self.start_drag()
            return
        super().mouseMoveEvent(event)

    def start_drag(self) -> None:
        try:
            files = self.prepare_drag_files()
        except Exception as exc:
            self.toastRequested.emit(f"Drag failed. {exc}")
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(p)) for p in files])
        drag = QDrag(self)
        drag.setMimeData(mime)
        self.toastRequested.emit(f"Dragged {len(files)} files ({self._drag_format})")
        try:
            drag.exec(Qt.DropAction.CopyAction)
        finally:
            drag.deleteLater()


def fitting_columns(items, preferred: int, width: int) -> int:
    """Wrap when a font or translation is wider than the usual compact grid."""
    for count in range(preferred, 1, -1):
        widths = [max(min(w.maximumWidth(), w.sizeHint().width()) for w in items[i::count])
                  for i in range(count)]
        if sum(widths) + (count - 1) * 3 + 12 <= width:
            return count
    return 1


class ExportBar(QFrame):
    """Compact Ctrl+E export bar synced to current window state."""

    toastRequested = Signal(str)
    visibilityChanged = Signal()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.visibilityChanged.emit()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.visibilityChanged.emit()

    def __init__(self, workspace: Workspace, manager: StageManager, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        self.manager = manager
        self.setObjectName("ExportBar")

        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(8, 6, 8, 6)
        self._grid.setSpacing(4)
        self._compact: bool | None = None

        self.fmt_checks = {
            "svg_layered": caption(QCheckBox("Layered SVG")),
            "svg_split": caption(QCheckBox("Split SVG")),
            "psd": caption(QCheckBox("PSD")),
            "png": caption(QCheckBox("PNG")),
        }
        for chk in self.fmt_checks.values():
            chk.setChecked(True)

        self.scale_combo = QComboBox()
        self.scale_combo.addItem("1×", 1)
        self.scale_combo.addItem("2×", 2)

        self.transparent_chk = caption(QCheckBox("Transparent"))
        self.transparent_chk.setChecked(True)

        self._copy_btn = caption(QPushButton("Copy"))
        self._copy_btn.clicked.connect(lambda: self._run_export(copy_only=True))

        self._exp_btn = caption(QPushButton("Export"))
        self._exp_btn.setObjectName("PrimaryBtn")
        self._exp_btn.clicked.connect(lambda: self._run_export(copy_only=False))

        self._close_btn = QPushButton("×")
        self._close_btn.setFixedWidth(24)
        self._close_btn.clicked.connect(self.hide)

        self._items: list[QWidget] = [
            *self.fmt_checks.values(),
            self.scale_combo,
            self.transparent_chk,
            self._copy_btn,
            self._exp_btn,
            self._close_btn,
        ]
        self.set_compact(False)
        self.hide()

    def set_compact(self, compact: bool) -> None:
        columns = fitting_columns(self._items, 3, self.window().width() - 16) if compact else len(self._items)
        if getattr(self, "_columns", 0) == columns:
            return
        self._compact = compact
        self._columns = columns
        while self._grid.count():
            self._grid.takeAt(0)
        if compact:
            self._grid.setContentsMargins(5, 5, 5, 5)
            self._grid.setSpacing(3)
            for idx, w in enumerate(self._items):
                self._grid.addWidget(w, idx // columns, idx % columns)
        else:
            self._grid.setContentsMargins(8, 6, 8, 6)
            self._grid.setSpacing(4)
            for col, w in enumerate(self._items):
                self._grid.addWidget(w, 0, col)
        self.adjustSize()

    def _run_export(self, *, copy_only: bool) -> None:
        fmts = [k for k, chk in self.fmt_checks.items() if chk.isChecked()]
        if not fmts:
            fmts = ["png"]
        scale = int(self.scale_combo.currentData() or 1)
        transparent = self.transparent_chk.isChecked()
        stamp = datetime.now().strftime("export_%Y%m%d_%H%M%S")
        try:
            res = self.manager.export_current(
                self.workspace,
                formats=["png"] if copy_only else fmts,
                out_name=stamp,
                scale=scale,
                transparent=transparent,
                copy_to_clipboard=copy_only,
            )
            if copy_only:
                ok = res.get("clipboard", {}).get("copied", False)
                self.toastRequested.emit("Copied to clipboard" if ok else "Exported. Clipboard unavailable")
            else:
                self.toastRequested.emit(f"Exported to projections/{res['name']}")
                self.hide()
        except LoomCastError as exc:
            self.toastRequested.emit(exc.message)


class FloatingHUD(QFrame):
    """Dark frosted-glass right-side floating HUD overlaid without squeezing the canvas."""

    backgroundChanged = Signal(str)
    toastRequested = Signal(str)
    closeRequested = Signal()

    def __init__(self, workspace: Workspace, manager: StageManager, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        self.manager = manager
        self.setObjectName("FloatingPanel")
        self.setFixedWidth(322)
        self._syncing = False
        self._solo_layer: str | None = None
        self._pre_solo_visibility: dict[str, bool] | None = None
        self._guide_styles = load_guide_styles()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(6)

        header = QHBoxLayout()
        hdr_lbl = caption(QLabel("LoomCast · Controls"))
        hdr_lbl.setStyleSheet("font-weight: 700; color: #FFFFFF;")
        self.rev_lbl = QLabel("r1")
        self.rev_lbl.setObjectName("MutedText")
        hide_btn = caption(QPushButton("Close"))
        hide_btn.setFixedHeight(22)
        hide_btn.clicked.connect(self._on_close_clicked)
        header.addWidget(hdr_lbl)
        header.addStretch(1)
        header.addWidget(self.rev_lbl)
        header.addWidget(hide_btn)
        outer.addLayout(header)

        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)

        self.tabs.addTab(self._wrap_scroll(self._build_camera_tab()), "Camera")
        self.tabs.addTab(self._wrap_scroll(self._build_layers_tab()), "Layers")
        self.tabs.addTab(self._wrap_scroll(self._build_pose_tab()), "Pose")
        self.presets_panel = PresetsPanel(workspace, manager)
        self.presets_panel.toastRequested.connect(self.toastRequested.emit)
        self.tabs.addTab(self.presets_panel, "Presets")

        self.sync_from_state(manager.snapshot(workspace))
        self.hide()

    def refresh_language(self) -> None:
        for index, name in enumerate(("Camera", "Layers", "Pose", "Presets")):
            self.tabs.setTabText(index, tr(self, name))
        refresh_choices(self.model_combo, names=True)
        refresh_choices(self.lens_combo, names=True)
        for name in ("base_female", "base_male"):
            index = self.dna_combo.findData(name)
            if index >= 0:
                self.dna_combo.setItemText(index, tr(self, name))
        for i, (layer, button) in enumerate(self.layer_eye_btns.items(), 1):
            title = tr(self, layer)
            button.setText(f"{i} {title}")
            button.setToolTip(notice(self, f"Click to toggle. Alt-click to isolate {title}"))
        for name, button in self.pen_btns.items():
            button.setText("● " + display(self, name))
        caption = "▾ Hide 9 guide pens" if self.pen_toggle_btn.isChecked() else "▸ Show 9 guide pens"
        self.pen_toggle_btn.setText(tr(self, caption))
        self.presets_panel.refresh_language()

    def _wrap_scroll(self, widget: QWidget) -> QScrollArea:
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setWidget(widget)
        return sc

    # ── Tab 1: Character, Lens, Angle & Dolly Zoom ────────────────────────

    def _build_camera_tab(self) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(2, 4, 4, 4)
        lay.setSpacing(8)

        # DNA & Model & Lens card
        c1 = QFrame()
        c1.setObjectName("SectionCard")
        g = QGridLayout(c1)
        g.setContentsMargins(8, 8, 8, 8)
        g.setSpacing(5)
        g.addWidget(caption(QLabel("Character")), 0, 0)
        self.dna_combo = QComboBox()
        self._refresh_dna_combo()
        self.dna_combo.currentIndexChanged.connect(lambda _: self._on_dna_changed(self.dna_combo.currentData()))
        g.addWidget(self.dna_combo, 0, 1)

        g.addWidget(caption(QLabel("Model")), 1, 0)
        self.model_combo = QComboBox()
        add_choices(self.model_combo, MODEL_KINDS)
        self.model_combo.currentIndexChanged.connect(lambda _: self._on_model_changed(self.model_combo.currentData()))
        g.addWidget(self.model_combo, 1, 1)

        g.addWidget(caption(QLabel("Camera")), 2, 0)
        self.lens_combo = QComboBox()
        add_choices(self.lens_combo, ANGLES)
        self.lens_combo.activated.connect(lambda _: self._on_lens_changed(self.lens_combo.currentData()))
        g.addWidget(self.lens_combo, 2, 1)

        g.addWidget(caption(QLabel("Background")), 3, 0)
        bg_row = QGridLayout()
        bg_row.setSpacing(3)
        self.bg_group = QButtonGroup(self)
        self.bg_btns: dict[str, QPushButton] = {}
        for index, mode in enumerate(BACKGROUND_MODES):
            b = caption(QPushButton(BG_LABELS[mode]))
            b.setCheckable(True)
            b.setFixedHeight(22)
            b.clicked.connect(lambda _, m=mode: self._on_bg_changed(m))
            self.bg_group.addButton(b)
            self.bg_btns[mode] = b
            bg_row.addWidget(b, index // 2, index % 2)
        g.addLayout(bg_row, 3, 1)
        lay.addWidget(c1)

        # Angles & Dolly Zoom card
        c2 = QFrame()
        c2.setObjectName("SectionCard")
        al = QVBoxLayout(c2)
        al.setContentsMargins(8, 8, 8, 8)
        al.setSpacing(6)
        at = caption(QLabel("Camera angles and focal length"))
        at.setObjectName("SectionTitle")
        al.addWidget(at)

        self.yaw_slider = PrecisionSlider("Yaw", -180, 180, 32, step=0.5, decimals=1, suffix="°")
        self.pitch_slider = PrecisionSlider("Pitch", -90, 90, 0, step=0.5, decimals=1, suffix="°")
        self.roll_slider = PrecisionSlider("Roll", -180, 180, 0, step=0.5, decimals=1, suffix="°")
        self.yaw_slider.valueChanged.connect(lambda _: self._commit_camera_from_sliders("yaw"))
        self.pitch_slider.valueChanged.connect(lambda _: self._commit_camera_from_sliders("pitch"))
        self.roll_slider.valueChanged.connect(lambda _: self._commit_camera_from_sliders("roll"))
        for sl in (self.yaw_slider, self.pitch_slider, self.roll_slider):
            al.addWidget(sl)

        self.lock_chk = caption(QCheckBox("Lock subject size (dolly zoom)"))
        self.lock_chk.setChecked(True)
        self.lock_chk.toggled.connect(self._on_lock_toggled)
        al.addWidget(self.lock_chk)

        self.focal_slider = PrecisionSlider("Focal length (35 mm)", 12, 200, 39, step=0.5, decimals=1, suffix="mm")
        self.fov_slider = PrecisionSlider("Vertical FOV", 6, 178, 34, step=0.5, decimals=1, suffix="°")
        self.extent_slider = PrecisionSlider("Extent", 0.3, 16.0, 1.45, step=0.05, decimals=2)

        self.focal_slider.valueChanged.connect(self._on_focal_changed)
        self.fov_slider.valueChanged.connect(self._on_fov_changed)
        self.extent_slider.valueChanged.connect(lambda _: self._commit_camera_from_sliders("extent"))

        al.addWidget(self.focal_slider)
        al.addWidget(self.fov_slider)
        al.addWidget(self.extent_slider)

        self.focal_hint = caption(QLabel("16 mm dramatic · 35 mm natural · 85 mm portrait"))
        self.focal_hint.setObjectName("MutedText")
        al.addWidget(self.focal_hint)
        lay.addWidget(c2)
        lay.addStretch(1)
        return box

    # ── Tab 2: 6 View Profiles, 3 Layers (Alt Solo), 9 Pens, Occlusion ───

    def _build_layers_tab(self) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(2, 4, 4, 4)
        lay.setSpacing(8)

        # 6 View Profiles
        vp_card = QFrame()
        vp_card.setObjectName("SectionCard")
        vpl = QVBoxLayout(vp_card)
        vpl.setContentsMargins(8, 8, 8, 8)
        vpl.setSpacing(5)
        vt = caption(QLabel("View profiles"))
        vt.setObjectName("SectionTitle")
        vpl.addWidget(vt)
        grid = QGridLayout()
        grid.setSpacing(4)
        self.profile_btns: dict[str, QPushButton] = {}
        for idx, (pid, _) in enumerate(VIEW_PROFILES.items()):
            btn = caption(QPushButton(VIEW_PROFILE_LABELS.get(pid, pid)))
            btn.setCheckable(True)
            btn.setFixedHeight(24)
            btn.clicked.connect(lambda _, p=pid: self._on_profile_clicked(p))
            self.profile_btns[pid] = btn
            grid.addWidget(btn, idx // 2, idx % 2)
        vpl.addLayout(grid)
        lay.addWidget(vp_card)

        # 3 Layer visibility + Alt-Solo + Opacity
        l_card = QFrame()
        l_card.setObjectName("SectionCard")
        ll = QVBoxLayout(l_card)
        ll.setContentsMargins(8, 8, 8, 8)
        ll.setSpacing(5)
        lt = caption(QLabel("3 layers · Alt-click to isolate"))
        lt.setObjectName("SectionTitle")
        ll.addWidget(lt)
        self.layer_eye_btns: dict[str, QPushButton] = {}
        self.layer_op_sliders: dict[str, QSlider] = {}
        self.layer_op_labels: dict[str, QLabel] = {}
        for idx, layer in enumerate(GUIDE_LAYERS, 1):
            row = QHBoxLayout()
            row.setSpacing(5)
            btn = QPushButton(f"{idx} {layer}")
            btn.setCheckable(True)
            btn.setChecked(True)
            btn.setFixedWidth(97)
            btn.setFixedHeight(24)
            btn.setToolTip(f"Click to toggle. Alt-click to isolate {layer}")
            btn.clicked.connect(lambda checked, ly=layer: self._on_layer_btn_clicked(ly, checked))
            sl = QSlider(Qt.Orientation.Horizontal)
            sl.setRange(0, 100)
            sl.setValue(100)
            sl.valueChanged.connect(lambda v, ly=layer: self._on_layer_opacity(ly, v))
            pct = QLabel("100%")
            pct.setFixedWidth(36)
            pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            pct.setObjectName("MutedText")
            self.layer_eye_btns[layer] = btn
            self.layer_op_sliders[layer] = sl
            self.layer_op_labels[layer] = pct
            row.addWidget(btn)
            row.addWidget(sl, 1)
            row.addWidget(pct)
            ll.addLayout(row)
        lay.addWidget(l_card)

        # Collapsible 9 pens
        self.pen_toggle_btn = QPushButton("▸ Show 9 guide pens")
        self.pen_toggle_btn.setCheckable(True)
        self.pen_toggle_btn.toggled.connect(self._toggle_pens_drawer)
        lay.addWidget(self.pen_toggle_btn)

        self.pens_drawer = QFrame()
        self.pens_drawer.setObjectName("SectionCard")
        pl = QGridLayout(self.pens_drawer)
        pl.setContentsMargins(8, 8, 8, 8)
        pl.setSpacing(4)
        self.pen_btns: dict[str, QPushButton] = {}
        for idx, (pen_name, spec) in enumerate(self._guide_styles["pens"].items()):
            b = QPushButton(f"● {pen_name}")
            b.setCheckable(True)
            b.setChecked(True)
            b.setFixedHeight(23)
            b.setStyleSheet(
                f"QPushButton {{ text-align: left; padding-left: 6px; }}"
                f"QPushButton:checked {{ border-left: 3px solid {spec['color']}; }}"
            )
            b.toggled.connect(lambda checked, pn=pen_name: self._on_pen_toggled(pn, checked))
            self.pen_btns[pen_name] = b
            pl.addWidget(b, idx // 2, idx % 2)
        self.pens_drawer.hide()
        lay.addWidget(self.pens_drawer)

        # Occlusion mode & stroke scale
        o_card = QFrame()
        o_card.setObjectName("SectionCard")
        ol = QVBoxLayout(o_card)
        ol.setContentsMargins(8, 8, 8, 8)
        ol.setSpacing(6)
        ot = caption(QLabel("Occlusion · applied when still"))
        ot.setObjectName("SectionTitle")
        ol.addWidget(ot)
        orow = QHBoxLayout()
        orow.setSpacing(4)
        self.occ_btns: dict[str, QPushButton] = {}
        for mode, text in OCCLUSION_LABELS.items():
            b = caption(QPushButton(text))
            b.setCheckable(True)
            b.setFixedHeight(24)
            b.clicked.connect(lambda _, m=mode: self._on_occ_changed(m))
            self.occ_btns[mode] = b
            orow.addWidget(b)
        ol.addLayout(orow)

        self.stroke_scale_slider = PrecisionSlider("Stroke width", 0.5, 2.5, 1.0, step=0.05, decimals=2, suffix="×")
        self.stroke_scale_slider.valueChanged.connect(self._on_stroke_scale_changed)
        ol.addWidget(self.stroke_scale_slider)
        lay.addWidget(o_card)

        note = caption(QLabel("Use click-through for a quick overlay. Drag out the three-layer SVG or PSD to draw in your art app."))
        note.setObjectName("MutedText")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addStretch(1)
        return box

    # ── Tab 3: Pose, Jaw, Eye Opening, Gaze Pad ─────────────

    def _build_pose_tab(self) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(2, 4, 4, 4)
        lay.setSpacing(8)

        # Head & Neck
        h_card = QFrame()
        h_card.setObjectName("SectionCard")
        hl = QVBoxLayout(h_card)
        hl.setContentsMargins(8, 8, 8, 8)
        hl.setSpacing(5)
        ht = caption(QLabel("Head / Neck / Jaw"))
        ht.setObjectName("SectionTitle")
        hl.addWidget(ht)

        self.head_sliders = [
            PrecisionSlider("Head X · Pitch", -45, 45, 0, step=0.5, suffix="°"),
            PrecisionSlider("Head Y · Yaw", -60, 60, 0, step=0.5, suffix="°"),
            PrecisionSlider("Head Z · Roll", -45, 45, 0, step=0.5, suffix="°"),
        ]
        self.neck_sliders = [
            PrecisionSlider("Neck X · Pitch", -35, 35, 0, step=0.5, suffix="°"),
            PrecisionSlider("Neck Y · Yaw", -45, 45, 0, step=0.5, suffix="°"),
            PrecisionSlider("Neck Z · Roll", -35, 35, 0, step=0.5, suffix="°"),
        ]
        self.jaw_slider = PrecisionSlider("Jaw opening", 0, 40, 0, step=0.5, suffix="°")
        for sl in (*self.head_sliders, *self.neck_sliders, self.jaw_slider):
            sl.valueChanged.connect(lambda _: self._commit_pose())
            hl.addWidget(sl)
        lay.addWidget(h_card)

        # Eyes & Gaze
        e_card = QFrame()
        e_card.setObjectName("SectionCard")
        el = QVBoxLayout(e_card)
        el.setContentsMargins(8, 8, 8, 8)
        el.setSpacing(5)
        et = caption(QLabel("Expression and gaze"))
        et.setObjectName("SectionTitle")
        el.addWidget(et)
        self.link_eyes_chk = caption(QCheckBox("Link eye openness"))
        self.link_eyes_chk.setChecked(True)
        el.addWidget(self.link_eyes_chk)
        self.l_eye_slider = PrecisionSlider("Left eye opening", 0, 100, 100, step=1, decimals=0, suffix="%")
        self.r_eye_slider = PrecisionSlider("Right eye opening", 0, 100, 100, step=1, decimals=0, suffix="%")
        self.l_eye_slider.valueChanged.connect(lambda v: self._on_eye_slider("left", v))
        self.r_eye_slider.valueChanged.connect(lambda v: self._on_eye_slider("right", v))
        el.addWidget(self.l_eye_slider)
        el.addWidget(self.r_eye_slider)

        grow = QHBoxLayout()
        self.gaze_btns: dict[str, QPushButton] = {}
        for gm, lbl in (("straight", "Straight"), ("camera", "At camera"), ("target", "Target")):
            b = caption(QPushButton(lbl))
            b.setCheckable(True)
            b.setFixedHeight(23)
            b.clicked.connect(lambda _, m=gm: self._on_gaze_mode(m))
            self.gaze_btns[gm] = b
            grow.addWidget(b)
        el.addLayout(grow)

        pad_row = QHBoxLayout()
        self.gaze_pad = GazePad()
        self.gaze_pad.targetChanged.connect(self._on_gaze_pad)
        pad_row.addWidget(self.gaze_pad)
        pad_hint = caption(QLabel("Drag the blue dot to aim both eyes"))
        pad_hint.setObjectName("MutedText")
        pad_hint.setWordWrap(True)
        pad_row.addWidget(pad_hint, 1)
        el.addLayout(pad_row)
        lay.addWidget(e_card)

        lay.addStretch(1)
        return box

    def _refresh_dna_combo(self) -> None:
        cur = self.dna_combo.currentData()
        self.dna_combo.blockSignals(True)
        self.dna_combo.clear()
        try:
            for item in dna_list(self.workspace):
                name = item["name"]
                self.dna_combo.addItem(tr(self, name) if name in ("base_female", "base_male") else name, name)
        except Exception:
            for name in ("base_female", "base_male"):
                self.dna_combo.addItem(tr(self, name), name)
        if cur:
            select(self.dna_combo, cur)
        self.dna_combo.blockSignals(False)

    # ── Sync from StageManager snapshot ───────────────────────────────────

    def sync_from_state(self, state: dict) -> None:
        self._syncing = True
        try:
            self.rev_lbl.setText(f"r{state['revision']}")
            self._refresh_dna_combo()
            self.dna_combo.blockSignals(True)
            select(self.dna_combo, state["dna"])
            self.dna_combo.blockSignals(False)

            scene = state["scene"]
            model = scene["model"]
            self.model_combo.blockSignals(True)
            select(self.model_combo, model)
            self.model_combo.blockSignals(False)

            cam = scene.get("camera", {})
            if "lens" in cam:
                cam = normalize_orbit_camera(cam, lock_subject_size=state["lock_subject_size"])
                lens = cam["lens"]
                self.lens_combo.blockSignals(True)
                select(self.lens_combo, lens)
                self.lens_combo.blockSignals(False)
                self.yaw_slider.set_value(cam["yaw"])
                self.pitch_slider.set_value(cam["pitch"])
                self.roll_slider.set_value(cam["roll"])
                self.extent_slider.set_value(cam["extent"])

                is_ortho = lens in ("orthographic", "isometric")
                is_fisheye = lens == "fisheye"
                self.focal_slider.setEnabled(not is_ortho and not is_fisheye)
                self.fov_slider.setEnabled(not is_ortho)
                self.lock_chk.setEnabled(not is_ortho)
                self.lock_chk.blockSignals(True)
                self.lock_chk.setChecked(bool(state["lock_subject_size"]))
                self.lock_chk.blockSignals(False)
                if not is_ortho:
                    fov_val = float(cam["fov"])
                    self.fov_slider.set_range(20 if is_fisheye else 6, 180 if is_fisheye else 178)
                    self.fov_slider.set_value(fov_val)
                    if not is_fisheye:
                        fmm = fov_to_focal_mm(fov_val)
                        self.focal_slider.set_value(fmm)

            bg = state.get("background_mode", "gray")
            for mode, btn in self.bg_btns.items():
                btn.blockSignals(True)
                btn.setChecked(mode == bg)
                btn.blockSignals(False)

            # Layers, profiles, pens, occlusion
            vp = state.get("view_profile")
            for pid, btn in self.profile_btns.items():
                btn.blockSignals(True)
                btn.setChecked(pid == vp)
                btn.blockSignals(False)

            for layer in GUIDE_LAYERS:
                vis = bool(state["layer_visibility"].get(layer, True))
                op_pct = int(round(float(state["layer_opacity"].get(layer, 1.0)) * 100))
                self.layer_eye_btns[layer].blockSignals(True)
                self.layer_eye_btns[layer].setChecked(vis)
                self.layer_eye_btns[layer].blockSignals(False)
                self.layer_op_sliders[layer].blockSignals(True)
                self.layer_op_sliders[layer].setValue(op_pct)
                self.layer_op_sliders[layer].blockSignals(False)
                self.layer_op_labels[layer].setText(f"{op_pct}%")

            for pn, btn in self.pen_btns.items():
                btn.blockSignals(True)
                btn.setChecked(bool(state["pen_visibility"].get(pn, True)))
                btn.blockSignals(False)

            occ = state.get("occlusion_mode", "full")
            for mode, btn in self.occ_btns.items():
                btn.blockSignals(True)
                btn.setChecked(mode == occ)
                btn.blockSignals(False)
            self.stroke_scale_slider.set_value(float(state.get("stroke_scale", 1.0)))

            # Pose & expression
            pose = scene.get("pose", {})
            has_head = "Head" in pose
            has_neck = "Neck" in pose
            for i, sl in enumerate(self.head_sliders):
                sl.setEnabled(has_head)
                if has_head:
                    sl.set_value(pose["Head"].get("rotation", [0, 0, 0])[i])
            for i, sl in enumerate(self.neck_sliders):
                sl.setEnabled(has_neck)
                if has_neck:
                    sl.set_value(pose["Neck"].get("rotation", [0, 0, 0])[i])
            self.jaw_slider.setEnabled(model != "hand")
            if model != "hand":
                self.jaw_slider.set_value(pose.get("Jaw", {}).get("rotation", [0, 0, 0])[0])

            expr = scene.get("expression", {})
            self.l_eye_slider.setEnabled(model != "hand")
            self.r_eye_slider.setEnabled(model != "hand")
            self.l_eye_slider.set_value(float(expr.get("LeftEyeOpenness", 1.0)) * 100.0)
            self.r_eye_slider.set_value(float(expr.get("RightEyeOpenness", 1.0)) * 100.0)

            gaze = scene.get("gaze")
            gm = "straight" if gaze is None else "camera" if gaze == {} else "target"
            for mode, btn in self.gaze_btns.items():
                btn.setEnabled(model != "hand")
                btn.blockSignals(True)
                btn.setChecked(mode == gm)
                btn.blockSignals(False)
            self.gaze_pad.setEnabled(model != "hand" and gm == "target")
            if gm == "target" and "target" in gaze and "target" in cam:
                dx = gaze["target"][0] - cam["target"][0]
                dy = gaze["target"][1] - cam["target"][1]
                self.gaze_pad.set_xy(dx / 2.0, dy / 1.5)
            else:
                self.gaze_pad.set_xy(0.0, 0.0)

        finally:
            self._syncing = False

    # ── UI event handlers ─────────────────────────────────────────────────

    def toggle_layer_solo(self, layer: str) -> None:
        """Alt+Click solo: isolate one layer; Alt+Click same layer again restores prior state."""
        cur = self.manager.snapshot(self.workspace)["layer_visibility"]
        if self._solo_layer == layer and self._pre_solo_visibility is not None:
            restore = dict(self._pre_solo_visibility)
            self._solo_layer = None
            self._pre_solo_visibility = None
            self.manager.set_state(self.workspace, layer_visibility=restore, source="ui", update_anchor=False)
            self.toastRequested.emit("Restored layer visibility")
        else:
            if self._pre_solo_visibility is None:
                self._pre_solo_visibility = dict(cur)
            self._solo_layer = layer
            solo = {ly: (ly == layer) for ly in GUIDE_LAYERS}
            self.manager.set_state(self.workspace, layer_visibility=solo, source="ui", update_anchor=False)
            self.toastRequested.emit(f"Isolated {tr(self, layer)}")

    def _on_layer_btn_clicked(self, layer: str, checked: bool) -> None:
        if self._syncing:
            return
        if QGuiApplication.keyboardModifiers() & Qt.KeyboardModifier.AltModifier:
            self.toggle_layer_solo(layer)
            return
        self._solo_layer = None
        self._pre_solo_visibility = None
        self.manager.set_state(self.workspace, layer_visibility={layer: checked}, source="ui", update_anchor=False)

    def _on_layer_opacity(self, layer: str, pct: int) -> None:
        self.layer_op_labels[layer].setText(f"{pct}%")
        if self._syncing:
            return
        self.manager.set_state(self.workspace, layer_opacity={layer: pct / 100.0}, source="ui", update_anchor=False)

    def _toggle_pens_drawer(self, expanded: bool) -> None:
        self.pens_drawer.setVisible(expanded)
        self.pen_toggle_btn.setText(tr(self, "▾ Hide 9 guide pens" if expanded else "▸ Show 9 guide pens"))

    def _on_pen_toggled(self, pen_name: str, checked: bool) -> None:
        if self._syncing:
            return
        self.manager.set_state(self.workspace, pen_visibility={pen_name: checked}, source="ui", update_anchor=False)

    def _on_profile_clicked(self, profile_id: str) -> None:
        if self._syncing:
            return
        self.manager.set_state(self.workspace, view_profile=profile_id, source="ui", update_anchor=False)
        self.toastRequested.emit(f"Profile · {tr(self, VIEW_PROFILE_LABELS.get(profile_id, profile_id))}")

    def _on_occ_changed(self, mode: str) -> None:
        if self._syncing:
            return
        self.manager.set_state(self.workspace, occlusion_mode=mode, source="ui", update_anchor=False)

    def _on_stroke_scale_changed(self, val: float) -> None:
        if self._syncing:
            return
        self.manager.set_state(self.workspace, stroke_scale=val, source="ui", update_anchor=False)

    def _on_dna_changed(self, dna_name: str) -> None:
        if self._syncing or not dna_name:
            return
        self.manager.set_state(self.workspace, dna=dna_name, source="ui", update_anchor=False)

    def _on_model_changed(self, model_name: str) -> None:
        if self._syncing or not model_name:
            return
        self.manager.adjust(self.workspace, {"model": model_name}, source="ui")

    def _on_lens_changed(self, lens_name: str) -> None:
        if self._syncing or not lens_name:
            return
        self.manager.adjust(self.workspace, {"lens": lens_name}, source="ui")

    def _on_bg_changed(self, mode: str) -> None:
        if self._syncing:
            return
        self.manager.set_state(self.workspace, background_mode=mode, source="ui", update_anchor=False)
        self.backgroundChanged.emit(mode)

    def _on_lock_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        self.manager.set_state(self.workspace, lock_subject_size=checked, source="ui", update_anchor=False)

    def _on_close_clicked(self) -> None:
        self.hide()
        self.closeRequested.emit()

    def _on_focal_changed(self, mm: float) -> None:
        if self._syncing:
            return
        fov = focal_mm_to_fov(mm)
        self._syncing = True
        self.fov_slider.set_value(fov)
        self._syncing = False
        self._commit_camera_from_sliders("fov", fov_override=round(fov, 4))

    def _on_fov_changed(self, fov: float) -> None:
        if self._syncing:
            return
        if self.focal_slider.isEnabled() and 6.0 <= fov <= 175.0:
            self._syncing = True
            self.focal_slider.set_value(fov_to_focal_mm(fov))
            self._syncing = False
        self._commit_camera_from_sliders("fov", fov_override=round(float(fov), 4))

    def _commit_camera_from_sliders(self, changed_field: str | None = None, *, fov_override: float | None = None) -> None:
        if self._syncing:
            return
        state = self.manager.snapshot(self.workspace)
        scene = deepcopy(state["scene"])
        cam = scene.get("camera", {})
        if "lens" not in cam:
            return
        cam = normalize_orbit_camera(cam, lock_subject_size=state["lock_subject_size"])
        # Only update the field being edited so unedited fields retain their full floating-point precision.
        if changed_field is None or changed_field == "yaw":
            cam["yaw"] = round(self.yaw_slider.value(), 3)
        if changed_field is None or changed_field == "pitch":
            cam["pitch"] = round(self.pitch_slider.value(), 3)
        if changed_field is None or changed_field == "roll":
            cam["roll"] = round(self.roll_slider.value(), 3)
        if changed_field is None or changed_field == "extent":
            cam["extent"] = round(self.extent_slider.value(), 4)
        if (changed_field is None or changed_field == "fov") and cam["lens"] not in ("orthographic", "isometric"):
            cam["fov"] = round(self.fov_slider.value(), 3) if fov_override is None else float(fov_override)
        scene["camera"] = cam
        self.manager.set_state(self.workspace, scene=scene, source="ui", update_anchor=False)

    def _commit_pose(self) -> None:
        if self._syncing:
            return
        state = self.manager.snapshot(self.workspace)
        scene = deepcopy(state["scene"])
        pose = scene["pose"]
        if "Head" in pose:
            pose["Head"]["rotation"] = [round(sl.value(), 2) for sl in self.head_sliders]
        if "Neck" in pose:
            pose["Neck"]["rotation"] = [round(sl.value(), 2) for sl in self.neck_sliders]
        if scene["model"] != "hand":
            jv = round(self.jaw_slider.value(), 2)
            if jv > 0 or "Jaw" in pose:
                pose["Jaw"] = {"rotation": [jv, 0.0, 0.0]}
        self.manager.set_state(self.workspace, scene=scene, source="ui", update_anchor=False)

    def _on_eye_slider(self, side: str, val: float) -> None:
        if self._syncing:
            return
        ratio = round(val / 100.0, 3)
        delta: dict = {}
        if self.link_eyes_chk.isChecked():
            self._syncing = True
            self.l_eye_slider.set_value(val)
            self.r_eye_slider.set_value(val)
            self._syncing = False
            delta["left_eye_open"] = ratio
            delta["right_eye_open"] = ratio
        elif side == "left":
            delta["left_eye_open"] = ratio
        else:
            delta["right_eye_open"] = ratio
        self.manager.adjust(self.workspace, delta, source="ui")

    def _on_gaze_mode(self, mode: str) -> None:
        if self._syncing:
            return
        self.manager.adjust(self.workspace, {"gaze_mode": mode}, source="ui")

    def _on_gaze_pad(self, gx: float, gy: float) -> None:
        if self._syncing:
            return
        state = self.manager.snapshot(self.workspace)
        scene = deepcopy(state["scene"])
        t = scene["camera"]["target"]
        scene["gaze"] = {"target": [round(t[0] + gx * 2.0, 4), round(t[1] + gy * 1.5, 4), round(t[2] + 2.5, 4)]}
        self.manager.set_state(self.workspace, scene=scene, source="ui", update_anchor=False)
