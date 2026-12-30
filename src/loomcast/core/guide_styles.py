"""Pure visual style definitions for the 4 guide layers, 12 pens, and 6 view profiles."""
from pathlib import Path
import re

from .validation import keys, label, number, read_json

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets"
GUIDE_STYLES_PATH = ASSETS_DIR / "guides" / "guide_styles.json"

GUIDE_LAYERS = ("透视", "结构", "切面", "定位")
GUIDE_PENS = frozenset((
    "透视",
    "定位",
    "辅助",
    "骨点",
    "背线",
    "切面",
    "截面",
    "细节定位",
    "眼裂",
    "眼角",
    "球冠",
    "眼球经纬",
))
EYE_PENS = frozenset(("眼球经纬", "球冠", "眼裂"))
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
        raise ValueError("guide_styles.json 格式无效，须包含 4 个标准图层与 12 支辅助笔")
    GuideStyles(data).validate()
    return data


class GuideStyles:
    """Validate and serve pure visual pen styles (color, size, opacity) without host brush fields."""

    def __init__(self, data: dict | None = None):
        self.data = load_guide_styles() if data is None else data
        if not isinstance(self.data.get("pens"), dict) or not self.data["pens"]:
            raise ValueError("缺少辅助笔样式表")
        self.paper = bool(self.data.get("paper", True))

    def validate(self) -> None:
        for name in self.data["pens"]:
            self.pen(name)

    def has_pen(self, name: str) -> bool:
        return name in self.data["pens"]

    def pen(self, name: str) -> dict:
        label(name)
        if name not in self.data["pens"]:
            raise ValueError(f"样式表缺少用笔 {name}")
        data = self.data["pens"][name]
        allowed = {"color", "size", "opacity", "default_layer"}
        keys(data, allowed)
        for req in ("color", "size", "opacity"):
            if req not in data:
                raise ValueError(f"用笔 {name} 缺少字段 {req}")
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(data["color"])):
            raise ValueError(f"{name} 的颜色需要 #RRGGBB")
        number(data["size"], 0.1, 1000, "笔宽")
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
        raise ValueError(f"occlusion_mode 需为 {OCCLUSION_MODES} 之一，收到 {occlusion_mode!r}")
    scale = float(number(stroke_scale, 0.5, 2.5, "stroke_scale"))

    resolved_layers = {layer: True for layer in GUIDE_LAYERS}
    if layer_visibility is not None:
        if not isinstance(layer_visibility, dict):
            raise ValueError("layer_visibility 应为对象")
        unknown = set(layer_visibility) - set(GUIDE_LAYERS)
        if unknown:
            raise ValueError("未知图层 " + ", ".join(sorted(unknown)))
        for k, v in layer_visibility.items():
            if type(v) is not bool:
                raise ValueError(f"图层 {k} 可见性须为布尔值")
            resolved_layers[k] = v

    resolved_pens = {pen: True for pen in GUIDE_PENS}
    if view_profile is not None:
        if view_profile not in VIEW_PROFILES:
            raise ValueError(f"未知显示预设 {view_profile!r}，可选 {sorted(VIEW_PROFILES)}")
        active = set(VIEW_PROFILES[view_profile])
        resolved_pens = {pen: (pen in active) for pen in GUIDE_PENS}

    if pen_visibility is not None:
        if not isinstance(pen_visibility, dict):
            raise ValueError("pen_visibility 应为对象")
        unknown = set(pen_visibility) - GUIDE_PENS
        if unknown:
            raise ValueError("未知辅助笔 " + ", ".join(sorted(unknown)))
        for k, v in pen_visibility.items():
            if type(v) is not bool:
                raise ValueError(f"辅助笔 {k} 可见性须为布尔值")
            resolved_pens[k] = v

    resolved_opacity = {layer: 1.0 for layer in GUIDE_LAYERS}
    if layer_opacity is not None:
        if not isinstance(layer_opacity, dict):
            raise ValueError("layer_opacity 应为对象")
        unknown = set(layer_opacity) - set(GUIDE_LAYERS)
        if unknown:
            raise ValueError("未知图层 " + ", ".join(sorted(unknown)))
        for k, v in layer_opacity.items():
            resolved_opacity[k] = float(number(v, 0.0, 1.0, f"{k} 不透明度"))

    return {
        "view_profile": view_profile,
        "layer_visibility": resolved_layers,
        "pen_visibility": resolved_pens,
        "layer_opacity": resolved_opacity,
        "stroke_scale": scale,
        "occlusion_mode": occlusion_mode,
    }
