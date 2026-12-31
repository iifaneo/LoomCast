"""Verify live bilingual controls, old inputs and preferences on an offscreen Windows canvas."""
import argparse
import ctypes as ct
import json
from pathlib import Path
import subprocess
import tempfile

from loomcast.core.identifiers import localized_names
from loomcast.stage.ipc import StageIPCClient
from loomcast.workspace import Workspace
from portable_ipc import find_window, post, wait_for


def exercise(exe, root, width):
    ws = Workspace(root)
    prefs = root / ".ui_settings.json"
    prefs.write_text(json.dumps(dict(language="en", geometry=[30, 30, width, 850],
                                     always_on_top=False, drag_format="svg_split")), "utf-8")
    source = Path(__file__).resolve().parents[1] / "docs/examples/synthetic_character_calibration"
    names = localized_names()
    report = {}

    def language():
        return json.loads(prefs.read_bytes())["language"]

    for start, end in (("en", "zh"), ("zh", "en")):
        assert language() == start
        proc = subprocess.Popen([exe, "--workspace", root, "--offscreen-stage", "--dna", names["base_female"],
                                 "--model", names["portrait"], "--lens", names["two_point"]])
        try:
            client = StageIPCClient(ws, timeout=12)
            hwnd = wait_for(lambda: find_window(proc.pid))
            wait_for(client.is_alive)
            dpi = ct.windll.user32.GetDpiForWindow(hwnd) / 96

            def send(msg, w=0, l=0):
                if not ct.windll.user32.SendMessageTimeoutW(hwnd, msg, w, l, 2, 10000, None):
                    raise ct.WinError()

            def click(x, y):
                packed = round(y * dpi) << 16 | round(x * dpi)
                send(0x201, 1, packed)
                send(0x202, 0, packed)

            def pins():
                send(0x8000 + 26)
                return json.loads((root / "inspect-pins.json").read_bytes())

            assert client.stage_get()["dna"] == "base_female"
            initial = client.stage_adjust({"dna": names["base_male"]})
            assert initial["dna"] == "base_male"
            assert client.stage_adjust({"dna": names["base_female"]})["dna"] == "base_female"
            hidden = client.stage_adjust({"hide_layers": [names["Planes"]]})
            assert not hidden["layer_visibility"]["Planes"]
            restored = client.stage_adjust({"show_layers": [names["Planes"]]})
            assert restored["layer_visibility"]["Planes"]
            if width >= 500:
                click(width - 205, 28)
                file = root / "measurements.json"
                sample = json.loads((source / "step1_yaw86_register.json").read_bytes())
                for view in sample["views"]:
                    view["scene"]["model"] = names["portrait"]
                    camera = view["scene"]["camera"]
                    camera["lens"] = names[camera["lens"]]
                    for group in ("observed", "register", "check"):
                        if group in view:
                            view[group] = {names[k]: v for k, v in view[group].items()}
                # A jaw-only fit stays on the native canvas. portable_side_views
                # also exercises multi-field handoff to the full editor.
                sample["adjust"] = {names["Head.JawAngle"] + key[len("Head.JawAngle"):]: value
                                    for key, value in sample["adjust"].items() if key.startswith("Head.JawAngle[")}
                file.write_text(json.dumps(sample, ensure_ascii=False), "utf-8")
                before = file.read_bytes()
                click(55, 484)
                click(177, 449)
                draft = pins()
                assert draft["candidate"] and "RightTragus" in draft["summary"], draft["summary"]
                assert len(draft["views"]) == 3
                assert "Head.JawAngle" in draft["candidate"]["nodes"]
                assert file.read_bytes() == before
            state = client.stage_get()
            click(width - (422 if width >= 460 else 262), 28)
            assert language() == end
            assert state == client.stage_get()
            if width >= 500:
                after = pins()
                for key in ("candidate", "summary", "views", "adjust", "signature", "last_result", "landmark"):
                    assert draft[key] == after[key], key
            report[start] = dict(switched_to=end, revision=state["revision"], fit_preserved=True if width >= 500 else None)
        finally:
            if hwnd := find_window(proc.pid):
                post(hwnd, 0x10)
            assert proc.wait(timeout=15) == 0
        assert language() == end
        assert json.loads(prefs.read_bytes())["drag_format"] == "svg_split"
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    results = {}
    for width in (620, 300):
        with tempfile.TemporaryDirectory() as temp:
            results[width] = exercise(args.exe.resolve(), Path(temp), width)
    args.out.write_text(json.dumps(results, indent=2), "utf-8")
    print(results)
