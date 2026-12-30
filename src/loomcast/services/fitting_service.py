"""Multi-view head/neck DNA fitting, gaze calibration, and 7 anti-coupling guardrails.

Pure Python service layer with zero Krita or Qt dependencies. Never writes back to DNA files.
"""
from copy import deepcopy
from math import asin, atan2, cos, degrees, dist, hypot, radians, sin, sqrt
from pathlib import Path
import re
from typing import Any

from ..core.construction import Construction
from ..core.dna import ANGULAR_FIELDS, LEGACY_EYES, validate_dna
from ..core.eyes import SOLID_ANGLE
from ..core.lids import LID_ANGLES, LID_CONTROLS, LID_PINS, PEAKS, lid_controls, neutral_angles
from ..core.models import Builder
from ..core.projection import Projector, compile_projection
from ..core.scene import camera_settings
from ..core.guide_styles import GuideStyles
from ..core.solids import Jaw, occluded
from ..core.space import Camera, EPS, add, dot, mix, rotate, scalar, scale, sub, unit, vector
from ..core.validation import file_sha256, keys, read_json, write_json
from ..errors import (
    COUPLING_VIOLATION,
    ILL_CONDITIONED_FIT,
    VALIDATION_ERROR,
    LoomCastError,
)
from ..workspace import Workspace
from .dna_service import resolve_dna

SECTION = re.compile(r"([头颈])截面\[(0|[1-9][0-9]*)\]([左右前后])端")
LONGITUDE = {"左": -90, "右": 90, "前": 0, "后": 180}

GLOBE, INSET, IRIS = "眼.球半径比", "眼.球心后退比", SOLID_ANGLE
EYE_PASSES = ((GLOBE, INSET), (IRIS,))
EYE_FIELDS = (GLOBE, INSET, IRIS)


class _IllConditionedError(ValueError):
    """Internal marker for SVD rank deficiency or failed local finite-difference probes."""


def _resolve_input_path(workspace: Workspace, raw_path: str | Path, base_dir: Path | None) -> Path:
    p = Path(raw_path)
    if base_dir is not None and not p.is_absolute():
        p = base_dir / p
    return workspace.resolve_ref_file(str(p))


def _normalize_fit_gaze(fg_raw: Any, view_index: int) -> dict | None:
    if fg_raw is None or fg_raw is False:
        return None
    if fg_raw is True:
        return {"distance": None, "vergence": True}
    if isinstance(fg_raw, dict):
        keys(fg_raw, {"distance", "vergence"})
        d = fg_raw.get("distance")
        if d is not None:
            d = scalar(d)
            if d <= 0:
                raise ValueError(f"视图 {view_index} 的 fit_gaze.distance 须为正数")
        if "vergence" in fg_raw and type(fg_raw["vergence"]) is not bool:
            raise ValueError(f"视图 {view_index} 的 fit_gaze.vergence 须为布尔值")
        if d is not None and fg_raw.get("vergence") is True:
            raise ValueError("指定固定 distance 时不能同时开启 vergence")
        return {"distance": d, "vergence": fg_raw.get("vergence", d is None)}
    raise ValueError("fit_gaze 应为布尔值或含 distance / vergence 的对象")


def prepare_views(
    workspace: Workspace,
    raw_views: list[dict],
    *,
    base_dir: Path | None = None,
    default_scene: dict | None = None,
) -> list[dict]:
    """Validate and normalize raw view specs, enforcing workspace/allowlist sandbox on file paths."""
    if not isinstance(raw_views, list) or not raw_views:
        raise LoomCastError(VALIDATION_ERROR, "views 至少需要一个视图")
    prepared: list[dict] = []
    for i, row in enumerate(raw_views, 1):
        try:
            keys(row, {"scene", "size", "image", "observed", "check", "register", "crown", "fit_gaze"})
            scene_raw = row.get("scene", default_scene)
            if isinstance(scene_raw, str):
                scene_path = _resolve_input_path(workspace, scene_raw, base_dir)
                scene = read_json(scene_path)
            else:
                scene = deepcopy(scene_raw)
            if not isinstance(scene, dict) or scene.get("model") != "头像":
                raise ValueError(f"视图 {i} 需要头像 scene，不能拟合其他模型")

            if "size" not in row:
                raise ValueError(f"视图 {i} 须提供正整数 size [宽,高]")
            size = row["size"]
            if (
                not isinstance(size, (list, tuple))
                or len(size) != 2
                or any(type(d) is not int or d <= 0 for d in size)
            ):
                raise ValueError("size 必须是正整数 [宽,高]")
            config = {"width": size[0], "height": size[1]}

            image_path = None
            if "image" in row and row["image"] is not None:
                image_path = _resolve_input_path(workspace, row["image"], base_dir)

            targets: dict[str, tuple[tuple[float, float], float | None, str]] = {}
            for group in ("observed", "register", "check"):
                pins = row.get(group, {})
                if not isinstance(pins, dict) or (pins.keys() & targets.keys()):
                    raise ValueError("observed、register 和 check 应按用途分列，同一点勿重复")
                for name, xy in pins.items():
                    if group == "observed":
                        x, y, sigma = vector(xy)
                        if sigma <= 0:
                            raise ValueError(f"{name} 的读数误差须为正数")
                    else:
                        x, y = vector(xy, 2)
                        sigma = None
                    if not (0 <= x < config["width"] and 0 <= y < config["height"]):
                        raise ValueError(f"视图 {i} 参考点 {name} 在画面外，请检查尺寸和裁切")
                    targets[name] = ((x, y), sigma, group)

            crown = deepcopy(row.get("crown"))
            if not targets and crown is None:
                raise ValueError("需要 observed、register、check 或 crown 中至少一类量取依据")
            if crown is not None:
                keys(crown, {"outer", "inward", "range_px", "basis", "sigma_px"})
                x, y = vector(crown["outer"], 2)
                dx, dy = vector(crown["inward"], 2)
                lo, hi = vector(crown["range_px"], 2)
                if (
                    not 0 <= x < config["width"]
                    or not 0 <= y < config["height"]
                    or hypot(dx, dy) < 1e-10
                    or not 0 <= lo <= hi
                ):
                    raise ValueError(f"视图 {i} 的发厚区间、内收方向或外发点不合法")
                if "sigma_px" in crown and (
                    scalar(crown["sigma_px"]) <= 0
                    or not isinstance(crown.get("basis"), str)
                    or not crown["basis"].strip()
                ):
                    raise ValueError("试算头高时请给出正的 sigma_px 和独立的发厚依据 basis")

            fg = _normalize_fit_gaze(row.get("fit_gaze"), i)
            prepared.append(
                dict(
                    scene=scene,
                    config=config,
                    targets=targets,
                    image=image_path,
                    crown=crown,
                    fit_gaze=fg,
                )
            )
        except LoomCastError:
            raise
        except (ValueError, TypeError, KeyError, OSError) as exc:
            raise LoomCastError(VALIDATION_ERROR, str(exc), details={"view": i}) from exc
    return prepared


def effective_controls(nodes: dict) -> dict[str, float]:
    """Evaluate omitted ratios from this archive, including its current neutral angles."""
    return dict(zip(LID_CONTROLS, lid_controls(nodes.__getitem__, nodes), strict=True))


