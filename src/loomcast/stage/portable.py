"""Wire format shared with the small Win32 stage. Never deserialize executable objects."""
from __future__ import annotations

import json
import struct
import sys
from array import array
from itertools import chain
from pathlib import Path
from types import SimpleNamespace

from ..core.dna import builtin_catalog, load_builtin_dna
from ..core.eyes import eye_side
from ..core.guide_styles import GUIDE_LAYERS, VIEW_PROFILES, load_guide_styles, resolve_display_filters
from ..core.projection import _make_projector
from ..core.space import ANGLES
from .state import DEFAULT_FOV, StageManager

HEADER = struct.Struct("<4sII")
RECORD = struct.Struct("<IBBBB")
MAGIC = b"LC04"
MAX_META = 4 * 1024 * 1024
MAX_RECORDS = 16384
MAX_POINTS = 1_000_000


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def canvas_geometry(state, dna):
    """Produce the world curves only. No editor buffers or array framework."""
    projector, _, _ = _make_projector(*state["size"], state["scene"], dna, compact_preview=True)
    projector.guides(interactive=True, occlusion_mode="full", record_world=True, skip_2d=True)
    eyes = {"spheres": projector.eyes.spheres} if projector.eyes else None
    return SimpleNamespace(styles=projector.styles, world_strokes=projector.world_strokes,
                           _eye_ctx=eyes,
                           motion=_eye_motion(projector) if eyes else [])


def _eye_motion(projector):
    """Preserve the desktop cache's second attachment pass for camera-tracking eyes."""
    from ..core.eyes import EyeStudy
    from ..core.projection import _EyeCacheProxy
    base = projector.tree
    anchors = {name: dict(a) for name, a in base.anchors.items()
               if not a.get("eye") and a.get("detail") != "Eyelids"}
    tree = SimpleNamespace(forms=base.forms, joints=base.joints, anchors=anchors, nodes=base.nodes)
    proxy = _EyeCacheProxy(projector.camera, tree, projector.jaw, base.nodes, projector.styles)
    expression = {side + "EyeOpenness": lid.openness for side, lid in projector.eyes.openings.items()}
    follow = EyeStudy(proxy, {}, expression)
    specs = _attachment(projector, projector.eyes)
    for item, other in zip(specs, _attachment(projector, follow), strict=True):
        item["tracking"] = other
    return specs


def _attachment(projector, eyes):
    """The native orbit needs only the attachment frame and indices of moving curves."""
    from ..core.lids import neutral_angles
    from ..core.space import add, mix, scale
    nodes = projector.nodes
    angles = neutral_angles(nodes.value, nodes.values)
    curves = {item["part"]: i for i, item in enumerate(projector.world_strokes)}
    motion = []
    for side, lid in eyes.openings.items():
        lids = ["UpperLid", "LowerLid"] if lid.openness else ["ClosedEye", "ClosedEye"]
        names = ["IrisRing", "VisualAxis", "EyeMeridian"]
        names.extend(name + suffix for name in lids for suffix in ("HeightArc", "InnerLine", "OuterArc"))
        pos, height, depth = nodes.point("Eye.LidCrease")
        crease = add(mix(lid.inner, lid.outer, pos),
                     add(scale(lid.up, height*lid.width), scale(lid.front, depth*lid.width)))
        motion.append(dict(
            side=side, center=lid.center, radius=lid.radius, iris=eyes.spheres[side]["iris_radius"],
            across=lid.across, up=lid.up, front=lid.front, inner=lid.inner, outer=lid.outer,
            outer_ray=lid.outer_ray, crease=crease,
            angles=angles, gain=list(eyes.controls[1:]), openness=lid.openness,
            equator=curves.get(side+"EyeballEquator", -1), ring=curves.get(side+"EyeballRing", -1),
            strokes=[curves.get(side+name, -1) for name in names],
        ))
    return motion


