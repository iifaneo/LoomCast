"""Frameless PureRef-style LoomCastWindow assembling canvas, HUD, export bar, and IPC."""
from datetime import datetime

from PySide6.QtCore import QLocale, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QPushButton, QWidget

from ..core.guide_styles import GUIDE_LAYERS
from ..localization import label, preferred_language
from ..stage.ipc import StageIPCServer
from ..stage.state import BACKGROUND_MODES, StageManager
from ..workspace import Workspace
from .i18n import caption, notice, refresh_captions, tooltip, tr
from .canvas import GuideCanvas
from .hud import DragOutHandle, ExportBar, FloatingHUD, fitting_columns
from .theme import DARK_GLASS_QSS, load_ui_settings, save_ui_settings
from .win_hotkeys import set_win32_click_through


class LoomCastWindow(QWidget):
    """Single-viewport frameless floating reference stage with live MCP IPC sync."""

    ipcStateUpdated = Signal(dict)

    def __init__(
        self,
        workspace: Workspace,
        manager: StageManager,
        ipc_server: StageIPCServer | None = None,
        parent=None,
        *,
        resumed_settings: dict | None = None,
        resumed_drafts: dict | None = None,
        panel_state: dict | None = None,
    ):
        super().__init__(parent)
        self.workspace = workspace
        self.manager = manager
        self.ipc_server = ipc_server
        self._drafts = dict(resumed_drafts or {})
        self._panel_state = panel_state
        self._settings = dict(resumed_settings) if resumed_settings is not None else load_ui_settings(workspace)
        self.ui_language = preferred_language(self._settings.get("language"), QLocale.system().name())
        self._settings["language"] = self.ui_language
        self._always_on_top = bool(self._settings.get("always_on_top", True))
        self._click_through = False
        self._overlay_hotkey_checked = False
        self._overlay_hotkey_available = True
        self._topmost_hotkey_available = True
        self._startup_warning: str | None = None
        self._win_opacity = float(max(0.2, min(1.0, self._settings.get("window_opacity", 0.96))))

        self.setWindowTitle("LoomCast")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet(DARK_GLASS_QSS)
        self._apply_window_flags(show=False)
        self.setWindowOpacity(self._win_opacity)

        gx, gy, gw, gh = self._settings.get("geometry", [160, 120, 620, 760])
        self.setGeometry(int(gx), int(gy), max(300, int(gw)), max(340, int(gh)))

        # Apply persisted background mode
        bg = self._settings.get("background_mode", "gray")
        if resumed_settings is None and bg in BACKGROUND_MODES:
            self.manager.set_state(workspace, background_mode=bg, source="ui", update_anchor=False)

        # Canvas fills entire window
        self.canvas = GuideCanvas(workspace, manager, self)
        self.canvas.opacityDeltaRequested.connect(self._adjust_opacity)

        # Subtle floating micro-toolbar (top-right, wraps cleanly to 2 rows in narrow windows)
        self.toolbar = QFrame(self)
        self.toolbar.setObjectName("MicroToolbar")
        self._tb_grid = QGridLayout(self.toolbar)
        self._tb_grid.setContentsMargins(5, 4, 5, 4)
        self._tb_grid.setSpacing(3)
        self._tb_compact: bool | None = None

        self.drag_handle = DragOutHandle(workspace, manager, self._settings.get("drag_format", "svg_layered"))
        self.drag_handle.formatChanged.connect(self._on_drag_format_changed)
        self.drag_handle.toastRequested.connect(self.show_toast)

        self.hud_btn = caption(QPushButton("Controls"))
        tooltip(self.hud_btn, "Show or hide controls (Tab)")
        self.hud_btn.setCheckable(True)
        self.hud_btn.clicked.connect(self.toggle_hud)

        self.cal_btn = caption(QPushButton("Calibrate"))
        tooltip(self.cal_btn, "Align references and calibrate points (Ctrl+Shift+C)")
        self.cal_btn.setCheckable(True)
        self.cal_btn.clicked.connect(self.toggle_calibration)

        self.pin_btn = caption(QPushButton("Pin"))
        tooltip(self.pin_btn, "Toggle always on top (Ctrl+Shift+T)")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(self._always_on_top)
        self.pin_btn.clicked.connect(self.toggle_topmost)

        self.overlay_btn = caption(QPushButton("Overlay"))
        tooltip(self.overlay_btn,
            "Click-through overlay (Ctrl+Shift+O)\nUse for quick comparisons. Drag out a layered SVG or PSD to start drawing."
        )
        self.overlay_btn.setCheckable(True)
        self.overlay_btn.clicked.connect(self.toggle_click_through)

        self.bg_btn = caption(QPushButton("Backdrop"))
        tooltip(self.bg_btn, "Cycle backgrounds · transparent, white, gray, checker")
        self.bg_btn.clicked.connect(self.cycle_background)

        self.close_btn = QPushButton("×")
        self.close_btn.setObjectName("DangerBtn")
        self.close_btn.setFixedWidth(24)
        tooltip(self.close_btn, "Close window")
        self.close_btn.clicked.connect(self.close)

        self.language_btn = QPushButton()
        self.language_btn.setObjectName("LanguageBtn")
        self.language_btn.clicked.connect(self.toggle_language)

        self._tb_items: list[QWidget] = [
            self.language_btn,
            self.drag_handle,
            self.hud_btn,
            self.cal_btn,
            self.pin_btn,
            self.overlay_btn,
            self.bg_btn,
            self.close_btn,
        ]
        self._set_toolbar_compact(False)

        # Do not allocate the editor's control trees during drawing-only use.
        self._hud = self._calibration_panel = self._export_bar = None
        self.canvas.imageFileDropped.connect(self._on_image_dropped)

        self.overlay_banner = QLabel(
            "Click-through is on · Press Ctrl+Shift+O to interact again",
            self,
        )
        caption(self.overlay_banner)
        self.overlay_banner.setWordWrap(True)
        self.overlay_banner.setObjectName("OverlayBanner")
        self.overlay_banner.hide()

        self.toast = QLabel("", self)
        self.toast.setObjectName("ToastPill")
        self.toast.setWordWrap(True)
        self.toast.hide()
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.setInterval(1700)
        self._toast_timer.timeout.connect(self.toast.hide)

        # Thread-safe StageManager listener -> Qt main thread signal
        self._stage_listener = self._emit_stage_update
        self.ipcStateUpdated.connect(self._on_stage_updated, Qt.ConnectionType.QueuedConnection)
        self.manager.subscribe(self._stage_listener)
        # A live IPC request may have finished while the widgets were being built.
        latest = self.manager.snapshot(workspace)
        if latest["revision"] > self.canvas._state["revision"]:
            self._on_stage_updated(latest)

        self._bind_shortcuts()
        self._refresh_language()
        if self._settings.get("hud_visible", False):
            self.hud.show()
            self.hud_btn.setChecked(True)
        self._layout_overlays()

    @property
    def hud(self):
        if self._hud is None:
            panel = self._hud = FloatingHUD(self.workspace, self.manager, self)
            panel.backgroundChanged.connect(lambda m: self._persist_setting("background_mode", m))
            panel.toastRequested.connect(self.show_toast)
            panel.closeRequested.connect(self._on_hud_closed)
            if "hud" in self._drafts:
                from .drafts import restore_hud
                restore_hud(panel, self._drafts.pop("hud"))
            if self._panel_state:
                panel.tabs.setCurrentIndex(self._panel_state["tab"])
                panel.pen_toggle_btn.setChecked(self._panel_state["pens"])
                panel.link_eyes_chk.setChecked(self._panel_state.get("linked", panel.link_eyes_chk.isChecked()))
                panel._solo_layer = self._panel_state["solo"]
                panel._pre_solo_visibility = self._panel_state["visibility"]
            refresh_captions(panel)
            panel.refresh_language()
            self._layout_overlays()
        return self._hud

    @property
    def calibration_panel(self):
        if self._calibration_panel is None:
            from .calibration import CalibrationPanel
            panel = self._calibration_panel = CalibrationPanel(self.workspace, self.manager, self.canvas, self)
            panel.toastRequested.connect(self.show_toast)
            panel.dnaUpdated.connect(lambda _: self._hud and self._hud._refresh_dna_combo())
            panel.closeRequested.connect(self._on_calibration_closed)
            if "calibration" in self._drafts:
                from .drafts import restore_calibration
                restore_calibration(panel, self._drafts.pop("calibration"))
            refresh_captions(panel)
            panel.refresh_language()
            self._layout_overlays()
        return self._calibration_panel

    @property
    def export_bar(self):
        if self._export_bar is None:
            self._export_bar = ExportBar(self.workspace, self.manager, self)
            self._export_bar.toastRequested.connect(self.show_toast)
            self._export_bar.visibilityChanged.connect(self._layout_overlays)
            if "export" in self._drafts:
                from .drafts import restore_export
                restore_export(self._export_bar, self._drafts.pop("export"))
            refresh_captions(self._export_bar)
            self._layout_overlays()
        return self._export_bar

    def has_active_panels(self):
        return any(p is not None and p.isVisible() for p in (self._hud, self._export_bar, self._calibration_panel))

    def _emit_stage_update(self, state: dict) -> None:
        self.ipcStateUpdated.emit(state)

    def _on_stage_updated(self, state: dict) -> None:
        # Concurrent notifications can arrive out of order on the Qt queue.
        if state["revision"] < self.canvas._state["revision"]:
            return
        interactive = state.get("source") == "ui"
        self.canvas.apply_stage_state(state, interactive=interactive)
        if self._hud is not None:
            self._hud.sync_from_state(state)
            if state.get("source") in ("mcp", "preset"):
                self._hud.presets_panel.refresh()
        if state.get("source") == "mcp":
            self.show_toast(f"AI synced (r{state['revision']})")

    def _apply_window_flags(self, *, show: bool = True) -> None:
        # Clear/set WA_TransparentForMouseEvents BEFORE setWindowFlags so Qt does not
        # silently re-apply WindowTransparentForInput when exiting click-through.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, bool(self._click_through))
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
        if self._always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        if self._click_through:
            flags |= Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(flags)
        set_win32_click_through(self, self._click_through)
        if show:
            self.show()
            if not self._click_through:
                self.raise_()
                self.activateWindow()

    def _bind_shortcuts(self) -> None:
        QShortcut(QKeySequence("Tab"), self, activated=self.toggle_hud)
        QShortcut(QKeySequence("Ctrl+C"), self, activated=self.copy_to_clipboard)
        QShortcut(QKeySequence("Ctrl+E"), self, activated=self.toggle_export_bar)
        self._shortcut_topmost = QShortcut(QKeySequence("Ctrl+Shift+T"), self, activated=self.toggle_topmost)
        self._shortcut_overlay = QShortcut(QKeySequence("Ctrl+Shift+O"), self, activated=self.toggle_click_through)
        QShortcut(QKeySequence("Ctrl+Shift+L"), self, activated=self.toggle_language)
        QShortcut(QKeySequence("Ctrl+Shift+C"), self, activated=self.toggle_calibration)
        QShortcut(QKeySequence("R"), self, activated=self.reset_view)
        for idx, layer in enumerate(GUIDE_LAYERS, 1):
            QShortcut(QKeySequence(str(idx)), self, activated=lambda ly=layer: self.toggle_layer(ly))

    def toggle_language(self) -> None:
        self.ui_language = "zh" if self.ui_language == "en" else "en"
        self._persist_setting("language", self.ui_language)
        self._refresh_language()
        self._layout_overlays()

    def _refresh_language(self) -> None:
        refresh_captions(self)
        self.language_btn.setText(label("Chinese", "zh") if self.ui_language == "en" else "EN")
        tip = "Switch to Chinese (Ctrl+Shift+L)" if self.ui_language == "en" else "Switch to English (Ctrl+Shift+L)"
        self.language_btn.setToolTip(tr(self, tip))
        self.language_btn.setAccessibleName(tr(self, "Language"))
        self.drag_handle._update_label()
        if self._hud is not None:
            self._hud.refresh_language()
        if self._calibration_panel is not None:
            self._calibration_panel.refresh_language()
        self.toast.hide()

    def _set_toolbar_compact(self, compact: bool) -> None:
        columns = fitting_columns(self._tb_items, 4, self.width() - 18) if compact else len(self._tb_items)
        if getattr(self, "_tb_columns", 0) == columns:
            return
        self._tb_compact = compact
        self._tb_columns = columns
        while self._tb_grid.count():
            self._tb_grid.takeAt(0)
        for index, widget in enumerate(self._tb_items):
            self._tb_grid.addWidget(widget, index // columns, index % columns)
        self.toolbar.adjustSize()

    def _is_narrow_for_both_panels(self) -> bool:
        return self.width() < (324 + 322 + 140)

    def _layout_overlays(self) -> None:
        w, h = self.width(), self.height()
        self.canvas.setGeometry(0, 0, w, h)

        needed = sum(b.sizeHint().width() for b in self._tb_items) + 3 * (len(self._tb_items) - 1) + 30
        self._set_toolbar_compact(w < needed)
        self.toolbar.adjustSize()
        self.toolbar.move(max(8, w - self.toolbar.width() - 10), 10)
        self.toolbar.raise_()

        if (self._is_narrow_for_both_panels() and self._hud and self._hud.isVisible()
                and self._calibration_panel and self._calibration_panel.isVisible()):
            self.calibration_panel.set_active(False)
            self.cal_btn.setChecked(False)

        hud_w = min(322, max(240, w - 20))
        cal_w = min(324, max(240, w - 20))
        hud_top = 10 + self.toolbar.height() + 6
        # A translated export bar can span several rows. Keep scrollable panels
        # above it whenever their horizontal ranges would overlap.
        bottom = h - 10
        if self._export_bar is not None:
            bar = self._export_bar
            bar.set_compact(w < 675)
            bar.adjustSize()
            bar.move(max(8, (w - bar.width()) // 2), max(8, h - bar.height() - 12))
            if bar.isVisible() and bar.x() < max(hud_w, cal_w) + 16:
                bottom = bar.y() - 6
        hud_h = max(100, bottom - hud_top)
        if self._hud is not None:
            self.hud.setFixedWidth(hud_w)
            self.hud.setGeometry(max(8, w - hud_w - 10), hud_top, hud_w, hud_h)
            if self.hud.isVisible():
                self.hud.raise_()

        if self._calibration_panel is not None:
            self.calibration_panel.setFixedWidth(cal_w)
            self.calibration_panel.setGeometry(10, hud_top, cal_w, hud_h)
            if self.calibration_panel.isVisible():
                self.calibration_panel.raise_()

        # Keep both mouth corners visible without changing the camera or export.
        calibrating = self._calibration_panel is not None and self._calibration_panel.isVisible()
        self.setMinimumWidth(500 if calibrating else 300)
        left = cal_w + 20 if calibrating else 0
        right = hud_w + 20 if calibrating and self._hud and self._hud.isVisible() else 0
        self.canvas.setContentsMargins(left, 0, right, 0)

        if self._export_bar is not None and self._export_bar.isVisible():
            self._export_bar.raise_()

        self.overlay_banner.setMaximumWidth(max(220, w - 24))
        self.overlay_banner.adjustSize()
        self.overlay_banner.move(12, 12)
        if self.overlay_banner.isVisible():
            self.overlay_banner.raise_()

        self._position_toast()

    def _position_toast(self) -> None:
        self.toast.setMaximumWidth(max(230, self.width() - 20))
        self.toast.adjustSize()
        x = max(10, (self.width() - self.toast.width()) // 2)
        y = max(10, self.height() - self.toast.height() - 48)
        self.toast.move(x, y)
        if self.toast.isVisible():
            self.toast.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._layout_overlays()

    def show_toast(self, message: str) -> None:
        self.toast.setText(notice(self, str(message)))
        self.toast.show()
        self._position_toast()
        self._toast_timer.start()

    # ── Actions & toggles ─────────────────────────────────────────────────

    def _on_hud_closed(self) -> None:
        self._layout_overlays()
        self.hud_btn.setChecked(False)
        self._persist_setting("hud_visible", False)

    def _on_calibration_closed(self) -> None:
        self._layout_overlays()
        self.cal_btn.setChecked(False)

    def set_global_hotkey_status(
        self,
        *,
        overlay_available: bool,
        topmost_available: bool,
        native_checked: bool = True,
    ) -> None:
        self._overlay_hotkey_checked = bool(native_checked)
        self._overlay_hotkey_available = bool(overlay_available)
        self._topmost_hotkey_available = bool(topmost_available)
        if native_checked:
            self._shortcut_overlay.setEnabled(not overlay_available)
            self._shortcut_topmost.setEnabled(not topmost_available)
        else:
            self._shortcut_overlay.setEnabled(True)
            self._shortcut_topmost.setEnabled(True)
        warnings: list[str] = []
        if native_checked and not overlay_available:
            self.overlay_btn.setEnabled(False)
            tooltip(self.overlay_btn,
                "Could not register Ctrl+Shift+O. Another app may be using it.\n"
                "Click-through is disabled so the window stays interactive."
            )
            warnings.append("Ctrl+Shift+O is busy. Click-through disabled")
        else:
            self.overlay_btn.setEnabled(True)
            tooltip(self.overlay_btn,
                "Click-through overlay (Ctrl+Shift+O)\nUse for quick comparisons. Drag out a layered SVG or PSD to start drawing."
            )
        if native_checked and not topmost_available:
            tooltip(self.pin_btn, "Use this button to toggle always on top. Ctrl+Shift+T is in use")
            warnings.append("Ctrl+Shift+T is busy. Use Pin on the toolbar")
        if warnings:
            msg = " · ".join(warnings)
            self._startup_warning = msg
            self.show_toast(msg)
        else:
            self._startup_warning = None

    def toggle_hud(self) -> None:
        vis = not self.hud.isVisible()
        if vis and self._is_narrow_for_both_panels() and self._calibration_panel and self._calibration_panel.isVisible():
            self.calibration_panel.set_active(False)
            self.cal_btn.setChecked(False)
        self.hud.setVisible(vis)
        self._layout_overlays()
        self.hud_btn.setChecked(vis)
        if vis:
            self.hud.presets_panel.refresh()
            self.hud.raise_()
        self._persist_setting("hud_visible", vis)

    def toggle_calibration(self) -> None:
        vis = not self.calibration_panel.isVisible()
        if vis and self._is_narrow_for_both_panels() and self._hud and self._hud.isVisible():
            self.hud.hide()
            self.hud_btn.setChecked(False)
            self._persist_setting("hud_visible", False)
        self.calibration_panel.set_active(vis)
        self.cal_btn.setChecked(vis)
        self._layout_overlays()
        if vis:
            self.show_toast("Calibration mode · Ctrl+Shift+C to exit")

    def _on_image_dropped(self, path: str) -> None:
        if not self.calibration_panel.isVisible():
            if self._is_narrow_for_both_panels() and self._hud and self._hud.isVisible():
                self.hud.hide()
                self.hud_btn.setChecked(False)
                self._persist_setting("hud_visible", False)
            self.calibration_panel.set_active(True)
            self.cal_btn.setChecked(True)
            self._layout_overlays()
        try:
            self.calibration_panel.load_reference_image(path)
        except Exception as exc:
            self.show_toast(f"Cannot load reference. {exc}")

    def toggle_export_bar(self) -> None:
        vis = not self.export_bar.isVisible()
        self.export_bar.setVisible(vis)
        if vis:
            self.export_bar.raise_()

    def toggle_topmost(self) -> None:
        self._always_on_top = not self._always_on_top
        self.pin_btn.setChecked(self._always_on_top)
        self._apply_window_flags(show=self.isVisible())
        self._persist_setting("always_on_top", self._always_on_top)
        self.show_toast("Always on top enabled" if self._always_on_top else "Always on top disabled")

    def toggle_click_through(self) -> None:
        if not self._click_through and self._overlay_hotkey_checked and not self._overlay_hotkey_available:
            self.overlay_btn.setChecked(False)
            self.show_toast("Ctrl+Shift+O is busy. Click-through disabled")
            return
        self._click_through = not self._click_through
        self.overlay_btn.setChecked(self._click_through)
        self.canvas.set_click_through_indicator(self._click_through)
        self.overlay_banner.setVisible(self._click_through)
        self.toolbar.setVisible(not self._click_through)
        if self._click_through:
            if self._hud:
                self._hud.hide()
            if self._calibration_panel:
                self._calibration_panel.set_active(False)
            self.cal_btn.setChecked(False)
            if self._export_bar:
                self._export_bar.hide()
        self._apply_window_flags(show=self.isVisible())
        self._layout_overlays()
        self.show_toast("Click-through on · Ctrl+Shift+O to exit" if self._click_through else "Click-through off")

    def cycle_background(self) -> None:
        cur = self.manager.snapshot(self.workspace)["background_mode"]
        idx = (BACKGROUND_MODES.index(cur) + 1) % len(BACKGROUND_MODES) if cur in BACKGROUND_MODES else 0
        nxt = BACKGROUND_MODES[idx]
        self.manager.set_state(self.workspace, background_mode=nxt, source="ui", update_anchor=False)
        self._persist_setting("background_mode", nxt)
        self.show_toast(f"Background · {tr(self, nxt)}")

    def toggle_layer(self, layer: str) -> None:
        cur = self.manager.snapshot(self.workspace)["layer_visibility"].get(layer, True)
        self.manager.set_state(self.workspace, layer_visibility={layer: not cur}, source="ui", update_anchor=False)
        self.show_toast(f"{tr(self, 'Show' if not cur else 'Hide')} layer · {tr(self, layer)}")

    def reset_view(self) -> None:
        self.manager.reset_to_anchor(self.workspace)
        self.show_toast("Restored the last camera anchor")

    def copy_to_clipboard(self) -> None:
        stamp = datetime.now().strftime("clip_%Y%m%d_%H%M%S")
        try:
            res = self.manager.export_current(
                self.workspace,
                formats=["png"],
                out_name=stamp,
                scale=1,
                transparent=True,
                copy_to_clipboard=True,
            )
            ok = res.get("clipboard", {}).get("copied", False)
            self.show_toast("Copied transparent PNG to clipboard" if ok else "Clipboard unavailable. PNG saved")
        except Exception as exc:
            self.show_toast(f"Copy failed. {exc}")

    def _adjust_opacity(self, delta: float) -> None:
        self._win_opacity = max(0.2, min(1.0, round(self._win_opacity + delta, 2)))
        self.setWindowOpacity(self._win_opacity)
        self._persist_setting("window_opacity", self._win_opacity)
        self.show_toast(f"Window opacity {int(round(self._win_opacity * 100))}%")

    def _on_drag_format_changed(self, fmt: str) -> None:
        self._persist_setting("drag_format", fmt)
        self.show_toast(f"Default drag format · {fmt}")

    def _persist_setting(self, key: str, value) -> None:
        self._settings[key] = value
        try:
            save_ui_settings(self.workspace, self._settings)
        except Exception:
            pass

    def closeEvent(self, event) -> None:
        geo = self.geometry()
        self._settings["geometry"] = [geo.x(), geo.y(), geo.width(), geo.height()]
        self._settings["always_on_top"] = self._always_on_top
        self._settings["window_opacity"] = self._win_opacity
        self._settings["hud_visible"] = self._hud is not None and self._hud.isVisible()
        self._settings["drag_format"] = self.drag_handle.drag_format
        try:
            save_ui_settings(self.workspace, self._settings)
        except Exception:
            pass
        self._toast_timer.stop()
        self.canvas._settle_timer.stop()
        self.manager.unsubscribe(self._stage_listener)
        super().closeEvent(event)