def controls(nodes: dict, adjust: dict):
    """A positive span is the largest allowed change in native units."""
    if not isinstance(adjust, dict):
        raise ValueError("adjust 应为 字段分量 → 最大改变量")
    for label, span in adjust.items():
        match = re.fullmatch(r"([头颈眼鼻唇耳发]\.[^\[\]]+)((?:\[(?:0|[1-9][0-9]*)\])*)", label)
        if not match:
            raise ValueError(f"{label} 不是当前模板可调的头颈节点")
        key = match[1]
        if key in LEGACY_EYES:
            raise ValueError("旧档眼睑三元组只读，请使用三项切面角")
        if key in ANGULAR_FIELDS and key not in nodes:
            raise ValueError(f"旧档没有 {key}，请另用完整新版模板拟合，不要混写两代眼部字段")
        idx = [int(v) for v in re.findall(r"\[(\d+)\]", match[2])]
        if key in nodes:
            val = nodes[key]
        elif key in LID_CONTROLS and LID_ANGLES[0] in nodes:
            val = effective_controls(nodes)[key]
        else:
            raise ValueError(f"{label} 不是当前模板可调的头颈节点")
        for n in idx:
            if not isinstance(val, list) or n >= len(val):
                raise ValueError(f"{label} 下标越界")
            val = val[n]
        if isinstance(val, list) or scalar(span) <= 0:
            raise ValueError(f"{label} 请指定标量或具体分量，并给出正的改动上限")
        yield key, idx, scalar(val), span


def candidate(base: dict, params: list, x) -> dict:
    dna = deepcopy(base)
    for (key, idx, original, span), step in zip(params, x, strict=True):
        parent, last = dna["nodes"], key
        for n in idx:
            parent, last = parent[last], n
        parent[last] = original + float(step) * span
    return validate_dna(dna, dna["character"])


def locate_sections(dna: dict, snap: dict, view: dict, *, tree=None) -> None:
    """Add only explicitly requested sparse samples, never a silhouette or saved anchor."""
    import numpy as np
    samples = [match for name in view["targets"] if (match := SECTION.fullmatch(name))]
    if not samples and view["crown"] is None:
        return
    cfg, pose, p = snap["config"], snap["scene"]["pose"], snap["projection"]
    if tree is None:
        model, nodes = Builder(dna).build("头像", portrait_neck="颈" in pose)
        tree = Construction(model["forms"], pose, nodes)
    jaw = Jaw.from_tree(tree)
    w, h = cfg["width"], cfg["height"]
    cam = Camera.create(snap["camera"], w, h)

    def screen(world):
        point = cam.camera(world)
        return cam.screen(point) if cam.near <= point[2] <= cam.far else None

    if view["crown"] is not None:
        y, u, z, *_ = dna["nodes"]["头.截面"][-1]
        p["cap_center"] = screen(tree.forms["头"].world((u, y, z)))
    for match in samples:
        name, part, row, side = match[0], match[1], int(match[2]), match[3]
        profile = dna["nodes"][part + ".截面"]
        if part not in tree.forms or not 0 < row < len(profile) - 1:
            raise ValueError(f"{name} 需要场景中实际存在的头或颈，且只能用内部截面行")
        if part == "头" and jaw:
            raise ValueError(f"{name} 需中性下颌，张口时改用有明确对应的面部点")
        form = tree.forms[part]
        axis = 2 if side in "左右" else 0
        direction = np.asarray(form.frame.rows)[:, axis]
        if cam.perspective or abs(np.dot(direction, cam.axes[2])) < 1 - 1e-9:
            raise ValueError(f"{name} 要求相对{part}体正交平视，正背面量左右端，正侧面量前后端")
        world = form.world((LONGITUDE[side], profile[row][0], 0), "surface")
        xy = screen(world)
        inside = bool(xy and 0 <= xy[0] < w and 0 <= xy[1] < h)
        blocked = []
        if inside:
            starts, ends = np.array([cam.ray_start(world)]), np.array([world])
            for key, other in tree.forms.items():
                if key == part:
                    continue
                test = jaw.occluded if key == "头" and jaw else occluded
                if test(other, starts, ends)[0]:
                    blocked.append(key)
        p["anchors"][name] = dict(
            form=part,
            detail="截面取样",
            screen=xy,
            in_frame=inside,
            blocked_by=blocked,
        )


def _project_one(dna: dict, view: dict) -> tuple[dict, dict]:
    cfg = view["config"]
    _, snap = compile_projection(
        cfg["width"],
        cfg["height"],
        view["scene"],
        dna,
        measure_visibility=True,
    )
    locate_sections(dna, snap, view)
    return snap["projection"], snap


def project_views(dna: dict, views: list[dict]) -> list[dict]:
    return [_project_one(dna, view)[0] for view in views]


def _trial_views(dna, views):
    """Only finite-difference probes use sparse visibility. Accepted steps get full reports."""
    result = []
    styles = GuideStyles()
    models = {}
    for view in views:
        cfg, scene = view["config"], view["scene"]
        neck = "颈" in scene["pose"]
        if neck not in models:
            models[neck] = Builder(dna).build("头像", portrait_neck=neck)
        model, nodes = models[neck]
        camera = camera_settings(scene, cfg)
        projector = Projector(camera, cfg, model, scene["pose"], nodes, guide_styles=styles,
                              detail_marks=scene.get("detail_marks", ()),
                              expression=scene.get("expression"), gaze=scene.get("gaze"))
        p = projector.fitting_pins(view["targets"])
        snap = dict(config=cfg, scene=scene, camera=camera, projection=p)
        locate_sections(dna, snap, view, tree=projector.tree)
        result.append(p)
    return result


def reason(name: str, pin: dict, projection: dict, hair: bool | None, view: dict) -> str | None:
    if not pin["in_frame"]:
        return "投影出框"
    if pin["blocked_by"]:
        return "遮挡 " + "、".join(pin["blocked_by"])
    if pin.get("detail") == "头面读数":
        return "投影极值只复查外形"
    if pin.get("estimated"):
        return "投影估计点"
    if hair is False and name in projection["cranium"]["hair"]:
        return "外发不参与头颈拟合"
    if hair is True and name not in projection["cranium"]["hair"]:
        return "发量阶段固定头颈"
    opening = view["scene"].get("expression", {}).get(name[0] + "眼开度", 1)
    if (name.endswith("闭合点") and opening) or (name.endswith(("上睑峰", "下睑低点")) and not opening):
        return "眼睑状态不符"
    if (
        name.endswith(("基点", "眼球心", "颌枢", "眼窝", "耳根"))
        or name in {"颅顶", "颅心", "颅底", "头根", "颈根", "枕后点", "枕底点", "顶后点"}
        or name.endswith(("顶侧点", "耳后颅面"))
    ):
        return "内部点需由相关表面实测约束"
    return None


def active_points(views: list[dict], projections: list[dict], hair: bool | None) -> list[tuple]:
    active = []
    for i, (view, p) in enumerate(zip(views, projections, strict=True)):
        for name, (xy, sigma, group) in view["targets"].items():
            if name not in p["anchors"]:
                raise ValueError(f"视图 {i+1} 无定位点 {name}，请核对同版 anchors")
            pin = p["anchors"][name]
            if group == "observed" and not reason(name, pin, p, hair, view):
                active.append((i, name, xy, sigma))
    return active


def lid_evidence(key: str, views: list[dict], projections: list[dict]) -> list[tuple]:
    depth, upper, lower = LID_CONTROLS
    name = {depth: "外眦", upper: PEAKS[0], lower: PEAKS[1], **dict(zip(LID_ANGLES, LID_PINS))}[key]
    rows = [r for r in active_points(views, projections, False) if r[1] in ("左" + name, "右" + name)]
    if key in LID_ANGLES[:2]:
        neutral = []
        for row in rows:
            eye = projections[row[0]]["face"]["openings"][row[1][0]]
            if eye["openness"] == 1 and abs(eye["pitch_deg"]) < 1e-5:
                neutral.append(row)
        return neutral or rows
    if key in LID_ANGLES or key == depth:
        return rows
    groups: dict[tuple, list] = {}
    for row in rows:
        i, side = row[0], row[1][0]
        if views[i]["scene"].get("gaze") is None:
            continue
        eye = projections[i]["face"]["openings"][side]
        groups.setdefault((side, eye["openness"]), []).append((eye["pitch_deg"], row))
    result = []
    for group in groups.values():
        pitch = [a for a, _ in group]
        if max(pitch) - min(pitch) > 1e-5:
            result.extend(row for _, row in group)
    return result


