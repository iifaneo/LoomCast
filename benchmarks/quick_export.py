"""Exercise the desktop export bar with real window messages, without touching the system clipboard."""
import argparse
import ctypes as ct
import json
from pathlib import Path
import subprocess
import tempfile
import time

from PIL import Image, ImageChops
from psd_tools import PSDImage

from loomcast.stage.ipc import StageIPCClient
from loomcast.stage.state import StageManager
from loomcast.workspace import Workspace
from portable_export import compare_image, compare_psd
from portable_ipc import find_window, post, wait_for
from windows import measure
from windows_session import Session


def dib(exe, root):
    """Compare the bytes given to PNG, legacy DIB and alpha-aware DIB clients."""
    subprocess.run([str(exe), "--workspace", str(root), "--inspect-export", "--no-ipc"],
                   check=True, timeout=20)
    with Image.open(root / "projections/clipboard_sample/guides.png") as image:
        image.load()
        assert image.mode == "RGBA"
        white = Image.new("RGBA", image.size, "white")
        flat = Image.alpha_composite(white, image).convert("RGB")
        for path, expected in (("rgba.dib", image), ("rgb.dib", flat)):
            with Image.open(root / path) as other:
                assert expected.size == other.size and expected.mode == other.mode
                assert all(hi == 0 for _, hi in ImageChops.difference(expected, other).getextrema())
    return list(image.size)


def run(exe, root, name, width, height, lens="two_point"):
    ws = Workspace(root)
    ws.root.mkdir(parents=True, exist_ok=True)
    settings = {"geometry": [-20000, -20000, width, height], "hud_visible": name == "panel",
                "always_on_top": False, "background_mode": "gray"}
    (ws.root / ".ui_settings.json").write_text(json.dumps(settings), encoding="utf-8")
    proc = subprocess.Popen([str(exe), "--workspace", str(root), "--offscreen-stage",
                             "--inspect-export", "--lens", lens])
    session = Session()
    session.start(proc)
    try:
        client = StageIPCClient(ws, timeout=10)
        hwnd = wait_for(lambda: find_window(proc.pid))
        wait_for(client.is_alive)
        start = client.stage_get()
        dpi = ct.windll.user32.GetDpiForWindow(hwnd) / 96
        base = start["size"]

        def click(item):
            if width < 580:
                x = width/2 + (item%3-1) * (min(width-16, 330)-7) / 3
                y = height - 93 + 31 * (item//3)
            else:
                widths = [78, 78, 56, 56, 44, 69, 45, 48, 25]
                x = (width-547)/2 + 8 + sum(widths[:item]) + item*4 + widths[item]/2
                y = height - 32
            at = (round(y*dpi) << 16) + round(x*dpi)
            post(hwnd, 0x201, 1, at)
            post(hwnd, 0x202, 0, at)

        session.phase = name
        scale = 1
        if name == "fallback_png":
            for i in range(4):
                click(i)
        if name == "compact":
            click(4)
            click(5)
            click(0)
            click(1)
            scale = 2
        before = time.perf_counter()
        click(7 if name != "copy" else 6)
        directory = wait_for(lambda: next(ws.projections_dir.glob("export_*"), None), 16)
        wait_for(lambda: len(session.pids()) == 1, 10)
        state = client.stage_get()
        elapsed = (time.perf_counter()-before)*1000
        assert state == start, "Export silently changed the scene"
        assert not list(ws.projections_dir.glob(".staging_*"))
        assert not list(ws.root.glob(".canvas-*.tmp"))
        files = sorted(file.name for file in directory.rglob("*") if file.is_file())
        with Image.open(directory / "guides.png") as im:
            im.load()
            assert im.size == tuple(x*scale for x in base)
            assert im.getpixel((0, 0))[3] == (255 if name == "compact" else 0)
        if name in ("fallback_png", "copy"):
            assert files == ["guides.png", "positions.json", "scene.json"]
        elif name == "compact":
            assert files == ["guides.png", "guides.psd", "positions.json", "scene.json"]
            psd = PSDImage.open(directory / "guides.psd")
            assert len(psd) == 4 and psd.size == im.size
        else:
            assert len(files) == 8 and len(list((directory / "layers").glob("*.svg"))) == 3
        if lens == "two_point":
            assert session.samples[name]["processes"] == 1
        session.phase = "after"
        time.sleep(.25)
        after = measure(proc.pid)
        post(hwnd, 0x10)
        assert proc.wait(timeout=10) == 0
        return dict(dpi=dpi, latency_ms=round(elapsed, 3), phases=session.samples, after=after, files=files)
    finally:
        session.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)


