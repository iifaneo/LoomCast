"""Exercise the real offscreen Windows calibration panel with the public side views."""
import argparse
import ctypes as ct
import json
import os
from pathlib import Path
import subprocess
import tempfile

from loomcast.services import fit_check, fit_solve
from loomcast.stage.calculation import format_summary
from loomcast.stage.ipc import StageIPCClient
from loomcast.stage.portable import validate_calibration_catalog
from loomcast.stage.state import normalize_orbit_camera
from loomcast.workspace import Workspace
from portable_export import equal
from portable_ipc import find_window, post, wait_for


def exercise(exe, root):
    validate_calibration_catalog(exe.parent / "geometry")
    examples = exe.parent / "docs/examples/synthetic_character_calibration"
    ws = Workspace(root)
    settings = {"geometry": [-20000, -20000, 620, 950], "always_on_top": False}
    (root / ".ui_settings.json").write_text(json.dumps(settings), encoding="utf-8")
    proc = subprocess.Popen([str(exe), "--workspace", str(root), "--offscreen-stage",
                             "--inspect-calibration", "--lens", "orthographic"],
                            env={**os.environ, "QT_QPA_PLATFORM": "windows"})
    results = {}
    try:
        client = StageIPCClient(ws, timeout=25)
        hwnd = wait_for(lambda: find_window(proc.pid))
        wait_for(client.is_alive)
        path = root / "inspect-pins.json"
        file = root / "measurements.json"

        dpi = ct.windll.user32.GetDpiForWindow(hwnd) / 96

        def send(message, w=0, l=0):
            # A second outstanding dump can replace a file the test is reading.
            if not ct.windll.user32.SendMessageTimeoutW(hwnd, message, w, l, 2, 10000, None):
                raise ct.WinError()

        def click(x, y):
            pos = round(y * dpi) << 16 | round(x * dpi)
            send(0x201, 1, pos)
            send(0x202, 0, pos)

        def snapshot():
            path.unlink(missing_ok=True)

            def ready():
                send(0x8000 + 26)
                return path.is_file()

            # A multi-parameter solve may still be in the editor worker.
            wait_for(ready, 35)
            return json.loads(path.read_bytes())

        for name in ("step1_jaw_and_nose", "step1_yaw86", "step1_yaw86_register"):
            fixture = examples / (name + ".json")
            raw = fixture.read_bytes()
            assert raw == (Path(__file__).resolve().parents[1] / fixture.relative_to(exe.parent)).read_bytes()
            data = json.loads(raw)
            file.write_bytes(raw)
            click(55, 484)
            loaded = snapshot()
            assert len(loaded["views"]) == 3, loaded["summary"]
            for row in data["views"]:
                row["scene"]["camera"] = normalize_orbit_camera(row["scene"]["camera"])
            for operation, x in (("check", 60), ("solve", 177)):
                click(x, 449)
                if operation == "check":
                    expected = fit_check(ws, "base_female", data["views"], "ui_check", write_output=False)
                else:
                    expected = fit_solve(ws, "base_female", data["views"], data["adjust"], "ui_solve", write_output=False)
                actual = snapshot()
                assert actual["last_result"], actual["summary"]
                equal(expected["errors_px"], actual["last_result"]["errors_px"])
                equal(expected["report"]["views"], actual["last_result"]["report"]["views"])
                assert actual["summary"] == format_summary(expected), actual["summary"]
                results[name + "_" + operation] = actual["summary"]
                print(name, operation, actual["summary"].split("Suggested changes")[0], flush=True)

        # Diagnostic menus select the first option without opening a system popup.
        view = data["views"][0]
        xy = [480.123456, 700.678912, .4567]
        view["observed"]["MouthCorner"] = xy
        view["check"] = {"LeftMouthCorner": [400, 500]}
        file.write_text(json.dumps({"views": [view]}), encoding="utf-8")
        click(55, 484)
        first = snapshot()["views"][0]
        assert first["observed"]["LeftMouthCorner"] == xy and not first["check"]
        assert "MouthCorner" not in first["observed"]
        file.unlink()
        click(264, 484)
        wait_for(file.is_file)
        assert json.loads(file.read_bytes())["views"][0]["observed"]["LeftMouthCorner"] == xy
        click(55, 484)
        assert snapshot()["views"][0]["observed"]["LeftMouthCorner"] == xy
        click(257, 216)
        for _ in range(5):
            click(58, 248)
        left = snapshot()
        click(58, 248)
        right = snapshot()
        assert left["landmark"] == "LeftMouthCorner" and right["landmark"] == "RightMouthCorner"
        assert left["landmark_xy"] and right["landmark_xy"] and left["landmark_xy"] != right["landmark_xy"]
        for snap in (left, right):
            ox, _, scale = snap["origin"]
            x = (ox + scale * snap["landmark_xy"][0]) / dpi
            assert 334 + 10 < x < 620 - 10, x
        assert "mirror" in left["landmark_hint"] and "mirror" in right["landmark_hint"]
        results["corners"] = [left["landmark_xy"], right["landmark_xy"]]
        for character in ("base_female", "base_male"):
            if character != "base_female":
                client.stage_adjust({"dna": character})
            # Read each projection from the native selector, then check both
            # corners against the fitter without rounding through a device click.
            right = snapshot()
            fo = right["views"][0]
            check = {"RightMouthCorner": right["landmark_xy"]}
            for _ in range(len(json.loads((exe.parent / "geometry/calibration.json").read_bytes())["landmarks"]) - 1):
                click(58, 248)
            left = snapshot()
            assert left["landmark"] == "LeftMouthCorner" and left["landmark_xy"]
            check["LeftMouthCorner"] = left["landmark_xy"]
            click(58, 248)
            view = {"scene": fo["scene"], "size": fo["size"], "check": check}
            file.write_text(json.dumps({"views": [view]}, ensure_ascii=False), encoding="utf-8")
            click(55, 484)
            click(60, 449)
            result = snapshot()
            expected = fit_check(ws, character, [view], "corners", write_output=False)
            equal(expected["report"]["views"], result["last_result"]["report"]["views"])
            assert result["summary"] == format_summary(expected)
            errors = result["last_result"]["errors_px"]["check"]
            assert errors["comparable"] == 2 and errors["max_after_px"]["error"] < 1.e-7
            results[character] = errors
        assert not list(ws.dna_dir.glob("*.json"))
        return results
    finally:
        if proc.poll() is not None:
            print(f"Unexpected canvas exit: {proc.returncode:#x}", flush=True)
        else:
            handle = find_window(proc.pid)
            if handle:
                post(handle, 0x10)
            proc.wait(timeout=15)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    args.out.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix="lc-side-", dir=args.out.parent) as tmp:
        report = exercise(args.exe.resolve(strict=True), Path(tmp).resolve())
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
