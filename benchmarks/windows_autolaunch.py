"""Use a clean installed MCP command to launch and re-use one private desktop.

Run with an installed Windows wheel, preferably without Qt. The launcher, MCP
server and native canvas are contained in a Job Object before any is allowed to
run. A separately opened canvas must survive a client exit. The SDK can
terminate the canvas that the client itself launched when its job closes.
"""
import argparse
import asyncio
import ctypes as ct
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

import win32api
import win32con as con
import win32event
import win32gui as gui
import win32job
import win32process
import win32service


async def client(exe, workspace, existing):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    import loomcast

    assert Path(loomcast.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    cmd = Path(sys.executable).with_name("loomcast-mcp.exe")
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "SYSTEMROOT", "APPDATA", "TEMP", "TMP", "LOCALAPPDATA", "USERPROFILE", "WINDIR"}}
    env.update(PYTHONUTF8="1", PYTHONNOUSERSITE="1", LOOMCAST_DESKTOP_EXE=str(exe))
    params = StdioServerParameters(command=str(cmd), args=["--workspace", str(workspace)], env=env)
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()

        async def call(name, **kwargs):
            result = await session.call_tool(name, kwargs)
            assert not result.isError, name
            return json.loads(result.content[0].text)

        assert (await call("stage_get"))["stage_mode"] == ("live_window" if existing else "headless")
        res = await call("stage_set", size=[1016, 1270], auto_launch=True)
        assert res["stage_mode"] == "live_window" and res["size"] == [1016, 1270]
        path = workspace / ".stage_ipc.json"
        pid = json.loads(path.read_bytes())["pid"]
        changed = await call("stage_set", size=[1280, 960], auto_launch=True,
                             expected_revision=res["revision"])
        assert changed["revision"] == res["revision"] + 1 and changed["stage_mode"] == "live_window"
        assert json.loads(path.read_bytes())["pid"] == pid
        readback = await call("stage_get")
        assert readback["revision"] == changed["revision"] and readback["size"] == [1280, 960]
        if existing:
            assert pid == existing
        output = "Reuse" if existing else "Autostart"
        await call("stage_export", out_name=output)
        files = workspace / "projections" / output
        assert all((files / ("guides." + ext)).stat().st_size > 0 for ext in ("psd", "png", "svg"))
        assert len(list((files / "layers").glob("*.svg"))) == 3


def verify(exe, folder, name):
    start = win32process.STARTUPINFO()
    start.lpDesktop = name
    argv = [sys.executable, "-I", str(Path(__file__).resolve()), str(exe), "--child", str(folder)]
    job = win32job.CreateJobObject(None, 'Job_' + uuid.uuid4().hex)
    marker = folder / ".stage_ipc.json"

    def spawn(args):
        process, thread, pid, _ = win32process.CreateProcess(
            args[0], subprocess.list2cmdline(args), None, None, False,
            subprocess.CREATE_NO_WINDOW | 0x00000004, None, str(folder), start)
        try:
            win32job.AssignProcessToJobObject(job, process)
            win32process.ResumeThread(thread)
        except Exception:
            win32api.TerminateProcess(process, 1)
            process.Close()
            raise
        finally:
            thread.Close()
        return process, pid

    def run_client(existing=0):
        proc, _ = spawn(argv + ["--existing", str(existing)])
        try:
            assert win32event.WaitForSingleObject(proc, 90000) == win32event.WAIT_OBJECT_0
            if win32process.GetExitCodeProcess(proc) != 0:
                error = folder / "error.txt"
                raise RuntimeError(error.read_text(encoding="utf-8") if error.exists() else "MCP launch failed")
        finally:
            proc.Close()

    def visible(pid):
        hwnd = 0
        while True:
            hwnd = gui.FindWindowEx(0, hwnd, "LoomCastStage", None)
            if not hwnd:
                return 0
            if win32process.GetWindowThreadProcessId(hwnd)[1] == pid and gui.IsWindowVisible(hwnd):
                return hwnd

    def close(canvas, pid):
        window = visible(pid)
        assert window and json.loads(marker.read_bytes())["pid"] == pid
        gui.PostMessage(window, con.WM_CLOSE, 0, 0)
        assert win32event.WaitForSingleObject(canvas, 15000) == win32event.WAIT_OBJECT_0
        assert win32process.GetExitCodeProcess(canvas) == 0 and not marker.exists()

    try:
        run_client()
        time.sleep(.4)
        auto_pid = json.loads(marker.read_bytes())["pid"] if marker.exists() else 0
        survived = bool(auto_pid and visible(auto_pid))
        if survived:
            window = win32api.OpenProcess(con.SYNCHRONIZE | 0x1000, False, auto_pid)
            try:
                close(window, auto_pid)
            finally:
                window.Close()
        # The Windows MCP SDK may remove the entire job on disconnect.
        # Launch the desktop independently in the same temporary workspace,
        # including any stale discovery file, and verify the next session.
        canvas, pid = spawn([str(exe), "--workspace", str(folder)])
        try:
            deadline = time.monotonic()+15
            while not visible(pid) and time.monotonic() < deadline:
                time.sleep(.05)
            assert visible(pid)
            run_client(pid)
            close(canvas, pid)
        finally:
            canvas.Close()
        return survived
    finally:
        win32job.TerminateJobObject(job, 1)
        job.Close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--child", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--existing", type=int, default=0, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not sys.flags.isolated or not __debug__:
        parser.error("Use python -I with assertions enabled")
    exe = args.exe.resolve(strict=True)
    if args.child:
        try:
            asyncio.run(client(exe, args.child, args.existing))
        except Exception:
            import traceback
            (args.child / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
        return
    if not args.out:
        parser.error("--out is required")
    name = "LoomCastLink_" + uuid.uuid4().hex
    original = win32service.GetThreadDesktop(win32api.GetCurrentThreadId())
    desktop = win32service.CreateDesktop(name, 0, con.GENERIC_ALL, None)
    try:
        desktop.SetThreadDesktop()
        ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="Auto launch-") as tmp:
            linked = verify(exe, Path(tmp).resolve(), name)
        record = dict(autolaunch=True, reused=True, export=True, manual_survived_disconnect=True, auto_survived_disconnect=linked, closed=True)
        args.out.write_text(json.dumps(record, indent=2), encoding="utf-8")
        print(record)
    finally:
        original.SetThreadDesktop()
        desktop.CloseDesktop()


if __name__ == "__main__":
    main()
