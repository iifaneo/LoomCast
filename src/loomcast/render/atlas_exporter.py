"""Offline single-file HTML landmark atlas exporter (zero Krita or Qt dependencies)."""
import json
from math import dist
from pathlib import Path

from ..core.construction import Construction
from ..core.eyes import SOLID_ANGLE
from ..core.lids import LID_ANGLES, LID_CONTROLS, LID_PINS, lid_controls
from ..core.models import Builder
from ..core.projection import compile_projection
from ..core.space import Camera
from ..core.validation import file_sha256, write_text_atomic
from ..errors import CONFLICT_OR_EXISTS, VALIDATION_ERROR, LoomCastError

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets" / "atlas"
ATLAS_SIZE = (1000, 1200)
ATLAS_ANGLES = {"Front": 0, "Oblique": 40, "Profile": 90, "RearOblique": 145}

GUIDES = {
    "Head.CranialWidthDepth": ["MedianCircle", "CoronalRing", "BrowEquator"],
    "Head.SideCut": ["LeftSideCutCircle", "RightSideCutCircle"],
    "Head.RearDepthRatio": ["RearMidlineArc", "RearCrownArc", "PostauricularArc"],
    "Head.EarRoot": ["EarAxis", "LeftEarBlock", "RightEarBlock"],
    "Head.JawAngle": [side + k for side in ("Left", "Right") for k in ("PreauricularPlane", "LateralCheek")],
    "Ear.SemiAxes": ["LeftEarBlock", "RightEarBlock"],
    "Ear.Tragus": [side + k for side in ("Left", "Right") for k in ("EarBlock", "PreauricularPlane")],
    "Head.InnerCanthus": [side + k + "InnerLine" for side in ("Left", "Right") for k in ("UpperLid", "LowerLid")],
    "Head.OuterCanthus": [side + k + "OuterArc" for side in ("Left", "Right") for k in ("UpperLid", "LowerLid")],
    "Head.EyeSocket": [side + k for side in ("Left", "Right") for k in ("EyeballRing", "EyeballEquator", "EyeMeridian")],
    "Eye.RadiusRatio": [side + k for side in ("Left", "Right") for k in ("EyeballRing", "EyeballEquator", "EyeMeridian")],
    "Eye.OuterCanthusDepthRatio": [side + k + "OuterArc" for side in ("Left", "Right") for k in ("UpperLid", "LowerLid")],
    **{
        "Eye." + k + s: [side + name for side in ("Left", "Right") for name in (k + "HeightArc", k + "InnerLine", k + "OuterArc", "EyeMeridian")]
        for k in ("UpperLid", "LowerLid")
        for s in ("FollowRatio", "PlaneAngle")
    },
    "Eye.ClosedPlaneAngle": [side + k for side in ("Left", "Right") for k in ("ClosedEyeHeightArc", "ClosedEyeInnerLine", "ClosedEyeOuterArc", "EyeMeridian")],
    SOLID_ANGLE: ["LeftIrisRing", "RightIrisRing"],
    "Neck.UpperSectionRing": ["NeckUpperSectionRing"],
    "Torso.SectionRing": ["MidNeckRing"],
    **{"Head." + k: ["Head·Head." + k] for k in ("Midline", "EyeRing", "NoseBaseRing")},
}

RELATED = {
    "Head.SemiAxes": "Crown, BothTemple, Chin, Occiput, ChinBottom, LowestFacePoint",
    "Head.CranialWidthDepth": "CranialCenter",
    "Head.RearDepthRatio": "RearCrown, Occiput, OcciputBase, BothSkullBehindEar, BothCrownSide",
    "Ear.SemiAxes": "BothEarTop, BothEarlobe, BothTragus, BothEarBack",
    "Center": "BothEarRoot",
    "Neck.SkullBase": "HeadRoot",
    "Neck.SemiAxes": "HeadRoot, NeckRoot, FrontNeck, Suboccipital",
    "Neck.UpperSectionRing": "BothNeckMuscleLine·NeckUpperSectionRing",
    "Torso.SectionRing": "BothNeckMuscleLine·MidNeckRing",
    "Ribcage.SemiAxes": "SternalNotch, NeckRoot",
    "Ribcage.NeckNotch": "NeckRoot",
    "Ribcage.SternalNotch": "SternalNotch",
    "Eye.RadiusRatio": "BothEyeballCenter, BothIrisCenter",
    "Eye.OuterCanthusDepthRatio": "BothInnerCanthus, BothOuterCanthus",
    "Eye.UpperLidFollowRatio": "BothUpperLidPeak, BothLidCrease",
    "Eye.LowerLidFollowRatio": "BothLowerLidLow",
    SOLID_ANGLE: "BothIrisLeft, BothIrisRight, BothIrisTop, BothIrisBottom",
}


