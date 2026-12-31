"""Exercise normal Windows modal text/file input, without switching desktops.

Only windows owned by this test's canvas are addressed. No globally simulated
keystrokes, clipboard or host workspaces. All dialog paths are test fixtures.
"""
import argparse
import ctypes as ct
from ctypes import wintypes as wt
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from types import SimpleNamespace
import uuid

from PIL import Image
import win32api
import win32con as con
import win32event
import win32gui as gui
import win32process
import win32service

from handoff import click
from loomcast.stage.ipc import StageIPCClient
from loomcast.workspace import Workspace
from portable_ipc import find_window, post, wait_for
from presets import find_dialog
from windows import measure
from windows_session import Session


def run(exe, ws, desktop):
    info = win32process.STARTUPINFO()
    info.lpDesktop = desktop
    env = {**os.environ, "LOOMCAST_WORKSPACE": str(ws.root)}
    process, thread, pid, _ = win32process.CreateProcess(
        str(exe), subprocess.list2cmdline([str(exe)]), None, None, False,
        con.CREATE_UNICODE_ENVIRONMENT, env, str(ws.root), info)
    thread.Close()
    job = Session()
    client = StageIPCClient(ws, timeout=5)
    checks = []
    try:
        job.start(SimpleNamespace(_handle=process))
        hwnd = wait_for(lambda: find_window(pid))
        wait_for(client.is_alive)
        time.sleep(.25)
        click(hwnd, 405, 26)
        time.sleep(.15)
        start = measure(pid)

        def open_modal(phase, x, y):
            job.phase = phase
            click(hwnd, x, y)
            dlg = wait_for(lambda: find_dialog(pid), 12)
            wait_for(lambda: gui.IsWindowVisible(dlg.value))
            wait_for(lambda: len(job.pids()) == 2)
            assert not gui.IsWindowEnabled(hwnd.value)
            assert win32process.GetWindowThreadProcessId(dlg.value)[1] in set(job.pids()) - {pid}
            assert client.is_alive()
            return dlg

        def close_modal(dlg, name, confirm):
            post(dlg, con.WM_COMMAND, con.IDOK if confirm else con.IDCANCEL)
            wait_for(lambda: not find_dialog(pid) and gui.IsWindowEnabled(hwnd.value) and job.pids() == [pid], 12)
            assert client.is_alive()
            job.phase = "returned"
            checks.append(name)
            time.sleep(.18)
            print(name, measure(pid), flush=True)

        def text_input(text, expect, confirm):
            dlg = open_modal("typing", 292, 411)
            field = wait_for(lambda: gui.GetDlgItem(dlg.value, 100))
            time.sleep(.25)
            # Both control text and focus must survive leaving the canvas.
            data = ct.create_unicode_buffer(1024)
            ct.windll.user32.SendMessageW(wt.HWND(field), con.WM_GETTEXT, len(data), data)
            assert data.value.replace("\r\n", "\n") == expect
            assert gui.GetWindowLong(field, con.GWL_STYLE) & con.ES_MULTILINE
            assert ct.windll.user32.SendMessageW(wt.HWND(field), con.WM_SETTEXT, 0, ct.c_wchar_p(text))
            close_modal(dlg, "text accepted" if confirm else "cancel preserved draft", confirm)

        custom = '{\n  "Head.NoseTip[2]": 0.03,\n  "Head.Glabella[1]": 0.02\n}'
        for _ in range(3):
            text_input(custom.replace("\n", "\r\n"), "{}" if not checks else custom, True)
            text_input("Cancel edit · Keep draft", custom, False)

        def file_input(phase, x, y, path):
            dlg = open_modal(phase, x, y)
            time.sleep(.35)
            if path:
                def field():
                    fields = []

                    def visit(h, _):
                        if gui.GetClassName(h) == "Edit" and gui.IsWindowVisible(h):
                            parent = gui.GetParent(h)
                            if gui.GetClassName(parent).lower().startswith("combo"):
                                fields.append(h)
                        return True

                    gui.EnumChildWindows(dlg.value, visit, None)
                    return fields[0] if len(fields) == 1 else None

                edit = wait_for(field, 8)
                assert ct.windll.user32.SendMessageW(wt.HWND(edit), con.WM_SETTEXT, 0, ct.c_wchar_p(str(path)))
            close_modal(dlg, phase, path is not None)

        original = client.stage_get()
        file_input("cancel_picker", 80, 143, None)
        assert client.stage_get() == original
        measurements = ws.root / "Measurements.json"
        file_input("save_json", 264, 483, measurements)
        wait_for(measurements.exists)
        packet = json.loads(measurements.read_bytes())
        assert packet["adjust"] == json.loads(custom)
        packet["adjust"] = {}
        measurements.write_text(json.dumps(packet, ensure_ascii=False), encoding="utf-8")
        file_input("open_json", 61, 483, measurements)
        text_input("Draft", "{}", False)
        photo = ws.root / "Reference image.png"
        Image.new("RGB", (412, 331), "#345667").save(photo)
        file_input("browse_image", 80, 143, photo)
        wait_for(lambda: client.stage_get()["size"] == [412, 331])
        click(hwnd, 256, 145)
        click(hwnd, 303, 75)
        time.sleep(.5)
        end = measure(pid)
        assert end["rss"] - start["rss"] < 8
        # Verify foreground keyboard handling after the modal owner is restored.
        rev = client.stage_get()["revision"]
        post(hwnd, con.WM_KEYDOWN, ord("1"))
        wait_for(lambda: client.stage_get()["revision"] == rev + 1)
        checks.append("layer key after return")
        post(hwnd, con.WM_CLOSE)
        assert win32event.WaitForSingleObject(process, 15000) == win32event.WAIT_OBJECT_0
        assert win32process.GetExitCodeProcess(process) == 0
        wait_for(lambda: not job.pids())
        assert not (ws.root / ".stage_ipc.json").exists()
        return dict(start=start, end=end, checks=checks, phases=job.samples)
    finally:
        job.close()
        process.Close()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("exe", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    name = "LoomCastDialogs_" + uuid.uuid4().hex
    original = win32service.GetThreadDesktop(win32api.GetCurrentThreadId())
    desktop = win32service.CreateDesktop(name, 0, con.GENERIC_ALL, None)
    try:
        desktop.SetThreadDesktop()
        ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
        with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-text-") as tmp:
            result = run(args.exe.resolve(strict=True), Workspace(Path(tmp).resolve()), name)
            args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
            print(len(result["checks"]), "checks", {k: v["rss"] for k, v in result["phases"].items()})
    finally:
        original.SetThreadDesktop()
        desktop.CloseDesktop()


if __name__ == "__main__":
    main()
