"""High-resolution PNG renderer supporting transparency, vector box+zoom crop, labels, and legend."""
from io import BytesIO
from pathlib import Path
import struct
import zlib
from PIL import Image, ImageDraw, ImageFont

from ..core.guide_styles import GUIDE_LAYERS, GuideStyles, resolve_display_filters
from .._backend import native
from ..core.validation import atomic_binary_writer, number
from .bands import RasterPlan
from .raster import composite_rgba, hex_to_rgb, rasterize_layer

PAPER_RGB = (250, 248, 244)
_FONT_CANDIDATES = (
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/arial.ttf",
)


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in _FONT_CANDIDATES:
        p = Path(candidate)
        if p.is_file():
            try:
                return ImageFont.truetype(str(p), size)
            except OSError:
                continue
    return ImageFont.load_default()


def _layout(
    ir: dict,
    *,
    layers: list[str] | None = None,
    view_profile: str | None = None,
    layer_visibility: dict[str, bool] | None = None,
    pen_visibility: dict[str, bool] | None = None,
    layer_opacity: dict[str, float] | None = None,
    stroke_scale: float = 1.0,
    occlusion_mode: str | None = None,
    scale: int = 1,
    transparent: bool = True,
    box: list[float] | tuple[float, float, float, float] | None = None,
    zoom: float | None = None,
):
    base_scale = float(number(scale, 1, 4, "scale", integer=True))
    eff_occlusion = ir.get("occlusion_mode", "full") if occlusion_mode is None else occlusion_mode

    merged_layer_vis = dict(layer_visibility) if layer_visibility is not None else None
    if layers is not None:
        unknown = set(layers) - set(GUIDE_LAYERS)
        if unknown:
            raise ValueError("Unknown layer " + ", ".join(sorted(unknown)))
        selected = set(layers)
        merged_layer_vis = {layer: (layer in selected) for layer in GUIDE_LAYERS}

    filters = resolve_display_filters(
        view_profile=view_profile,
        layer_visibility=merged_layer_vis,
        pen_visibility=pen_visibility,
        layer_opacity=layer_opacity,
        stroke_scale=stroke_scale,
        occlusion_mode=eff_occlusion,
    )

    src_w, src_h = int(ir["width"]), int(ir["height"])
    if box is not None:
        if len(box) != 4:
            raise ValueError("Supply box as [x, y, w, h]")
        bx, by, bw, bh = [float(v) for v in box]
        if bw <= 0 or bh <= 0:
            raise ValueError("Box width and height must be positive")
        eff_zoom = float(number(2 if zoom is None else zoom, 1, 8, "zoom"))
        render_scale = eff_zoom
        out_w = max(1, int(round(bw * render_scale)))
        out_h = max(1, int(round(bh * render_scale)))
        offset_xy = (bx, by)
    else:
        if zoom is not None:
            eff_zoom = float(number(zoom, 1, 8, "zoom"))
            render_scale = eff_zoom
        else:
            render_scale = base_scale
        out_w = max(1, int(round(src_w * render_scale)))
        out_h = max(1, int(round(src_h * render_scale)))
        offset_xy = (0.0, 0.0)

    return filters, out_w, out_h, render_scale, offset_xy


def render_png(
    ir: dict,
    *,
    anchors: dict | None = None,
    layers: list[str] | None = None,
    view_profile: str | None = None,
    layer_visibility: dict[str, bool] | None = None,
    pen_visibility: dict[str, bool] | None = None,
    layer_opacity: dict[str, float] | None = None,
    stroke_scale: float = 1.0,
    occlusion_mode: str | None = None,
    scale: int = 1,
    transparent: bool = True,
    box: list[float] | tuple[float, float, float, float] | None = None,
    zoom: float | None = None,
    show_labels: bool = False,
    show_legend: bool = False,
) -> Image.Image:
    """Render LoomCast vector IR to a PIL RGBA image."""
    filters, out_w, out_h, render_scale, offset_xy = _layout(
        ir, layers=layers, view_profile=view_profile, layer_visibility=layer_visibility,
        pen_visibility=pen_visibility, layer_opacity=layer_opacity, stroke_scale=stroke_scale,
        occlusion_mode=occlusion_mode, scale=scale, transparent=transparent, box=box, zoom=zoom,
    )
    if native is not None:
        img = RasterPlan(ir, filters, out_w, out_h, render_scale, offset=offset_xy, paper=not transparent).image()
    else:
        img = _render_reference(ir, out_w, out_h, filters, render_scale, offset_xy, transparent)
    if not (show_labels and anchors) and not show_legend:
        return img
    notes = _Annotations(out_w, out_h, filters, anchors, show_labels, show_legend, render_scale, offset_xy)
    return notes.paint(0, img)


def _render_reference(ir, out_w, out_h, filters, render_scale, offset_xy, transparent):
    import numpy as np
    if transparent:
        canvas = np.zeros((out_h, out_w, 4), dtype=np.uint8)
    else:
        canvas = np.empty((out_h, out_w, 4), dtype=np.uint8)
        canvas[:, :, :3] = PAPER_RGB
        canvas[:, :, 3] = 255

    strokes = ir["strokes"]
    for layer in GUIDE_LAYERS:
        if not filters["layer_visibility"][layer]:
            continue
        layer_strokes = [
            s for s in strokes
            if s["layer"] == layer and filters["pen_visibility"].get(s["pen"], True)
        ]
        layer_rgba = rasterize_layer(
            layer_strokes,
            out_w,
            out_h,
            scale=render_scale,
            stroke_scale=filters["stroke_scale"],
            occlusion_mode=filters["occlusion_mode"],
            ssaa=2,
            offset_xy=offset_xy,
        )
        canvas = composite_rgba(canvas, layer_rgba, filters["layer_opacity"][layer])

    return Image.fromarray(canvas)


