"""Same-scene DNA comparison service reporting node diffs and sorted anchor shifts in px."""
from math import dist

from ..core import identifiers
from ..core.projection import compile_projection
from ..core.validation import number
from ..errors import VALIDATION_ERROR, LoomCastError
from ..workspace import Workspace
from .dna_service import resolve_dna


def dna_compare(
    workspace: Workspace,
    dna_a: str,
    dna_b: str,
    scene: dict,
    size: list[int] | tuple[int, int],
    *,
    parts: list[str] | None = None,
    lens: str | None = None,
) -> dict:
    if not isinstance(size, (list, tuple)) or len(size) != 2:
        raise LoomCastError(VALIDATION_ERROR, "Use size [width, height]")
    try:
        w = int(number(size[0], 1, 16384, "width", integer=True))
        h = int(number(size[1], 1, 16384, "height", integer=True))
    except ValueError as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc

    if parts:
        parts = [identifiers.identifier(p) for p in parts]
    first, _ = resolve_dna(workspace, dna_a)
    second, _ = resolve_dna(workspace, dna_b)
    if first == second:
        raise LoomCastError(
            VALIDATION_ERROR,
            "The two DNA archives are identical.",
            hint="Choose different characters to compare.",
        )

    try:
        _, a = compile_projection(w, h, scene, first, lens=lens, measure_visibility=True)
        _, b = compile_projection(w, h, scene, second, lens=lens, measure_visibility=True)
    except ValueError as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc

    if a["camera"] != b["camera"] or a["scene"] != b["scene"]:
        raise LoomCastError(VALIDATION_ERROR, "Keep the scene and camera fixed when comparing DNA archives")

    a_nodes, b_nodes = first["nodes"], second["nodes"]
    changed = sorted(k for k in a_nodes.keys() | b_nodes.keys() if a_nodes.get(k) != b_nodes.get(k))
    left, right = a["projection"], b["projection"]
    rows: list[dict] = []
    for name in sorted(left["anchors"].keys() & right["anchors"].keys()):
        if parts and not any(part in name for part in parts):
            continue
        p0, p1 = left["anchors"][name], right["anchors"][name]
        u, v = p0["screen"], p1["screen"]
        shifted = dist(u, v) if u and v else None

        def sample(anchor, projection):
            xy = anchor["screen"]
            row = {
                "px": [round(c, 2) for c in xy] if xy else None,
                "depth": round(anchor["depth"], 5),
                "in_frame": anchor["in_frame"],
                "blocked_by": anchor["blocked_by"],
            }
            if name in projection["measurements"]:
                row["offset_R"] = projection["measurements"][name]["offset"]
            return row

        start, end = sample(p0, left), sample(p1, right)
        if not parts and start == end:
            continue
        rows.append({
            "part": name,
            "before": start,
            "after": end,
            "shift_px": round(shifted, 2) if shifted is not None else None,
        })

    if parts and not rows:
        raise LoomCastError(
            VALIDATION_ERROR,
            "No matching parts.",
            hint="Call query_landmarks to list anchor names.",
            details={"parts": parts},
        )
    rows.sort(key=lambda r: r["shift_px"] if r["shift_px"] is not None else -1, reverse=True)
    return {
        "dna": [first["character"], second["character"]],
        "lens": lens or scene["camera"].get("lens", "Custom"),
        "model": scene["model"],
        "size": [w, h],
        "node_changes": changed,
        "landmarks": rows,
    }
