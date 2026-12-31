"""Single-file 3-layer named SVG and 3-file split SVG exporters."""
from pathlib import Path

from .._backend import native
from ..core.guide_styles import DIM_OCCLUDED_FACTOR, GUIDE_LAYERS, resolve_display_filters
from ..core.validation import write_text_atomic

SPLIT_FILENAMES = {
    "Perspective": "01-Perspective.svg",
    "Structure": "02-Structure.svg",
    "Planes": "03-Planes.svg",
}


def escape(text):
    """XML text without loading the SAX reader and HTTP stack for exports."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def quoteattr(text):
    value = escape(text).replace("\n", "&#10;").replace("\r", "&#13;").replace("\t", "&#9;")
    if '"' in value and "'" not in value:
        return "'" + value + "'"
    return '"' + value.replace('"', "&quot;") + '"'


def _fmt_num(val: float) -> str:
    s = f"{float(val):.4f}".rstrip("0").rstrip(".")
    return s if s and s != "-0" else "0"


def _fmt_opacity(val: float) -> str:
    s = f"{max(0.0, min(1.0, float(val))):.4f}".rstrip("0").rstrip(".")
    return s if s else "0"


def _polyline_xml(stroke: dict, stroke_scale: float, occlusion_mode: str) -> str | None:
    is_occ = bool(stroke.get("occluded", False))
    if occlusion_mode == "visible_only" and is_occ:
        return None
    pts = stroke.get("points", ())
    if len(pts) < 2:
        return None
    op = float(stroke["opacity"])
    if occlusion_mode == "dim_occluded" and is_occ:
        op *= DIM_OCCLUDED_FACTOR
    pts_str = (native.svg_points(pts) if native is not None else
               " ".join(f"{_fmt_num(x)},{_fmt_num(y)}" for x, y in pts))
    width = max(0.1, float(stroke["width"]) * stroke_scale)
    occ_attr = ' data-occluded="true"' if is_occ else ""
    return (
        f'    <polyline points="{pts_str}" fill="none"'
        f' stroke={quoteattr(stroke["color"])}'
        f' stroke-width="{_fmt_num(width)}"'
        f' stroke-opacity="{_fmt_opacity(op)}"'
        f' stroke-linecap="round" stroke-linejoin="round"'
        f' data-part={quoteattr(stroke["part"])}'
        f' data-pen={quoteattr(stroke["pen"])}{occ_attr} />'
    )


def _layer_group_xml(
    layer: str,
    strokes: list[dict],
    *,
    visible: bool,
    opacity: float,
    pen_visibility: dict[str, bool],
    stroke_scale: float,
    occlusion_mode: str,
    include_hidden_layers: bool,
) -> str:
    attrs = [
        f'id={quoteattr(layer)}',
        'inkscape:groupmode="layer"',
        f'inkscape:label={quoteattr(layer)}',
        f'opacity="{_fmt_opacity(opacity)}"',
    ]
    if not visible:
        attrs.append('style="display:none"')
    lines = [f'  <g {" ".join(attrs)}>']
    if visible or include_hidden_layers:
        for s in strokes:
            if s["layer"] != layer:
                continue
            if not pen_visibility.get(s["pen"], True):
                continue
            item = _polyline_xml(s, stroke_scale, occlusion_mode)
            if item is not None:
                lines.append(item)
    lines.append("  </g>")
    return "\n".join(lines)


def _wrap_svg(width: int, height: int, body: list[str], *, transparent: bool = True, title: str = "LoomCast Guides") -> str:
    header = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg"'
            f' xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"'
            f' version="1.1" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
        ),
        f"  <title>{escape(title)}</title>",
    ]
    if not transparent:
        header.append(f'  <rect id="paper-bg" width="{width}" height="{height}" fill="#FAF8F4" />')
    return "\n".join([*header, *body, "</svg>", ""])


def build_layered_svg(
    ir: dict,
    *,
    view_profile: str | None = None,
    layer_visibility: dict[str, bool] | None = None,
    pen_visibility: dict[str, bool] | None = None,
    layer_opacity: dict[str, float] | None = None,
    stroke_scale: float = 1.0,
    occlusion_mode: str | None = None,
    include_hidden_layers: bool = False,
    transparent: bool = True,
) -> str:
    """Build a single-file 3-layer Inkscape-named SVG from a LoomCast vector IR."""
    eff_occlusion = ir.get("occlusion_mode", "full") if occlusion_mode is None else occlusion_mode
    filters = resolve_display_filters(
        view_profile=view_profile,
        layer_visibility=layer_visibility,
        pen_visibility=pen_visibility,
        layer_opacity=layer_opacity,
        stroke_scale=stroke_scale,
        occlusion_mode=eff_occlusion,
    )
    strokes = ir["strokes"]
    groups = [
        _layer_group_xml(
            layer,
            strokes,
            visible=filters["layer_visibility"][layer],
            opacity=filters["layer_opacity"][layer],
            pen_visibility=filters["pen_visibility"],
            stroke_scale=filters["stroke_scale"],
            occlusion_mode=filters["occlusion_mode"],
            include_hidden_layers=include_hidden_layers,
        )
        for layer in GUIDE_LAYERS
    ]
    return _wrap_svg(int(ir["width"]), int(ir["height"]), groups, transparent=transparent)


def export_layered_svg(ir: dict, out_path: Path | str, **kwargs) -> Path:
    svg = build_layered_svg(ir, **kwargs)
    return write_text_atomic(out_path, svg, encoding="utf-8")


def export_split_svgs(
    ir: dict,
    out_dir: Path | str,
    *,
    view_profile: str | None = None,
    layer_visibility: dict[str, bool] | None = None,
    pen_visibility: dict[str, bool] | None = None,
    layer_opacity: dict[str, float] | None = None,
    stroke_scale: float = 1.0,
    occlusion_mode: str | None = None,
    include_hidden_layers: bool = False,
    transparent: bool = True,
) -> list[Path]:
    """Export 3 equal-size independent SVG files (01-Perspective.svg .. 03-Planes.svg) for CSP multi-layer import."""
    eff_occlusion = ir.get("occlusion_mode", "full") if occlusion_mode is None else occlusion_mode
    filters = resolve_display_filters(
        view_profile=view_profile,
        layer_visibility=layer_visibility,
        pen_visibility=pen_visibility,
        layer_opacity=layer_opacity,
        stroke_scale=stroke_scale,
        occlusion_mode=eff_occlusion,
    )
    dest = Path(out_dir)
    dest.mkdir(parents=True, exist_ok=True)
    w, h = int(ir["width"]), int(ir["height"])
    strokes = ir["strokes"]
    written: list[Path] = []
    for idx, layer in enumerate(GUIDE_LAYERS):
        group = _layer_group_xml(
            layer,
            strokes,
            visible=filters["layer_visibility"][layer],
            opacity=filters["layer_opacity"][layer],
            pen_visibility=filters["pen_visibility"],
            stroke_scale=filters["stroke_scale"],
            occlusion_mode=filters["occlusion_mode"],
            include_hidden_layers=include_hidden_layers,
        )
        # Only place the paper background on the bottom-most split SVG so stacking layers never obscures lower lines.
        layer_transparent = transparent if idx == 0 else True
        svg = _wrap_svg(w, h, [group], transparent=layer_transparent, title=f"LoomCast - {layer}")
        written.append(write_text_atomic(dest / SPLIT_FILENAMES[layer], svg, encoding="utf-8"))
    return written
