"""Handle a portable command without loading the editor for headless IPC."""
from __future__ import annotations

import json
import os

from ..errors import VALIDATION_ERROR, LoomCastError
from ..services.presets_service import preset_get
from ..workspace import Workspace
from .ipc import StageIPCServer
from .portable import cacheable, canvas_geometry, encode, read_request, write_packet
from .runtime_rig import write_resident
from .state import StageManager

RETURN_TO_CANVAS = 42


def resume(handle: int) -> int:
    import msvcrt
    fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
    with os.fdopen(fd, "r+b") as stream:
        return dispatch(stream, read_request(stream))


def dispatch(stream, packet):
    """Return a framed error even when the current DNA disappears during handoff."""
    command = packet["command"]
    try:
        if command == "bootstrap":
            ws = Workspace(packet["workspace"])
            manager = StageManager(dna=packet["dna"], model=packet["model"], lens=packet["lens"])
            manager.set_state(ws, background_mode=packet["settings"]["background_mode"],
                              source="ui", update_anchor=False)
            write_resident(stream, ws, dict(**manager.session(), settings=packet["settings"]))
            return RETURN_TO_CANVAS
        if command in ("reload", "controls", "quick", "preset", "trial") or (
            command == "ipc" and "listener" in packet
        ):
            if process_batch(stream, packet):
                return RETURN_TO_CANVAS
        from ..ui.portable import resume_editor
        return resume_editor(stream, packet)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, ArithmeticError, LoomCastError) as exc:
        error = exc if isinstance(exc, LoomCastError) else LoomCastError(VALIDATION_ERROR, str(exc))
        if packet.get("peers") and "listener" in packet:
            # Only still-unadopted sockets. Never repeat a committed request,
            # even when preparing the return packet fails after the response.
            ws = Workspace(packet["workspace"])
            server = StageIPCServer(ws, StageManager(), token=packet["token"], write_discovery=False)
            try:
                server.start(listener=packet["listener"], peers=packet.pop("peers"),
                             idle_peers=packet.pop("idle_peers", ()), unavailable=error)
                server.wait_for_batch()
            except (ValueError, OSError):
                pass
            finally:
                if server._thread is not None:
                    server.stop()
        stream.seek(0)
        write_packet(stream, {"error": error.message.encode("utf-8", "replace")[:4096].decode("utf-8", "ignore")})
        stream.truncate()
        stream.flush()
        return 43


def process_batch(stream, packet):
    """Adopt authenticated connections, leaving the desktop canvas on screen.

    A camera, occlusion setting or draft the resident renderer cannot represent
    is resumed in the regular editor with the committed revision and reset point.
    """
    ws = Workspace(packet["workspace"])
    manager = StageManager.resume(ws, packet["state"], packet["anchor"])
    if packet["command"] == "reload" and not packet.get("peers"):
        return return_packet(stream, packet, ws)
    if packet["command"] == "trial":
        from .calculation import calculate
        drafts = json.loads(packet["drafts"])
        panel = drafts["calibration"]
        panel.update(last_result=None, candidate=None, signature=None)
        tool = packet["action"]["tool"]
        try:
            result = calculate(ws, manager, panel["views"], panel["index"], tool, text=panel["adjust"])
            panel.update(result)
        except (LoomCastError, ValueError, TypeError, ArithmeticError, KeyError, OSError, RuntimeError) as exc:
            operation = {"check": "Check", "gaze": "Solve gaze", "solve": "Trial fit"}[tool]
            message = exc.message if isinstance(exc, LoomCastError) else str(exc)
            packet["feedback"] = panel["summary"] = f"{operation} failed. {message}"
        packet.update(manager.session(), trial=True, drafts=encode(drafts).decode("utf-8"))
        if not packet.get("peers"):
            return return_packet(stream, packet, ws)
    if packet["command"] == "quick":
        action = dict(packet["action"])
        copy = action["copy_to_clipboard"]
        if packet.get("offscreen"):
            action["copy_to_clipboard"] = False
        try:
            result = manager.export_current(ws, **action)
        except (LoomCastError, ValueError, OSError) as exc:
            packet["feedback"] = str(exc)
        else:
            if copy:
                copied = result.get("clipboard", {}).get("copied")
                packet["feedback"] = "Copied to clipboard" if copied else "Clipboard unavailable. PNG saved"
            else:
                packet["quick"]["visible"] = False
                packet["feedback"] = f"Exported to projections/{result['name']}"
        if not packet.get("peers"):
            return return_packet(stream, packet, ws)
    if packet["command"] == "preset":
        try:
            name = packet["action"]["name"]
            manager.apply_preset(ws, preset_get(ws, name), source="preset")
            packet["feedback"] = f"Applied preset “{name}”"
        except (LoomCastError, ValueError, KeyError, TypeError, OSError) as exc:
            packet["feedback"] = f"Cannot apply preset. {exc}"
        packet.update(manager.session())
        if not packet.get("peers"):
            return return_packet(stream, packet, ws)
    if packet["command"] == "controls":
        try:
            action = packet["action"]
            if "model" in action:
                manager.adjust(ws, action, source="ui")
            else:
                manager.set_state(ws, source="ui", update_anchor=False, **action)
        except (LoomCastError, ValueError) as exc:
            packet["warning"] = str(exc)
            return False
        packet.update(manager.session())
        # A socket can already be accepted while the user is changing
        # templates. Finish those requests before returning the new scene.
        if not packet.get("peers"):
            return return_packet(stream, packet, ws)
    server = StageIPCServer(ws, manager, token=packet["token"], write_discovery=False)
    server.start(listener=packet["listener"], peers=packet.pop("peers", ()),
                 idle_peers=packet.pop("idle_peers", ()))
    with server._server.socket.dup() as backup:
        try:
            server.wait_for_batch()
        finally:
            server.stop()
        packet.update(manager.session())
        if return_packet(stream, packet, ws):
            return True
        packet["listener"] = backup.detach()
        return False


def return_packet(stream, packet, ws):
    state = packet["state"]
    if not cacheable(state, packet.get("resident")):
        return False
    try:
        payload = {k: packet[k] for k in ("state", "anchor", "settings", "overlay", "drafts", "panel",
                                          "quick", "feedback", "gallery", "trial")
                   if k in packet}
        preview = None
        if packet.get("trial"):
            candidate = json.loads(packet["drafts"])["calibration"]["candidate"]
            if candidate:
                if state["occlusion_mode"] != "full":
                    return False
                preview = canvas_geometry(state, candidate)
                payload["trial_preview"] = True
        write_resident(stream, ws, payload, preview)
        return True
    except (OSError, ValueError, KeyError, RuntimeError, TypeError, LoomCastError):
        # The response was already sent. Never replay the original mutations.
        return False