def crown_check(spec: dict, projection: dict) -> dict:
    x, y = vector(spec["outer"], 2)
    dx, dy = vector(spec["inward"], 2)
    lo, hi = vector(spec["range_px"], 2)
    length = hypot(dx, dy)
    dx, dy = dx / length, dy / length
    result = dict(
        outer=[x, y],
        range_px=[lo, hi],
        basis=spec.get("basis"),
        sigma_px=spec.get("sigma_px"),
        inferred_segment=[[x + t * dx, y + t * dy] for t in (lo, hi)],
    )
    pair = projection["cranium"]["hair"]["发顶"]
    root, hair = (projection["anchors"][name]["screen"] for name in (pair["root"], "发顶"))
    cap = projection["cap_center"]
    result.update(projected_root=root, projected_cap=cap, projected_hair=hair, distance_world=pair["distance"])

    def offsets(pt):
        u, v = pt[0] - x, pt[1] - y
        along, lateral = u * dx + v * dy, u * dy - v * dx
        outside = max(lo - along, 0.0, along - hi)
        return along, lateral, outside, hypot(lateral, outside)

    if root:
        along, lateral, outside, separation = offsets(root)
        result.update(
            inward_px=along,
            lateral_px=lateral,
            outside_range_px=outside,
            distance_to_segment_px=separation,
        )
    if cap:
        result["cap_distance_to_segment_px"] = offsets(cap)[3]
        if root:
            result["cap_to_root_px"] = dist(cap, root)
    return result


def bounded_fit(count: int, error, *, eye_depth: bool = False, lid: str | None = None):
    import numpy as np
    def trial(x):
        try:
            return error(x)
        except ValueError:
            return None

    x = np.zeros(count)
    residual = error(x)
    for _ in range(8):
        columns = []
        for i in range(count):
            step = np.zeros_like(x)
            step[i] = 0.001 if x[i] <= 0.999 else -0.001
            probe = trial(x + step)
            if probe is None:
                step *= -1
                probe = trial(x + step) if abs(x[i] + step[i]) <= 1 else None
            if probe is None:
                raise _IllConditionedError("局部试探越界或受遮挡，请减少变量或核实镜头")
            columns.append((probe - residual) / step[i])
        jac = np.column_stack(columns)
        singular = np.linalg.svd(jac, compute_uv=False)
        if lid and (len(singular) < count or singular[-1] < 1.0):
            needed = "斜侧外眦" if lid == LID_CONTROLS[0] else "定高弧与垂直中线的交点"
            raise _IllConditionedError(f"本轮允许的投影变化小于读数误差，请补充{needed}实测")
        if eye_depth and (len(singular) < count or singular[-1] < 1.0):
            raise _IllConditionedError(
                "在本轮步幅内，球半径或后退量的独立投影变化小于读数误差。请核实视线、固定弱项或增加有效视角"
            )
        if len(singular) < count or singular[-1] < 1e-6 * max(1.0, singular[0]):
            raise _IllConditionedError("这些视图不能独立确定选定分量，请冻结弱项或增加另一角度的实测点")
        direction = np.linalg.solve(jac.T @ jac + np.eye(len(x)), -jac.T @ residual - x)
        for scale_step in (1.0, 0.5, 0.25, 0.125, 0.0625):
            y = np.clip(x + scale_step * direction, -1.0, 1.0)
            if np.max(np.abs(y - x)) < 1e-5:
                return x
            other = trial(y)
            if other is not None and other @ other + y @ y < residual @ residual + x @ x:
                x, residual = y, other
                break
        else:
            break
    return x


def solve(base: dict, views: list[dict], params: list, active: list, hair, scalp: list, *, lid: str | None = None):
    import numpy as np
    if not active:
        raise ValueError("需要可见实测点。推定的头皮区间不能独自决定头高")

    def error(x):
        predictions = _trial_views(candidate(base, params, x), views)
        result = []
        for i, name, target, sigma in active:
            p = predictions[i]
            pin = p["anchors"][name]
            if reason(name, pin, p, hair, views[i]):
                raise ValueError(f"改动使 {name} 失去对应，请缩小步幅")
            result.extend((np.array(pin["screen"]) - target) / sigma)
        for i in scalp:
            spec = views[i]["crown"]
            check = crown_check(spec, predictions[i])
            if not check["projected_root"]:
                raise ValueError("颅顶在相机深度范围之外")
            lo, hi = spec["range_px"]
            along = check["inward_px"]
            result.extend((
                (along - min(hi, max(lo, along))) / spec["sigma_px"],
                check["lateral_px"] / spec["sigma_px"],
            ))
        return np.asarray(result)

    return bounded_fit(len(params), error, lid=lid)


def calibrate_lid(key: str, dna: dict, views: list[dict], projections: list[dict], adjust: dict, report: dict, used: set):
    if key in LID_ANGLES and key not in dna["nodes"]:
        return dna, projections
    rows = lid_evidence(key, views, projections)
    evidence = []
    for i, name, target, sigma in rows:
        pin = projections[i]["anchors"][name]
        eye = projections[i]["face"]["openings"][name[0]]
        evidence.append(dict(
            view=i + 1,
            point=name,
            sigma_px=sigma,
            pitch_deg=eye["pitch_deg"],
            openness=eye["openness"],
            before_px=dist(pin["screen"], target),
        ))
    nodes = dna["nodes"]
    current = effective_controls(nodes)[key] if key in LID_CONTROLS else nodes[key]
    record = report["lid_calibration"][key] = dict(
        fitted=False,
        evidence=evidence,
        before=current,
        after=current,
        stored=key in nodes,
        status="本轮未选调，沿用输入值" if key in nodes else "本轮未选调，按读取器默认值计算",
    )
    if key not in adjust:
        return dna, projections
    params = list(controls(dna["nodes"], {key: adjust[key]}))
    try:
        if not rows:
            if key == LID_CONTROLS[0]:
                raise ValueError("需要可见外眦实测，不能用眶缘或睫毛代替")
            if key in LID_ANGLES:
                raise ValueError(f"需要同版可见的{LID_PINS[LID_ANGLES.index(key)]}与垂直中线交点的实测")
            peak = PEAKS[LID_CONTROLS.index(key) - 1]
            raise ValueError(f"需要同眼同开度、已知不同视线俯仰的{peak}实测")
        if key == LID_CONTROLS[0]:
            if all(abs(projections[i]["face"]["openings"][name[0]]["head_front_cosine"]) > 1 - 1e-7
                   for i, name, _, _ in rows):
                raise ValueError("单靠正面眦距无法区分退深和横向读数误差，请补充斜侧外眦")
        subset = sorted({row[0] for row in rows})
        indices = {i: j for j, i in enumerate(subset)}
        terms = [(indices[i], *data) for i, *data in rows]
        step = solve(dna, [views[i] for i in subset], params, terms, False, [], lid=key)
        fitted = candidate(dna, params, step) if step[0] else dna
        updated = project_views(fitted, views)
    except ValueError as exc:
        record.update(status="沿用输入值", reason=str(exc))
        report["warnings"].append(f"{key} 未校准，{exc}")
        return dna, projections
    record.update(fitted=True, status="已独立试算，待复核", after=fitted["nodes"].get(key, current))
    if key in LID_ANGLES[:2] and not any(
        e["openness"] == 1 and abs(e["pitch_deg"]) < 1e-5 for e in evidence
    ):
        report["warnings"].append(f"{key} 缺少正视全开观测，试算依赖给定的开度、闭合角和随动比")
    for item, (i, name, target, _) in zip(evidence, rows, strict=True):
        item["after_px"] = dist(updated[i]["anchors"][name]["screen"], target)
        used.add((i, name))
    if any(item["after_px"] > item["sigma_px"] for item in evidence):
        report["warnings"].append(f"{key} 仍有偏差超过读数误差，请复核眦点、开度与视线")
    if abs(step[0]) > 0.99999:
        report["limits_reached"].append(key)
    return fitted, updated