def _expand(names: str):
    for name in names.split(", "):
        if name.startswith("Both"):
            yield "Left" + name.removeprefix("Both")
            yield "Right" + name.removeprefix("Both")
        else:
            yield name


def glossary() -> tuple[dict, dict, dict]:
    fields: dict = {}
    units: dict = {}
    levels: dict = {"Head": {}, "Neck": {}}
    notes: dict = {}
    group = ""
    text = (ASSETS_DIR / "landmarks.md").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("## "):
            group = line[3:]
        if not line.startswith("| "):
            continue
        cells = [c.strip().replace("`", "").replace("**", "") for c in line.strip("|").split("|")]
        label = cells[0]
        if len(cells) == 4 and line.startswith("| `"):
            _, name, kind, body = cells
            if label in fields:
                raise ValueError(f"Duplicate field {label}")
            unit = kind.split(" · ")[0].removesuffix(" path")
            is_path = label in GUIDES and label not in RELATED and name in GUIDES[label]
            pins = [] if label.endswith(".Section") or is_path else list(_expand(RELATED.get(label, name)))
            fields[label] = dict(
                group=group,
                key=label,
                name=name,
                kind=kind,
                body=body,
                unit=units.get("Box" if unit.lower().endswith("box") else unit, ""),
                paths=GUIDES.get(label, []),
                related=label in RELATED,
                pins=pins,
            )
        elif group == "Coordinates and measurements" and len(cells) == 2:
            units[label] = cells[1]
        elif group == "Projection-only points" and label not in ("Derived points", "---") and "…" not in label:
            notes.update({pin: cells[1] for pin in _expand(label)})
        elif label and label[0] in "−0123456789":
            levels["Head" if group.startswith("Head") else "Neck"][float(label.replace("−", "-"))] = cells[1]
    return fields, levels, notes


def archive_fields(fields: dict, nodes: dict) -> dict:
    """Keep the actual stored keys on a legacy archive, without converting any values."""
    if LID_ANGLES[0] in nodes:
        return fields
    pins = dict(zip(LID_ANGLES, LID_PINS, strict=True))
    result = {}
    for key, item in fields.items():
        if key in pins:
            key = "Eye." + pins[key]
            item = dict(
                item,
                key=key,
                kind="Legacy · read-only",
                unit="[Chord position, height ratio, protrusion ratio]",
                body="Legacy projection derives the plane angle from height and eye radius ratios. The original triplet stays read-only.",
            )
        result[key] = item
    return result


def view_for(dna: dict, angle: float, used: set, *, closed: bool = False) -> tuple[dict, dict]:
    w, h = ATLAS_SIZE
    scene = dict(
        version=1,
        model="portrait",
        pose={"Head": {"position": [0, 0, 0]}, "Neck": {"rotation": [0, 0, 0]}},
        camera=dict(lens="orthographic", yaw=angle, target=[0, -0.205, 0], extent=1.78),
    )
    model, nodes = Builder(dna).build("portrait", portrait_neck=True)
    tree = Construction(model["forms"], scene["pose"], nodes)
    # A finite target at socket height keeps the neutral lid pitch exactly zero.
    scene["gaze"] = {"target": [0, tree.anchors["RightEyeSocket"]["world"][1], 25]}
    if closed:
        scene["expression"] = {side + "EyeOpenness": 0 for side in ("Left", "Right")}
    ir, snap = compile_projection(w, h, scene, dna, used_nodes=used)
    p = snap["projection"]
    paths = [
        [
            st["part"],
            st["layer"],
            [[round(x, 1), round(y, 1)] for x, y in st["points"]],
            st["color"],
            st["opacity"],
            st["width"],
        ]
        for st in ir["strokes"]
        if st["layer"] in ("Structure", "Planes")
    ]
    pins = {
        k: [round(t, 2) for t in v["screen"]]
        for k, v in p["anchors"].items()
        if v["screen"] and v.get("detail") != "PlaneSample"
    }
    for name in ("LeftSideCutCenter", "RightSideCutCenter"):
        pins[name] = p["cranium"][name]["screen"]
    cam = Camera.create(snap["camera"], w, h)
    profiles = {}
    for part in ("Head", "Neck"):
        form = tree.forms[part]
        profiles[part] = []
        for y, *_ in dna["nodes"][part + ".Section"]:
            points = [cam.screen(cam.camera(form.world((lon, y, 0), "surface"))) for lon in (-90, 90, 0, 180)]
            profiles[part].append([[round(px, 2), round(py, 2)] for px, py in points])
    eyes = {}
    for side, eye in p["face"]["openings"].items():
        eyes[side] = {key: eye[key] for key in ("equator_heights", "openness", "pitch_deg")}
        a, b = (p["anchors"][name]["world"] for name in eye["corners"])
        eyes[side]["width"] = dist(a, b)
        eyes[side]["iris"] = p["eyes"]["spheres"][side]["iris"]
    roots = {k: v["root"] for k, v in p["cranium"]["hair"].items()}
    return dict(pins=pins, paths=paths, profiles=profiles, eyes=eyes), roots


