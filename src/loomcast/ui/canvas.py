"""60fps QPainter PureRef canvas with WorldGuideCache, settle pass, gestures, and edge resize."""
from copy import deepcopy
from pathlib import Path
import struct
import sys
import time

from PySide6.QtCore import QByteArray, QDataStream, QIODevice, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from ..core.dna import builtin_catalog
from ..core.guide_styles import DIM_OCCLUDED_FACTOR, GUIDE_LAYERS
from ..core.projection import WorldGuideCache
from ..core.scene import camera_settings
from ..core.space import Camera, add, scale
from ..core.validation import fingerprint
from ..errors import LoomCastError
from ..services.dna_service import resolve_dna
from ..stage.calculation import landmark_hint
from .i18n import notice, tr
from ..stage.calibration_options import MOUTH_CORNERS
from ..stage.state import StageManager, normalize_orbit_camera
from ..workspace import Workspace

RESIZE_MARGIN = 6
SNAP_DISTANCE = 12


def _polygon(points):
    """QDataStream reads a QPolygonF from one contiguous array of double pairs."""
    if hasattr(points, "tobytes") and points.nbytes == len(points) * 16:
        raw = QByteArray(struct.pack("=I", len(points)) + points.tobytes())
        stream = QDataStream(raw, QIODevice.OpenModeFlag.ReadOnly)
        if sys.byteorder == "little":
            stream.setByteOrder(QDataStream.ByteOrder.LittleEndian)
        polygon = QPolygonF()
        stream >> polygon
        if stream.status() == QDataStream.Status.Ok and polygon.size() == len(points):
            return polygon
    return QPolygonF([QPointF(x, y) for x, y in points])


