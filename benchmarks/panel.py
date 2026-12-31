"""Drive real Win32 mouse and keyboard messages, isolated outside the desktop."""
import argparse
import ctypes as ct
import json
from pathlib import Path
import subprocess
import tempfile
import time

from loomcast.stage.ipc import StageIPCClient
from loomcast.workspace import Workspace
from portable_ipc import find_window, post, wait_for
from windows import measure
from windows_session import Session


def exercise(exe, tmp):
    ws = Workspace(tmp)
    settings = {"geometry": [-20000, -20000, 620, 760], "hud_visible": True,
                "always_on_top": False, "background_mode": "gray"}
    (ws.root / ".ui_settings.json").write_text(json.dumps(settings), encoding="utf-8")
    proc = subprocess.Popen([str(exe), "--workspace", str(ws.root), "--offscreen-stage"])
    session = Session()
    session.start(proc)
    try:
        client = StageIPCClient(ws, timeout=4)
        hwnd = wait_for(lambda: find_window(proc.pid))
        wait_for(client.is_alive)
        dpi = ct.windll.user32.GetDpiForWindow(hwnd) / 96
        session.phase = "panel"
        checks = []

        def point(x, y):
            return (round(y*dpi) << 16) + round(x*dpi)

        def click(x, y, *, right=False):
            at = point(x, y)
            post(hwnd, 0x204 if right else 0x201, 2 if right else 1, at)
            post(hwnd, 0x205 if right else 0x202, 0, at)

        def check(label, test):
            try:
                wait_for(lambda: test(client.stage_get()), 3)
                assert len(session.pids()) == 1
            except Exception as exc:
                raise AssertionError((label, client.stage_get())) from exc
            checks.append(label)

        def scene(label, test):
            check(label, lambda s: test(s["scene"]))

        check("initial", lambda s: s["revision"] == 2)
        click(440, 458)
        check("dolly", lambda s: not s["lock_subject_size"])
        click(412, 106)
        click(335, 296)
        check("layer", lambda s: not s["layer_visibility"]["Perspective"])
        click(335, 296)
        check("layer back", lambda s: s["layer_visibility"]["Perspective"])
        check("three layers", lambda s: set(s["layer_visibility"]) == {"Perspective", "Structure", "Planes"})
        click(427, 399)
        click(344, 435)
        check("pen", lambda s: len(s["pen_visibility"]) == 9 and not s["pen_visibility"]["Perspective"])
        click(491, 106)
        click(500, 192)
        scene("head", lambda s: s["pose"]["Head"]["rotation"][0] > 10)
        click(500, 192, right=True)
        scene("head reset", lambda s: s["pose"]["Head"]["rotation"][0] == 0)
        click(563, 310)
        for ch in "-7.5":
            post(hwnd, 0x102, ord(ch))
        post(hwnd, 0x100, 13)
        scene("neck typed", lambda s: s["pose"]["Neck"]["rotation"][0] == -7.5)
        click(446, 474)
        scene("jaw", lambda s: 18 < s["pose"]["Jaw"]["rotation"][0] < 22)
        click(377, 558)
        scene("linked", lambda s: s.get("expression", {}).get("LeftEyeOpenness", 1.) < .5 and
              s["expression"]["LeftEyeOpenness"] == s["expression"]["RightEyeOpenness"])
        click(537, 505)
        click(583, 605)
        scene("single eye", lambda s: s["expression"]["RightEyeOpenness"] > .8 and s["expression"]["LeftEyeOpenness"] < .5)
        click(445, 635)
        scene("look at camera", lambda s: s.get("gaze") == {})
        click(542, 635)
        scene("manual", lambda s: "target" in s.get("gaze", {}))
        click(380, 682)
        scene("target", lambda s: s["gaze"]["target"][0] > .2 and s["gaze"]["target"][1] > .2)
        post(hwnd, 0x100, ord("R"))
        scene("reset all", lambda s: "Jaw" not in s["pose"] and "gaze" not in s)
        # External edits intentionally set the next reset anchor.
        client.stage_adjust({"detail_marks": ["Eyelids"]})
        scene("legacy groups", lambda s: "Eyelids" in s.get("detail_marks", []))
        post(hwnd, 0x100, 9)
        session.phase = "after"
        time.sleep(.3)
        after = measure(proc.pid)
        assert not list(ws.root.glob(".canvas-*.tmp"))
        post(hwnd, 0x10)
        assert proc.wait(timeout=10) == 0
        return dict(dpi=dpi, checks=checks, phases=session.samples, after=after)
    finally:
        session.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("exe", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-panel-") as tmp:
        data = exercise(args.exe.resolve(strict=True), Path(tmp))
        args.out.write_text(json.dumps(data, indent=2), encoding="utf-8")
        print(data["checks"], data["after"])


if __name__ == "__main__":
    main()
