"""Select landmarks, calculate baseline, fit a jaw, compare and discard the preview."""
import argparse
import ctypes as ct
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from handoff import click
from loomcast.core import compile_projection, load_builtin_dna
from loomcast.core.validation import fingerprint
from loomcast.services.fitting_service import fit_check, fit_solve
from loomcast.stage.ipc import StageIPCClient
from loomcast.workspace import Workspace
from portable_export import equal
from portable_ipc import find_window, post, wait_for
from presets import find_dialog
from windows_session import Session


def exercise(exe, root):
    session = Session()
    ws = Workspace(root)
    client = StageIPCClient(ws, timeout=25)
    user = ct.windll.user32
    user.GetDlgItem.restype = ct.c_void_p
    settings = dict(geometry=[-20000, -20000, 1060, 850], hud_visible=False,
                    background_mode="gray", always_on_top=False)
    (root / ".ui_settings.json").write_text(json.dumps(settings), encoding="utf-8")
    proc = subprocess.Popen([str(exe), "--workspace", str(root), "--offscreen-stage", "--inspect-calibration",
                             "--lens", "orthographic"], env={**os.environ, "QT_QPA_PLATFORM": "windows"})
    session.start(proc)
    try:
        hwnd = wait_for(lambda: find_window(proc.pid))
        wait_for(client.is_alive)
        discovery = (root / ".stage_ipc.json").read_bytes()
        path = root / "inspect-pins.json"
        dpi = user.GetDpiForWindow(hwnd) / 96
        checks = []

        def snapshot():
            path.unlink(missing_ok=True)
            post(hwnd, 0x8000 + 26)
            wait_for(path.is_file, 6)
            return json.loads(path.read_bytes())

        def entry(x, y, text, cancel=False):
            previous, session.phase = session.phase, "text"
            click(hwnd, x, y)
            dlg = wait_for(lambda: find_dialog(proc.pid), 5)
            wait_for(lambda: user.IsWindowVisible(dlg))
            field = ct.c_void_p(wait_for(lambda: user.GetDlgItem(dlg, 100)))
            assert user.SendMessageW(field, 0x000c, 0, ct.c_wchar_p(text))
            post(dlg, 0x111, 2 if cancel else 1)
            wait_for(lambda: not find_dialog(proc.pid), 5)
            wait_for(lambda: user.IsWindowEnabled(hwnd) and session.pids() == [proc.pid], 5)
            session.phase = previous

        def trial(label, x):
            session.phase = label
            click(hwnd, x, 449)
            time.sleep(.12)
            wait_for(lambda: not list(root.glob(".canvas-*.tmp")) and session.pids() == [proc.pid], 35)
            assert user.IsWindowVisible(hwnd)
            assert (root / ".stage_ipc.json").read_bytes() == discovery
            data = snapshot()
            print(label, data["summary"][:65], flush=True)
            checks.append(label)
            return data

        session.phase = "prepare"
        target = load_builtin_dna("base_female")
        target["nodes"]["Head.JawAngle"] = [110.0, -0.63, 0.029]
        entry(159, 246, "RightJawAngle")
        entry(289, 249, "0.2")
        click(hwnd, 259, 215)
        views = []
        for turn in range(2):
            if turn:
                click(hwnd, 236, 109)
                client.stage_adjust({"yaw": 90})
            state = client.stage_get()
            scene = state["scene"]
            _, ref = compile_projection(*state["size"], scene, target, measure_visibility=True)
            screen = ref["projection"]["anchors"]["RightJawAngle"]["screen"]
            ox, oy, scale = snapshot()["origin"]
            click(hwnd, (ox+scale*screen[0])/dpi, (oy+scale*screen[1])/dpi)
            pin = snapshot()["views"][turn]["observed"]["RightJawAngle"]
            assert pin[-1] == .2 and abs(pin[0]-screen[0]) < 1
            views.append(dict(scene=scene, size=state["size"], observed={"RightJawAngle": pin}))
        initial = client.stage_get()
        data = trial("check", 60)
        expected = fit_check(ws, "base_female", views, "ui_check", write_output=False)
        equal(json.loads(json.dumps(expected)), data["last_result"])
        assert data["candidate"] is None
        assert client.stage_get() == initial
        click(hwnd, 152, 410)
        data = trial("solve", 177)
        adjust = json.loads(data["adjust"])
        assert len(adjust) == 3
        expected = fit_solve(ws, "base_female", views, adjust, "ui_solve", write_output=False)
        equal(json.loads(json.dumps(expected)), data["last_result"])
        assert data["candidate"]["nodes"]["Head.JawAngle"] == data["last_result"]["changes"]["Head.JawAngle"]["after"]
        assert data["signature"] == ["base_female", fingerprint(load_builtin_dna("base_female")),
                                     fingerprint(views), fingerprint(adjust)]
        assert data["preview"]
        assert client.stage_get() == initial
        session.phase = "custom"
        entry(289, 411, "draft", cancel=True)
        assert snapshot()["signature"] == data["signature"]
        entry(289, 411, '{"Head.JawAngle[0]":')
        bad_json = trial("syntax", 177)
        assert "Trial failed" in bad_json["summary"] and not bad_json["candidate"]
        assert bad_json["adjust"] == '{"Head.JawAngle[0]":'
        entry(289, 411, "[" * 70 + "]" * 70)
        assert "Nesting too deep" in trial("depth", 177)["summary"]
        entry(289, 411, " ")
        no_change = trial("empty", 177)
        assert not no_change["candidate"] and no_change["last_result"]["adjust"] == {}
        custom = {"Head.JawAngle[2]": 0.01, "Head.JawAngle[0]": 6.}
        text = json.dumps(custom, ensure_ascii=False, indent=2) + "\n"
        entry(289, 411, text.replace("\n", "\r\n"))
        partial = trial("subset", 177)
        assert partial["adjust"] == text
        partial_fit = fit_solve(ws, "base_female", views, custom, "ui_solve", write_output=False)
        equal(json.loads(json.dumps(partial_fit)), partial["last_result"])
        entry(289, 411, json.dumps(adjust, ensure_ascii=False))
        data = trial("restore", 177)
        equal(json.loads(json.dumps(expected)), data["last_result"])
        checks.append("cancel and restore custom draft")
        session.phase = "measurements"
        file = root / "measurements.json"
        click(hwnd, 264, 484)
        wait_for(file.is_file)
        exported = json.loads(file.read_bytes())
        equal({"views": views, "adjust": adjust}, exported)
        clean = file.read_bytes()
        exported["views"][-1]["size"] = [0, -1]
        file.write_text(json.dumps(exported), encoding="utf-8")
        click(hwnd, 55, 484)
        assert snapshot()["signature"] == data["signature"]
        file.write_bytes(clean)
        checks.append("measurement round trip and invalid late view")
        click(hwnd, 132, 517)
        assert not snapshot()["preview"]
        click(hwnd, 132, 517)
        client.stage_adjust({"pitch": 1.25})
        assert snapshot()["preview"]
        session.phase = "stale"
        entry(245, 517, "Stale copy")
        assert not snapshot()["signature"] and not (ws.dna_dir / "Stale copy.json").exists()
        checks.append("stale fit rejected")
        click(hwnd, 55, 484)
        loaded = snapshot()
        assert len(loaded["views"]) == 2 and loaded["index"] == 0 and not loaded["last_result"]
        assert json.loads(loaded["adjust"]) == adjust
        equal(views[0]["scene"], client.stage_get()["scene"])
        click(hwnd, 251, 311)
        cleared = snapshot()
        assert not any(cleared[k] for k in ("candidate", "signature", "last_result"))
        checks.append("preview invalidation")
        bad = trial("invalid", 57)
        assert "failed" in bad["summary"] and not bad["last_result"]
        assert not ws.dna_dir.exists() or not list(ws.dna_dir.glob("*.json"))
        click(hwnd, 55, 484)
        data = trial("repeat", 177)
        equal(json.loads(json.dumps(expected)), data["last_result"])
        assert data["candidate"]
        session.phase = "copy"
        ws.dna_dir.mkdir(exist_ok=True)
        other = ws.dna_dir / "Keep original.json"
        other.write_bytes(b"keep")
        entry(246, 517, "Keep original")
        assert other.read_bytes() == b"keep" and snapshot()["candidate"] == data["candidate"]
        name = "Calibrated copy"
        entry(246, 517, name)
        done = snapshot()
        assert not done["candidate"] and not done["signature"] and name in done["summary"], done["summary"]
        assert client.stage_get()["dna"] == name and session.pids() == [proc.pid]
        from loomcast.services.dna_service import resolve_dna
        candidate, source = resolve_dna(ws, name)
        assert source == "workspace" and candidate["nodes"] == data["candidate"]["nodes"]
        assert candidate["description"] == "Created from base_female in Calibration" and candidate["calibration"] == "uncalibrated"
        assert (ws.root / ".locks" / ("dna_" + fingerprint(name)[:16] + ".lock")).exists()
        assert not list(ws.dna_dir.glob("*.tmp"))
        reset = client.stage_get()
        client.stage_adjust({"yaw": 4}, source="ui")
        post(hwnd, 0x100, ord("R"))
        wait_for(lambda: client.stage_get()["revision"] == reset["revision"] + 2)
        equal(reset["scene"], client.stage_get()["scene"])
        checks.extend(["re-solve", "name collision", "verified new copy", "reset new anchor"])
        post(hwnd, 0x10)
        assert proc.wait(timeout=15) == 0
        assert session.samples["text"]["processes"] == 2
        for phase in ("check", "solve", "syntax", "depth", "empty", "subset", "restore", "measurements", "stale", "repeat", "copy"):
            assert session.samples[phase]["processes"] == 1, session.samples
        return dict(checks=checks, phases=session.samples)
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
    with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-trial-") as tmp:
        data = exercise(args.exe.resolve(strict=True), Path(tmp).resolve())
        args.out.write_text(json.dumps(data, indent=2), encoding="utf-8")
        print(data["checks"], {k: round(v["rss"], 3) for k, v in data["phases"].items()})


if __name__ == "__main__":
    main()
