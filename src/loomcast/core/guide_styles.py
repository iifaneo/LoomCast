"""Pure visual style definitions for the 3 guide layers, 9 pens, and 6 view profiles."""
from pathlib import Path
import re

from . import identifiers
from .validation import keys, label, number, read_json

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets"
GUIDE_STYLES_PATH = ASSETS_DIR / "guides" / "guide_styles.json"

GUIDE_LAYERS = ("Perspective", "Structure", "Planes")
GUIDE_PENS = frozenset((
    "Perspective",
    "Guides",
    "BonePoints",
    "BackLines",
    "Planes",
    "Section",
    "EyeOpening",
    "IrisCap",
    "EyeGrid",
))
EYE_PENS = frozenset(("EyeGrid", "IrisCap", "EyeOpening"))
OCCLUSION_MODES = ("full", "dim_occluded", "visible_only")
DIM_OCCLUDED_FACTOR = 0.28


def load_guide_styles() -> dict:
    data = read_json(GUIDE_STYLES_PATH)
    keys(data, {"version", "paper", "layers", "pens", "view_profiles"})
    if (
        type(data.get("version")) is not int
        or data["version"] != 1
        or type(data.get("paper")) is not bool
        or tuple(data.get("layers", ())) != GUIDE_LAYERS
        or not isinstance(data.get("pens"), dict)
        or set(data["pens"]) != GUIDE_PENS
    ):
        raise ValueError("guide_styles.json must contain the three standard layers and nine guide pens")
    GuideStyles(data).validate()
    return data


class GuideStyles:
    """Validate and serve pure visual pen styles (color, size, opacity) without host brush fields."""

    def __init__(self, data: dict | None = None):
        self.data = load_guide_styles() if data is None else data
        if not isinstance(self.data.get("pens"), dict) or not self.data["pens"]:
            raise ValueError("Missing guide pen styles")
        self.paper = bool(self.data.get("paper", True))

    def validate(self) -> None:
        for name in self.data["pens"]:
            self.pen(name)

    def has_pen(self, name: str) -> bool:
        return name in self.data["pens"]

    def pen(self, name: str) -> dict:
        label(name)
        if name not in self.data["pens"]:
            raise ValueError(f"Missing style for pen {name}")
        data = self.data["pens"][name]
        allowed = {"color", "size", "opacity", "default_layer"}
        keys(data, allowed)
        for req in ("color", "size", "opacity"):
            if req not in data:
                raise ValueError(f"Pen {name} is missing {req}")
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(data["color"])):
            raise ValueError(f"Use #RRGGBB for the color of {name}")
        number(data["size"], 0.1, 1000, "Pen width")
        number(data["opacity"], 0, 1, "opacity")
        return {
            "color": str(data["color"]),
            "size": float(data["size"]),
            "opacity": float(data["opacity"]),
        }


VIEW_PROFILES = {
    name: tuple(spec["pens"])
    for name, spec in load_guide_styles()["view_profiles"].items()
}


def current_display_settings(data: dict) -> dict:
    """Read v0.4.3 and earlier presets/snapshots without reviving the removed layer."""
    data = identifiers.settings(data)
    current = dict(data)
    for key, retired in (("layer_visibility", ("Markers",)), ("layer_opacity", ("Markers",)),
                         ("pen_visibility", ("Markers", "EyeCorners", "DetailMarkers"))):
        values = data.get(key)
        if isinstance(values, dict):
            current[key] = {k: v for k, v in values.items() if k not in retired}
    return current


def resolve_display_filters(
    *,
    view_profile: str | None = None,
    layer_visibility: dict[str, bool] | None = None,
    pen_visibility: dict[str, bool] | None = None,
    layer_opacity: dict[str, float] | None = None,
    stroke_scale: float = 1.0,
    occlusion_mode: str = "full",
) -> dict:
    """Normalize and validate display/export filters shared by SVG, split SVG, PSD, and PNG."""
    if occlusion_mode not in OCCLUSION_MODES:
        raise ValueError(f"Expected an occlusion_mode from {OCCLUSION_MODES}, got {occlusion_mode!r}")
    layer_visibility = identifiers.keyed(layer_visibility)
    layer_opacity = identifiers.keyed(layer_opacity)
    pen_visibility = identifiers.keyed(pen_visibility)
    scale = float(number(stroke_scale, 0.5, 2.5, "stroke_scale"))

    resolved_layers = {layer: True for layer in GUIDE_LAYERS}
    if layer_visibility is not None:
        if not isinstance(layer_visibility, dict):
            raise ValueError("layer_visibility must be an object")
        unknown = set(layer_visibility) - set(GUIDE_LAYERS)
        if unknown:
            raise ValueError("Unknown layer " + ", ".join(sorted(unknown)))
        for k, v in layer_visibility.items():
            if type(v) is not bool:
                raise ValueError(f"Visibility of layer {k} must be a boolean")
            resolved_layers[k] = v

    resolved_pens = {pen: True for pen in GUIDE_PENS}
    if view_profile is not None:
        if view_profile not in VIEW_PROFILES:
            raise ValueError(f"Unknown view profile {view_profile!r}. Choose from {sorted(VIEW_PROFILES)}")
        active = set(VIEW_PROFILES[view_profile])
        resolved_pens = {pen: (pen in active) for pen in GUIDE_PENS}

    if pen_visibility is not None:
        if not isinstance(pen_visibility, dict):
            raise ValueError("pen_visibility must be an object")
        unknown = set(pen_visibility) - GUIDE_PENS
        if unknown:
            raise ValueError("Unknown guide pen " + ", ".join(sorted(unknown)))
        for k, v in pen_visibility.items():
            if type(v) is not bool:
                raise ValueError(f"Visibility of pen {k} must be a boolean")
            resolved_pens[k] = v

    resolved_opacity = {layer: 1.0 for layer in GUIDE_LAYERS}
    if layer_opacity is not None:
        if not isinstance(layer_opacity, dict):
            raise ValueError("layer_opacity must be an object")
        unknown = set(layer_opacity) - set(GUIDE_LAYERS)
        if unknown:
            raise ValueError("Unknown layer " + ", ".join(sorted(unknown)))
        for k, v in layer_opacity.items():
            resolved_opacity[k] = float(number(v, 0.0, 1.0, f"{k} opacity"))

    return {
        "view_profile": view_profile,
        "layer_visibility": resolved_layers,
        "pen_visibility": resolved_pens,
        "layer_opacity": resolved_opacity,
        "stroke_scale": scale,
        "occlusion_mode": occlusion_mode,
    }
