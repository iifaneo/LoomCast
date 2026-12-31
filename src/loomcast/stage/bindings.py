"""Compile the shipped jaw hinges to small binary deformation tables at build time.

Each moving landmark rotates around a single axis. All links are affine
combinations of landmarks. Their vertices therefore have exactly the form
  p(t) = center + cos(t) * radius + sin(t) * (axis x radius).
Two different nonzero rotations determine center and radius. A separate
neutral curve set is essential: the lips join and the head midline merges
only at zero. The build checks the identities at two independent angles.
"""
from __future__ import annotations

from copy import deepcopy
from math import cos, dist, hypot, radians, sin
from struct import Struct

from ..core.details import available
from ..core.guide_styles import GUIDE_LAYERS
from ..core.projection import _make_projector
from ..core.space import add, compose, cross, rotate, rotation, scale, sub
from .portable import HEADER, canvas_geometry, encode


def _records(cache):
    result = []
    names = list(cache.styles.data["pens"])
    for stroke in cache.world_strokes:
        style = (GUIDE_LAYERS.index(stroke["layer"]), names.index(stroke["pen"]), 0)
        result.append((stroke["part"], style, stroke["world"]))
    return result


def _same(a, b, tolerance=1e-12):
    if len(a) != len(b):
        return False
    return all(abs(x-u) <= tolerance and abs(y-v) <= tolerance and abs(z-w) <= tolerance
               for (x, y, z), (u, v, w) in zip(a, b, strict=True))


def _blocks(neutral, open_rows):
    """Map each neutral curve to its replacement(s), retaining drawing order."""
    j = 0
    for i, (name, style, points) in enumerate(neutral):
        if j >= len(open_rows) or (name, style) != open_rows[j][:2]:
            raise ValueError(f"Missing source stroke {name} after opening the jaw")
        start = j
        j += 1
        if i+1 < len(neutral):
            while j < len(open_rows) and open_rows[j][:2] != neutral[i+1][:2]:
                j += 1
        else:
            j = len(open_rows)
        other = open_rows[start][2]
        if j == start+1 and _same(points, other, 0.):
            continue
        yield i, start, j


def _neck(projector, indices):
    """Keep the portrait neck's height sections, socket and muscle endpoints."""
    neck = projector.neck
    form = neck.form
    profile = form.profile
    levels = []
    for path in projector.model["neck"]["sections"].values():
        (t0, h, z0), (t1, end, z1) = projector.nodes.value(path)
        if t0 != -180 or t1 != 180 or h != end or z0 or z1:
            raise ValueError("Built-in neck rings require horizontal sections")
        levels.append(h)
    if len(levels) != 2 or len(indices) != 7:
        raise ValueError("Incomplete built-in neck guides")
    design = projector.model["neck"]
    anchors = projector.tree.anchors
    socket = anchors[design["origin"]]["world"]
    chest = design["chest_offset"]
    offset = sub(anchors[chest["target"]]["world"], anchors[chest["origin"]]["world"])
    return dict(
        ids=indices, socket=socket, origin=form.frame.origin, radii=form.radii,
        offset=offset, levels=levels, bottom=neck.bottom, top=neck.top,
        heights=profile._heights, rows=[row[1:] for row in profile._rows], slopes=profile._tangents,
    )


