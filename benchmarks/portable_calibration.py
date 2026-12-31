"""Drive the released Win32 calibration panel using an isolated hidden workspace."""
import argparse
import ctypes as ct
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from PIL import Image, ImageDraw
from handoff import click, drop
from loomcast.stage.ipc import StageIPCClient
from loomcast.workspace import Workspace
from portable_ipc import find_window, post, wait_for
from windows_session import Session


def write_image(path, size, orientation, hue):
    with Image.new("RGB", size, (45, 84, 116)) as im:
        draw = ImageDraw.Draw(im)
        draw.rectangle([0, 0, size[0]//2, size[1]//2], (hue, 44, 138))
        draw.ellipse([2, size[1]//2, size[0]//2, size[1]-1], (223, 130, hue))
        exif = Image.Exif()
        exif[274] = orientation
        im.save(path, exif=exif)


def exercise(exe, root, count):
    session = Session()
    ws = Workspace(root)
    client = StageIPCClient(ws, timeout=10)
    settings = {"geometry": [-20000, -20000, 620, 760], "hud_visible": False,
                "always_on_top": False, "background_mode": "gray"}
    (root / ".ui_settings.json").write_text(json.dumps(settings), encoding="utf-8")
    proc = subprocess.Popen([str(exe), "--workspace", str(root), "--offscreen-stage"],
                            env={**os.environ, "QT_QPA_PLATFORM": "windows"})
    session.start(proc)
    try:
        hwnd = wait_for(lambda: find_window(proc.pid))
        dpi = ct.windll.user32.GetDpiForWindow(hwnd) / 96
        wait_for(client.is_alive)
        path = root / "inspect-pins.json"
        checks = []

        def action(x, y):
            click(hwnd, x, y)

        def snapshot():
            path.unlink(missing_ok=True)
            post(hwnd, 0x8000 + 26)
            wait_for(path.is_file, 5)
            assert session.pids() == [proc.pid]
            return json.loads(path.read_bytes())

        def image_test(suffix, size, turn, i):
            file = root / f"Calibration {i:02d}.{suffix}"
            write_image(file, size, turn, 120+i % 70)
            rev = client.stage_get()["revision"]
            drop(hwnd, file)
            state = wait_for(lambda: (s if (s := client.stage_get())["revision"] == rev+1 else None), 6)
            expected = list(size[::-1] if turn >= 5 else size)
            assert state["size"] == expected, (suffix, turn, state["size"], expected)
            draft = snapshot()
            w, h, orientation = draft["decoded"]
            assert orientation == turn
            assert w*h <= (round(620*dpi)+1)*(round(760*dpi)+1)
            view = draft["views"][draft["index"]]
            assert view["size"] == expected and Path(view["image_path"]) == file
            checks.append([suffix, turn, expected, [w, h]])
            return draft

        session.phase = "panel"
        action(406, 26)
        draft = snapshot()
        assert draft["opacity"] == 55 and draft["visible"]
        assert draft["views"][0]["scene"] == client.stage_get()["scene"]
        session.phase = "directions"
        for fmt in ("jpg", "png", "webp"):
            for i in range(1, 9):
                image_test(fmt, (311, 227), i, i)
        image_test("bmp", (271, 229), 1, 1)

        session.phase = "pins"
        action(257, 216)
        pin = snapshot()
        assert pin["picking"]
        for i, group in enumerate(("observed", "register", "check")):
            if i:
                action(58, 248)
                action(206, 248)
            x, y = 438 + 25*i, 309 + 61*i
            action(x, y)
            pin = snapshot()
            assert pin["group"] == i, pin["group"]
            ox, oy, scale = pin["origin"]
            xy = [round((round(x*dpi)-ox)/scale, 3), round((round(y*dpi)-oy)/scale, 3)]
            if not i:
                xy.append(1.5)
            actual = pin["views"][0][group][pin["landmark"]]
            assert xy == actual, (xy, actual)
        action(209, 248)
        action(462, 300)
        pin = snapshot()
        assert not pin["views"][0]["check"] and len(pin["views"][0]["observed"]) == 2
        action(155, 282)
        action(102, 316)
        action(175, 353)
        pin = snapshot()
        assert pin["views"][0]["fit_gaze"] and len(pin["views"][0]["observed"]) == 1
        action(44, 180)
        action(132, 181)
        pin = snapshot()
        assert not pin["visible"] and pin["opacity"] < 35
        action(44, 180)

        for j in range(count):
            fmt = ("jpg", "png", "bmp", "webp")[j % 4]
            session.phase = f"large_{fmt}"
            action(236, 111)
            image_test(fmt, (4096, 4096), 1, 10+j)
            client.stage_adjust({"yaw": 1.25, "pitch": -.5})
        session.phase = "views"
        end = snapshot()
        assert end["index"] == count and len(end["views"]) == count + 1
        action(83, 111)
        first = snapshot()
        assert first["index"] == 0 and first["views"][0] == pin["views"][0]
        assert client.stage_get()["size"] == [271, 229]
        action(306, 110)
        deleted = snapshot()
        assert deleted["index"] == 0 and len(deleted["views"]) == count
        assert client.stage_get()["size"] == [4096, 4096]
        action(255, 144)
        cleared = snapshot()
        assert cleared["decoded"] == [0, 0, 1] and not cleared["views"][0]["image_path"]
        time.sleep(.3)
        session.phase = "after"
        action(304, 73)
        time.sleep(.25)
        action(406, 26)
        assert snapshot()["views"] == cleared["views"]
        assert not snapshot()["picking"]
        action(304, 73)
        time.sleep(.3)
        assert all(s["processes"] == 1 for s in session.samples.values())
        post(hwnd, 0x10)
        assert proc.wait(timeout=10) == 0
        return dict(checks=checks, large_views=count, phases=session.samples)
    finally:
        session.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("exe", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--count", type=int, default=16)
    args = cli.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-cal-") as tmp:
        data = exercise(args.exe.resolve(strict=True), Path(tmp).resolve(), args.count)
        args.out.write_text(json.dumps(data, indent=2), encoding="utf-8")
        print(len(data["checks"]), "images", {k: v["rss"] for k, v in data["phases"].items()})


if __name__ == "__main__":
    main()
