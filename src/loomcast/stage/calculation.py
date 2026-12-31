"""Read-only calibration trials shared by Qt and the portable headless worker."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from typing import Any

from ..core import identifiers
from ..core.projection import _make_projector
from ..core.validation import fingerprint
from ..services.dna_service import resolve_dna
from ..services.fitting_service import fit_check, fit_gaze, fit_solve, reason
from ..workspace import Workspace
from ..localization import format_text, label, message


def _effective_workspace(workspace: Workspace, views) -> Workspace:
    extra_dirs: list[Path] = []
    for v in views:
        img = v.get("image_path")
        if img:
            parent = Path(img).resolve().parent
            if parent not in extra_dirs:
                extra_dirs.append(parent)
    if not extra_dirs:
        return workspace
    return Workspace(workspace.root, allow_ref_dirs=(*workspace.allow_ref_dirs, *extra_dirs))


def view_payload(views) -> list[dict]:
    payload = []
    for v in views:
        entry: dict[str, Any] = {
            "size": list(v["size"]),
            "scene": deepcopy(v["scene"]),
        }
        if v.get("image_path"):
            entry["image"] = str(v["image_path"])
        if v["observed"]:
            entry["observed"] = deepcopy(v["observed"])
        if v["register"]:
            entry["register"] = deepcopy(v["register"])
        if v["check"]:
            entry["check"] = deepcopy(v["check"])
        if v.get("fit_gaze"):
            entry["fit_gaze"] = deepcopy(v["fit_gaze"])
        if v.get("crown") is not None:
            entry["crown"] = deepcopy(v["crown"])
        payload.append(entry)
    return payload


def landmark_hint(dna, scene, size, name):
    """Classify the actual projected anchor using the fitter's visibility rules."""
    if name == "MouthCorner":
        return None, "Choose LeftMouthCorner or RightMouthCorner"
    if scene["model"] != "portrait":
        return None, "Switch to the portrait model"
    projector, _, _ = _make_projector(*size, scene, dna)
    projection = projector.fitting_pins([name])
    pin = projection["anchors"].get(name)
    if pin is None:
        return None, "Unknown landmark. Check the anchor name"
    excluded = reason(name, pin, projection, None, {"scene": scene})
    if not pin["in_frame"]:
        return None, "Outside frame"
    if pin["blocked_by"]:
        return pin["screen"], "Occluded at this angle"
    if excluded:
        return pin["screen"], f"Reference only · {excluded}"
    return pin["screen"], "Use the front view for left and right. Check mirrored images" if name.endswith("MouthCorner") else "Ready to check"


def format_summary(res: dict, language: str = "en") -> str:
    def local(source):
        return label(source, language)

    source = res["source"]
    if source in ("base_female", "base_male"):
        source = local(source)
    lines = [format_text(language, "Source DNA · {0} · Active points · {1}", source, res["active_points"])]
    for grp, title in (("observed", "Measured"), ("used", "Used"), ("check", "Holdout")):
        st = res["errors_px"][grp]
        if st["total"]:
            mx = st["max_after_px"]
            err_txt = f"{mx['error']:.3f} px ({local(mx['point'])})" if mx else local("No comparable points")
            lines.append(format_text(language, "{0} {1}/{2} · Max error {3}",
                                     local(title), st["comparable"], st["total"], err_txt))
    alignment = res["errors_px"]["register"]
    if alignment["total"]:
        worst = alignment["max_after_px"]
        detail = (format_text(language, "View {0} · {1} off by {2} px", worst["view"],
                              local(worst["point"]), f"{worst['error']:.2f}")
                  if worst else local("No comparable points"))
        lines.append(format_text(language, "Registration {0}/{1} · {2}",
                                 alignment["comparable"], alignment["total"], detail))
    if res["changes"]:
        lines.append(local("Suggested changes"))
        for k, v in res["changes"].items():
            lines.append(f"  {k}: {v['before']} → {v['after']}")
    else:
        lines.append(local("No changes suggested"))
    for g in res.get("gaze_calibration", []):
        if g.get("fitted"):
            ang = g["head_angles_deg"]
            lines.append(message(f"View {g['view']} gaze · yaw {ang['yaw']:+.2f}° · pitch {ang['pitch']:+.2f}°", language))
    report = res.get("report")
    if isinstance(report, dict):
        for i, row in enumerate(report.get("views", []), 1):
            crown = row.get("crown")
            if isinstance(crown, dict):
                role = local(crown.get("role", "Review only"))
                dist_px = crown.get("distance_to_segment_px")
                if dist_px is None:
                    lines.append(message(f"View {i} hair interval ({role}) · outside camera depth range", language))
                else:
                    lines.append(message(f"View {i} hair interval ({role}) · {dist_px:.2f} px from estimated segment", language))
    if res.get("warnings"):
        lines.append(local("Warnings"))
        for w in res["warnings"][:5]:
            lines.append("  • " + message(w, language))
    return "\n".join(lines)


def calculate(workspace, manager, views, index, tool, *, text="{}", adjust=None,
              distance=None, vergence=None, save_report=False):
    """Run the exact same fitter and produce a JSON-compatible preview.

    Keep candidate DNA separate from the active scene. The explicit commit in
    the editor still checks the source, views and expected field values.
    """
    name = manager.snapshot(workspace)["dna"]
    payload = view_payload(views)
    ws = _effective_workspace(workspace, views)
    options = dict(render_overlay=save_report, write_output=save_report)
    signature = candidate = None
    if tool == "check":
        result = fit_check(ws, name, payload, "ui_check", **options)
    elif tool == "solve":
        if adjust is None:
            adjust = identifiers.keyed(json.loads(text.strip() or "{}"))
        result = fit_solve(ws, name, payload, adjust, "ui_solve", **options)
        dna, _ = resolve_dna(workspace, name)
        signature = (name, fingerprint(dna), fingerprint(payload), fingerprint(adjust))
        if result["changes"]:
            candidate = deepcopy(dna)
            for key, item in result["changes"].items():
                candidate["nodes"][key] = deepcopy(item["after"])
    elif tool == "gaze":
        result = fit_gaze(ws, name, payload, "ui_gaze", distance=distance, vergence=vergence, **options)
        for entry in result.get("gaze_after", []):
            i = entry["view"] - 1
            if 0 <= i < len(views):
                views[i]["scene"]["gaze"] = deepcopy(entry["gaze"])
        manager.set_state(workspace, scene=deepcopy(views[index]["scene"]), source="ui", update_anchor=False)
    else:
        raise ValueError("Unknown calibration action")
    return dict(last_result=result, signature=signature, candidate=candidate, summary=format_summary(result))
