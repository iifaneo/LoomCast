"""Shared high-quality straight-alpha stroke rasterizer for PSD and PNG exporters."""
from __future__ import annotations
import math
from functools import lru_cache
from typing import TYPE_CHECKING
from PIL import Image, ImageDraw

from ..core.guide_styles import DIM_OCCLUDED_FACTOR

if TYPE_CHECKING:
    import numpy as np


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    c = hex_color.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def stroke_effective_opacity(stroke: dict, occlusion_mode: str) -> float:
    op = float(stroke["opacity"])
    if occlusion_mode == "dim_occluded" and stroke.get("occluded", False):
        op *= DIM_OCCLUDED_FACTOR
    return max(0.0, min(1.0, op))


@lru_cache(maxsize=64)
def _opacity_lut(op: float) -> np.ndarray:
    import numpy as np
    key = round(float(op), 4)
    return np.clip(np.rint(np.arange(256, dtype=np.float32) * np.float32(key)), 0, 255).astype(np.uint8)


def _draw_polyline_on_mask(
    draw: ImageDraw.ImageDraw,
    pts: list[tuple[float, float]],
    width_px: float,
) -> None:
    """Draw a polyline with round joints (native joint='curve') and round endcaps onto an L-mode mask."""
    if len(pts) < 2:
        return
    w_int = max(1, int(round(width_px)))
    draw.line(pts, fill=255, width=w_int, joint="curve")
    r = width_px * 0.5
    if r >= 0.75:
        x0, y0 = pts[0]
        x1, y1 = pts[-1]
        draw.ellipse((x0 - r, y0 - r, x0 + r, y0 + r), fill=255)
        draw.ellipse((x1 - r, y1 - r, x1 + r, y1 + r), fill=255)


def rasterize_layer_planar(
    strokes: list[dict],
    width: int,
    height: int,
    *,
    scale: float = 1.0,
    stroke_scale: float = 1.0,
    occlusion_mode: str = "full",
    ssaa: int = 2,
    offset_xy: tuple[float, float] = (0.0, 0.0),
) -> tuple[int, int, tuple[np.ndarray | int, np.ndarray | int, np.ndarray | int, np.ndarray]]:
    """Rasterize filtered strokes into tight-bbox planar straight-alpha channels (r, g, b, a).

    Single-color layers return scalar ints for r, g, b (zero RGB memory allocated and O(1) RLE).
    Multi-color layers return contiguous uint8 arrays with r=g=b=0 everywhere a=0.
    """
    import numpy as np
    out_w = max(1, int(round(width)))
    out_h = max(1, int(round(height)))
    empty_a = np.zeros((0, 0), dtype=np.uint8)
    if not strokes:
        return 0, 0, (0, 0, 0, empty_a)

    ss = max(1, int(ssaa))
    ox, oy = offset_xy

    grouped: dict[tuple[tuple[int, int, int], float], list[tuple[list[tuple[float, float]], float]]] = {}
    for s in strokes:
        if occlusion_mode == "visible_only" and s.get("occluded", False):
            continue
        op = stroke_effective_opacity(s, occlusion_mode)
        if op <= 0.0:
            continue
        raw_pts = s.get("points", ())
        if len(raw_pts) < 2:
            continue
        pts = [((p[0] - ox) * scale, (p[1] - oy) * scale) for p in raw_pts]
        w = max(0.5, float(s["width"]) * stroke_scale * scale)
        key = (hex_to_rgb(s["color"]), round(op, 4))
        grouped.setdefault(key, []).append((pts, w))

    if not grouped:
        return 0, 0, (0, 0, 0, empty_a)

    all_xs = [p[0] for items in grouped.values() for pts, _ in items for p in pts]
    all_ys = [p[1] for items in grouped.values() for pts, _ in items for p in pts]
    all_pad = int(math.ceil(max(w for items in grouped.values() for _, w in items))) + 2
    lx0 = max(0, int(math.floor(min(all_xs))) - all_pad)
    ly0 = max(0, int(math.floor(min(all_ys))) - all_pad)
    lx1 = min(out_w, int(math.ceil(max(all_xs))) + all_pad)
    ly1 = min(out_h, int(math.ceil(max(all_ys))) + all_pad)
    if lx1 <= lx0 or ly1 <= ly0:
        return 0, 0, (0, 0, 0, empty_a)

    lw, lh = lx1 - lx0, ly1 - ly0
    downsample = Image.Resampling.BOX if ss == 2 else Image.Resampling.LANCZOS

    # Single-color fast path: 1 mask, uint8 LUT alpha, scalar RGB (zero RGB buffer / blending).
    if len(grouped) == 1:
        (rgb, op), items = next(iter(grouped.items()))
        mask = Image.new("L", (lw * ss, lh * ss), 0)
        draw = ImageDraw.Draw(mask)
        for pts, w in items:
            _draw_polyline_on_mask(draw, [((px - lx0) * ss, (py - ly0) * ss) for px, py in pts], w * ss)
        if ss > 1:
            mask = mask.resize((lw, lh), downsample)
        alpha = _opacity_lut(op)[np.asarray(mask)]
        return ly0, lx0, (rgb[0], rgb[1], rgb[2], alpha)

    # Multi-color sparse path: contiguous uint8 planes blended strictly on non-zero mask pixels.
    pr = np.zeros((lh, lw), dtype=np.uint8)
    pg = np.zeros((lh, lw), dtype=np.uint8)
    pb = np.zeros((lh, lw), dtype=np.uint8)
    pa = np.zeros((lh, lw), dtype=np.uint8)
    inv_255 = np.float32(1.0 / 255.0)
    first_group = True

    for (rgb, op), items in grouped.items():
        xs = [p[0] for pts, _ in items for p in pts]
        ys = [p[1] for pts, _ in items for p in pts]
        pad = int(math.ceil(max(w for _, w in items))) + 2
        x0 = max(lx0, int(math.floor(min(xs))) - pad)
        y0 = max(ly0, int(math.floor(min(ys))) - pad)
        x1 = min(lx1, int(math.ceil(max(xs))) + pad)
        y1 = min(ly1, int(math.ceil(max(ys))) + pad)
        bw, bh = x1 - x0, y1 - y0
        if bw <= 0 or bh <= 0:
            continue

        mask = Image.new("L", (bw * ss, bh * ss), 0)
        draw = ImageDraw.Draw(mask)
        for pts, w in items:
            _draw_polyline_on_mask(draw, [((px - x0) * ss, (py - y0) * ss) for px, py in pts], w * ss)
        if ss > 1:
            mask = mask.resize((bw, bh), downsample)

        m_arr = np.asarray(mask)
        ys_nz, xs_nz = np.nonzero(m_arr)
        if ys_nz.size == 0:
            continue

        ry = ys_nz + (y0 - ly0)
        rx = xs_nz + (x0 - lx0)
        if first_group:
            pr[ry, rx] = rgb[0]
            pg[ry, rx] = rgb[1]
            pb[ry, rx] = rgb[2]
            pa[ry, rx] = _opacity_lut(op)[m_arr[ys_nz, xs_nz]]
            first_group = False
        else:
            sa = m_arr[ys_nz, xs_nz].astype(np.float32) * np.float32(op * (1.0 / 255.0))
            da = pa[ry, rx].astype(np.float32) * inv_255
            inv_sa = 1.0 - sa
            oa = sa + da * inv_sa
            d_weight = da * inv_sa
            inv_oa = 1.0 / oa
            pr[ry, rx] = np.clip(
                np.rint((np.float32(rgb[0]) * sa + pr[ry, rx].astype(np.float32) * d_weight) * inv_oa),
                0,
                255,
            ).astype(np.uint8)
            pg[ry, rx] = np.clip(
                np.rint((np.float32(rgb[1]) * sa + pg[ry, rx].astype(np.float32) * d_weight) * inv_oa),
                0,
                255,
            ).astype(np.uint8)
            pb[ry, rx] = np.clip(
                np.rint((np.float32(rgb[2]) * sa + pb[ry, rx].astype(np.float32) * d_weight) * inv_oa),
                0,
                255,
            ).astype(np.uint8)
            pa[ry, rx] = np.clip(np.rint(oa * np.float32(255.0)), 0, 255).astype(np.uint8)

    return ly0, lx0, (pr, pg, pb, pa)