def _pose(state, dna, neutral):
    """Classify rigid strokes and the few links crossing a joint at build time.

    This is done on unprojected, double-precision vertices. Do not assume that
    a pen, layer or drawing index belongs to a specific body part.
    """
    p, _, _ = _make_projector(*state["size"], state["scene"], dna, compact_preview=True)
    head = p.tree.forms["Head"].frame
    pivot = p.tree.anchors["HeadRoot"]["world"] if p.neck is None else head.origin
    neck = p.model.get("neck", {}).get("guides", [])
    target = deepcopy(state)
    angles = [23., 14., 29.]
    target["scene"]["pose"]["Head"]["rotation"] = angles
    changed = _records(canvas_geometry(target, dna))
    transform = compose(rotation(angles), tuple(zip(*head.rows)))
    rigid, linked, special = [], [], []
    for i, ((name, style, points), (other, ink, after)) in enumerate(zip(neutral, changed, strict=True)):
        if name != other or style != ink:
            raise ValueError("Stroke order changed during head rotation")
        if name in neck:
            special.append(i)
            continue
        if name.endswith("EyeballRing"):
            rigid.append(i)
            continue
        if _same(points, after):
            continue
        placed = [add(rotate(transform, sub(point, pivot)), pivot) for point in points]
        if _same(placed, after):
            rigid.append(i)
            continue
        if len(points) != 73 or name not in ("LeftNeckMuscle", "RightNeckMuscle"):
            raise ValueError(f"Unknown head joint connection {name}")
        free = [dist(p, q) < 1.e-12 for p, q in zip(placed[::24], after[::24], strict=True)]
        rebuilt = [placed[k*24] if moved else points[k*24] for k, moved in enumerate(free)]
        if not _same(rebuilt, after[::24]):
            raise ValueError(f"Cannot locate head joint {name}")
        linked.append([i, free])
    return dict(pivot=pivot, basis=head.rows, rigid=rigid, links=linked,
                neck=_neck(p, special) if p.neck else None)


def write_bindings(path, state, dna, base):
    from .print_data import write_print_data
    write_print_data(path.with_suffix(".lcp"), state, dna, base)
    write_details(path.with_suffix(".lcd"), state)
    if not base.motion:
        return
    scene = deepcopy(state)
    neutral = _records(base)
    eye = base.motion[0]
    axis = scale(eye["across"], 1 if eye["side"] == "Right" else -1)
    if abs(hypot(*axis)-1.) > 1.e-12:
        raise ValueError("Jaw axis must be a unit vector")

    def at(angle):
        scene["scene"]["pose"]["Jaw"] = {"rotation": [angle, 0, 0]}
        return _records(canvas_geometry(scene, dna))

    samples = [at(angle) for angle in (10., 40., .125, 32.75)]
    a, b, *checks = map(radians, (10., 40., .125, 32.75))
    dc, ds = cos(b)-cos(a), sin(b)-sin(a)
    blocks, raw = [], bytearray()
    vertex = Struct("<6d")
    ca, sa = cos(a), sin(a)
    verify = [(cos(t), sin(t)) for t in checks]
    divisor = dc*dc+ds*ds
    for index, start, end in _blocks(neutral, samples[0]):
        curves = []
        for j in range(start, end):
            name, style, first = samples[0][j]
            if any(s[j][:2] != (name, style) or len(s[j][2]) != len(first) for s in samples[1:]):
                raise ValueError(f"Discontinuous jaw stroke {name}")
            # Encode moving vertices one at a time. These tiny 3D operations
            # need neither a dense array for every stroke nor a BLAS runtime.
            curves.append([*style, len(first)])
            for k, point in enumerate(first):
                delta = sub(samples[1][j][2][k], point)
                across = cross(axis, delta)
                radius = tuple((dc*d-ds*r)/divisor for d, r in zip(delta, across, strict=True))
                tangent = cross(axis, radius)
                center = sub(sub(point, scale(radius, ca)), scale(tangent, sa))
                for sample, (ct, st) in zip(samples[2:], verify, strict=True):
                    predicted = add(add(center, scale(radius, ct)), scale(tangent, st))
                    if not _same((sample[j][2][k],), (predicted,)):
                        raise ValueError(f"Jaw rotation violates the hinge constraint for {name}")
                raw.extend(vertex.pack(*center, *radius))
        blocks.append([index, curves])
    meta = encode({"axis": axis, "blocks": blocks, "pose": _pose(state, dna, neutral)})
    with path.open("wb") as stream:
        stream.write(HEADER.pack(b"LCJ2", len(meta), len(neutral)))
        stream.write(meta)
        stream.write(raw)


def write_details(path, state):
    """Keep valid group names for old scenes. Anchor coordinates live in the print table."""
    path.write_bytes(encode({"groups": available(state["scene"]["model"])}))