def write_packet(stream, payload, cache=None):
    """Write a small JSON state followed by unboxed little-endian 3D polylines.

    The two apparent contours of the eyeballs rotate with the camera. Their
    records carry the center and radius, not a view-dependent approximation.
    """
    count = 0
    if cache is not None:
        styles = cache.styles
        names = list(styles.data["pens"])
        payload = {
            **payload,
            "pens": [dict(name=n, **styles.pen(n)) for n in names],
            "layers": list(GUIDE_LAYERS),
            "motion": getattr(cache, "motion", []),
        }
        count = len(cache.world_strokes)
    meta = encode(payload)
    if len(meta) > MAX_META or count > MAX_RECORDS:
        raise ValueError("Canvas data is too large")
    stream.write(HEADER.pack(MAGIC, len(meta), count))
    stream.write(meta)
    if cache is None:
        return
    total = 0

    def record(item, layer, kind, points):
        nonlocal total
        total += 65 if kind == 4 else len(points)
        if total > MAX_POINTS or (kind == 0 and len(points) < 2):
            raise ValueError("Invalid canvas point count")
        pts = array("d", chain.from_iterable(points))
        if len(pts) != 3 * len(points) or not all(-1e15 < v < 1e15 for v in pts):
            raise ValueError("Invalid canvas coordinates")
        if sys.byteorder != "little":
            pts.byteswap()
        stream.write(RECORD.pack(len(points), GUIDE_LAYERS.index(layer), names.index(item["pen"]), kind, 0))
        stream.write(pts)

    for s in cache.world_strokes:
        if s["part"] in ("LeftEyeballRing", "RightEyeballRing") and len(s["world"]) == 65 and cache._eye_ctx:
            eye = cache._eye_ctx["spheres"][eye_side(s["part"])]
            record(s, s["layer"], 4, [eye["center"], (eye["radius"], 0., 0.)])
        else:
            record(s, s["layer"], 0, s["world"])


def read_request(stream):
    head = stream.read(HEADER.size)
    if len(head) != HEADER.size:
        raise ValueError("Incomplete window state")
    magic, length, count = HEADER.unpack(head)
    if magic != MAGIC or length > MAX_META or count:
        raise ValueError("Invalid window state")
    raw = stream.read(length)
    if len(raw) != length or stream.read(1):
        raise ValueError("Incomplete window state")
    try:
        request = json.loads(raw.decode("utf-8"))
        # Reject non-finite numbers (including overflow), unpaired surrogates
        # and deeply nested inputs before handing any state to the editor.
        encode(request)
        stack = [(request, 0)]
        while stack:
            item, depth = stack.pop()
            if depth >= 64:
                raise ValueError("Window state exceeds the nesting limit")
            if isinstance(item, (dict, list)):
                values = item.values() if isinstance(item, dict) else item
                stack.extend((v, depth + 1) for v in values if isinstance(v, (list, dict)))
    except RecursionError as exc:
        raise ValueError("Window state exceeds the nesting limit") from exc
    if not isinstance(request, dict):
        raise ValueError("Invalid window state")
    return request


def cacheable(state, resident=None):
    """Hand back orbit views when the parent can reconstruct every active mask."""
    scene = state["scene"]
    if "lens" not in scene["camera"]:
        return False
    if state["occlusion_mode"] == "full":
        return True
    # Only accept occlusion for templates whose ray bodies were verified by
    # the parent. The editor can still move the camera or toggle displays.
    if not resident or state["dna"] != resident["dna"]:
        return False
    base = resident["scene"]
    return {k: v for k, v in scene.items() if k != "camera"} == {
        k: v for k, v in base.items() if k != "camera"
    }


def word_ranges():
    """Ranges accepted by Python's Unicode alnum predicate for portable filenames."""
    ranges = []
    for value in range(128, 0x110000):
        if chr(value).isalnum():
            if not ranges or ranges[-1][1] + 1 != value:
                ranges.append([value, value])
            else:
                ranges[-1][1] = value
    return ranges


def check_templates():
    """Capture constant DNA controls only. All view-dependent data is recomputed."""
    from ..services.fitting_service import fit_check
    from ..workspace import Workspace

    result = {}
    for name in builtin_catalog():
        state = StageManager(dna=name).snapshot()
        view = dict(scene=state["scene"], size=state["size"], observed={"NoseTip": [0, 0, 1]})
        template = fit_check(Workspace(Path.cwd()), name, [view], "check", write_output=False)
        report = template["report"]
        for field in ("active_points", "errors_px", "warnings", "eye_calibration", "lid_calibration"):
            del template[field]
        del report["active_points"], report["errors_px"], report["views"]
        result[name] = template
    return result