def rasterize_layer(
    strokes: list[dict],
    width: int,
    height: int,
    *,
    scale: float = 1.0,
    stroke_scale: float = 1.0,
    occlusion_mode: str = "full",
    ssaa: int = 2,
    offset_xy: tuple[float, float] = (0.0, 0.0),
) -> np.ndarray:
    """Rasterize filtered strokes for one layer into a (H, W, 4) uint8 straight-alpha RGBA array."""
    import numpy as np
    out_w = max(1, int(round(width)))
    out_h = max(1, int(round(height)))
    ly0, lx0, (pr, pg, pb, pa) = rasterize_layer_planar(
        strokes,
        out_w,
        out_h,
        scale=scale,
        stroke_scale=stroke_scale,
        occlusion_mode=occlusion_mode,
        ssaa=ssaa,
        offset_xy=offset_xy,
    )
    rgba = np.zeros((out_h, out_w, 4), dtype=np.uint8)
    lh, lw = pa.shape
    if lh == 0 or lw == 0:
        return rgba
    if isinstance(pr, int):
        rgba[ly0:ly0 + lh, lx0:lx0 + lw, 0] = pr
        rgba[ly0:ly0 + lh, lx0:lx0 + lw, 1] = pg
        rgba[ly0:ly0 + lh, lx0:lx0 + lw, 2] = pb
    else:
        rgba[ly0:ly0 + lh, lx0:lx0 + lw, 0] = pr
        rgba[ly0:ly0 + lh, lx0:lx0 + lw, 1] = pg
        rgba[ly0:ly0 + lh, lx0:lx0 + lw, 2] = pb
    rgba[ly0:ly0 + lh, lx0:lx0 + lw, 3] = pa
    return rgba


def composite_rgba(
    dst: np.ndarray,
    src: np.ndarray,
    layer_opacity: float = 1.0,
) -> np.ndarray:
    """Composite straight-alpha uint8 src over straight-alpha uint8 dst in-place on active pixels."""
    import numpy as np
    if layer_opacity <= 0.0:
        return dst
    ys, xs = np.nonzero(src[:, :, 3])
    if ys.size == 0:
        return dst
    sa = src[ys, xs, 3].astype(np.float32) * np.float32(layer_opacity / 255.0)
    da = dst[ys, xs, 3].astype(np.float32) * np.float32(1.0 / 255.0)
    sr = src[ys, xs, :3].astype(np.float32)
    dr = dst[ys, xs, :3].astype(np.float32)
    inv_sa = 1.0 - sa
    oa = sa + da * inv_sa
    inv_oa = 1.0 / oa
    dst[ys, xs, :3] = np.clip(
        np.rint((sr * sa[:, None] + dr * (da * inv_sa)[:, None]) * inv_oa[:, None]),
        0,
        255,
    ).astype(np.uint8)
    dst[ys, xs, 3] = np.clip(np.rint(oa * np.float32(255.0)), 0, 255).astype(np.uint8)
    return dst