def screen_ray(cam: Camera, xy):
    dx = xy[0] - cam.center[0]
    dy = cam.center[1] - xy[1]
    side, up, fwd = cam.axes
    if not cam.perspective:
        origin = add(cam.eye, add(scale(side, dx / cam.f), scale(up, dy / cam.f)))
        return origin, fwd
    if not cam.fisheye:
        direction = unit(add(add(scale(side, dx / cam.f), scale(up, dy / cam.f)), fwd))
        return cam.eye, direction
    r_px = hypot(dx, dy)
    if r_px <= EPS:
        return cam.eye, fwd
    theta = r_px / cam.f
    radial = add(scale(side, dx / r_px), scale(up, dy / r_px))
    direction = unit(add(scale(radial, sin(theta)), scale(fwd, cos(theta))))
    return cam.eye, direction


def ray_sphere_hit(origin, direction, center, radius, perspective: bool):
    oc = sub(origin, center)
    b = dot(oc, direction)
    c = dot(oc, oc) - radius * radius
    disc = b * b - c
    if disc >= 0:
        t = -b - sqrt(disc)
        if (not perspective) or t > 0:
            p = add(origin, scale(direction, t))
            return p, unit(sub(p, center)), 0.0
    t_close = -b
    p_close = add(origin, scale(direction, t_close))
    miss_dist = dist(p_close, center) - radius
    return p_close, unit(sub(p_close, center)), miss_dist


def calibrate_gaze(dna: dict, views: list[dict], projections: list[dict], report: dict, used: set):
    import numpy as np
    working = [deepcopy(v) for v in views]
    updated = list(projections)
    records = report["gaze_calibration"] = []
    for i, view in enumerate(views):
        fg = view.get("fit_gaze")
        if not fg:
            continue
        before_gaze = deepcopy(view["scene"].get("gaze"))
        record = dict(
            view=i + 1,
            fitted=False,
            before=before_gaze,
            after=deepcopy(before_gaze),
            status="证据不足，沿用输入视线",
            evidence=[],
        )
        records.append(record)
        obs_eyes = []
        expression = view["scene"].get("expression", {})
        for side in ("左", "右"):
            name = side + "虹膜心"
            entry = view["targets"].get(name)
            if entry is not None and entry[2] == "observed" and expression.get(side + "眼开度", 1) > 0:
                xy, sigma, _ = entry
                obs_eyes.append((side, name, xy, sigma))
        if not obs_eyes:
            record["reason"] = "需要未闭眼的左虹膜心或右虹膜心实测"
            report["warnings"].append(f"视图 {i+1} 视线方向未校准，{record['reason']}")
            continue

        cfg = view["config"]
        w, h = cfg["width"], cfg["height"]
        model, nodes = Builder(dna).build("头像", portrait_neck="颈" in view["scene"]["pose"])
        tree = Construction(model["forms"], view["scene"]["pose"], nodes)
        rows = tree.forms["头"].frame.rows
        head_right = rotate(rows, (1, 0, 0))
        head_up = rotate(rows, (0, 1, 0))
        head_fwd = rotate(rows, (0, 0, 1))
        cam = Camera.create(camera_settings(view["scene"], cfg), w, h)
        spheres = updated[i]["eyes"]["spheres"]
        c_left, r_left = spheres["左"]["center"], spheres["左"]["radius"]
        c_right, r_right = spheres["右"]["center"], spheres["右"]["radius"]
        mid = mix(c_left, c_right, 0.5)
        ipd = dist(c_left, c_right)

        normals = []
        before_errors = {}
        invalid_reason = None
        for side, name, xy, sigma in obs_eyes:
            pin = updated[i]["anchors"][name]
            before_errors[name] = dist(pin["screen"], xy) if pin["screen"] else None
            origin, direction = screen_ray(cam, xy)
            sphere = spheres[side]
            _, n_hit, miss_dist = ray_sphere_hit(
                origin, direction, sphere["center"], sphere["radius"], cam.perspective
            )
            if miss_dist > 0:
                near_pt = add(sphere["center"], scale(n_hit, sphere["radius"]))
                cam_pt = cam.camera(near_pt)
                px_miss = dist(cam.screen(cam_pt), xy) if cam.near <= cam_pt[2] <= cam.far else float("inf")
                if px_miss > max(3.0 * sigma, 3.0) or dot(n_hit, head_fwd) <= 0.02:
                    invalid_reason = f"{name} 落在当前眼球轮廓外或背向，请先复核配准、眼窝位置或眼球半径"
                    break
            elif dot(n_hit, head_fwd) <= 0.02:
                invalid_reason = f"{name} 落在当前眼球轮廓外或背向，请先复核配准、眼窝位置或眼球半径"
                break
            normals.append((side, n_hit))

        if invalid_reason:
            record["reason"] = invalid_reason
            report["warnings"].append(f"视图 {i+1} 视线方向未校准，{invalid_reason}")
            continue

        mean_dir = (
            sum(n[0] for _, n in normals),
            sum(n[1] for _, n in normals),
            sum(n[2] for _, n in normals),
        )
        d0 = unit(mean_dir)
        limit_init = radians(82)
        pitch0 = max(-limit_init, min(limit_init, asin(max(-0.99, min(0.99, dot(d0, head_up))))))
        yaw0 = max(-limit_init, min(limit_init, atan2(dot(d0, head_right), max(1e-4, dot(d0, head_fwd)))))

        min_dist = max(2.5 * max(r_left, r_right), 1.25 * ipd)
        max_dist = 200.0
        fixed_dist = fg["distance"]
        use_vergence = (len(obs_eyes) == 2) and (fixed_dist is None) and fg["vergence"]
        if fixed_dist is not None:
            default_dist = fixed_dist
        elif isinstance(before_gaze, dict) and before_gaze.get("target") is not None:
            default_dist = max(min_dist, min(max_dist, dist(before_gaze["target"], mid)))
        else:
            default_dist = 25.0

        inv_lo, inv_hi = 1.0 / max_dist, 1.0 / min_dist
        if use_vergence:
            n_map = dict(normals)
            nl, nr = n_map["左"], n_map["右"]
            w0 = sub(c_left, c_right)
            b_val = dot(nl, nr)
            denom = 1.0 - b_val * b_val
            if denom > 1e-6:
                d_val = dot(nl, w0)
                e_val = dot(nr, w0)
                t_val = (b_val * e_val - d_val) / denom
                s_val = (e_val - b_val * d_val) / denom
                if t_val > min_dist and s_val > min_dist:
                    pl = add(c_left, scale(nl, t_val))
                    pr = add(c_right, scale(nr, s_val))
                    p_mid = mix(pl, pr, 0.5)
                    inv0 = max(inv_lo, min(inv_hi, 1.0 / dist(p_mid, mid)))
                else:
                    inv0 = max(inv_lo, min(inv_hi, 1.0 / default_dist))
            else:
                inv0 = max(inv_lo, min(inv_hi, 1.0 / default_dist))
            x = np.array([yaw0, pitch0, inv0], dtype=float)
            lo = np.array([-radians(84), -radians(84), inv_lo], dtype=float)
            hi = np.array([radians(84), radians(84), inv_hi], dtype=float)
        else:
            fixed_inv = 1.0 / default_dist
            x = np.array([yaw0, pitch0], dtype=float)
            lo = np.array([-radians(84), -radians(84)], dtype=float)
            hi = np.array([radians(84), radians(84)], dtype=float)

        def target_from(params):
            yaw, pitch = float(params[0]), float(params[1])
            inv_d = float(params[2]) if use_vergence else fixed_inv
            d = add(
                scale(add(scale(head_right, sin(yaw)), scale(head_fwd, cos(yaw))), cos(pitch)),
                scale(head_up, sin(pitch)),
            )
            return add(mid, scale(d, 1.0 / inv_d))

        def eval_params(params):
            target_pt = target_from(params)
            # Gaze leaves the socket, canthal solve and radius invariant.
            # Only the two iris poles enter this residual, not their visibility.
            projected = {}
            for side, sphere in spheres.items():
                delta = sub(target_pt, sphere["center"])
                if dot(delta, head_fwd) <= 0 or dist(target_pt, sphere["center"]) <= sphere["radius"]:
                    raise ValueError("共同注视点应在头部前方且位于眼球外")
                point = add(sphere["center"], scale(unit(delta), sphere["radius"]))
                local = cam.camera(point)
                projected[side] = cam.screen(local) if cam.near <= local[2] <= cam.far else None
            res = []
            for side, name, xy, sigma in obs_eyes:
                scr = projected[side]
                if scr is None:
                    raise ValueError(f"{name} 投影不可用")
                res.extend(((scr[0] - xy[0]) / sigma, (scr[1] - xy[1]) / sigma))
            if use_vergence:
                res.append(1e-3 * (float(params[2]) - 1.0 / 25.0))
            return np.asarray(res, dtype=float), target_pt

        try:
            residual, best_target = eval_params(x)
            for _ in range(15):
                cols = []
                for k in range(len(x)):
                    h_step = 1e-5 if x[k] + 1e-5 <= hi[k] else -1e-5
                    probe = x.copy()
                    probe[k] += h_step
                    if not (lo[k] <= probe[k] <= hi[k]):
                        raise ValueError("视线试探越界")
                    r_probe, _ = eval_params(probe)
                    cols.append((r_probe - residual) / h_step)
                jac = np.column_stack(cols)
                jtj = jac.T @ jac + 1e-6 * np.eye(len(x))
                direction = np.linalg.solve(jtj, -jac.T @ residual)
                cur_cost = float(residual @ residual)
                improved = False
                for step_scale in (1.0, 0.5, 0.25, 0.125, 0.0625):
                    y = np.clip(x + step_scale * direction, lo, hi)
                    if np.max(np.abs(y - x)) < 1e-7:
                        improved = False
                        break
                    try:
                        r_y, t_y = eval_params(y)
                    except ValueError:
                        continue
                    if float(r_y @ r_y) < cur_cost:
                        x, residual, best_target = y, r_y, t_y
                        improved = True
                        break
                if not improved:
                    break
            trial_scene = {**view["scene"], "gaze": {"target": list(best_target)}}
            new_proj, _ = _project_one(dna, {**view, "scene": trial_scene})
        except (ValueError, np.linalg.LinAlgError) as exc:
            record["reason"] = f"视线方向求解失败，{exc}"
            report["warnings"].append(f"视图 {i+1} {record['reason']}")
            continue

        hard_blockers = {"头", "鼻楔", "眼球背面", "眼窝遮挡", "闭眼"}
        blocked_reason = None
        lid_blocked = []
        for _, name, _, _ in obs_eyes:
            pin = new_proj["anchors"][name]
            if not pin["in_frame"]:
                blocked_reason = f"拟合视线后 {name} 投影出框"
                break
            bad = [b for b in pin["blocked_by"] if b in hard_blockers]
            if bad:
                blocked_reason = f"拟合视线后 {name} 被{'、'.join(bad)}遮挡"
                break
            if "眼睑" in pin["blocked_by"]:
                lid_blocked.append(name)
        if blocked_reason:
            record["reason"] = blocked_reason
            report["warnings"].append(f"视图 {i+1} 视线方向未采纳，{blocked_reason}")
            continue
        for name in lid_blocked:
            report["warnings"].append(f"视图 {i+1} 拟合视线后的 {name} 被当前眼睑遮挡，请复核上下睑切面角或开度")

        solved_gaze = {"target": [float(v) for v in best_target]}
        working[i]["scene"]["gaze"] = solved_gaze
        updated[i] = new_proj
        evidence = []
        for _, name, xy, sigma in obs_eyes:
            used.add((i, name))
            after_px = dist(new_proj["anchors"][name]["screen"], xy)
            evidence.append(dict(point=name, sigma_px=sigma, before_px=before_errors[name], after_px=after_px))
        inv_d = float(x[2]) if use_vergence else fixed_inv
        record.update(
            fitted=True,
            status="已独立试算，待复核",
            after=solved_gaze,
            head_angles_deg={"yaw": degrees(float(x[0])), "pitch": degrees(float(x[1]))},
            distance=1.0 / inv_d,
            vergence_fitted=use_vergence,
            normals={s: list(new_proj["eyes"]["spheres"][s]["iris"]["normal"]) for s in ("左", "右")},
            fixation=new_proj["face"]["fixation"],
            evidence=evidence,
        )
        if any(item["after_px"] > item["sigma_px"] for item in evidence):
            report["warnings"].append(
                f"视图 {i+1} 视线方向拟合后虹膜心偏差仍超过读数误差，请复核配准、眼窝位置、眼球半径或双眼共同注视假设"
            )
    return working, updated


