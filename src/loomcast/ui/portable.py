"""Resume a Win32 canvas in the complete editor without changing its IPC URL or token."""
from __future__ import annotations

import ctypes
import json
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

from ..errors import LoomCastError
from ..stage.handoff import RETURN_TO_CANVAS
from ..stage.ipc import StageIPCServer
from ..stage.portable import cacheable, encode
from ..stage.runtime_rig import write_resident
from ..stage.state import StageManager
from ..workspace import Workspace
from .drafts import collect
from .win_hotkeys import GlobalHotkeyManager
from .window import LoomCastWindow


def resume_editor(stream, packet):
    ws = Workspace(packet["workspace"])
    manager = StageManager.resume(ws, packet["state"], packet["anchor"])
    app = QApplication.instance() or QApplication(["LoomCast"])
    app.setApplicationName("LoomCast")
    app.setQuitOnLastWindowClosed(True)
    cmd = packet["command"]
    server = None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    ready = ctypes.c_void_p(packet["ready"])
    if "listener" in packet:
        server = StageIPCServer(ws, manager, token=packet["token"], write_discovery=False)
    drafts = json.loads(packet.get("drafts", "{}"))
    if "quick" in packet:
        drafts["export"] = packet["quick"]
    if "gallery" in packet and "panel" in packet:
        drafts["hud"] = {**packet["panel"], **packet["gallery"]}
    window = LoomCastWindow(
        ws, manager, ipc_server=server, resumed_settings=packet["settings"],
        resumed_drafts=drafts,
        panel_state=packet.get("panel"),
    )
    if server:
        server.start(listener=packet["listener"], peers=packet.pop("peers", ()),
                     idle_peers=packet.get("idle_peers", ()))
    hotkeys = GlobalHotkeyManager(window.toggle_click_through, window.toggle_topmost)
    app.installNativeEventFilter(hotkeys)
    if packet.get("offscreen"):
        window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        window.move(-20000, -20000)
    else:
        hotkeys.register()
    if hotkeys.attempted:
        window.set_global_hotkey_status(
            overlay_available=hotkeys.overlay_hotkey_available,
            topmost_available=hotkeys.topmost_hotkey_available,
        )
    window.show()
    if packet.get("overlay"):
        window.toggle_click_through()
    elif packet.get("quick", {}).get("visible"):
        window.toggle_export_bar()
    if cmd == "hud" and not window.hud.isVisible():
        window.toggle_hud()
    elif cmd == "calibration":
        window.toggle_calibration()
        action = packet.get("action") or {}
        panel = window.calibration_panel
        tools = {
            "check": panel._ui_run_check, "solve": panel._ui_run_solve, "gaze": panel._ui_run_gaze,
            "add": panel.add_view_from_current_stage, "remove": panel._remove_current_view,
            "select": lambda: panel.select_view(action["index"]),
            "import": lambda: panel._import_measurements(action["file"]),
        }
        tool = tools.get(action.get("tool"))
        if tool:
            QTimer.singleShot(0, tool)
    elif cmd == "drop":
        window._on_image_dropped(packet["image"])
    elif cmd == "export":
        window.toggle_export_bar()
    elif cmd == "copy":
        QTimer.singleShot(0, window.copy_to_clipboard)
    elif cmd == "drag":
        QTimer.singleShot(0, window.drag_handle.start_drag)
    elif cmd == "reset":
        window.reset_view()
    if packet.get("calibrating") and cmd not in ("hud", "calibration", "drop") and not packet.get("overlay"):
        window.toggle_calibration()
    if packet.get("warning"):
        window.show_toast(packet["warning"])
    elif packet.get("feedback"):
        window.show_toast(packet["feedback"])

    app.processEvents()
    kernel.SetEvent(ready)
    kernel.CloseHandle(ready)

    last_change = time.monotonic()
    blocked_revision = None
    revision = manager.snapshot()["revision"]
    idle = QTimer(window)
    idle.setInterval(250)

    def return_when_idle():
        nonlocal last_change, revision, server, blocked_revision
        # Never interrupt a work-in-progress gesture, modal dialog or active panel.
        if not window.isVisible() or window.isMinimized() or not window.canvas.isVisible():
            return
        if (window.has_active_panels() or
                window.canvas._drag_mode or QApplication.activeModalWidget() or
                QApplication.activePopupWidget() or QApplication.mouseButtons()):
            last_change = time.monotonic()
            return
        state = manager.snapshot()
        if not cacheable(state, packet.get("resident")) or state["revision"] == blocked_revision:
            return
        if state["revision"] != revision:
            revision = state["revision"]
            last_change = time.monotonic()
            return
        if time.monotonic() - last_change < (3.0 if cmd == "ipc" else 1.8):
            return
        # Hand back only a coherent state. While stopping, the listening socket
        # remains open in the parent so newly arriving connections queue there.
        idle.stop()
        if server:
            server.stop()
        try:
            session = manager.session()
            state = session["state"]
            if cacheable(state, packet.get("resident")):
                geo = window.geometry()
                settings = {
                    **window._settings, "geometry": [geo.x(), geo.y(), geo.width(), geo.height()],
                    "hud_visible": False, "always_on_top": window._always_on_top,
                    "window_opacity": window._win_opacity, "drag_format": window.drag_handle.drag_format,
                }
                stream.seek(0)
                saved = collect(window)
                drafts = encode(saved).decode("utf-8")
                quick = {**saved["export"], "visible": False} if "export" in saved else None
                panel_state = window._panel_state
                if window._hud is not None:
                    hud = window._hud
                    panel_state = dict(tab=hud.tabs.currentIndex(), pens=hud.pen_toggle_btn.isChecked(),
                                       solo=hud._solo_layer, visibility=hud._pre_solo_visibility,
                                       linked=hud.link_eyes_chk.isChecked())
                write_resident(stream, ws, dict(**session, settings=settings, drafts=drafts,
                                                panel=panel_state, gallery=saved.get("hud"), quick=quick,
                                                overlay=window._click_through))
                window.hide()
                app.exit(RETURN_TO_CANVAS)
                return
        except (OSError, ValueError, KeyError, RuntimeError, TypeError, LoomCastError) as exc:
            # Reattempt after the next edit instead of repeatedly interrupting
            # IPC and showing the same warning for an unchanged transfer.
            blocked_revision = state["revision"]
            window.show_toast(f"Keeping the editor session open. {exc}")
        if server:
            # An unsupported scene arrived during shutdown. Reuse a duplicate
            # of the parent's listener and keep the current editor active.
            server.start(listener=backup.dup().detach())
        last_change = time.monotonic()
        idle.start()

    backup = server._server.socket.dup() if server else None
    idle.timeout.connect(return_when_idle)
    idle.start()
    try:
        return app.exec()
    finally:
        hotkeys.unregister()
        app.removeNativeEventFilter(hotkeys)
        if server:
            server.stop()
        if backup:
            backup.close()