class GuideCanvas(QWidget):
    """Single-viewport antialiased vector canvas driven by WorldGuideCache and StageManager."""

    opacityDeltaRequested = Signal(float)
    userInteracted = Signal()
    canvasPointPicked = Signal(float, float)
    landmarkHintChanged = Signal(str)
    imageFileDropped = Signal(str)
    viewportResized = Signal()

    _DROP_IMAGE_EXTS = frozenset((".png", ".jpg", ".jpeg", ".webp", ".bmp"))

    def __init__(self, workspace: Workspace, manager: StageManager, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        self.manager = manager
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._state: dict = manager.snapshot(workspace)
        self._dna_cache: dict[str, tuple[dict, str, tuple[int, int] | None]] = {}
        self._builtins = frozenset(builtin_catalog())
        self._qcolor_cache: dict[str, QColor] = {}
        self._world_cache: WorldGuideCache | None = None
        self._current_ir: dict | None = None
        self._is_interacting = False
        self._click_through = False
        self.last_frame_ms: float = 0.0
        self.last_project_ms: float = 0.0
        self.last_paint_ms: float = 0.0
        self.last_settle_ms: float = 0.0

        # v0.3 visual calibration overlay state (zero cost when inactive)
        self._ref_image: QImage | None = None
        self._ref_opacity: float = 0.55
        self._ref_visible: bool = True
        self._calibration_active: bool = False
        self._pick_mode: bool = False
        self._landmark = ""
        self._landmark_xy = None
        self._calibration_pins: dict[str, dict] = {}
        self._calibration_preview_points: dict[str, dict] | None = None
        self._preview_dna_override: dict | None = None

        self._drag_mode: str | None = None
        self._drag_start_pos = QPointF()
        self._drag_start_win = None
        self._drag_start_geo = None
        self._drag_start_cam: dict = {}
        self._resize_edges = ""

        self._settle_timer = QTimer(self)
        self._settle_timer.setSingleShot(True)
        self._settle_timer.setInterval(120)
        self._settle_timer.timeout.connect(self._run_settle_pass)

        self._sync_world_and_render(interactive=True, schedule_settle=True)

    def _dna_disk_stamp(self, name: str) -> tuple[int, int] | None:
        if name in self._builtins:
            return None
        try:
            ws_path = self.workspace.safe_under(self.workspace.dna_dir, name + ".json")
            if ws_path.is_file():
                st = ws_path.stat()
                return (int(st.st_mtime_ns), int(st.st_size))
        except Exception:
            pass
        return None

    def _is_dna_stale(self, name: str) -> bool:
        if self._preview_dna_override is not None:
            return False
        cached = self._dna_cache.get(name)
        if cached is None:
            return True
        _, _, cached_stamp = cached
        if name in self._builtins:
            return False
        return cached_stamp != self._dna_disk_stamp(name)

    def _get_dna(self, name: str) -> tuple[dict, str]:
        if self._preview_dna_override is not None:
            return self._preview_dna_override, fingerprint(self._preview_dna_override)
        cur_stamp = self._dna_disk_stamp(name)
        cached = self._dna_cache.get(name)
        if cached is not None:
            data, fp, cached_stamp = cached
            if name in self._builtins or cached_stamp == cur_stamp:
                return data, fp
        data, _ = resolve_dna(self.workspace, name)
        fp = fingerprint(data)
        self._dna_cache = {name: (data, fp, cur_stamp)}
        return data, fp

    def invalidate_dna_cache(self) -> None:
        self._dna_cache.clear()
        self._world_cache = None

    def set_calibration_active(self, active: bool) -> None:
        self._calibration_active = bool(active)
        if not active:
            self._pick_mode = False
            self.setCursor(Qt.CursorShape.ArrowCursor)
        self._refresh_landmark()
        self.update()

    def set_landmark(self, name: str) -> None:
        self._landmark = name.strip()
        self._refresh_landmark()
        self.update()

    def _refresh_landmark(self, scene=None) -> None:
        self._landmark_xy = None
        name = self._landmark
        if not self._calibration_active or not name or (not self._pick_mode and name not in MOUTH_CORNERS):
            self.landmarkHintChanged.emit("")
            return
        try:
            state = self._state
            preview = self._preview_dna_override is not None
            dna, _ = resolve_dna(self.workspace, state["dna"]) if preview else self._get_dna(state["dna"])
            self._landmark_xy, hint = landmark_hint(dna, scene or state["scene"], state["size"], name)
            if hint.startswith("Reference only · "):
                hint = tr(self, "Reference only") + " · " + notice(self, hint.removeprefix("Reference only · "))
            else:
                hint = tr(self, hint)
            if preview and self._landmark_xy is not None:
                hint = tr(self, "Original character") + " · " + hint
        except (KeyError, ValueError, TypeError, LoomCastError):
            hint = tr(self, "Point unavailable in this view")
        self.landmarkHintChanged.emit(hint)

    def set_pick_mode(self, enabled: bool) -> None:
        self._pick_mode = bool(enabled)
        self._refresh_landmark()
        self.update()
        self.setCursor(
            Qt.CursorShape.CrossCursor if (self._calibration_active and self._pick_mode) else Qt.CursorShape.ArrowCursor
        )

    def set_reference_image(
        self,
        qimage: QImage | None,
        *,
        opacity: float | None = None,
        visible: bool | None = None,
    ) -> None:
        self._ref_image = qimage
        if opacity is not None:
            self._ref_opacity = max(0.0, min(1.0, float(opacity)))
        if visible is not None:
            self._ref_visible = bool(visible)
        self.update()

    def set_calibration_pins(self, pins: dict[str, dict]) -> None:
        self._calibration_pins = dict(pins)
        self.update()

    def set_calibration_preview(
        self,
        preview_points: dict[str, dict] | None,
        candidate_dna: dict | None = None,
    ) -> None:
        dna_changed = (candidate_dna is not self._preview_dna_override) and (
            candidate_dna is None or self._preview_dna_override is None or fingerprint(candidate_dna) != fingerprint(self._preview_dna_override)
        )
        self._calibration_preview_points = preview_points
        self._preview_dna_override = candidate_dna
        if dna_changed:
            self._world_cache = None
            self.render_interactive()
        else:
            self.update()

    def set_click_through_indicator(self, enabled: bool) -> None:
        self._click_through = bool(enabled)
        self.update()

    def apply_stage_state(self, state: dict, *, interactive: bool = False) -> None:
        """Accept a new StageManager snapshot and re-project immediately."""
        prev = self._state
        self._state = state
        geom_changed = (
            prev.get("dna") != state.get("dna")
            or self._is_dna_stale(state["dna"])
            or prev.get("scene", {}).get("model") != state.get("scene", {}).get("model")
            or prev.get("scene", {}).get("pose") != state.get("scene", {}).get("pose")
            or prev.get("scene", {}).get("expression") != state.get("scene", {}).get("expression")
            or prev.get("scene", {}).get("detail_marks") != state.get("scene", {}).get("detail_marks")
            or prev.get("scene", {}).get("gaze") != state.get("scene", {}).get("gaze")
            or prev["scene"].get("head_marks") != state["scene"].get("head_marks")
        )
        filters_only = (
            not geom_changed
            and prev.get("scene", {}).get("camera") == state.get("scene", {}).get("camera")
            and prev.get("occlusion_mode") == state.get("occlusion_mode")
            and prev.get("size") == state.get("size")
            and self._current_ir is not None
        )
        if filters_only:
            self.update()
            return
        self._sync_world_and_render(
            interactive=interactive,
            schedule_settle=(interactive or state.get("occlusion_mode", "full") != "full"),
        )

    def render_interactive(self, camera_override: dict | None = None) -> float:
        """Fast <16ms vectorized projection pass used during live drags and slider scrubs."""
        t0 = time.perf_counter()
        state = self._state
        w, h = int(state["size"][0]), int(state["size"][1])
        scene = state["scene"]
        if camera_override is not None:
            scene = {**scene, "camera": camera_override}
        dna_data, dna_fp = self._get_dna(state["dna"])
        g_key = WorldGuideCache.geometry_key(dna_fp, scene)
        if self._world_cache is None or self._world_cache.key != g_key:
            self._world_cache = WorldGuideCache.build(w, h, scene, dna_data, key=g_key)
        cam_dict = camera_settings(scene, {"width": w, "height": h})
        self._current_ir = self._world_cache.project(cam_dict, w, h, _packed=True)
        if self._calibration_active:
            self._refresh_landmark(scene)
        self.last_project_ms = (time.perf_counter() - t0) * 1000.0
        self.last_frame_ms = self.last_project_ms
        self.update()
        return self.last_project_ms

    def _sync_world_and_render(self, *, interactive: bool, schedule_settle: bool) -> None:
        self._is_interacting = interactive
        self.render_interactive()
        if schedule_settle:
            self._settle_timer.start()
        elif self._state.get("occlusion_mode", "full") != "full":
            self._run_settle_pass()

    def _run_settle_pass(self) -> None:
        """Fast occlusion settle pass run 120ms after dragging stops using cached 3D geometry."""
        self._is_interacting = False
        occ = self._state.get("occlusion_mode", "full")
        if occ == "full" and self._current_ir is not None:
            self.update()
            return
        t0 = time.perf_counter()
        try:
            state = self._state
            w, h = int(state["size"][0]), int(state["size"][1])
            scene = state["scene"]
            dna_data, dna_fp = self._get_dna(state["dna"])
            g_key = WorldGuideCache.geometry_key(dna_fp, scene)
            if self._world_cache is None or self._world_cache.key != g_key:
                self._world_cache = WorldGuideCache.build(w, h, scene, dna_data, key=g_key)
            cam_dict = camera_settings(scene, {"width": w, "height": h})
            self._current_ir = self._world_cache.project(cam_dict, w, h, occlusion_mode=occ, _packed=True)
            self.last_settle_ms = (time.perf_counter() - t0) * 1000.0
            self.update()
        except Exception:
            pass

    def _viewport_transform(self) -> tuple[float, float, float, float, float]:
        """Return (scale, ox, oy, draw_w, draw_h) fitting the IR inside widget while preserving aspect."""
        ir = self._current_ir
        if not ir:
            return 1.0, 0.0, 0.0, float(self.width()), float(self.height())
        iw, ih = max(1, int(ir["width"])), max(1, int(ir["height"]))
        area = self.contentsRect()
        ww, wh = max(1, area.width()), max(1, area.height())
        s = min(ww / iw, wh / ih)
        dw, dh = iw * s, ih * s
        return s, area.x() + (ww - dw) * 0.5, area.y() + (wh - dh) * 0.5, dw, dh

    def _paint_background(self, p: QPainter, rect: QRectF) -> None:
        mode = self._state.get("background_mode", "gray")
        if mode == "transparent":
            # Subtle tint so frameless edges remain subtly visible when not click-through.
            if not self._click_through:
                p.fillRect(self.rect(), QColor(0, 0, 0, 2))
            return
        if mode == "white":
            p.fillRect(rect, QColor(250, 248, 244, 255))
        elif mode == "gray":
            p.fillRect(rect, QColor(42, 45, 54, 242))
        elif mode == "checker":
            p.save()
            p.setClipRect(rect)
            cell = 16
            c1, c2 = QColor(62, 66, 76, 235), QColor(46, 49, 58, 235)
            p.fillRect(rect, c1)
            x0, y0 = int(rect.left()), int(rect.top())
            x1, y1 = int(rect.right()) + cell, int(rect.bottom()) + cell
            for iy, y in enumerate(range(y0, y1, cell)):
                for ix, x in enumerate(range(x0, x1, cell)):
                    if (ix + iy) % 2 == 1:
                        p.fillRect(QRectF(x, y, cell, cell), c2)
            p.restore()

    def paintEvent(self, event) -> None:
        t_paint = time.perf_counter()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        s, ox, oy, dw, dh = self._viewport_transform()
        canvas_rect = QRectF(ox, oy, dw, dh)
        self._paint_background(p, canvas_rect)

        if self._calibration_active and self._ref_visible and self._ref_image is not None:
            p.save()
            p.setOpacity(self._ref_opacity)
            p.drawImage(canvas_rect, self._ref_image)
            p.restore()

        ir = self._current_ir
        if not ir:
            p.end()
            self.last_paint_ms = (time.perf_counter() - t_paint) * 1000.0
            return

        # Subtle frame outline when visible background is active
        if self._state.get("background_mode", "gray") != "transparent" or not self._click_through:
            border_pen = QPen(QColor(255, 255, 255, 36 if not self._click_through else 18), 1.0)
            p.setPen(border_pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(canvas_rect.adjusted(0.5, 0.5, -0.5, -0.5))

        layer_vis = self._state["layer_visibility"]
        pen_vis = self._state["pen_visibility"]
        layer_op = self._state["layer_opacity"]
        stroke_scale = float(self._state.get("stroke_scale", 1.0))
        occ_mode = "full" if self._is_interacting else self._state.get("occlusion_mode", "full")

        strokes = ir["strokes"]
        by_layer: dict[str, list[dict]] = {layer: [] for layer in GUIDE_LAYERS}
        for st in strokes:
            layer = st["layer"]
            if not layer_vis.get(layer, True):
                continue
            if not pen_vis.get(st["pen"], True):
                continue
            if occ_mode == "visible_only" and st.get("occluded", False):
                continue
            by_layer[layer].append(st)

        pen = QPen()
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.save()
        p.translate(ox, oy)
        p.scale(s, s)

        for layer in GUIDE_LAYERS:
            items = by_layer[layer]
            if not items:
                continue
            l_op = float(layer_op.get(layer, 1.0))
            if l_op <= 0.0:
                continue
            for st in items:
                pts = st["points"]
                if len(pts) < 2:
                    continue
                alpha = float(st["opacity"]) * l_op
                if occ_mode == "dim_occluded" and st.get("occluded", False):
                    alpha *= DIM_OCCLUDED_FACTOR
                if alpha <= 0.005:
                    continue
                hex_c = st["color"]
                base_col = self._qcolor_cache.get(hex_c)
                if base_col is None:
                    base_col = QColor(hex_c)
                    self._qcolor_cache[hex_c] = base_col
                col = QColor(base_col)
                col.setAlphaF(min(1.0, max(0.0, alpha)))
                pen.setColor(col)
                pen.setWidthF(max(0.6 / s, float(st["width"]) * stroke_scale))
                p.setPen(pen)
                if len(pts) == 2:
                    x0, y0 = pts[0]
                    x1, y1 = pts[1]
                    p.drawLine(QPointF(x0, y0), QPointF(x1, y1))
                else:
                    p.drawPolyline(_polygon(pts))

        p.restore()
        if self._calibration_active:
            self._paint_calibration_markers(p, s, ox, oy)

        p.end()
        self.last_paint_ms = (time.perf_counter() - t_paint) * 1000.0

    def _paint_calibration_markers(self, p: QPainter, s: float, ox: float, oy: float) -> None:
        group_colors = {
            "observed": QColor("#00cbd4"),
            "register": QColor("#f4a42d"),
            "check": QColor("#4ade80"),
        }
        # Draw preview connectors & projected after squares first.
        if self._calibration_preview_points:
            for item in self._calibration_preview_points.values():
                if not item.get("in_frame") or not item.get("after"):
                    continue
                tx, ty = item["target"]
                ax, ay = item["after"]
                p_t = QPointF(ox + tx * s, oy + ty * s)
                p_a = QPointF(ox + ax * s, oy + ay * s)
                p.setPen(QPen(QColor(255, 160, 120, 180), 1.2, Qt.PenStyle.DashLine))
                p.drawLine(p_t, p_a)
                sq_color = QColor("#9a899f") if item.get("blocked_by") else QColor("#ff5533")
                p.setBrush(sq_color)
                p.setPen(QPen(QColor("#FFFFFF"), 1.0))
                p.drawRect(QRectF(p_a.x() - 3.5, p_a.y() - 3.5, 7.0, 7.0))

        # This ring is a calibration overlay only, never a guide or an exported mark.
        if self._landmark_xy is not None:
            x, y = self._landmark_xy
            center = QPointF(ox + x*s, oy + y*s)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor("#141a25"), 4.0))
            p.drawEllipse(center, 10, 10)
            p.setPen(QPen(QColor("#ffda68"), 2.0))
            p.drawEllipse(center, 10, 10)

        # Draw user-placed calibration pins.
        font = p.font()
        font.setPointSize(9)
        p.setFont(font)
        for name, pin in self._calibration_pins.items():
            x, y = pin["xy"]
            pt = QPointF(ox + x * s, oy + y * s)
            col = group_colors.get(pin.get("group", "observed"), QColor("#00cbd4"))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(0, 0, 0, 180), 3.2))
            p.drawEllipse(pt, 5.5, 5.5)
            p.setPen(QPen(col, 1.8))
            p.drawEllipse(pt, 5.5, 5.5)
            p.setPen(QColor(0, 0, 0, 210))
            title = tr(self, name)
            p.drawText(QPointF(pt.x() + 8.0, pt.y() + 4.0), title)
            p.setPen(QColor("#F4F7FF"))
            p.drawText(QPointF(pt.x() + 7.0, pt.y() + 3.0), title)

    # ── Edge hit-testing & PureRef mouse gestures ─────────────────────────

    def _hit_edges(self, pos: QPointF) -> str:
        x, y = pos.x(), pos.y()
        w, h = self.width(), self.height()
        edges = ""
        if y <= RESIZE_MARGIN:
            edges += "T"
        elif y >= h - RESIZE_MARGIN:
            edges += "B"
        if x <= RESIZE_MARGIN:
            edges += "L"
        elif x >= w - RESIZE_MARGIN:
            edges += "R"
        return edges

    def _cursor_for_edges(self, edges: str):
        if edges in ("TL", "BR"):
            return Qt.CursorShape.SizeFDiagCursor
        if edges in ("TR", "BL"):
            return Qt.CursorShape.SizeBDiagCursor
        if edges in ("L", "R"):
            return Qt.CursorShape.SizeHorCursor
        if edges in ("T", "B"):
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.ArrowCursor

    def _snap_window_pos(self, x: int, y: int, w: int, h: int) -> tuple[int, int]:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return x, y
        avail = screen.availableGeometry()
        if abs(x - avail.left()) <= SNAP_DISTANCE:
            x = avail.left()
        elif abs((x + w) - avail.right()) <= SNAP_DISTANCE:
            x = avail.right() - w
        if abs(y - avail.top()) <= SNAP_DISTANCE:
            y = avail.top()
        elif abs((y + h) - avail.bottom()) <= SNAP_DISTANCE:
            y = avail.bottom() - h
        return x, y

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.viewportResized.emit()

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in self._DROP_IMAGE_EXTS:
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            if url.isLocalFile():
                p = Path(url.toLocalFile())
                if p.suffix.lower() in self._DROP_IMAGE_EXTS and p.is_file():
                    self.imageFileDropped.emit(str(p))
                    event.acceptProposedAction()
                    return
        event.ignore()

    def mousePressEvent(self, event) -> None:
        pos = event.position()
        win = self.window()
        edges = self._hit_edges(pos)
        if event.button() == Qt.MouseButton.LeftButton and edges:
            self._drag_mode = "resize"
            self._resize_edges = edges
            self._drag_start_pos = event.globalPosition()
            self._drag_start_geo = win.geometry()
            event.accept()
            return
        if (
            self._calibration_active
            and self._pick_mode
            and event.button() == Qt.MouseButton.LeftButton
            and self._current_ir is not None
        ):
            s, ox, oy, dw, dh = self._viewport_transform()
            if ox <= pos.x() <= ox + dw and oy <= pos.y() <= oy + dh and s > 0:
                ix = (pos.x() - ox) / s
                iy = (pos.y() - oy) / s
                ix = max(0.0, min(float(self._current_ir["width"] - 1), ix))
                iy = max(0.0, min(float(self._current_ir["height"] - 1), iy))
                self.canvasPointPicked.emit(ix, iy)
                event.accept()
                return
        if event.button() == Qt.MouseButton.RightButton:
            self._drag_mode = "move_window"
            self._drag_start_pos = event.globalPosition()
            self._drag_start_win = win.pos()
            event.accept()
            return

        cam = self._state["scene"].get("camera", {})
        if "lens" not in cam:
            event.ignore()
            return
        self._drag_start_pos = event.globalPosition()
        self._drag_start_cam = deepcopy(normalize_orbit_camera(cam, lock_subject_size=self._state["lock_subject_size"]))
        mods = event.modifiers()
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton and mods & Qt.KeyboardModifier.ShiftModifier
        ):
            self._drag_mode = "pan"
            self._is_interacting = True
            self.userInteracted.emit()
            event.accept()
        elif event.button() == Qt.MouseButton.LeftButton and mods & Qt.KeyboardModifier.AltModifier:
            self._drag_mode = "roll"
            self._is_interacting = True
            self.userInteracted.emit()
            event.accept()
        elif event.button() == Qt.MouseButton.LeftButton:
            self._drag_mode = "orbit"
            self._is_interacting = True
            self.userInteracted.emit()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_mode is None:
            edges = self._hit_edges(event.position())
            if edges:
                self.setCursor(self._cursor_for_edges(edges))
            elif self._calibration_active and self._pick_mode:
                self.setCursor(Qt.CursorShape.CrossCursor)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)
            return

        gp = event.globalPosition()
        dx = gp.x() - self._drag_start_pos.x()
        dy = gp.y() - self._drag_start_pos.y()
        win = self.window()

        if self._drag_mode == "move_window" and self._drag_start_win is not None:
            nx = int(round(self._drag_start_win.x() + dx))
            ny = int(round(self._drag_start_win.y() + dy))
            nx, ny = self._snap_window_pos(nx, ny, win.width(), win.height())
            win.move(nx, ny)
            event.accept()
            return

        if self._drag_mode == "resize" and self._drag_start_geo is not None:
            geo = self._drag_start_geo
            left, top, right, bottom = geo.left(), geo.top(), geo.right(), geo.bottom()
            min_w, min_h = win.minimumWidth(), 340
            if "L" in self._resize_edges:
                left = min(right - min_w, int(round(geo.left() + dx)))
            if "R" in self._resize_edges:
                right = max(left + min_w, int(round(geo.right() + dx)))
            if "T" in self._resize_edges:
                top = min(bottom - min_h, int(round(geo.top() + dy)))
            if "B" in self._resize_edges:
                bottom = max(top + min_h, int(round(geo.bottom() + dy)))
            win.setGeometry(left, top, right - left + 1, bottom - top + 1)
            event.accept()
            return

        cam = deepcopy(self._drag_start_cam)
        if self._drag_mode == "orbit":
            yaw = (float(cam["yaw"]) - dx * 0.45 + 180.0) % 360.0 - 180.0
            pitch = max(-90.0, min(90.0, float(cam["pitch"]) + dy * 0.45))
            cam["yaw"] = round(yaw, 3)
            cam["pitch"] = round(pitch, 3)
        elif self._drag_mode == "roll":
            roll = (float(cam["roll"]) + dx * 0.45 + 180.0) % 360.0 - 180.0
            cam["roll"] = round(roll, 3)
        elif self._drag_mode == "pan":
            try:
                cfg = {"width": self._state["size"][0], "height": self._state["size"][1]}
                cobj = Camera.create(camera_settings({**self._state["scene"], "camera": cam}, cfg), cfg["width"], cfg["height"])
                unit_per_px = float(cam["extent"]) / max(1.0, self.height())
                move_vec = add(scale(cobj.axes[0], -dx * unit_per_px), scale(cobj.axes[1], dy * unit_per_px))
                cam["target"] = [round(cam["target"][i] + move_vec[i], 5) for i in range(3)]
            except Exception:
                return

        self._commit_live_camera(cam)
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        was_camera = self._drag_mode in ("orbit", "roll", "pan")
        self._drag_mode = None
        self._resize_edges = ""
        if was_camera:
            self._settle_timer.start()
        event.accept()

    def wheelEvent(self, event) -> None:
        delta_y = event.angleDelta().y()
        if delta_y == 0:
            return
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            step = 0.05 if delta_y > 0 else -0.05
            self.opacityDeltaRequested.emit(step)
            event.accept()
            return
        cam = self._state["scene"].get("camera", {})
        if "lens" not in cam:
            return
        cam = normalize_orbit_camera(cam, lock_subject_size=self._state["lock_subject_size"])
        factor = 0.90 if delta_y > 0 else 1.11
        if self._state["lock_subject_size"] or cam["lens"] in ("orthographic", "isometric"):
            cam["extent"] = round(max(0.15, float(cam["extent"]) * factor), 4)
        else:
            dist = float(cam.get("distance", 2.0)) * factor
            cam["distance"] = round(max(0.2, dist), 4)
        self._is_interacting = True
        self._commit_live_camera(cam)
        self._settle_timer.start()
        event.accept()

    def _commit_live_camera(self, cam: dict) -> None:
        scene = deepcopy(self._state["scene"])
        scene["camera"] = cam
        self.manager.set_state(
            self.workspace,
            scene=scene,
            source="ui",
            update_anchor=False,
        )
