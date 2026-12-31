"""Digital Node Archives. One self-contained, pose-independent JSON per person."""
from math import asin, pi, sin
from pathlib import Path

from . import identifiers
from .validation import child, keys, read_json, slug
from .eyes import SOLID_ANGLE, eye_dimensions
from .lids import LID_ANGLES, LID_PINS, lid_controls
from .solids import Profile
from .space import scalar, vector

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets"
BUILTIN_DNA_DIR = ASSETS_DIR / "dna"
NODE_FIELDS_PATH = ASSETS_DIR / "schema" / "node_fields.json"

FIELDS = read_json(NODE_FIELDS_PATH)
OPTIONAL_NODES = frozenset(
    name for kind, group in FIELDS.items() if kind.startswith("optional_")
    for name in group
)
NODE_NAMES = frozenset(name for group in FIELDS.values() for name in group) - OPTIONAL_NODES
ANGULAR_FIELDS = frozenset((*LID_ANGLES, SOLID_ANGLE))
LEGACY_EYES = frozenset("Eye."+k for k in LID_PINS)
FORMAT = "Digital Node Archive"


def required_fields(nodes):
    """Legacy eyelid controls are read as one group."""
    if nodes.keys().isdisjoint(LID_ANGLES) and not LEGACY_EYES.isdisjoint(nodes):
        return (NODE_NAMES - set(LID_ANGLES)) | LEGACY_EYES
    return NODE_NAMES


def validate_dna(data, name):
    keys(data, {"format", "version", "character", "description", "references",
                "calibration", "detail_version", "nodes"})
    if data.get("format") != FORMAT or any(type(data.get(k)) is not int or data[k] != 1
                                           for k in ("version", "detail_version")):
        raise ValueError("Digital Node Archive and detail data must both use version 1")
    if data.get("character") != slug(name):
        raise ValueError(f"DNA character must be {name}")
    if data.get("calibration") not in ("uncalibrated", "calibrated"):
        raise ValueError("DNA calibration must be uncalibrated or calibrated")
    if "description" in data and not isinstance(data["description"], str):
        raise ValueError("DNA description must be text")
    refs = data.get("references")
    if not isinstance(refs, list) or any(not isinstance(r, str) or not r.strip() for r in refs):
        raise ValueError("DNA references must be a list of sources")
    if data["calibration"] == "calibrated" and not refs:
        raise ValueError("Calibrated DNA requires measurement sources in references")
    nodes = data.get("nodes")
    if not isinstance(nodes, dict):
        raise ValueError("DNA nodes must be an object")
    required = required_fields(nodes)
    allowed = required | OPTIONAL_NODES
    keys(nodes, allowed)
    missing = required - nodes.keys()
    if missing:
        raise ValueError("Missing DNA nodes " + ", ".join(sorted(missing)))
    for field_type, names in FIELDS.items():
        kind = field_type.removeprefix("optional_")
        for key in names:
            if key not in nodes:
                continue
            value = nodes[key]
            try:
                if kind == "scalar":
                    scalar(value)
                elif kind in ("vector2", "vector3"):
                    v = vector(value, int(kind[-1]))
                    if (key.endswith(".SemiAxes") or key == "Head.CranialWidthDepth") and min(v) <= 0:
                        raise ValueError("Semi-axes must be positive")
                    if key == "Head.JawAngle" and not -1 <= v[1] <= 1:
                        raise ValueError("Jaw angle section height must be in [-1, 1]")
                elif not isinstance(value, list) or len(value) < 2:
                    raise ValueError("Provide an array of sections or path points")
                elif kind == "profile":
                    Profile(value)
                else:
                    for row in value:
                        vector(row)
            except ValueError as error:
                raise ValueError(f"Invalid DNA node {key}. {error}") from error
    if nodes["Head.RearDepthRatio"] <= 0 or not 0 < nodes["Head.SideCut"] < 1:
        raise ValueError("RearDepthRatio must be positive and SideCut must be in (0, 1)")
    if any(not -1 < nodes[k] < 1 for k in ("Finger.JointHeight", "Finger.DistalJointHeight")):
        raise ValueError("Finger joint planes must lie between the two end faces")
    eye_dimensions(nodes.__getitem__)
    lid_controls(nodes.__getitem__, nodes)
    return data


def import_nodes(nodes) -> list[str]:
    """Convert retired fields in the working copy only. Return list of migrated/dropped keys."""
    migrated: list[str] = []
    for retired in ("Head.JawCorner", "Head.JawBase"):
        if retired in nodes:
            nodes.pop(retired)
            migrated.append(f"removed:{retired}")
    if "Eye.IrisRadiusRatio" in nodes and SOLID_ANGLE not in nodes:
        r = scalar(nodes.get("Eye.RadiusRatio"))
        iris = scalar(nodes.pop("Eye.IrisRadiusRatio"))
        if not 0 < iris < r:
            raise ValueError("The legacy iris radius must be positive and smaller than the eyeball radius")
        nodes[SOLID_ANGLE] = 4*pi*sin(.5*asin(iris/r))**2
        migrated.append("converted:Eye.IrisRadiusRatio->Eye.IrisSolidAngle")
        for old in ("Eye.PupilSolidAngle", "Eye.PupilRadiusRatio", "Eye.PupilVerticalRadiusRatio"):
            if old in nodes:
                nodes.pop(old)
                migrated.append(f"removed:{old}")
    return migrated


def load_dna_file(path: Path | str, name: str | None = None) -> dict:
    data = identifiers.archive(read_json(path))
    name = identifiers.character(name)
    nodes = data.get("nodes") if isinstance(data, dict) else None
    if isinstance(nodes, dict):
        import_nodes(nodes)
    if name is None and isinstance(data, dict):
        name = data.get("character")
    return validate_dna(data, name)


def builtin_catalog() -> list[str]:
    return [p.stem for p in sorted(BUILTIN_DNA_DIR.glob("*.json")) if p.is_file()]


def load_builtin_dna(name: str) -> dict:
    name = identifiers.character(name)
    path = child(BUILTIN_DNA_DIR, slug(name) + ".json")
    if not path.is_file():
        raise ValueError(f"Unknown built-in DNA template {name}")
    return load_dna_file(path, name)


class Nodes:
    """A model's scratch table, with derived mirror points and usage tracking."""
    def __init__(self, dna):
        self.values = dna["nodes"].copy()
        self.details = dna.get("detail_version") == 1
        self.used = set()

    def value(self, name):
        if name not in self.values:
            raise ValueError(f"Cannot project without DNA node {name}")
        self.used.add(name)
        return self.values[name]

    def point(self, key):
        return vector(self.value(key))
