"""Generate the synthetic StarMist (StarMist) inputs if missing and run the full end-to-end calibration workflow."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile

from loomcast.core import compile_projection, load_builtin_dna
from loomcast.services import (
    dna_audit,
    dna_compare,
    dna_copy,
    dna_patch,
    fit_check,
    fit_solve,
    generate_atlas,
    project_guides,
    scene_init,
)
from loomcast.workspace import Workspace

EXAMPLE_DIR = Path(__file__).resolve().parent


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def run_workflow(out_root: Path) -> dict:
    ws = Workspace(out_root)
    char = "StarMist example"

    # 1. Copy read-only built-in template into an isolated workspace copy
    dna_copy(ws, "base_female", char, description="Original public synthetic calibration example (StarMist)")

    # 2. Step 1: baseline check + jaw turn & nose tip solve + safe patch
    s1 = _read_json(EXAMPLE_DIR / "step1_jaw_and_nose.json")
    r_check = fit_check(ws, char, s1["views"], "01_baseline_check")
    r1 = fit_solve(ws, char, s1["views"], s1["adjust"], "02_jaw_and_nose")
    assert r1["errors_px"]["check"]["max_after_px"]["error"] < 0.5, r1["errors_px"]
    dna_patch(ws, char, r1["suggested_patches"])

    # 3. Step 2: eye globe radius & inset (known gaze views only!)
    s2 = _read_json(EXAMPLE_DIR / "step2_eyes.json")
    r2 = fit_solve(ws, char, s2["views"], s2["adjust"], "03_eye_globe")
    assert r2["errors_px"]["check"]["max_after_px"]["error"] < 0.5, r2["errors_px"]
    dna_patch(ws, char, r2["suggested_patches"])

    # 4. Step 3: unknown gaze + iris solid angle chained solve
    s3 = _read_json(EXAMPLE_DIR / "step3_gaze_iris.json")
    r3 = fit_solve(ws, char, s3["views"], s3["adjust"], "04_gaze_and_iris")
    assert r3["errors_px"]["check"]["max_after_px"]["error"] < 0.5, r3["errors_px"]
    dna_patch(
        ws,
        char,
        r3["suggested_patches"],
        calibration="calibrated",
        references=["synthetic://starmist/step1-3"],
    )

    # 5. Cross-view comparison & full-field audit
    scene = scene_init("portrait", "two_point", width=960, height=1200)["scene"]
    cmp_res = dna_compare(ws, "base_female", char, scene, [960, 1200])
    audit_res = dna_audit(ws, char)
    assert audit_res["unverified"] == [], f"Unverified fields: {audit_res['unverified']}"

    # 6. Offline HTML landmark atlas & multi-format guide exports
    atlas_res = generate_atlas(ws, dna_primary="base_female", dna_compare=char, out_name="starmist_atlas")
    export_res = project_guides(
        ws,
        char,
        scene,
        [960, 1200],
        "starmist_guides",
        formats=["ir", "svg_layered", "svg_split", "psd", "png"],
    )

    return {
        "character": char,
        "workspace": str(ws.root),
        "baseline_max_check_px": r_check["errors_px"]["check"]["max_after_px"],
        "step1_max_check_px": r1["errors_px"]["check"]["max_after_px"],
        "step2_max_check_px": r2["errors_px"]["check"]["max_after_px"],
        "step3_max_check_px": r3["errors_px"]["check"]["max_after_px"],
        "changed_nodes": cmp_res["node_changes"],
        "audit_unverified": audit_res["unverified"],
        "atlas_path": atlas_res["path"],
        "export_dir": export_res["out_dir"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run LoomCast synthetic calibration example (StarMist / StarMist)")
    parser.add_argument("--out", default=None, help="Output workspace directory (default: temporary directory)")
    args = parser.parse_args(argv)
    if args.out is not None:
        out_path = Path(args.out).resolve()
        if out_path.exists():
            if not out_path.is_dir():
                raise FileExistsError(f"The output path is a file. Use --out to choose a new directory to protect existing data. Path = {out_path}")
            if any(out_path.iterdir()):
                raise FileExistsError(f"The output directory is not empty. Use --out to choose a new directory to protect existing data. Path = {out_path}")
        summary = run_workflow(out_path)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            summary = run_workflow(Path(tmp))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
