"""Measurements for saved and current projections. Never fit or alter a point here."""
from math import atan2, degrees, dist

from .space import EPS, dot, sub, unit


def chord_metrics(anchors, side, up=(0., -1.)):
    """Report screen roll separately from signed lid heights in the eye's own frame."""
    def xy(name):
        return anchors[side + name]["screen"]

    a, b = xy("内眦"), xy("外眦")
    if not a or not b or dist(a, b) < EPS:
        return None
    dx, dy = unit(sub(b, a))
    sign = 1 if side == "右" else -1
    normal = (dy * sign, -dx * sign)
    if dot(normal, up) < 0:
        normal = (-normal[0], -normal[1])

    def height(name):
        return dot(sub(xy(name), a), normal) if xy(name) else None

    return dict(span_px=dist(a, b), tilt_deg=degrees(atan2(-dy, sign * dx)),
                upper_px=height("上睑峰"), lower_px=height("下睑低点"),
                width=dist(anchors[side+"内眦"]["world"], anchors[side+"外眦"]["world"]))


def summary(projection):
    """Use only positions.json data. A clear pin alone is not proof of an open nostril."""
    pins = projection["anchors"]
    if not all(side+"上睑峰" in pins for side in "左右"):
        raise ValueError("需要含头和眼睑定位的投影")
    face = projection.get("face", {})
    result = {}
    for side in "左右":
        opening = face.get("openings", {}).get(side, {})
        ear = projection["cranium"][side+"侧削心"]["screen"]
        root = pins[side+"耳根"]["screen"]
        result[side] = dict(chord=opening.get("chord", chord_metrics(pins, side)),
                            ear_dy_px=root[1]-ear[1] if root and ear else None,
                            nostril_blockers=pins[side+"鼻孔"]["blocked_by"],
                            iris_bottom_blockers=pins[side+"虹膜下"]["blocked_by"])
        if opening:
            result[side].update(pitch_deg=opening["pitch_deg"],
                                openness=opening["openness"], facing=opening["facing"],
                                depth_to_width=opening["depth_to_width"],
                                inner_blockers=pins[side+"内眦"]["blocked_by"],
                                outer_blockers=pins[side+"外眦"]["blocked_by"],
                                iris_blockers=pins[side+"虹膜心"]["blocked_by"])
            if "visibility" in opening:
                result[side].update(visibility=opening["visibility"], exposed=opening["exposed"])
            if "planes" in opening:
                eye = projection["eyes"]["spheres"][side]
                result[side].update(planes=opening["planes"], corners=opening["corners"],
                                    iris=eye.get("iris"), grid=opening.get("grid"), edges=opening.get("edges"),
                                    equator_heights=opening.get("equator_heights"),
                                    ear=face["ears"][side])
        if "nostrils" in face:
            result[side]["nostril"] = face["nostrils"][side]
    a, b = (pins[side+"内眦"]["screen"] for side in "左右")
    measures = dict(eyes=result, inner_distance_px=dist(a,b) if a and b else None,
                    chin=pins["颏点"]["screen"])
    if "fixation" in face:
        measures["fixation"] = face["fixation"]
    if "outline" in face:
        outline = face["outline"]
        measures["outline"] = dict(base=pins[outline["base"]]["screen"],
                                    lowest=pins.get(outline.get("lowest"),{}).get("screen"),
                                    source=outline.get("lowest_source"))
    return measures