def eye_pairs(views: list[dict], projections: list[dict], key: str):
    for i, (view, projection) in enumerate(zip(views, projections, strict=True)):
        def visible(name):
            entry = view["targets"].get(name)
            return (
                entry is not None
                and entry[2] == "observed"
                and not reason(name, projection["anchors"][name], projection, False, view)
            )

        if key in (GLOBE, INSET) and view.get("fit_gaze"):
            continue
        for side in ("左", "右"):
            pole = side + "虹膜心" if visible(side + "虹膜心") else None
            if key in (GLOBE, INSET):
                if pole:
                    yield i, (pole,)
                continue
            prefix = side + "虹膜"
            for axis in ("左右", "上下"):
                edges = tuple(prefix + d for d in axis if visible(prefix + d))
                if len(edges) == 2:
                    yield i, edges
                elif edges and pole:
                    yield i, (*edges, pole)


def eye_residual(views: list[dict], projections: list[dict], term: tuple):
    import numpy as np
    i, names = term
    view, p = views[i], projections[i]
    points, errors = [], []
    for name in names:
        pin = p["anchors"][name]
        if reason(name, pin, p, False, view):
            raise ValueError(f"{name} 在复投后不可用，请核对遮挡和视线")
        xy, sigma, _ = view["targets"][name]
        points.append(np.asarray(pin["screen"]) - xy)
        errors.append(sigma)
    residual = points[0] if len(points) == 1 else points[1] - points[0]
    return residual, hypot(*errors)


def eye_snapshot(dna: dict, projections: list[dict]) -> dict:
    nodes = dna["nodes"]
    ratios = {key: nodes[key] for key in (GLOBE, INSET)}
    pins = projections[0]["anchors"]
    widths = {s: dist(pins[s + "内眦"]["world"], pins[s + "外眦"]["world"]) for s in "左右"}
    spheres = projections[0]["eyes"]["spheres"]
    lengths = {
        s: {
            "球半径": eye["radius"],
            "球心后退": widths[s] * ratios[INSET],
            "虹膜半径": eye["iris_radius"],
        }
        for s, eye in spheres.items()
    }
    angles = neutral_angles(nodes.__getitem__, nodes)
    return dict(
        width=widths,
        ratios=ratios,
        model="angular" if LID_ANGLES[0] in nodes else "legacy",
        neutral_angles_deg=dict(zip(LID_PINS, map(degrees, angles), strict=True)),
        controls=effective_controls(nodes),
        defaulted=[k for k in LID_CONTROLS if k not in nodes],
        solid_angle_sr=nodes[IRIS],
        lengths=lengths,
        iris_to_globe=lengths["右"]["虹膜半径"] / lengths["右"]["球半径"],
    )


