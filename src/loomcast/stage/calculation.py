"""Read-only calibration trials shared by Qt and the portable headless worker."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from typing import Any

from ..core.validation import fingerprint
from ..services.dna_service import resolve_dna
from ..services.fitting_service import fit_check, fit_gaze, fit_solve
from ..workspace import Workspace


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


def format_summary(res: dict) -> str:
    lines = [f"来源 DNA: {res['source']} · 参与实测点: {res['active_points']}"]
    for grp, label in (("observed", "实测"), ("used", "参与"), ("check", "留出")):
        st = res["errors_px"][grp]
        if st["total"]:
            mx = st["max_after_px"]
            err_txt = f"{mx['error']:.3f} px ({mx['point']})" if mx else "无可比点"
            lines.append(f"{label} {st['comparable']}/{st['total']} · 最大偏差: {err_txt}")
    if res["changes"]:
        lines.append("建议修改:")
        for k, v in res["changes"].items():
            lines.append(f"  {k}: {v['before']} → {v['after']}")
    else:
        lines.append("建议修改: 无")
    for g in res.get("gaze_calibration", []):
        if g.get("fitted"):
            ang = g["head_angles_deg"]
            lines.append(f"视图{g['view']}视线: yaw={ang['yaw']:+.2f}° pitch={ang['pitch']:+.2f}°")
    report = res.get("report")
    if isinstance(report, dict):
        for i, row in enumerate(report.get("views", []), 1):
            crown = row.get("crown")
            if isinstance(crown, dict):
                role = crown.get("role", "只复查")
                dist_px = crown.get("distance_to_segment_px")
                if dist_px is None:
                    lines.append(f"视图{i}发厚区间({role}): 超出相机深度")
                else:
                    lines.append(f"视图{i}发厚区间({role}): 距推定线段 {dist_px:.2f} px")
    if res.get("warnings"):
        lines.append("警告:")
        for w in res["warnings"][:5]:
            lines.append("  • " + w)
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
            adjust = json.loads(text.strip() or "{}")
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
        raise ValueError("未知的校准操作")
    return dict(last_result=result, signature=signature, candidate=candidate, summary=format_summary(result))
