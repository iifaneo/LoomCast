"""Exercise real preset controls, persisted records, thumbnails and revision handling."""
import argparse
import ctypes as ct
from io import BytesIO
import json
from pathlib import Path
import subprocess
import tempfile
import time

from PIL import Image
from controls import equal
from loomcast.errors import CONFLICT_OR_EXISTS, LoomCastError
from loomcast.services.presets_service import PRESET_SCOPES, preset_get, preset_list, preset_save
from loomcast.stage.ipc import StageIPCClient
from loomcast.stage.state import StageManager
from loomcast.workspace import Workspace
from portable_ipc import find_window, post, wait_for
from windows import measure
from windows_session import Session, gallery_count


def find_dialog(pid):
    user = ct.windll.user32
    user.FindWindowExW.restype = ct.c_void_p
    ref = ct.c_void_p()
    while True:
        handle = user.FindWindowExW(None, ref, "#32770", None)
        if not handle:
            return
        ref = ct.c_void_p(handle)
        owner = ct.c_ulong()
        user.GetWindowThreadProcessId(ref, ct.byref(owner))
        if owner.value == pid:
            return ref
        # The text host is a separate, transient process owned by the canvas.
        user.GetWindow.restype = ct.c_void_p
        parent = user.GetWindow(ref, 4)
        if parent:
            user.GetWindowThreadProcessId(ct.c_void_p(parent), ct.byref(owner))
            if owner.value == pid:
                return ref


def compare_thumb(path, reference):
    with Image.open(path) as a, Image.open(BytesIO(reference)) as b:
        assert a.size == b.size
        x = a.convert("RGBA").tobytes()
        y = b.convert("RGBA").tobytes()
        mismatches = sum(i != j for i, j in zip(x, y, strict=True))
        assert mismatches == 0, (path.name, mismatches)