def drag(exe, root, fmt, original):
    ws = Workspace(root)
    ws.root.mkdir(parents=True, exist_ok=True)
    settings = {"geometry": [-20000, -20000, 620, 760], "always_on_top": False, "drag_format": fmt}
    (ws.root / ".ui_settings.json").write_text(json.dumps(settings), encoding="utf-8")
    proc = subprocess.Popen([str(exe), "--workspace", str(root), "--offscreen-stage"])
    session = Session()
    session.start(proc)
    try:
        hwnd = wait_for(lambda: find_window(proc.pid))
        dpi = ct.windll.user32.GetDpiForWindow(hwnd) / 96
        client = StageIPCClient(ws, timeout=15)
        wait_for(client.is_alive)
        state = client.stage_get()
        session.phase = "drag"
        start = time.perf_counter()
        point = (round(28*dpi) << 16) + round(270*dpi)
        post(hwnd, 0x201, 1, point)
        post(hwnd, 0x200, 1, point-round(3*dpi))
        assert client.stage_get() == state and not (root / ".drag_cache").exists()
        post(hwnd, 0x200, 1, point-round(15*dpi))
        post(hwnd, 0x202, 0, point-round(15*dpi))
        report = wait_for(lambda: (root/"drag-check.json") if (root/"drag-check.json").exists() else None)
        ms = 1000*(time.perf_counter()-start)
        count = 3 if fmt == "svg_split" else 1
        assert json.loads(report.read_bytes()) == {"ok": True, "count": count, "format": fmt}
        assert client.stage_get() == state and session.samples["drag"]["processes"] == 1
        out, = (root / ".drag_cache").iterdir()
        assert len([f for f in out.rglob("*") if f.is_file()]) == count
        files = {"svg_split": sorted((original / "layers").glob("*.svg")),
                 "svg_layered": [original/"guides.svg"], "png": [original/"guides.png"],
                 "psd": [original/"guides.psd"]}[fmt]
        assert len(files) == count
        for file in files:
            dest = out / file.relative_to(original)
            if fmt == "png":
                with Image.open(file) as a, Image.open(dest) as b:
                    compare_image(a, b)
            elif fmt == "psd":
                assert compare_psd(file, dest) == 3
            else:
                assert file.read_bytes() == dest.read_bytes()
        post(hwnd, 0x10)
        assert proc.wait(timeout=10) == 0
        return dict(count=count, latency_ms=round(ms, 3), phases=session.samples)
    finally:
        session.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("exe", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--compat", action="store_true")
    args = cli.parse_args()
    ct.windll.user32.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    exe = args.exe.resolve(strict=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent, prefix="lc-quick-") as tmp:
        root = Path(tmp)
        data = {"clipboard_size": dib(exe, root/"clipboard")}
        cases = [("all", 620, 760), ("panel", 620, 760), ("copy", 620, 760),
                 ("fallback_png", 420, 570), ("compact", 300, 340)]
        if args.compat:
            cases.append(("orthographic", 620, 760, "isometric"))
        for case in cases:
            name = case[0]
            test = data[name] = run(exe, root/name, *case)
            print(name, test["latency_ms"], test["phases"][name]["rss"], test["after"], flush=True)
            args.out.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        ws = Workspace(root / "reference")
        output = StageManager().export_current(ws)
        for fmt in ("svg_layered", "svg_split", "psd", "png"):
            data["drag_" + fmt] = drag(exe, root / ("Drag " + fmt), fmt, Path(output["out_dir"]))
            print(fmt, data["drag_" + fmt]["phases"]["drag"], flush=True)
        args.out.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
