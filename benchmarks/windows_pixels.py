"""Compare window BGRA data against a known single-threaded canvas.

The baseline and current binaries must run on the same monitor, with the
same DPI and font services. Compare all pixels, including transparent areas.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import tempfile

from portable import run


def cases():
    for w, h in ((300, 341), (545, 729), (620, 760), (1060, 850), (1365, 769), (1920, 1080)):
        for i, mode in enumerate(("transparent", "white", "gray", "checker")):
            for j, panel in enumerate(("canvas", "layers", "pose", "calibration", "export", "presets")):
                lens = ("two_point", "fisheye", "orthographic", "isometric")[(i+j) % 4]
                yield w, h, mode, panel, lens


def render(exe, case, folder):
    w, h, background, panel, lens = case
    settings = dict(geometry=[-20000, -20000, w, h], hud_visible=panel in ("layers", "pose", "presets"),
                    always_on_top=False, background_mode=background)
    with tempfile.TemporaryDirectory(dir=folder, prefix="lc-compare-") as tmp:
        path = Path(tmp).resolve()
        (path / ".ui_settings.json").write_text(json.dumps(settings), encoding="utf-8")
        run(exe, path, "--inspect-" + panel, "--lens", lens)
        info = json.loads((path / "canvas-inspect.json").read_bytes())
        actual = (path / "canvas.bgra").read_bytes()
        assert len(actual) == info["screen"][0]*info["screen"][1]*4
        assert info["state"]["background_mode"] == background
        assert info["state"]["scene"]["camera"]["lens"] == lens
        return sha256(actual).hexdigest(), len(actual)//4


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("current", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--stride", type=int, default=1)
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    report = dict(matched=0, pixels=0, failures=[])
    for i, case in enumerate(list(cases())[::args.stride]):
        reference = render(args.reference.resolve(strict=True), case, args.out.parent)
        actual = render(args.current.resolve(strict=True), case, args.out.parent)
        if reference == actual:
            report["matched"] += 1
            report["pixels"] += actual[1]
        else:
            print(case, "mismatch", flush=True)
            report["failures"].append(case)
        if not (i+1) % 12:
            print("through", i+1, "errors", len(report["failures"]), flush=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(report["matched"], "matched", report["pixels"], "pixels")
    return bool(report["failures"] or not report["matched"])


if __name__ == "__main__":
    raise SystemExit(main())