class _Annotations:
    """Keep a list of visible labels. Only paint overlays for strips they touch."""

    def __init__(self, w, h, filters, anchors, show_labels, show_legend, scale, offset):
        self.labels = []
        self.legend = []
        if show_labels and anchors:
            self.font = _load_font(max(11, int(round(12 * min(scale, 2.0)))))
            ox, oy = offset
            for name, item in anchors.items():
                xy = item.get("screen")
                if not xy or not item.get("in_frame"):
                    continue
                x, y = (xy[0] - ox)*scale, (xy[1] - oy)*scale
                if 0 <= x < w and 0 <= y < h:
                    _, a, _, b = self.font.getbbox(name)
                    self.labels.append((y + min(-4, a-9), y + max(4, b-5), x, y, name))

        if show_legend:
            styles = GuideStyles()
            self.legend_font = _load_font(12)
            self.legend = [(pen, hex_to_rgb(styles.pen(pen)["color"])) for pen in styles.data["pens"]
                           if filters["pen_visibility"].get(pen, True)]
            self.panel_h = 16 + 18*len(self.legend)
            if self.panel_h >= h:
                self.legend = []

    def paint(self, top, image):
        bottom = top + image.height
        labels = [label for label in self.labels if label[0] < bottom and label[1] >= top]
        legend = self.legend and top < 12 + self.panel_h and bottom >= 8
        if not labels and not legend:
            return image
        # Keep fractional text and circle origins nonnegative after translating
        # the strip. Pillow truncates positions toward zero, including at seams.
        origin = min([top] + [max(0, int(y)-8) for _, _, _, y, _ in labels])
        overlay = Image.new("RGBA", (image.width, bottom-origin))
        draw = ImageDraw.Draw(overlay)
        for _, _, x, y, name in labels:
            y -= origin
            draw.ellipse((x-3, y-3, x+3, y+3), fill=(220, 60, 40, 230), outline=(255, 255, 255, 230))
            draw.text((x+5, y-7), name, fill=(25, 25, 30, 240), font=self.font)
        if legend:
            x0, y0 = max(6, image.width - 140), 8-origin
            draw.rounded_rectangle((x0, y0, x0 + 132, y0 + self.panel_h), radius=6,
                                   fill=(255, 255, 255, 210), outline=(180, 180, 188, 220))
            for idx, (pen, rgb) in enumerate(self.legend):
                cy = y0 + 15 + idx*18
                draw.line((x0+10, cy, x0+28, cy), fill=(*rgb, 255), width=3)
                draw.text((x0+36, cy-7), pen, fill=(30, 32, 38, 255), font=self.legend_font)
        if top > origin:
            overlay = overlay.crop((0, top-origin, image.width, bottom-origin))
        return Image.alpha_composite(image, overlay)


def _chunk(output, kind, payload):
    output.write(struct.pack(">I", len(payload)))
    output.write(kind)
    output.write(payload)
    output.write(struct.pack(">I", zlib.crc32(payload, zlib.crc32(kind))))


class PngStream:
    """One zlib stream across all strips. No scanline depends on an earlier strip."""

    def __init__(self, output, width, height):
        self.output = output
        self.encoder = zlib.compressobj(1)
        self.rows = memoryview(b"")
        output.write(b"\x89PNG\r\n\x1a\n")
        _chunk(output, b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))

    def append(self, rgba):
        h, w, _ = rgba.shape
        size = h*(4*w+1)
        if len(self.rows) < size:
            self.rows = memoryview(bytearray(size))
        rows = self.rows[:size]
        native.png_rows(rgba, rows)
        compressed = self.encoder.compress(rows)
        if compressed:
            _chunk(self.output, b"IDAT", compressed)

    def finish(self):
        _chunk(self.output, b"IDAT", self.encoder.flush())
        _chunk(self.output, b"IEND", b"")


def _write_png(output, ir, *, anchors=None, show_labels=False, show_legend=False, **kwargs):
    if native is None:
        img = render_png(ir, anchors=anchors, show_labels=show_labels, show_legend=show_legend, **kwargs)
        img.save(output, format="PNG")
        return
    filters, w, h, scale, offset = _layout(ir, **kwargs)
    plan = RasterPlan(ir, filters, w, h, scale, offset=offset, paper=not kwargs.get("transparent", True))
    writer = PngStream(output, w, h)
    notes = (_Annotations(w, h, filters, anchors, show_labels, show_legend, scale, offset)
             if show_legend or (show_labels and anchors) else None)
    for y, pixels in plan.strips():
        if notes is not None:
            shape = pixels.shape
            stripe = Image.frombuffer("RGBA", (w, shape[0]), pixels, "raw", "RGBA", 0, 1)
            annotated = notes.paint(y, stripe)
            if annotated is not stripe:
                pixels = memoryview(annotated.tobytes()).cast("B", shape)
            del stripe, annotated
        writer.append(pixels)
    writer.finish()


def render_png_bytes(ir: dict, **kwargs) -> bytes:
    buf = BytesIO()
    _write_png(buf, ir, **kwargs)
    return buf.getvalue()


def export_png(ir: dict, out_path: Path | str, **kwargs) -> Path:
    with atomic_binary_writer(out_path) as output:
        _write_png(output, ir, **kwargs)
    return Path(out_path)
