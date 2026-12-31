"""Per-field perturbation regression audit for DNA templates (zero Krita/bridge dependencies)."""
from collections import Counter, defaultdict
from collections.abc import Callable
from copy import deepcopy
from math import dist

from ..core.details import available
from ..core.guide_styles import GuideStyles
from ..core.projection import _make_projector
from ..core.scene import make_scene
from ..errors import VALIDATION_ERROR, LoomCastError
from ..workspace import Workspace
from .dna_service import resolve_dna

AUDIT_WIDTH = 960
AUDIT_HEIGHT = 1200
ALL_MODELS = ("portrait", "hand", "half_body", "full_body")


def probe(key: str, value):
    """Apply a small valid perturbation to a single DNA field."""
    if isinstance(value, (float, int)):
        if key == "Head.SideCut":
            return value * 0.94
        return value + 0.036 if value < 0.9 else value - 0.036
    copy = deepcopy(value)
    if not copy:
        raise ValueError(f"{key} has no measurable component")
    if isinstance(copy[0], list):
        if len(copy[0]) == 5:
            for row in copy[1:-1]:
                row[3] *= 1.08
                row[4] *= 1.04
        else:
            for row in copy:
                row[2] += 0.014
    elif len(copy) == 2:
        copy[0] *= 1.06
    elif key.endswith((".SemiAxes", ".Proximal", ".Middle", ".Distal")):
        copy[0] *= 1.055
        copy[1] *= 1.035
    else:
        copy[2] += 0.025
    return copy


def _test_scene(model: str, lens: str) -> dict:
    scene = make_scene(model, "one_point" if lens == "Back face" else lens, AUDIT_WIDTH, AUDIT_HEIGHT)
    scene["detail_marks"] = available(model)
    if model != "hand":
        scene["gaze"] = {}
        scene["pose"]["Jaw"] = {"rotation": [12, 0, 0]}
        scene["expression"] = {"LeftEyeOpenness": 0}
    if model == "hand":
        scene["pose"]["ThumbMetacarpal"] = {"rotation": [-10, 21, 8]}
    if lens == "Back face":
        scene["camera"].update(lens="one_point", yaw=170, pitch=12)
    return scene


def _paths(ir: dict) -> dict[tuple[str, str], list]:
    result: dict[tuple[str, str], list] = defaultdict(list)
    for s in ir["strokes"]:
        result[(s["layer"], s["part"])].append(s["points"])
    return result


def _observations(projector):
    projector.measure_guide_anchors()
    return {key: (pin["screen"] if pin["in_frame"] else None, tuple(pin["blocked_by"]))
            for key, pin in projector.report["anchors"].items()}


def _compare(before, projector, paths, details):
    a, old = before
    if not details and a != paths:
        # Once a visible guide changes, no later view can change the
        # summary classification. No visibility pass is needed for this field.
        return {"status": "Guides changed", "guides": True, "blocked": [], "shift_px": 0.}
    new = _observations(projector)
    shifts = [
        (dist(old[k][0], new[k][0]), k)
        for k in old.keys() & new.keys()
        if old[k][0] is not None and new[k][0] is not None
    ]
    delta, anchor = max(shifts, default=(0.0, None))
    changed = sorted(
        k for k in old.keys() & new.keys()
        if old[k][1] != new[k][1]
    )
    b = paths
    lines = sorted("/".join(k) for k in a.keys() | b.keys() if a.get(k) != b.get(k))
    status = (
        "Guides changed" if lines
        else "Projected points changed" if delta > 1e-6
        else "Occlusion changed" if changed
        else "No change observed"
    )
    return {
        "status": status,
        "guides": lines,
        "blocked": changed,
        "anchor": anchor if delta > 1e-6 else None,
        "shift_px": round(delta, 4),
    }


def dna_audit(
    workspace: Workspace,
    name: str,
    *,
    include_details: bool = False,
    models: list[str] | tuple[str, ...] | None = None,
    progress_callback: Callable[[int, int, str], None] | None = None,
) -> dict:
    """Perturb every DNA field one at a time and verify observable projection response."""
    values, _ = resolve_dna(workspace, name)
    selected_models = tuple(models) if models is not None else ALL_MODELS
    unknown = set(selected_models) - set(ALL_MODELS)
    if unknown or not selected_models:
        raise LoomCastError(VALIDATION_ERROR, f"models must be a nonempty subset of {ALL_MODELS}")

    active: dict[str, list[str]] = defaultdict(list)
    baselines: dict[tuple[str, str], tuple[dict, dict]] = {}
    styles = GuideStyles()
    scenes = {}

    def sample(model, lens, dna):
        if (model, lens) not in scenes:
            scenes[model, lens] = _test_scene(model, lens)
        p, _, _ = _make_projector(AUDIT_WIDTH, AUDIT_HEIGHT, scenes[model, lens], dna, guide_styles=styles)
        return p, _paths(p.guides())

    def baseline(model, lens):
        p, paths = sample(model, lens, values)
        baselines[model, lens] = (paths, _observations(p))
        return {k.removeprefix("Mirror.") for k in p.nodes.used}

    for model in selected_models:
        for key in baseline(model, "two_point"):
            active[key].append(model)

    rows: dict[str, dict] = {}
    total = len(values["nodes"])
    for idx, (key, value) in enumerate(values["nodes"].items(), 1):
        if progress_callback is not None:
            progress_callback(idx, total, key)
        field_models = active[key]
        if not field_models:
            rows[key] = {"status": "Unused", "models": []}
            continue
        adjusted = {**values, "nodes": {**values["nodes"], key: probe(key, value)}}
        best = None
        for model in field_models:
            for lens in ("two_point", "one_point", "low_angle", "Back face"):
                if (model, lens) not in baselines:
                    baseline(model, lens)
                before = baselines[(model, lens)]
                row = _compare(before, *sample(model, lens, adjusted), include_details)
                row.update(model=model, lens=lens, models=field_models)
                if best is None or (bool(row["guides"]), row["shift_px"], len(row["blocked"])) > (
                    bool(best["guides"]), best["shift_px"], len(best["blocked"])
                ):
                    best = row
                if best["guides"]:
                    break
            if best["guides"]:
                break
        rows[key] = best

    counts = dict(Counter(r["status"] for r in rows.values()))
    result = {
        "dna": values["character"],
        "fields": len(rows),
        "counts": counts,
        "by_model": {m: sum(m in keys for keys in active.values()) for m in selected_models},
        "no_guide_change": [k for k, r in rows.items() if not r.get("guides")],
        "unverified": [k for k, r in rows.items() if r["status"] in ("No change observed", "Unused")],
    }
    if include_details:
        result["details"] = rows
    return result