def validate_calibration_catalog(directory):
    """Reject stale/mistyped menu entries, including a mismatched packaged catalog."""
    from .calibration_options import COMMON_LANDMARKS
    from ..core.details import available

    choices = json.loads((Path(directory) / "calibration.json").read_text("utf-8"))["landmarks"]
    if choices != COMMON_LANDMARKS or len(set(choices)) != len(choices):
        raise ValueError("Calibration menu differs from the shared catalog or has duplicate names")
    for template in builtin_catalog():
        dna = load_builtin_dna(template)
        state = StageManager(dna=template, lens="orthographic").snapshot()
        scene = state["scene"]
        scene["camera"]["yaw"] = 0
        for details in ([], available("portrait")):
            scene["detail_marks"] = details
            projector, _, _ = _make_projector(*state["size"], scene, dna)
            anchors = projector.fitting_pins(choices)["anchors"]
            missing = set(choices).difference(anchors)
            if missing:
                raise ValueError(f"Unknown calibration landmarks in {template} · {sorted(missing)}")


def build_catalog(directory):
    """Compile the shipped templates with the very same cache builder as the editor."""
    import io
    from .bindings import write_bindings
    from .calibration_options import ADJUST_PRESETS, COMMON_LANDMARKS
    from ..core.details import available
    from ..core.guide_styles import OCCLUSION_MODES
    from ..core.projection import compile_projection
    from ..core.validation import fingerprint

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    index = {}
    number = 0
    for name in builtin_catalog():
        dna = load_builtin_dna(name)
        for model in ("portrait", "hand", "half_body", "full_body"):
            # Share identical geometry without rounding world positions.
            blobs = {}
            for lens in ANGLES:
                stage = StageManager(dna=name, model=model, lens=lens)
                state = stage.snapshot()
                cache = canvas_geometry(state, dna)
                stream = io.BytesIO()
                write_packet(stream, {}, cache)
                data = stream.getvalue()
                if data not in blobs:
                    number += 1
                    blobs[data] = number
                    (directory / f"{number}.lcg").write_bytes(data)
                    write_bindings(directory / f"{number}.lcj", state, dna, cache)
                # Reference fingerprints disambiguate symmetric orthographic
                # arcs and signed zero at the clip planes on each platform.
                hashes = []
                for mode in OCCLUSION_MODES:
                    ir, _ = compile_projection(*state["size"], state["scene"], dna, occlusion_mode=mode)
                    hashes.append(fingerprint(ir))
                camera = state["scene"].pop("camera")
                del state["updated_at"], state["camera_summary"], state["focal_mm"]
                entry = index.setdefault(name, {}).setdefault(model, {"state": state, "lenses": {}})
                entry["lenses"][lens] = [blobs[data], camera]
                entry.setdefault("fingerprints", {})[lens] = hashes
    def write_catalog(name, value):
        (directory / name).write_text(
            json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")),
            encoding="utf-8",
        )

    write_catalog("check.json", check_templates())
    write_catalog("calibration.json", {
        "landmarks": COMMON_LANDMARKS,
        "adjust": [[k, json.dumps(v, ensure_ascii=False)] for k, v in ADJUST_PRESETS.items()],
    })
    validate_calibration_catalog(directory)
    write_catalog("word.json", word_ranges())
    write_catalog("index.json", index)
    write_catalog("controls.json", {
        "templates": list(index),
        "details": {name: available(name) for name in ("portrait", "hand", "half_body", "full_body")},
        "lens_names": list(ANGLES),
        "lens_angles": {name: [float(yaw), float(pitch)] for name, (yaw, pitch) in ANGLES.items()},
        "profile_labels": [[k, v["label"]] for k, v in load_guide_styles()["view_profiles"].items()],
        "lenses": {name: DEFAULT_FOV.get(name, 34.) for name in ANGLES},
        "profiles": {name: resolve_display_filters(view_profile=name)["pen_visibility"]
                     for name in VIEW_PROFILES},
    })
    return number