def calibrate_eyes(dna: dict, views: list[dict], projections: list[dict], adjust: dict, report: dict, used: set, *, groups=EYE_PASSES):
    import numpy as np
    records = {}
    for group in groups:
        key = group[0]
        selected = {k: adjust[k] for k in group if k in adjust}
        terms = list(eye_pairs(views, projections, key))
        evidence = []
        for term in terms:
            delta, sigma = eye_residual(views, projections, term)
            evidence.append(dict(view=term[0] + 1, points=list(term[1]), sigma_px=sigma, before_px=hypot(*delta)))
        for k in group:
            records[k] = dict(status="本轮未选调，沿用输入值", fitted=False, evidence=evidence)
        if not selected:
            continue
        params = list(controls(dna["nodes"], selected))

        def error(x):
            proj = _trial_views(candidate(dna, params, x), views)
            return np.concatenate([r / sigma for r, sigma in (eye_residual(views, proj, t) for t in terms)])

        try:
            if not terms:
                raise ValueError(
                    "缺少可见虹膜心" if key == GLOBE else "需同图同眼的可见对端，或一个可见边缘和实测中心"
                )
            if len(selected) == 2 and len({i for i, _ in terms}) < 2:
                raise ValueError("同时定球半径和后退量需独立视角或视线，单图请固定有依据的一项")
            x = bounded_fit(len(params), error, eye_depth=key == GLOBE)
            next_dna = candidate(dna, params, x)
            updated = project_views(next_dna, views)
        except ValueError as exc:
            for k in selected:
                records[k]["status"] = "证据不足或投影无效，沿用输入值"
                records[k]["reason"] = str(exc)
            report["warnings"].append("、".join(selected) + " 未校准，" + str(exc))
            continue
        for row, term in zip(evidence, terms, strict=True):
            row["after_px"] = hypot(*eye_residual(views, updated, term)[0])
            used.update((term[0], name) for name in term[1])
        if any(item["after_px"] > item["sigma_px"] for item in evidence):
            report["warnings"].append("、".join(selected) + " 仍有偏差超过读数误差，请复核边界、视线与几何约束")
            axes = {names[0][-1] in "左右" for _, names in terms}
            if key == IRIS and len(axes) == 2:
                report["warnings"].append("虹膜横纵读数不一致，请核对法向和遮挡")
        for k, value in zip(selected, x, strict=True):
            records[k].update(status="已独立试算，待复核", fitted=True)
            if abs(value) > 0.99999:
                report["limits_reached"].append(k)
        dna, projections = next_dna, updated
    return dna, projections, records


def report_view(view: dict, before: dict, after: dict, hair, use_crown: bool, used_names: set, after_view: dict | None = None) -> dict:
    after_view = view if after_view is None else after_view
    points = {}
    roles = {"register": "配准复查", "check": "留出复核"}
    for i, (name, (target, sigma, group)) in enumerate(view["targets"].items(), 1):
        pin = after["anchors"][name]
        prev = before["anchors"][name]
        skip = reason(name, prev, before, hair, view)
        role = (
            roles.get(group)
            or ("参与拟合" if name in used_names else None)
            or skip
            or ("实测对照" if hair is None else "未用于本轮独立校准")
        )
        xy, old = pin["screen"], prev["screen"]
        previous_reason = reason(name, prev, before, None, view)
        current_reason = reason(name, pin, after, None, after_view)
        points[name] = dict(
            id=i,
            group=group,
            role=role,
            used=name in used_names,
            target=list(target),
            sigma=sigma,
            excluded_before=previous_reason,
            excluded_after=current_reason,
            before=list(old) if old is not None else None,
            after=list(xy) if xy is not None else None,
            before_px=dist(old, target) if old else None,
            after_px=dist(xy, target) if xy else None,
            delta_px=[x - y for x, y in zip(xy, target)] if xy else None,
            in_frame=pin["in_frame"],
            blocked_by=pin["blocked_by"],
            visibility_changed=(
                prev["in_frame"] != pin["in_frame"] or prev["blocked_by"] != pin["blocked_by"]
            ),
        )
    cfg = view["config"]
    result = dict(
        points=points,
        size=[cfg["width"], cfg["height"]],
        scene=deepcopy(view["scene"]),
        face_before=before["face"],
        face=after["face"],
        irises_before={s: eye["iris"] for s, eye in before["eyes"]["spheres"].items()},
        irises={s: eye["iris"] for s, eye in after["eyes"]["spheres"].items()},
    )
    if view.get("fit_gaze"):
        result["gaze_after"] = deepcopy(after_view["scene"].get("gaze"))
    for key, projection in (("canthi_before", before), ("canthi", after)):
        result[key] = {
            side: {
                k: projection["anchors"][side + "外眦"][k]
                for k in ("surface_world", "reference_world", "world")
            }
            for side in ("左", "右")
        }
    if view["crown"] is not None:
        result["crown_before"] = crown_check(view["crown"], before)
        result["crown"] = crown_check(view["crown"], after)
        result["crown"]["role"] = "推定区间试算" if use_crown else "只复查"
    return result


def error_summary(rows: list[dict]) -> dict:
    groups: dict[str, list] = {"observed": [], "register": [], "check": [], "used": []}
    for i, row in enumerate(rows, 1):
        for name, point in row["points"].items():
            item = (i, name, point)
            groups[point["group"]].append(item)
            if point["used"]:
                groups["used"].append(item)
    result = {}
    for group, entries in groups.items():
        valid = [
            (i, name, p) for i, name, p in entries
            if not p["excluded_before"] and not p["excluded_after"]
        ]
        summary = result[group] = dict(total=len(entries), comparable=len(valid))
        for metric in ("before_px", "after_px"):
            worst = max(valid, key=lambda entry: entry[2][metric], default=None)
            summary["max_" + metric] = None if worst is None else dict(
                view=worst[0], point=worst[1], error=worst[2][metric]
            )
    return result