def run(exe, root, count, test_save=False):
    ws = Workspace(root)
    user = ct.windll.user32
    expected = StageManager()
    expected.set_state(ws, background_mode="gray", source="ui", update_anchor=False)
    settings = dict(geometry=[-20000, -20000, 620, 760], hud_visible=True,
                    always_on_top=False, background_mode="gray")
    (root / ".ui_settings.json").write_text(json.dumps(settings), encoding="utf-8")
    client = StageIPCClient(ws, timeout=8)
    proc = subprocess.Popen([str(exe), "--workspace", str(root), "--offscreen-stage"])
    session = Session()
    session.start(proc)
    try:
        hwnd = wait_for(lambda: find_window(proc.pid))
        wait_for(client.is_alive)
        dpi = user.GetDpiForWindow(hwnd) / 96
        checks = []

        def point(x, y):
            return (round(y*dpi) << 16) + round(x*dpi)

        def click(x, y):
            location = point(x, y)
            post(hwnd, 0x201, 1, location)
            post(hwnd, 0x202, 0, location)

        def edit(x, y, text, cancel=False):
            previous, session.phase = session.phase, "text"
            click(x, y)
            dlg = wait_for(lambda: find_dialog(proc.pid), 4)
            user.GetDlgItem.restype = ct.c_void_p
            field = ct.c_void_p(wait_for(lambda: user.GetDlgItem(dlg, 100), 3))
            wait_for(lambda: user.IsWindowVisible(dlg), 3)
            assert user.SendMessageW(field, 0x000c, 0, ct.c_wchar_p(text))
            buf = ct.create_unicode_buffer(4096)
            user.SendMessageW(field, 0x000d, len(buf), buf)
            assert buf.value == text, repr(buf.value)
            post(dlg, 0x111, 2 if cancel else 1)
            wait_for(lambda: not find_dialog(proc.pid), 4)
            wait_for(lambda: user.IsWindowEnabled(hwnd) and session.pids() == [proc.pid], 4)
            session.phase = previous

        def same():
            wait_for(lambda: client.stage_get()["revision"] == expected.snapshot()["revision"], 4)
            equal(expected.snapshot(), client.stage_get())
            assert session.pids() == [proc.pid]

        def adjust(delta):
            equal(expected.adjust(ws, delta), client.stage_adjust(delta))

        def read(name):
            wait_for(lambda: (ws.presets_dir / f"{name}.json").is_file(), 4)
            return preset_get(ws, name)

        same()
        session.phase = "new"
        click(561, 109)
        desc = "Daylight · Camera angle, notes in English " + "a" * 192
        edit(343, 175, "Invalid", cancel=True)
        edit(343, 175, "  Draft  ")
        edit(343, 206, desc)
        click(542, 206)
        record = read("Draft")
        assert record["scope"] == "full" and record["description"] == desc
        equal(expected.extract_preset_data("full"), record["data"])
        compare_thumb(ws.presets_dir / "Draft.png", expected.render_thumbnail_bytes(ws))
        checks.append("full with Unicode note")
        session.phase = "management"
        wait_for(lambda: gallery_count(hwnd) == 1)
        click(441, 339)  # pin
        same()  # Drain the posted clicks before opening a non-delete-sharing handle.
        wait_for(lambda: read("Draft")["pinned"], 4)
        wait_for(lambda: gallery_count(hwnd) == 1)
        edit(556, 339, "Test 01")
        assert read("Test 01")["pinned"]
        assert not (ws.presets_dir / "Draft.json").is_file()
        assert not (ws.presets_dir / "Draft.png").is_file()
        adjust({"yaw": -24.6, "jaw_angle": 8, "left_eye_open": .25,
                "right_eye_open": .8, "head_rot": [2., 6., 8.]})
        data = expected.extract_preset_data("full")
        wait_for(lambda: gallery_count(hwnd) == 1)
        click(500, 339)
        same()
        wait_for(lambda: read("Test 01")["data"] == data, 4)
        rec = read("Test 01")
        assert rec["created_at"] == record["created_at"] and rec["pinned"] and rec["description"] == desc
        compare_thumb(ws.presets_dir / "Test 01.png", expected.render_thumbnail_bytes(ws))
        checks.extend(["favorite", "rename", "overwrite", "thumbnail"])
        adjust({"pitch": 18, "roll": -5, "right_eye_open": .6, "jaw_angle": -5})
        wait_for(lambda: gallery_count(hwnd) == 1)
        click(389, 339)
        expected.apply_preset(ws, rec)
        same()
        # A stale request must not change either the active state or the reset point.
        try:
            client.preset_apply("Test 01", expected_revision=1)
        except LoomCastError as exc:
            assert exc.code == CONFLICT_OR_EXISTS
        else:
            raise AssertionError("stale revision accepted")
        post(hwnd, 0x100, ord("2"))
        wait_for(lambda: client.stage_get()["revision"] > expected.snapshot()["revision"])
        post(hwnd, 0x100, ord("R"))
        expected.set_state(ws, source="ui", update_anchor=False)
        expected.reset_to_anchor(ws)
        same()
        checks.extend(["apply", "stale revision", "reset anchor"])
        session.phase = "scopes"
        for scope in PRESET_SCOPES[:2]:
            click(550, 174)
            name = "Lens " + scope
            edit(344, 172, name)
            click(550, 207)
            saved = read(name)
            assert saved["scope"] == scope
            equal(expected.extract_preset_data(scope), saved["data"])
            adjust({"pitch": -1, "jaw_angle": 4, "gaze_mode": "camera"})
            rev = expected.snapshot()["revision"]
            equal(expected.apply_preset(ws, saved), client.preset_apply(name, expected_revision=rev))
            same()
            checks.append(scope)

        fixture = StageManager()
        fixture.adjust(ws, {"model": "full_body", "dna": "base_male", "lens": "orthographic", "roll": 5,
                            "detail_marks": ["GarmentEdges"], "head_rot": [1., 2., -3.]})
        fixture.set_state(ws, layer_visibility={"Structure": False}, stroke_scale=1.75, occlusion_mode="dim_occluded")
        thumb = fixture.render_thumbnail_bytes(ws)
        for scope in PRESET_SCOPES:
            name = "Legacy " + scope
            saved_data = fixture.extract_preset_data(scope)
            if scope == "full":
                saved_data["layer_visibility"]["Markers"] = True
                saved_data["layer_opacity"]["Markers"] = 0.85
                saved_data["pen_visibility"].update(Markers=True, EyeCorners=False, DetailMarkers=True)
            preset_save(ws, name, scope, saved_data, thumbnail_bytes=thumb)
            old = read(name)
            equal(expected.apply_preset(ws, old), client.preset_apply(name))
            assert read(name) == old
            same()
            checks.append("read " + scope)
        if test_save:
            for scope in PRESET_SCOPES:
                name = "Protocol test rôle " + scope
                summary = client.preset_save(name=name, scope=scope, description=desc, pinned=True)
                assert summary == next(s for s in preset_list(ws) if s["name"] == name)
                saved = read(name)
                equal(expected.extract_preset_data(scope), saved["data"])
                compare_thumb(ws.presets_dir / (name+".png"), expected.render_thumbnail_bytes(ws))
                checks.append("IPC save " + scope)
                same()

        session.phase = "many"
        data = fixture.extract_preset_data("camera_only")
        for i in range(count):
            preset_save(ws, f"Batch {i:04d}", "camera_only", data, thumbnail_bytes=thumb)
        (ws.presets_dir / "Damaged.json").write_bytes(b"{")
        (ws.presets_dir / "Batch 0000.png").write_bytes(b"truncated")
        began = time.perf_counter()
        click(563, 243)
        # A refresh over hundreds of recent files must not block the window.
        adjust({"yaw": .2})
        first_edit_ms = round((time.perf_counter()-began)*1000, 3)
        total = count + (10 if test_save else 7)
        wait_for(lambda: gallery_count(hwnd) == total, 60)
        loaded_ms = round((time.perf_counter()-began)*1000, 3)
        checks.append("edit while reading presets")
        assert gallery_count(hwnd, True) == total
        for scope_index in range(4):
            post(hwnd, 0x201, 1, point(604, 154))
            post(hwnd, 0x200, 1, point(604, 704))
            post(hwnd, 0x202, 0, point(604, 704))
            # Filters scroll with the card list. Return to the header before
            # clicking it so that a test never presses an unrelated card.
            post(hwnd, 0x201, 1, point(604, 704))
            post(hwnd, 0x200, 1, point(604, 110))
            post(hwnd, 0x202, 0, point(604, 110))
            click(506, 243)  # pinned only
            pinned = int(test_save) + int(scope_index == 3)
            if not scope_index:
                pinned = 1 + 3 * int(test_save)
            wait_for(lambda: gallery_count(hwnd, True) == pinned, 8)
            click(506, 243)
            click(339, 243)  # next scope
            matches = (count if scope_index == 0 else 0) + 2 + int(test_save)
            wait_for(lambda: gallery_count(hwnd, True) == (total if scope_index == 3 else matches), 8)
        same()
        checks.extend(["damaged metadata and thumbnail", "scroll", "favorite and scope filters"])
        assert preset_list(ws)[-1]["corrupted"]
        assert not list(ws.presets_dir.glob("*.tmp"))
        assert not list(root.glob(".canvas-*.tmp"))
        session.phase = "after"
        click(563, 243)
        post(hwnd, 0x100, 9)
        wait_for(lambda: gallery_count(hwnd) == -1)
        checks.append("cancel scan on close")
        time.sleep(.2)
        after = measure(proc.pid)
        assert session.samples["text"]["processes"] == 2
        assert all(s["processes"] == 1 for k, s in session.samples.items() if k != "text")
        post(hwnd, 0x10)
        assert proc.wait(timeout=8) == 0
        return dict(dpi=dpi, checks=checks, count=count, phases=session.samples, after=after,
                    first_edit_ms=first_edit_ms, loaded_ms=loaded_ms)
    finally:
        session.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("exe", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--count", type=int, default=200)
    cli.add_argument("--ipc-save", action="store_true")
    args = cli.parse_args()
    ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-presets-") as tmp:
        result = run(args.exe.resolve(strict=True), Path(tmp).resolve(), args.count, args.ipc_save)
        args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(len(result["checks"]), "checks,", result["count"], "cards,", result["after"])


if __name__ == "__main__":
    main()
