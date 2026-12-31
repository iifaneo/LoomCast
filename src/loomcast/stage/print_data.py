"""Compile print-only metadata. Never load these tables during ordinary orbit."""
from copy import deepcopy
from math import dist

from ..core.projection import _make_projector
from ..core.space import IDENTITY
from ..core.validation import fingerprint
from .portable import encode


def _capture(state, dna, angle=0):
    scene = deepcopy(state["scene"])
    if angle:
        scene["pose"]["Jaw"] = {"rotation": [angle, 0, 0]}
    p, _, _ = _make_projector(*state["size"], scene, dna, compact_preview=True)
    p._original_pins = list(p.tree.anchors)
    p._print_intersections = []
    p.guides(record_world=True)
    return p


def _lines(p):
    items = []
    for line, pivots in zip(p.world_strokes, p._print_intersections, strict=True):
        points = line["world"]
        name = line["part"]
        keep = []
        for pivot in pivots:
            i = min(range(len(points)), key=lambda j: dist(points[j], pivot))
            if dist(points[i], pivot) < 1.e-9:
                keep.append(i)
            else:
                # Most contacts are vertices. Other construction contacts may
                # coincide only in projection. Keep these in local 3D.
                keep.append(list(pivot))
        items.append([name, keep])
    boxes = {}
    for name in p.report["boxes"]:
        start = 0
        if name != "HeadBox" and p.eyes:
            start = next(i for i, (part, _) in enumerate(items) if part == "LeftEyeballEquator")
        boxes.setdefault(str(start), []).append(name)
    return dict(lines=items, boxes=boxes)


def _trim_locations(obj):
    for k in ("screen", "depth", "in_frame"):
        obj.pop(k, None)


def _visibility(path, projector, opened):
    """Analytic occluders are loaded only when the artist requests visibility."""
    bodies = []
    for name, form in projector.tree.forms.items():
        body = dict(name=name, kind=form.surface, origin=form.frame.origin,
                    rows=form.frame.rows, radii=form.radii)
        if form.surface == "loft":
            profile = form.profile
            body.update(half=profile.half, heights=profile._heights, values=[r[1:] for r in profile._rows],
                        slopes=profile._tangents, rear=profile.rear_ratio, base=profile.base, center=profile.center)
        bodies.append(body)
    jaw = None if opened is None else dict(pivot=list(opened.jaw.pivot), normal=list(opened.jaw.normal))
    path.with_suffix(".lcv").write_bytes(encode(dict(bodies=bodies, jaw=jaw)))


def _head_attachment(p):
    """Store the original local coordinates before the model is rotated.

    Inverting a rotated template introduces sub-pixel roundoff that can flip
    the medial/lateral eye test exactly on the meridian, or -0 at a clip edge.
    """
    from math import sin
    from ..core.eyes import eye_dimensions
    from ..core.space import vector

    head = p.tree.forms["Head"]
    spec = next(a for a in p.model["forms"] if a["id"] == "Head")
    radii = head.radii
    offset = (0., 0., 0.)
    pivot = head.frame.origin
    basis = IDENTITY
    if "parent" in spec:
        ref = spec["origin"]
        pivot = p.tree.anchors[ref]["world"]
        if spec.get("orientation", "parent") != "world":
            basis = p.tree.socket_rows.get(ref, p.tree.forms[spec["parent"]].frame.rows)
        offset = tuple(-x*r for x, r in zip(p.nodes.point(spec["pivot"]), radii, strict=True))
    local = {}
    for key in ("CranialCenter", "Crown", *[s+k for s in ("Left", "Right") for k in ("EyeSocket", "InnerCanthus", "OuterCanthus")]):
        anchor = spec["anchors"][key]
        local[key] = head.local(p.nodes.point(anchor["param"]), anchor.get("map", "box"))
    width, depth = vector(p.nodes.value("Head.CranialWidthDepth"), 2)
    r, inset, _, alpha = eye_dimensions(p.nodes.value)
    return dict(pivot=pivot, offset=offset, basis=basis, anchors=local, radius=r, inset=inset,
                ratio=p.eyes.controls[0], iris=sin(alpha), width=width, depth=depth, cut=p.nodes.value("Head.SideCut"))


def write_print_data(path, state, dna, cache):
    p = _capture(state, dna)
    report = p.report
    if [s["part"] for s in p.world_strokes] != [s["part"] for s in cache.world_strokes]:
        raise ValueError("Print and canvas strokes differ")
    for key in ("paths", "horizon", "directions"):
        report.pop(key, None)
    for name, form in p.tree.forms.items():
        report["forms"][name] = dict(
            origin=form.frame.origin, axes=[form.world(axis) for axis in IDENTITY], radii=form.radii
        )
    for box in report["boxes"].values():
        for corner in box["corners"]:
            _trim_locations(corner)
    for anchor in report["anchors"].values():
        _trim_locations(anchor)
    for metric in report["measurements"].values():
        for key in ("start", "end", "from_world", "to_world"):
            del metric[key]
    data = dict(lines=_lines(p), report=report, guide_count=len(cache.world_strokes),
                dna=dna, fingerprint=fingerprint(dna), pose=state["scene"]["pose"])
    alternate = None
    if p.eyes:
        data["attachment"] = _head_attachment(p)
        alternate = _capture(state, dna, 15)
        data["alternate"] = _lines(alternate)
        data["alternate"]["planes"] = alternate.report["planes"]
        data["lower"] = [k for k, a in report["anchors"].items() if k != "LowestFacePoint"
                         and dist(a["world"], alternate.report["anchors"][k]["world"]) > 1.e-9]
        data["closed"] = {}
        for side, lid in p.eyes.openings.items():
            lid.openness = 0.
            data["closed"][side] = lid.frame()
        for side in ("Left", "Right"):
            _trim_locations(report["cranium"][side+"SideCutCenter"])
        if "outline" in report["face"]:
            head = p.tree.forms["Head"]
            profile = head.profile
            data["shell"] = dict(heights=profile._heights, rows=[r[1:] for r in profile._rows],
                                 slopes=profile._tangents, posterior=profile.rear_ratio,
                                 base=profile.base, center=profile.center, radii=head.radii,
                                 origin=head.frame.origin, axes=head.frame.rows,
                                 normal=list(alternate.jaw.normal))
            data["candidates"] = [name for name in p._original_pins if name != "LowestFacePoint"]
            del report["anchors"]["LowestFacePoint"]
            report["face"]["outline"] = dict(front="Chin", base="ChinBottom")
    _visibility(path, p, alternate)
    path.write_bytes(encode(data))