def fit_core(base_dna: dict, views: list[dict], adjust: dict) -> dict:
    """Run the 6-stage bounded Gauss-Newton fitter with all 7 anti-coupling hard red lines.

    Never mutates base_dna or views. Raises LoomCastError with COUPLING_VIOLATION,
    ILL_CONDITIONED_FIT, or VALIDATION_ERROR on rule violations.
    """
    import numpy as np
    try:
        source_dna = validate_dna(deepcopy(base_dna), base_dna["character"])
        params = list(controls(source_dna["nodes"], adjust))
    except ValueError as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc

    # Red line 1: Bare head and hair (发.*) cannot be fitted in the same round.
    phases = {key.startswith("发.") for key, *_ in params}
    if len(phases) > 1:
        raise LoomCastError(
            COUPLING_VIOLATION,
            "头颈与外发须分两次拟合。先定裸头，再单独调发量",
            hint="请将发.* 字段拆分到独立的一轮 fit_solve。",
        )
    hair = next(iter(phases), None)

    # Red line 2: Crown interval head-height fit cannot move 头.颅顶 simultaneously.
    scalp = [
        i for i, v in enumerate(views)
        if "sigma_px" in (v["crown"] or {}) and "头.半轴[1]" in adjust
    ]
    if scalp and any(key.startswith("头.颅顶") for key in adjust):
        raise LoomCastError(
            COUPLING_VIOLATION,
            "按头皮推定区间试算头高时保持颅顶锚点不动，勿同时改颅顶和顶盖高度",
            hint="请移除头.颅顶* 或移除头.半轴[1]。",
        )

    independent = (*EYE_FIELDS, *LID_CONTROLS, *LID_ANGLES)
    geometry = [p for p in params if p[0] not in independent]
    depth, upper, lower = LID_CONTROLS

    # Red line 6: 眼.睑褶 cannot be solved with 眼.上睑切面角 or 眼.上睑随动比.
    if any(p[0] == "眼.睑褶" for p in geometry) and (LID_ANGLES[0] in adjust or upper in adjust):
        raise LoomCastError(
            COUPLING_VIOLATION,
            "先独立校准上睑切面角与随动比，再固定上睑校准眼.睑褶",
            hint="请将眼.睑褶移到独立轮次。",
        )

    # Red lines 4 & 5: Neutral anchors vs moving/depth controls.
    for control, anchor in ((depth, "头.外眦"), (upper, LID_ANGLES[0]), (lower, LID_ANGLES[1])):
        if control in adjust and any(p[0] == anchor for p in params):
            raise LoomCastError(
                COUPLING_VIOLATION,
                f"先独立校准 {anchor}，再固定该点核对 {control}",
                hint="请拆分中性锚点与退深/随动比到独立轮次。",
            )

    # Red line 4 (continued): 外眦退深比 vs 球体 / 内眦 / 眼窝.
    if depth in adjust and (GLOBE in adjust or INSET in adjust):
        raise LoomCastError(
            COUPLING_VIOLATION,
            "球面外眦与球心和半径耦合，请先独立校准球体，再固定球体求退深",
            hint="请先求解眼.球半径比/眼.球心后退比，再独立求解眼.外眦退深比。",
        )
    if depth in adjust and any(p[0] in ("头.内眦", "头.眼窝") for p in geometry):
        raise LoomCastError(
            COUPLING_VIOLATION,
            "先独立校准内眦和眼窝，再固定两者核对外眦退深",
            hint="请将眼.外眦退深比移到独立轮次。",
        )

    # Red line 3: 头.眼窝 vs 眼.球半径比 / 眼.球心后退比.
    socket = any(p[0] == "头.眼窝" for p in geometry)
    if socket and (GLOBE in adjust or INSET in adjust):
        raise LoomCastError(
            COUPLING_VIOLATION,
            "请先单独核定眼窝位置，再用冻结的眼窝校准球半径和后退量",
            hint="请先独立求解头.眼窝，再独立求解眼.球半径比/眼.球心后退比。",
        )

    try:
        before = project_views(source_dna, views)
        active = active_points(views, before, hair)
    except ValueError as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc

    result, after = source_dna, before
    report = dict(
        source=source_dna["character"],
        calibration=source_dna["calibration"],
        adjust=deepcopy(adjust),
        node_count=len(source_dna["nodes"]),
        changes={},
        views=[],
        warnings=[],
    )
    if LID_ANGLES[0] not in source_dna["nodes"]:
        report["warnings"].append("旧版眼睑按原三元组复投，推算的睑角不写回")
    report["lid_calibration"] = {}
    report["gaze_calibration"] = []

    has_gaze = any(v.get("fit_gaze") for v in views)
    if params:
        report["limits_reached"] = []
        active = [
            (i, name, xy, sigma)
            for i, name, xy, sigma in active
            if not before[i]["anchors"][name].get("eye")
            or (socket and name[1:] == "虹膜心" and not views[i].get("fit_gaze"))
        ]
        # Red line 7 (socket): fit_gaze views cannot solve 头.眼窝.
        if socket and not active:
            if has_gaze:
                raise LoomCastError(
                    COUPLING_VIOLATION,
                    "拟合眼窝位置需要视线已知的视图，不能仅靠开启 fit_gaze 的视图",
                    hint="请补充未开启 fit_gaze 且虹膜心可见的视图。",
                )
            raise LoomCastError(
                ILL_CONDITIONED_FIT,
                "拟合眼窝位置需要视线已知的视图，当前无可用虹膜心观测",
                hint="请补充视线已知的正面或斜视虹膜心实测。",
            )
        reserved = {name for k, name in zip(LID_CONTROLS, ("外眦", *PEAKS)) if k in adjust}
        reserved.update(name for k, name in zip(LID_ANGLES, LID_PINS) if k in adjust)
        if upper in adjust:
            reserved.add("睑褶")
        active = [row for row in active if row[1][1:] not in reserved]

    used = {(i, name) for i, name, *_ in active} if geometry else set()
    if scalp and active and not any(
        before[i]["anchors"][name]["form"] == "头"
        and before[i]["anchors"][name].get("detail") != "截面取样"
        for i, name, *_ in active
    ):
        raise LoomCastError(
            VALIDATION_ERROR,
            "按发厚试算头高需要另有可见面部实测，不能只靠截面或颈部点",
        )
    if len(scalp) == 1:
        report["warnings"].append("只有一个视图提供头皮区间，建议仅可作推定。请另核裸头顶盖与侧面深度")

    working_views = views
    # Stage 1: geometry
    if geometry:
        try:
            x = solve(source_dna, working_views, geometry, active, hair, scalp)
            result = candidate(source_dna, geometry, x)
            after = project_views(result, working_views)
        except _IllConditionedError as exc:
            raise LoomCastError(
                ILL_CONDITIONED_FIT,
                str(exc),
                hint="请补充独立角度的实测点、冻结弱项或缩小 adjust 步幅。",
            ) from exc
        except (ValueError, np.linalg.LinAlgError) as exc:
            raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc
        labels = [k for k in adjust if k not in independent]
        report["limits_reached"] = [k for k, val in zip(labels, x, strict=True) if abs(val) > 0.99999]

    # Stage 2: 眼.外眦退深比
    result, after = calibrate_lid(depth, result, working_views, after, adjust, report, used)

    # Red line 7 (globe/inset): fit_gaze views cannot be the sole source for globe radius/inset.
    if (GLOBE in adjust or INSET in adjust) and not list(eye_pairs(working_views, after, GLOBE)):
        gaze_has_iris = any(
            v.get("fit_gaze")
            and any(
                (side + "虹膜心") in v["targets"] and v["targets"][side + "虹膜心"][2] == "observed"
                for side in ("左", "右")
            )
            for v in working_views
        )
        if gaze_has_iris:
            raise LoomCastError(
                COUPLING_VIOLATION,
                "开启 fit_gaze 的视图不能参与眼球半径比或球心后退比求解，请补充视线已知的视图",
                hint="请提供未开启 fit_gaze 的已知视线视图，或先固定眼.球半径比与眼.球心后退比。",
            )

    # Stage 3: 眼.球半径比 / 眼.球心后退比 (non-fit_gaze views only)
    result, after, globe_fields = calibrate_eyes(
        result, working_views, after, adjust, report, used, groups=((GLOBE, INSET),)
    )
    # Stage 4: per-view gaze calibration
    working_views, after = calibrate_gaze(result, working_views, after, report, used)
    # Stage 5: 眼.虹膜立体角
    result, after, iris_fields = calibrate_eyes(
        result, working_views, after, adjust, report, used, groups=((IRIS,),)
    )
    fields = globe_fields | iris_fields
    # Stage 6: eyelid closure -> neutral upper/lower -> follow ratios
    for key in (LID_ANGLES[2], *LID_ANGLES[:2], upper, lower):
        result, after = calibrate_lid(key, result, working_views, after, adjust, report, used)

    start, end = eye_snapshot(source_dna, before), eye_snapshot(result, after)
    changed = any(abs(start["width"][s] - end["width"][s]) > 1e-9 for s in start["width"])
    report["eye_calibration"] = dict(before=start, after=end, width_changed=changed, fields=fields)
    if changed and not all(k in fields and fields[k]["fitted"] for k in EYE_FIELDS):
        report["warnings"].append("球面附着后的三维眦距 W 已改变，请复核球半径、球心后退和虹膜。未选调的参数沿用输入值")
    if hair is not True and IRIS not in adjust and fields[IRIS]["evidence"]:
        report["warnings"].append("虹膜边缘本轮仅对照，校准时将眼.虹膜立体角列入 adjust")
    report["active_points"] = len(used) if (params or has_gaze) else len(active)
    if params:
        if report["limits_reached"]:
            report["warnings"].append("达到本轮改量上限，先复核配准与证据　" + "、".join(report["limits_reached"]))
        for key, *_ in params:
            original = source_dna["nodes"].get(key)
            if result["nodes"].get(key) != original:
                report["changes"][key] = dict(before=original, after=result["nodes"][key])
                if original is None:
                    report["changes"][key]["effective_before"] = start["controls"][key]
    for i, (view, work_view, a, b) in enumerate(zip(views, working_views, before, after, strict=True)):
        row = report_view(view, a, b, hair, i in scalp, {n for j, n in used if j == i}, after_view=work_view)
        report["views"].append(row)
        if "crown" in row:
            for metric, label in (("distance_to_segment_px", "颅顶"), ("cap_distance_to_segment_px", "顶截面中心")):
                old, new = row["crown_before"].get(metric), row["crown"].get(metric)
                if new is None:
                    report["warnings"].append(f"视图 {i+1} {label} 在相机深度范围之外")
                elif old is not None and new > old + 1e-5:
                    report["warnings"].append(f"视图 {i+1} {label}离推定区间更远，请复核头高与配准")
        for name, item in row["points"].items():
            if (
                item["used"]
                and b["anchors"][name].get("eye")
                and item["after_px"] is not None
                and item["after_px"] > item["sigma"]
            ):
                report["warnings"].append(f"视图 {i+1} {name} 的位置偏差超过读数误差，请另查眼窝、视线和中心")
            if item["visibility_changed"]:
                report["warnings"].append(f"视图 {i+1} {name} 的遮挡或出框状态变化")
            if item["group"] in ("register", "check") and (item["excluded_before"] or item["excluded_after"]):
                why = item["excluded_after"] or item["excluded_before"]
                report["warnings"].append(f"视图 {i+1} {name} 无法作有效的{item['role']}，{why}")
            elif item["group"] == "check" and item["after_px"] > item["before_px"] + 1e-5:
                report["warnings"].append(f"视图 {i+1} 留出点 {name} 的误差增大，请核对读数精度")
    report["errors_px"] = error_summary(report["views"])
    return report


