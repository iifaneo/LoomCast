"""Check user-facing bindings, resize, persistence and unavailable hotkeys.

Windows are on a non-activated test desktop. Messages go to the test-owned
window only. No keyboard events, clipboard contents or mouse position from
the current desktop are used as test inputs or changed by this script.
"""
import argparse
import ctypes as ct
import json
from pathlib import Path
import tempfile
import time
import uuid

import win32api
import win32con as con
import win32gui as gui
import win32service

from loomcast.workspace import Workspace
from portable_ipc import wait_for
from windows_session import editor_window
from windows_upgrade import launch


def exercise(args, desktop, root):
    settings = {"geometry": [40, 30, 620, 760], "hud_visible": False, "window_opacity": .75,
                "background_mode": "gray", "always_on_top": False, "drag_format": "psd"}
    ws = Workspace(root)
    config = ws.root / ".ui_settings.json"
    config.write_text(json.dumps(settings), encoding="utf-8")
    report = {}
    with launch(args.exe, ws, desktop, expect="resident") as client:
        def get_handle():
            return editor_window({json.loads((ws.root / ".stage_ipc.json").read_bytes())["pid"]})
        window = wait_for(get_handle).value

        def flag(style):
            return bool(gui.GetWindowLong(window, con.GWL_EXSTYLE) & style)

        def send(msg, param=0, extra=0):
            value = ct.c_size_t()
            if not ct.windll.user32.SendMessageTimeoutW(ct.c_void_p(window), msg, param, extra, 2, 12000,
                                                       ct.byref(value)):
                raise TimeoutError("Test window did not process the message")
            return value.value

        def wheel(delta, key=0):
            x, y, right, bottom = gui.GetWindowRect(window)
            pt = ((y+bottom)//2 << 16) | ((x+right)//2 & 0xffff)
            send(con.WM_MOUSEWHEEL, (delta << 16) | key, pt)

        first = client.stage_get()
        assert not flag(con.WS_EX_TOPMOST)
        send(con.WM_HOTKEY, 62, (ord("T") << 16) | 6)
        assert flag(con.WS_EX_TOPMOST)
        assert not flag(con.WS_EX_TRANSPARENT)
        send(con.WM_HOTKEY, 61, (ord("O") << 16) | 6)
        assert flag(con.WS_EX_TRANSPARENT)
        wheel(120)
        assert first == client.stage_get()
        send(con.WM_HOTKEY, 61, (ord("O") << 16) | 6)
        assert not flag(con.WS_EX_TRANSPARENT)
        report["overlay_and_pin"] = True

        for delta, target in ((-120, .2), (120, 1.), (-120, .95)):
            for _ in range(1 if target == .95 else 18):
                wheel(delta, con.MK_CONTROL)
            assert abs(json.loads(config.read_bytes())["window_opacity"] - target) < 1e-7
        assert client.stage_get() == first
        report["opacity"] = [.2, 1., .95]
        wheel(120)
        current = client.stage_get()
        original = first["scene"]["camera"]
        assert current["scene"]["camera"]["extent"] < original["extent"]
        send(con.WM_KEYDOWN, ord("R"))
        assert client.stage_get()["scene"]["camera"] == original
        report["zoom_reset"] = True
        layers = set()
        for digit in "123":
            send(con.WM_KEYDOWN, ord(digit))
            changed = client.stage_get()["layer_visibility"]
            diff = [k for k, v in first["layer_visibility"].items() if changed[k] != v]
            assert len(diff) == 1
            layers.add(diff[0])
            send(con.WM_KEYDOWN, ord(digit))
            assert client.stage_get()["layer_visibility"] == first["layer_visibility"]
        assert layers == {"Perspective", "Structure", "Planes"}
        send(con.WM_KEYDOWN, ord("4"))
        assert client.stage_get()["layer_visibility"] == first["layer_visibility"]
        report["layers"] = sorted(layers)

        dpi = ct.windll.user32.GetDpiForWindow(ct.c_void_p(window))
        for w, h in ((620, 760), (340, 810), (1280, 580), (860, 640)):
            width, height = round(w * dpi / 96), round(h * dpi / 96)
            gui.SetWindowPos(window, 0, 0, 0, width, height,
                             con.SWP_NOMOVE | con.SWP_NOZORDER | con.SWP_NOACTIVATE)
            assert gui.GetClientRect(window) == (0, 0, width, height)
            send(con.WM_EXITSIZEMOVE)
            assert json.loads(config.read_bytes())["geometry"][2:] == [w, h]
        report["resize_count"] = 4
        send(con.WM_KEYDOWN, con.VK_TAB)
    stored = json.loads(config.read_bytes())
    assert stored["hud_visible"] and stored["always_on_top"] and stored["window_opacity"] == .95
    assert stored["drag_format"] == "psd" and stored["geometry"][2:] == [860, 640]
    report["persisted"] = True
    # A colliding shortcut must never strand an unclickable overlay.
    user = ct.WinDLL("user32")
    if not user.RegisterHotKey(None, 7421, 6, ord("O")):
        raise RuntimeError("Cannot simulate hotkey collision on private desktop")
    try:
        with launch(args.exe, ws, desktop, expect="resident") as client:
            window = wait_for(get_handle).value
            assert flag(con.WS_EX_TOPMOST)
            send(con.WM_HOTKEY, 61, (ord("O") << 16) | 6)
            time.sleep(.15)
            assert not flag(con.WS_EX_TRANSPARENT)
            report["collision_blocked"] = True
    finally:
        user.UnregisterHotKey(None, 7421)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.exe = args.exe.resolve(strict=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    desktop = "LoomCastInput_" + uuid.uuid4().hex
    original = win32service.GetThreadDesktop(win32api.GetCurrentThreadId())
    context = win32service.CreateDesktop(desktop, 0, con.GENERIC_ALL, None)
    try:
        context.SetThreadDesktop()
        ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
        with tempfile.TemporaryDirectory(prefix="lc-input-", dir=args.out.parent) as tmp:
            report = exercise(args, desktop, Path(tmp).resolve())
        print(report)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    finally:
        original.SetThreadDesktop()
        context.CloseDesktop()


if __name__ == "__main__":
    main()
