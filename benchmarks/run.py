"""Time real LoomCast operations against a checkout or installed wheel.

Run this same script in a fresh process for each source tree. No fixture or
timer imports LoomCast before --source is set. Outputs are never reused.
"""
import argparse
import hashlib
import json
import platform
import runpy
import statistics
import sys
import tempfile
from pathlib import Path
from time import perf_counter_ns


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "docs" / "examples" / "synthetic_character_calibration"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="directory containing loomcast/")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--suite", choices=("all", "quick", "workflow"), default="all")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    if args.source:
        sys.path.insert(0, str(args.source.resolve()))
    import loomcast
    import numpy
    import PIL
    from loomcast.core import compile_projection, load_builtin_dna, make_scene
    from loomcast.core.projection import WorldGuideCache
    from loomcast.core.scene import camera_settings
    from loomcast.render import export_layered_svg, export_png, export_psd, export_split_svgs, render_png
    from loomcast.services import fit_core, prepare_views, project_guides
    from loomcast.workspace import Workspace

    if args.source and not Path(loomcast.__file__).resolve().is_relative_to(args.source.resolve()):
        raise RuntimeError("wrong checkout loaded")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    print("Measuring", loomcast.__file__, flush=True)
    results = {}
    report = {
        "version": loomcast.__version__, "os": platform.platform(), "cpu": platform.processor(),
        "python": platform.python_version(), "numpy": numpy.__version__, "pillow": PIL.__version__,
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "results": results,
    }

    def measure(name, fn, *, count=None, warmup=True):
        if warmup:
            fn(-1)
        samples = []
        for index in range(count or args.repeats):
            start = perf_counter_ns()
            result = fn(index)
            samples.append((perf_counter_ns() - start) / 1e6)
            del result
        median = statistics.median(samples)
        results[name] = {"median_ms": median, "samples_ms": samples}
        print(f"{name:28s} {median:10.3f} ms (n={len(samples)})", flush=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    with tempfile.TemporaryDirectory(prefix="lc-bench-", dir=args.out.parent) as tmp:
        out = Path(tmp)
        ws = Workspace(out / "ws")
        if args.suite != "workflow":
            w, h = 1200, 1500
            dna = load_builtin_dna("base_female")
            head = make_scene("portrait", "two_point", w, h)
            head.update(detail_marks=["Eyelids", "Lips", "NoseAndEar"], gaze={})
            body = make_scene("full_body", "two_point", w, h)

            def orbit(scene, i):
                return {**scene, "camera": {**scene["camera"], "yaw": 18.2 + i * .71, "pitch": -5.1 + i * .13}}

            # 0.3 cannot combine lid details with dynamic gaze in its UI cache.
            live = {**head, "detail_marks": []}
            cache = WorldGuideCache.build(w, h, live, dna)
            frames = max(31, args.repeats)
            cameras = [camera_settings(orbit(live, i), {"width": w, "height": h}) for i in range(frames + 1)]
            measure("orbit", lambda i: cache.project(cameras[i], w, h), count=frames)
            measure("settle", lambda i: cache.project(cameras[i], w, h, occlusion_mode="dim_occluded"))
            measure("portrait", lambda i: compile_projection(w, h, orbit(head, i), dna, measure_visibility=True))
            measure("body", lambda i: compile_projection(w, h, orbit(body, i), dna, measure_visibility=True))
            measure("occlusion", lambda i: compile_projection(w, h, orbit(head, i), dna, occlusion_mode="dim_occluded"))
            # Each export receives a different real IR. Its compilation is excluded here.
            inputs = [compile_projection(w, h, orbit(head, i), dna)[0] for i in range(args.repeats + 1)]
            measure("svg", lambda i: export_layered_svg(inputs[i], out / f"{i}.svg"))
            measure("split_svg", lambda i: export_split_svgs(inputs[i], out / f"layers{i}"))
            measure("psd", lambda i: export_psd(inputs[i], out / f"{i}.psd"))
            measure("render_rgba", lambda i: render_png(inputs[i]))
            measure("png", lambda i: export_png(inputs[i], out / f"{i}.png"))
            measure("all_formats", lambda i: project_guides(
                ws, "base_female", orbit(head, i), [w, h], f"export{i}",
                formats=["ir", "svg_layered", "svg_split", "psd", "png"],
            ))
            case = json.loads((EXAMPLE / "step1_jaw_and_nose.json").read_text(encoding="utf-8"))
            views = prepare_views(ws, case["views"])
            measure("fit_jaw_nose", lambda _: fit_core(dna, views, case["adjust"]), warmup=False)
        if args.suite != "quick":
            # Time the entire documented example, including input loading, 3 fits,
            # overlays, on-disk patches, 226-field audit, atlas and all artifacts.
            workflow = runpy.run_path(str(EXAMPLE / "run_example.py"))["run_workflow"]
            measure("starmist", lambda i: workflow(out / f"run{i}"), warmup=False)


if __name__ == "__main__":
    main()