def _finalize_fit_output(
    workspace: Workspace,
    report: dict,
    views: list[dict],
    out_name: str,
    *,
    render_overlay: bool,
    write_output: bool,
) -> dict:
    overlays: list[dict] = []
    out_dir_str: str | None = None
    report_path_str: str | None = None
    report_sha256: str | None = None

    if write_output:
        with workspace.stage_output(workspace.reports_dir, out_name) as (staging, out_dir):
            if render_overlay:
                from ..render.overlay_renderer import export_fit_overlays
                overlays = export_fit_overlays(views, report, staging)
                for entry in overlays:
                    entry["path"] = str(out_dir / Path(entry["path"]).name)
            write_json(staging / "report.json", report)
        report_path = out_dir / "report.json"
        out_dir_str = str(out_dir)
        report_path_str = str(report_path)
        report_sha256 = file_sha256(report_path)

    suggested_patches = [
        {"key": k, "expected_before": v["before"], "after": v["after"]}
        for k, v in report["changes"].items()
    ]
    visibility_changed = [
        {
            "view": i,
            "point": name,
            "in_frame": pt["in_frame"],
            "blocked_by": pt["blocked_by"],
        }
        for i, row in enumerate(report["views"], 1)
        for name, pt in row["points"].items()
        if pt["visibility_changed"]
    ]
    gaze_after = [
        {"view": i, "gaze": row["gaze_after"]}
        for i, row in enumerate(report["views"], 1)
        if "gaze_after" in row
    ]

    summary = {
        "source": report["source"],
        "calibration": report["calibration"],
        "out_dir": out_dir_str,
        "report_path": report_path_str,
        "report_sha256": report_sha256,
        "overlays": overlays,
        "view_count": len(views),
        "active_points": report["active_points"],
        "adjust": report["adjust"],
        "changes": report["changes"],
        "suggested_patches": suggested_patches,
        "errors_px": report["errors_px"],
        "eye_calibration": report["eye_calibration"],
        "lid_calibration": report["lid_calibration"],
        "gaze_calibration": report["gaze_calibration"],
        "gaze_after": gaze_after,
        "warnings": report["warnings"],
        "limits_reached": report.get("limits_reached", []),
        "visibility_changed": visibility_changed,
    }
    if not write_output:
        summary["report"] = report
    return summary


def fit_check(
    workspace: Workspace,
    dna: str,
    views: list[dict],
    out_name: str,
    *,
    render_overlay: bool = False,
    base_dir: Path | None = None,
    write_output: bool = True,
) -> dict:
    """Read-only baseline check: ignores adjust and fit_gaze, reports errors and exclusions."""
    dna_data, _ = resolve_dna(workspace, dna)
    prepared = prepare_views(workspace, views, base_dir=base_dir)
    for view in prepared:
        view["fit_gaze"] = None
    report = fit_core(dna_data, prepared, {})
    return _finalize_fit_output(
        workspace, report, prepared, out_name, render_overlay=render_overlay, write_output=write_output
    )


def fit_solve(
    workspace: Workspace,
    dna: str,
    views: list[dict],
    adjust: dict[str, float],
    out_name: str,
    *,
    render_overlay: bool = False,
    base_dir: Path | None = None,
    write_output: bool = True,
) -> dict:
    """Run non-destructive 6-stage DNA fitting and write report.json + optional overlays."""
    dna_data, _ = resolve_dna(workspace, dna)
    prepared = prepare_views(workspace, views, base_dir=base_dir)
    report = fit_core(dna_data, prepared, adjust or {})
    return _finalize_fit_output(
        workspace, report, prepared, out_name, render_overlay=render_overlay, write_output=write_output
    )


def fit_gaze(
    workspace: Workspace,
    dna: str,
    views: list[dict],
    out_name: str,
    *,
    distance: float | None = None,
    vergence: bool | None = None,
    render_overlay: bool = False,
    base_dir: Path | None = None,
    write_output: bool = True,
) -> dict:
    """Convenience wrapper: freeze DNA and solve per-view scene.gaze.target from iris centers."""
    if distance is not None:
        try:
            distance = scalar(distance)
        except ValueError as exc:
            raise LoomCastError(VALIDATION_ERROR, f"distance 须为正数: {exc}") from exc
        if distance <= 0:
            raise LoomCastError(VALIDATION_ERROR, "distance 须为正数")
    if vergence is not None and type(vergence) is not bool:
        raise LoomCastError(VALIDATION_ERROR, "vergence 须为布尔值")
    if distance is not None and vergence is True:
        raise LoomCastError(VALIDATION_ERROR, "指定固定 distance 时不能同时开启 vergence")

    fg_setting: bool | dict = True
    if distance is not None:
        fg_setting = {"distance": distance}
    elif vergence is False:
        fg_setting = {"vergence": False}

    raw_views = [deepcopy(v) for v in views]
    for v in raw_views:
        v["fit_gaze"] = fg_setting

    dna_data, _ = resolve_dna(workspace, dna)
    prepared = prepare_views(workspace, raw_views, base_dir=base_dir)
    report = fit_core(dna_data, prepared, {})
    return _finalize_fit_output(
        workspace, report, prepared, out_name, render_overlay=render_overlay, write_output=write_output
    )