def portrait(dna: dict, fields: dict, levels: dict) -> dict:
    used: set[str] = set()
    views, closed = {}, {}
    roots = {}
    for name, angle in ATLAS_ANGLES.items():
        views[name], roots = view_for(dna, angle, used)
        closed[name], _ = view_for(dna, angle, used, closed=True)
    nodes = dna["nodes"]
    fields = archive_fields(fields, nodes)
    expected = used | (set(LID_CONTROLS) - nodes.keys())
    if fields.keys() != expected:
        raise ValueError(f"DNA nodes and landmark table differ by {fields.keys() ^ expected}")
    indexed = set(roots.values())
    for key, entry in fields.items():
        if not entry["pins"] and not entry["paths"] and not key.endswith(".Section"):
            raise ValueError(f"No landmarks for {key}")
        indexed.update(entry["pins"])
    for group in (views, closed):
        for name, view in group.items():
            if view["pins"].keys() != indexed:
                raise ValueError(f"Landmarks for {name} disagree with the point index by {view['pins'].keys() ^ indexed}")
    values = {k: nodes.get(k) for k in fields}
    defaults = {
        k: v
        for k, v in zip(LID_CONTROLS, lid_controls(nodes.__getitem__, nodes), strict=True)
        if k not in nodes
    }
    rows = {
        part: [levels[part].get(y, "Use this archive's section heights") for y, *_ in values[part + ".Section"]]
        for part in ("Head", "Neck")
    }
    return dict(
        values=values,
        defaults=defaults,
        views=views,
        closed=closed,
        roots=roots,
        rows=rows,
        legacy=LID_ANGLES[0] not in nodes,
        calibration=dna["calibration"],
    )


def build_atlas_html(dnas: list[dict]) -> tuple[str, dict]:
    """Compile one or more head/neck DNA archives into a standalone offline HTML atlas."""
    if not dnas:
        raise LoomCastError(VALIDATION_ERROR, "Provide at least one DNA archive to generate an atlas")
    try:
        base_fields, levels, notes = glossary()
        fields = archive_fields(base_fields, dnas[0]["nodes"])
        people = {d["character"]: portrait(d, base_fields, levels) for d in dnas}
    except ValueError as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc
    data = json.dumps(
        dict(fields=list(fields.values()), people=people, notes=notes),
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).replace("<", "\\u003c")
    template = (ASSETS_DIR / "atlas.html").read_text(encoding="utf-8")
    html = template.replace("<!--projection-data-->", data)
    pin_count = len(next(iter(people.values()))["views"]["Front"]["pins"])
    meta = {
        "characters": list(people.keys()),
        "field_count": len(fields),
        "angles": list(ATLAS_ANGLES.keys()),
        "coverage": {
            "fields": len(fields),
            "pins_per_view": pin_count,
            "angles": len(ATLAS_ANGLES),
            "legacy": any(p["legacy"] for p in people.values()),
        },
    }
    return html, meta


def export_atlas_html(dnas: list[dict], out_path: Path | str) -> dict:
    """Write a new standalone offline HTML atlas without overwriting existing files."""
    target = Path(out_path)
    if target.exists():
        raise LoomCastError(
            CONFLICT_OR_EXISTS,
            f"Atlas already exists at {target.name}",
            hint="Choose a new out_name to keep the existing atlas.",
            details={"path": str(target)},
        )
    html, meta = build_atlas_html(dnas)
    write_text_atomic(target, html, encoding="utf-8")
    return {
        "path": str(target),
        "sha256": file_sha256(target),
        "bytes": target.stat().st_size,
        **meta,
    }
