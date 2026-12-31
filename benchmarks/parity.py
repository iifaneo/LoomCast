"""Differential tests against a separate checkout, including uncommitted source."""
import argparse
from importlib.util import module_from_spec, spec_from_file_location
import json
from math import isclose
from numbers import Real
from pathlib import Path
import random
import sys

import numpy as np


def compare(x, y, path="root"):
    if isinstance(x, dict):
        if x.keys() != y.keys():
            raise AssertionError(f"{path}: {x.keys() ^ y.keys()}")
        for key in x:
            compare(x[key], y[key], f"{path}.{key}")
    elif isinstance(x, (tuple, list, np.ndarray)):
        if len(x) != len(y):
            raise AssertionError(f"{path}: length {len(x)} vs {len(y)}")
        for i, (a, b) in enumerate(zip(x, y)):
            compare(a, b, f"{path}[{i}]")
    elif isinstance(x, Real) and isinstance(y, Real):
        if not isclose(x, y, rel_tol=1.e-10, abs_tol=1.e-8):
            raise AssertionError(f"{path}: {x} vs {y}")
    elif x != y:
        raise AssertionError(f"{path}: {x!r} vs {y!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="original src/ directory")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--extra", type=int, default=24)
    parser.add_argument("--seed", type=int, default=735190)
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.source:
        sys.path.insert(0, str(args.source.resolve()))
    from loomcast import core
    from loomcast.core.details import available
    init = args.reference.resolve() / "loomcast" / "__init__.py"
    spec = spec_from_file_location("reference", init)
    module = module_from_spec(spec)
    sys.modules["reference"] = module
    spec.loader.exec_module(module)
    from reference import core as old

    seed = random.Random(args.seed)
    models = ("portrait", "hand", "half_body", "full_body")
    lenses = tuple(old.ANGLES)
    catalog = old.builtin_catalog()
    cases = [(m, lens, d) for d in catalog for m in models for lens in lenses]
    standard = len(cases)
    log = dict(standard=standard, extra=args.extra, seed=args.seed, checked=0, equal_ir=0, failures=[])
    for i in range(standard + args.extra):
        # Drawing parameters one case at a time makes all prefixes reproducible.
        model, lens, dna = cases[i] if i < standard else (
            seed.choice(models), seed.choice(lenses), seed.choice(catalog))
        w, h = (960, 1200) if i < standard else (seed.randint(360, 1400), seed.randint(400, 1600))
        scene = old.make_scene(model, lens, w, h)
        scene["detail_marks"] = available(model)
        if model != "hand":
            scene["pose"]["Jaw"] = {"rotation": [10, 0, 0]}
            scene.update(gaze={}, expression={"LeftEyeOpenness": .4, "RightEyeOpenness": 1.})
        options = {"measure_visibility": True}
        if i >= standard:
            scene["camera"].update(yaw=seed.uniform(-170,170), pitch=seed.uniform(-89,89),
                                   roll=seed.uniform(-60,60))
            scene["camera"]["extent"] *= seed.uniform(.48, 1.7)
            options.update(occlusion_mode=seed.choice(old.OCCLUSION_MODES))
        def run(api):
            used = set()
            try:
                ir, snap = api.compile_projection(w, h, scene, api.load_builtin_dna(dna), used_nodes=used, **options)
            except ValueError as exc:
                return None, str(exc), used
            return ir, snap, used

        left, right = run(old), run(core)
        try:
            assert left[2] == right[2], "used DNA fields differ"
            if left[0] != right[0]:
                compare(left[0], right[0], "ir")
            else:
                log["equal_ir"] += 1
            compare(left[1], right[1], "snapshot")
        except (AssertionError, TypeError, KeyError) as exc:
            failure = [i, model, lens, dna, str(exc), w, h, scene["camera"], options]
            log["failures"].append(failure)
            print(failure, flush=True)
        log["checked"] += 1
        if log["checked"] % 8 == 0:
            print("checked", log["checked"], "failures", len(log["failures"]), flush=True)
        args.out.write_text(json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8")
    if args.audit:
        from loomcast.services import dna_audit
        from loomcast.workspace import Workspace
        from reference.services import dna_audit as old_audit
        import tempfile
        with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
            ws = Workspace(tmp)
            for dna in catalog:
                baseline = old_audit(ws, dna, include_details=True)
                revised = dna_audit(ws, dna, include_details=True)
                compare(baseline, revised, "audit." + dna)
                log.setdefault("audited", {})[dna] = baseline["fields"]
                args.out.write_text(json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8")
    print("checked", log["checked"], "identical vector output", log["equal_ir"])
    return bool(log["failures"])


if __name__ == "__main__":
    raise SystemExit(main())
