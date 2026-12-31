"""Exercise real portable editor attachments and return to the same desktop canvas."""
import argparse
import ctypes as ct
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from PIL import Image
from controls import equal
from loomcast.stage.ipc import StageIPCClient
from loomcast.workspace import Workspace
from portable_ipc import find_window, post, wait_for
from presets import find_dialog
from windows_session import Session, editor_window


def click(hwnd, x, y):
    dpi = ct.windll.user32.GetDpiForWindow(hwnd) / 96
    point = round(y*dpi) << 16 | round(x*dpi)
    post(hwnd, 0x201, 1, point)
    post(hwnd, 0x202, 0, point)


def drop(hwnd, path):
    # WM_DROPFILES transfers ownership of a local handle. Restrict this test to
    # a child-owned command that receives a Unicode path instead.
    with (path.parent / "inspect-drop.json").open("w", encoding="utf-8") as stream:
        json.dump({"path": str(path)}, stream)
    post(hwnd, 0x8000 + 25)


def exercise(exe, root, native_calibration, include_drop=False):
    ws = Workspace(root)
    client = StageIPCClient(ws, timeout=25)
    user = ct.windll.user32
    user.GetDlgItem.restype = ct.c_void_p
    (ws.root / ".ui_settings.json").write_text(json.dumps({
        "geometry": [-20000, -20000, 620, 760], "hud_visible": True,
        "background_mode": "gray", "always_on_top": False,
    }), encoding="utf-8")
    session = Session()
    proc = subprocess.Popen([str(exe), "--workspace", str(ws.root), "--offscreen-stage"],
                            env={**os.environ, "QT_QPA_PLATFORM": "windows"})
    session.start(proc)
    checks = []

    def log(msg):
        print(msg, flush=True)
        checks.append(msg)

    try:
        wait_for(client.is_alive, 20)
        native = wait_for(lambda: find_window(proc.pid))
        discovery = ws.root / ".stage_ipc.json"
        first = discovery.read_bytes()
        state = client.stage_adjust({"yaw": -5.5, "jaw_angle": 4, "left_eye_open": .68})
        name = "Calibration draft A"
        click(native, 555, 107)
        click(native, 382, 172)
        dlg = wait_for(lambda: find_dialog(proc.pid))
        wait_for(lambda: user.IsWindowVisible(dlg))
        edit = ct.c_void_p(wait_for(lambda: user.GetDlgItem(dlg, 100)))
        assert user.SendMessageW(edit, 0x000c, 0, ct.c_wchar_p(name))
        post(dlg, 0x111, 1)
        wait_for(lambda: not find_dialog(proc.pid) and user.IsWindowEnabled(native) and session.pids() == [proc.pid])
        post(native, 0x100, 9)
        time.sleep(.15)
        log("native draft prepared")
        if include_drop:
            image = root / "View 01.png"
            with Image.new("RGB", (1536, 1792), (217, 233, 125)) as im:
                im.save(image)
            drop(native, image)
            state = wait_for(lambda: (s if (s := client.stage_get())["size"] == [1536, 1792] else None))
            log("reference accepted")
        def draft():
            file = root / "inspect-pins.json"
            file.unlink(missing_ok=True)
            post(native, 0x8000 + 26)
            wait_for(file.is_file, 5)
            return json.loads(file.read_bytes())

        saved_point = None
        for turn in range(2):
            session.phase = f"editor_{turn + 1}"
            if not include_drop or turn:
                click(native, 406, 26)
            if native_calibration:
                if not turn:
                    click(native, 253, 212)
                    click(native, 408, 356)
                    click(native, 59, 249)
                    click(native, 433, 382)
                    saved_point = draft()
                    assert len(saved_point["views"][0]["observed"]) == 2
                else:
                    restored = draft()
                    for key in ("views", "landmark", "group", "opacity", "visible", "adjust"):
                        assert saved_point[key] == restored[key], key
                    assert list(restored["views"][0]["observed"]) == list(saved_point["views"][0]["observed"])
                    log("reference draft retained")
                click(native, 197, 484)
            wait_for(lambda: not user.IsWindowVisible(native), 30)
            child = wait_for(lambda: editor_window(set(session.pids()) - {proc.pid}), 20)
            time.sleep(.4)
            assert discovery.read_bytes() == first
            equal(state, client.stage_get())
            log("same listener and state in Qt")
            state = client.stage_adjust({"roll": 2.25}, expected_revision=state["revision"])
            equal(state, client.stage_get())
            assert client.stage_get(include_landmarks=True)["landmark_count"] > 10
            click(child, 303, 72 if native_calibration else 30)
            wait_for(lambda: session.pids() == [proc.pid] and user.IsWindowVisible(native), 18)
            session.phase = f"returned_{turn + 1}"
            time.sleep(.3)
            assert discovery.read_bytes() == first
            equal(state, client.stage_get())
            assert not list(root.glob(".canvas-*.tmp"))
            log("returned with edits and same discovery")
        post(native, 0x100, 9)
        click(native, 560, 107)
        click(native, 540, 207)
        wait_for(lambda: (ws.presets_dir / (name + ".json")).is_file(), 6)
        saved = json.loads((ws.presets_dir / (name + ".json")).read_bytes())
        equal(state["scene"], saved["data"]["scene"])
        log("unsaved preset text retained")
        post(native, 0x100, ord("2"))
        wait_for(lambda: client.stage_get()["revision"] > state["revision"])
        post(native, 0x100, ord("R"))
        wait_for(lambda: client.stage_get()["revision"] == state["revision"] + 2)
        equal(state["scene"], client.stage_get()["scene"])
        log("reset point retained")
        post(native, 0x10)
        assert proc.wait(timeout=15) == 0
        assert not discovery.exists()
        wait_for(lambda: not session.pids())
        return {"checks": checks, "phases_mib": session.samples}
    finally:
        session.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("exe", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--legacy-panel", action="store_true")
    cli.add_argument("--drop", action="store_true")
    args = cli.parse_args()
    ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-handoff-") as tmp:
        data = exercise(args.exe.resolve(strict=True), Path(tmp).resolve(), not args.legacy_panel, args.drop)
        args.out.write_text(json.dumps(data, indent=2), encoding="utf-8")
        print({k: v["rss"] for k, v in data["phases_mib"].items()})


if __name__ == "__main__":
    main()
