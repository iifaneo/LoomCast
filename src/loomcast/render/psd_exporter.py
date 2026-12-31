"""Adobe PSD v1 with Unicode layers, straight alpha, tight bounds and PackBits."""
from __future__ import annotations
from contextlib import nullcontext
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import struct
from tempfile import TemporaryFile
from typing import TYPE_CHECKING

from ..core.guide_styles import GUIDE_LAYERS, resolve_display_filters
from .._backend import native
from ..core.validation import atomic_binary_writer, number, write_bytes_atomic
from .bands import RasterPlan
from .raster import rasterize_layer_planar

if TYPE_CHECKING:
    import numpy as np

ASCII_LAYER_FALLBACK = {
    "Paper": "Paper",
    "Perspective": "Perspective",
    "Structure": "Structure",
    "Planes": "Planes",
}
PAPER_RGB = (250, 248, 244)


def packbits_encode(data: bytes) -> bytes:
    """Encode one scanline using Adobe PackBits RLE."""
    n = len(data)
    if n == 0:
        return b""
    out = bytearray()
    i = 0
    while i < n:
        run_end = i + 1
        while run_end < n and run_end - i < 128 and data[run_end] == data[i]:
            run_end += 1
        if run_end - i >= 3:
            run_len = run_end - i
            out.append(257 - run_len)
            out.append(data[i])
            i = run_end
            continue
        lit_start = i
        i += 1
        while i < n and i - lit_start < 128:
            if i + 2 < n and data[i] == data[i + 1] == data[i + 2]:
                break
            i += 1
        lit_len = i - lit_start
        out.append(lit_len - 1)
        out.extend(data[lit_start:i])
    return bytes(out)


@lru_cache(maxsize=512)
def _uniform_row_bytes(width: int, byte_val: int) -> bytes:
    """Encode a constant-byte scanline using exact Adobe PackBits RLE in O(width / 128)."""
    if width <= 0:
        return b""
    q, r = divmod(width, 128)
    chunk = bytes((129, byte_val)) * q
    if r == 0:
        return chunk
    if r == 1:
        return chunk + bytes((0, byte_val))
    if r == 2:
        return chunk + bytes((1, byte_val, byte_val))
    return chunk + bytes((257 - r, byte_val))


def _encode_constant_plane_rle(height: int, width: int, val: int) -> tuple[list[int], bytes]:
    if height == 0 or width == 0:
        return [], b""
    row_b = _uniform_row_bytes(width, val)
    return [len(row_b)] * height, row_b * height


def _encode_planes(mask, channels):
    """Share a sparse PackBits program across all channels of a layer.

    Split at each row and every background run of at least three bytes.
    Short background runs stay in literals. Bounded chunks keep expansion
    arrays small even for noisy images with thousands of alternating runs.
    """
    import numpy as np
    height, width = mask.shape
    rows = min(height, max(1, 524288 // width))
    results = [([], bytearray()) for _ in channels]
    for top in range(0, height, rows):
        active = mask[top:top+rows]
        n = active.size
        # A transition into a run (or out of one) occurs exactly once,
        # independent of how many 128-byte packets the run eventually needs.
        edges = np.zeros(active.shape, dtype=bool)
        edges[:, 0] = True
        bg = np.zeros(active.shape, dtype=bool)
        if width >= 3:
            bg[:, :-2] = ~(active[:, :-2] | active[:, 1:-1] | active[:, 2:])
            edges[:, 1:] |= bg[:, 1:] & active[:, :-1]
            edges[:, 3:] |= active[:, 3:] & bg[:, :-3]
        start = np.flatnonzero(edges)
        length = np.diff(start, append=n)
        runs = bg.ravel()[start]
        count = (length+127)//128
        span = np.repeat(np.arange(len(start)), count)
        offset = (np.arange(len(span)) - np.repeat(np.cumsum(count)-count, count))*128
        size = np.minimum(128, length[span]-offset)
        repeated = runs[span] & (size >= 3)
        codes = np.where(repeated, 257-size, size-1).astype(np.uint8)
        packet_size = np.where(repeated, 2, 1+size)
        dest = np.cumsum(packet_size)-packet_size
        total = int(dest[-1]+packet_size[-1])
        row_start = dest[(start[span]+offset) % width == 0]
        sizes = np.diff(row_start, append=total).tolist()

        # Scatter all literal bytes in one pass. Background remainders of
        # length 1 or 2 also have literal headers but keep the fill colour.
        literal = ~runs[span]
        copies = size[literal]
        source = start[span[literal]]+offset[literal]
        target = dest[literal]+1
        relative = np.arange(copies.sum())-np.repeat(np.cumsum(copies)-copies, copies)
        source = np.repeat(source, copies)+relative
        target = np.repeat(target, copies)+relative
        for (plane, value), (counts, data) in zip(channels, results):
            batch = np.full(total, value, dtype=np.uint8)
            batch[dest] = codes
            batch[target] = plane[top:top+rows].ravel()[source]
            data.extend(batch)
            counts.extend(sizes)
    return [(counts, bytes(data)) for counts, data in results]


def _wrap_channel_rle(counts: list[int], payload: bytes) -> bytes:
    if not counts:
        return struct.pack(">H", 0)
    return struct.pack(">H", 1) + struct.pack(f">{len(counts)}H", *counts) + payload


def _pascal_name_padded4(ascii_name: str) -> bytes:
    raw = ascii_name.encode("ascii", errors="replace")[:255]
    buf = bytes([len(raw)]) + raw
    pad = (4 - (len(buf) % 4)) % 4
    return buf + (b"\x00" * pad)


def _build_luni_block(name: str) -> bytes:
    """Adobe Unicode layer name tagged block ('luni') so CJK names survive in PS/CSP/Krita/Procreate."""
    utf16 = name.encode("utf-16-be")
    char_count = len(utf16) // 2
    inner = struct.pack(">I", char_count) + utf16
    if len(inner) % 4 != 0:
        inner += b"\x00" * (4 - (len(inner) % 4))
    return b"8BIMluni" + struct.pack(">I", len(inner)) + inner


def _build_resolution_resource(dpi: float) -> bytes:
    """Image resource 0x03ED (ResolutionInfo) padded to even length."""
    fixed_dpi = int(round(dpi * 65536))
    data = struct.pack(">IHH IHH", fixed_dpi, 1, 1, fixed_dpi, 1, 1)
    return b"8BIM" + struct.pack(">H", 0x03ED) + b"\x00\x00" + struct.pack(">I", len(data)) + data


def _trim_alpha_bbox(alpha: np.ndarray) -> tuple[int, int, int, int]:
    """Return tight (top, left, bottom, right) bbox of non-zero pixels in alpha."""
    import numpy as np
    if alpha.size == 0:
        return 0, 0, 0, 0
    ys = np.flatnonzero(alpha.any(axis=1))
    if ys.size == 0:
        return 0, 0, 0, 0
    xs = np.flatnonzero(alpha.any(axis=0))
    return int(ys[0]), int(xs[0]), int(ys[-1]) + 1, int(xs[-1]) + 1


def _build_reference(
    ir: dict,
    *,
    scale: int = 1,
    view_profile: str | None = None,
    layer_visibility: dict[str, bool] | None = None,
    pen_visibility: dict[str, bool] | None = None,
    layer_opacity: dict[str, float] | None = None,
    stroke_scale: float = 1.0,
    occlusion_mode: str | None = None,
    include_paper_bg: bool = False,
    dpi: float = 144.0,
) -> bytes:
    """Build a standard 8-bit RGB 4-channel (RGBA) Adobe PSD with 3 named layers."""
    import numpy as np
    scale_i = int(number(scale, 1, 4, "scale", integer=True))
    dpi_f = float(number(dpi, 1, 2400, "dpi"))
    eff_occlusion = ir.get("occlusion_mode", "full") if occlusion_mode is None else occlusion_mode
    filters = resolve_display_filters(
        view_profile=view_profile,
        layer_visibility=layer_visibility,
        pen_visibility=pen_visibility,
        layer_opacity=layer_opacity,
        stroke_scale=stroke_scale,
        occlusion_mode=eff_occlusion,
    )
    out_w = int(ir["width"]) * scale_i
    out_h = int(ir["height"]) * scale_i
    strokes = ir["strokes"]

    layer_records = bytearray()
    layer_channel_data = bytearray()

    if include_paper_bg:
        mr = np.full((out_h, out_w), PAPER_RGB[0], dtype=np.uint8)
        mg = np.full((out_h, out_w), PAPER_RGB[1], dtype=np.uint8)
        mb = np.full((out_h, out_w), PAPER_RGB[2], dtype=np.uint8)
        ma = np.full((out_h, out_w), 255, dtype=np.uint8)
    else:
        mr = np.zeros((out_h, out_w), dtype=np.uint8)
        mg = np.zeros((out_h, out_w), dtype=np.uint8)
        mb = np.zeros((out_h, out_w), dtype=np.uint8)
        ma = np.zeros((out_h, out_w), dtype=np.uint8)

    first_visible = True
    inv_255 = np.float32(1.0 / 255.0)

    layer_count = len(GUIDE_LAYERS)
    # Optional editable bottom paper layer so artists can toggle/edit the background in PSD editors.
    if include_paper_bg:
        layer_count += 1
        cnt_r, pl_r = _encode_constant_plane_rle(out_h, out_w, PAPER_RGB[0])
        cnt_g, pl_g = _encode_constant_plane_rle(out_h, out_w, PAPER_RGB[1])
        cnt_b, pl_b = _encode_constant_plane_rle(out_h, out_w, PAPER_RGB[2])
        cnt_a, pl_a = _encode_constant_plane_rle(out_h, out_w, 255)
        paper_chans = [
            _wrap_channel_rle(cnt_a, pl_a),
            _wrap_channel_rle(cnt_r, pl_r),
            _wrap_channel_rle(cnt_g, pl_g),
            _wrap_channel_rle(cnt_b, pl_b),
        ]
        layer_records.extend(struct.pack(">iiii", 0, 0, out_h, out_w))
        layer_records.extend(struct.pack(">H", 4))
        for cid, cbytes in zip((-1, 0, 1, 2), paper_chans):
            layer_records.extend(struct.pack(">hI", cid, len(cbytes)))
            layer_channel_data.extend(cbytes)
        layer_records.extend(b"8BIMnorm" + struct.pack(">BBBB", 255, 0, 0x00, 0))
        paper_extra = bytearray()
        paper_extra.extend(struct.pack(">I", 0))
        paper_extra.extend(struct.pack(">I", 0))
        paper_extra.extend(_pascal_name_padded4(ASCII_LAYER_FALLBACK["Paper"]))
        paper_extra.extend(_build_luni_block("Paper"))
        layer_records.extend(struct.pack(">I", len(paper_extra)))
        layer_records.extend(paper_extra)

    # Bottom-to-top layer order matches GUIDE_LAYERS: Perspective -> Structure -> Planes
    for layer_name in GUIDE_LAYERS:
        layer_strokes = [
            s for s in strokes
            if s["layer"] == layer_name and filters["pen_visibility"].get(s["pen"], True)
        ]
        # Always rasterize active pens for PSD so artists can toggle hidden layers back on cleanly.
        ly0, lx0, (pr, pg, pb, pa) = rasterize_layer_planar(
            layer_strokes,
            out_w,
            out_h,
            scale=float(scale_i),
            stroke_scale=filters["stroke_scale"],
            occlusion_mode=filters["occlusion_mode"],
            ssaa=2,
        )
        t0, l0, b0, r0 = _trim_alpha_bbox(pa)
        if b0 > t0 and r0 > l0:
            pa = np.ascontiguousarray(pa[t0:b0, l0:r0])
            if not isinstance(pr, int):
                pr = np.ascontiguousarray(pr[t0:b0, l0:r0])
                pg = np.ascontiguousarray(pg[t0:b0, l0:r0])
                pb = np.ascontiguousarray(pb[t0:b0, l0:r0])
            top, left, bottom, right = ly0 + t0, lx0 + l0, ly0 + b0, lx0 + r0
        else:
            pa = np.zeros((0, 0), dtype=np.uint8)
            pr = pg = pb = 0
            top = left = bottom = right = 0

        lh, lw = pa.shape
        visible = filters["layer_visibility"][layer_name]
        opacity_f = filters["layer_opacity"][layer_name]

        if visible and opacity_f > 0.0 and lh > 0 and lw > 0:
            ys_nz, xs_nz = np.nonzero(pa)
            if ys_nz.size > 0:
                my = ys_nz + top
                mx = xs_nz + left
                is_scalar = isinstance(pr, int)
                if first_visible and not include_paper_bg and opacity_f == 1.0:
                    mr[my, mx] = pr if is_scalar else pr[ys_nz, xs_nz]
                    mg[my, mx] = pg if is_scalar else pg[ys_nz, xs_nz]
                    mb[my, mx] = pb if is_scalar else pb[ys_nz, xs_nz]
                    ma[my, mx] = pa[ys_nz, xs_nz]
                    first_visible = False
                else:
                    sa = pa[ys_nz, xs_nz].astype(np.float32) * np.float32(opacity_f / 255.0)
                    da = ma[my, mx].astype(np.float32) * inv_255
                    inv_sa = 1.0 - sa
                    oa = sa + da * inv_sa
                    d_weight = da * inv_sa
                    inv_oa = 1.0 / oa
                    sr = np.float32(pr) if is_scalar else pr[ys_nz, xs_nz].astype(np.float32)
                    sg = np.float32(pg) if is_scalar else pg[ys_nz, xs_nz].astype(np.float32)
                    sb = np.float32(pb) if is_scalar else pb[ys_nz, xs_nz].astype(np.float32)
                    mr[my, mx] = np.clip(
                        np.rint((sr * sa + mr[my, mx].astype(np.float32) * d_weight) * inv_oa), 0, 255
                    ).astype(np.uint8)
                    mg[my, mx] = np.clip(
                        np.rint((sg * sa + mg[my, mx].astype(np.float32) * d_weight) * inv_oa), 0, 255
                    ).astype(np.uint8)
                    mb[my, mx] = np.clip(
                        np.rint((sb * sa + mb[my, mx].astype(np.float32) * d_weight) * inv_oa), 0, 255
                    ).astype(np.uint8)
                    ma[my, mx] = np.clip(np.rint(oa * np.float32(255.0)), 0, 255).astype(np.uint8)
                    first_visible = False

        # Channels must be ordered Alpha(-1), R(0), G(1), B(2) matching channel info headers.
        if lh == 0 or lw == 0:
            empty_chan = struct.pack(">H", 0)
            chan_bytes = [empty_chan, empty_chan, empty_chan, empty_chan]
        else:
            channels = [(p, 0) for p in (pa, pr, pg, pb) if not isinstance(p, int)]
            encoded = iter(_encode_planes(pa != 0, channels))
            chan_bytes = []
            for ch in (pa, pr, pg, pb):
                cnt, pl = _encode_constant_plane_rle(lh, lw, ch) if isinstance(ch, int) else next(encoded)
                chan_bytes.append(_wrap_channel_rle(cnt, pl))

        layer_records.extend(struct.pack(">iiii", top, left, bottom, right))
        layer_records.extend(struct.pack(">H", 4))
        for cid, cbytes in zip((-1, 0, 1, 2), chan_bytes):
            layer_records.extend(struct.pack(">hI", cid, len(cbytes)))
            layer_channel_data.extend(cbytes)

        opacity_byte = max(0, min(255, int(round(opacity_f * 255))))
        flags = 0x00 if visible else 0x02  # bit 1 (0x02) = layer invisible
        layer_records.extend(b"8BIMnorm" + struct.pack(">BBBB", opacity_byte, 0, flags, 0))

        extra = bytearray()
        extra.extend(struct.pack(">I", 0))  # Layer mask data length
        extra.extend(struct.pack(">I", 0))  # Layer blending ranges length
        extra.extend(_pascal_name_padded4(ASCII_LAYER_FALLBACK[layer_name]))
        extra.extend(_build_luni_block(layer_name))

        layer_records.extend(struct.pack(">I", len(extra)))
        layer_records.extend(extra)

    layer_info = struct.pack(">h", -layer_count) + bytes(layer_records) + bytes(layer_channel_data)
    if len(layer_info) % 2 != 0:
        layer_info += b"\x00"
    layer_and_mask = struct.pack(">I", len(layer_info)) + layer_info + struct.pack(">I", 0)

    # Merged composite image data: R, G, B, A planes with PackBits RLE
    all_counts: list[int] = []
    all_payload: list[bytes] = []
    if include_paper_bg:
        fg_mask = (mr != PAPER_RGB[0]) | (mg != PAPER_RGB[1]) | (mb != PAPER_RGB[2])
        for cnt, pl in _encode_planes(fg_mask, list(zip((mr, mg, mb), PAPER_RGB))):
            all_counts.extend(cnt)
            all_payload.append(pl)
        cnt_a, pl_a = _encode_constant_plane_rle(out_h, out_w, 255)
        all_counts.extend(cnt_a)
        all_payload.append(pl_a)
    else:
        for cnt, pl in _encode_planes(ma != 0, [(p, 0) for p in (mr, mg, mb, ma)]):
            all_counts.extend(cnt)
            all_payload.append(pl)

    image_data = (
        struct.pack(">H", 1)
        + struct.pack(f">{len(all_counts)}H", *all_counts)
        + b"".join(all_payload)
    )

    resources = _build_resolution_resource(dpi_f)

    out = bytearray()
    out.extend(b"8BPS")
    out.extend(struct.pack(">H", 1))          # version
    out.extend(b"\x00" * 6)                   # reserved
    out.extend(struct.pack(">H", 4))          # channels (RGBA)
    out.extend(struct.pack(">II", out_h, out_w))
    out.extend(struct.pack(">HH", 8, 3))      # 8-bit, RGB color mode
    out.extend(struct.pack(">I", 0))          # Color Mode Data section
    out.extend(struct.pack(">I", len(resources)))
    out.extend(resources)
    out.extend(struct.pack(">I", len(layer_and_mask)))
    out.extend(layer_and_mask)
    out.extend(image_data)
    return bytes(out)


def _write_layers(output, w, h, dpi, filters, layers, merged):
    records = bytearray()
    channel_data = []
    data_size = 0
    for name, layer in layers.items():
        records.extend(struct.pack(">iiiiH", *layer.bounds(), 4))
        for cid, index in ((-1, 3), (0, 0), (1, 1), (2, 2)):
            counts, length = layer.counts(index)
            size = 2 + len(counts) + length
            records.extend(struct.pack(">hI", cid, size))
            channel_data.append((layer, index, counts))
            data_size += size
        opacity = filters["layer_opacity"].get(name, 1.)
        flags = 0 if filters["layer_visibility"].get(name, True) else 2
        records.extend(b"8BIMnorm" + struct.pack(">BBBB", round(opacity * 255), 0, flags, 0))
        extra = bytes(8) + _pascal_name_padded4(ASCII_LAYER_FALLBACK[name]) + _build_luni_block(name)
        records.extend(struct.pack(">I", len(extra)) + extra)

    resources = _build_resolution_resource(dpi)
    output.write(struct.pack(">4sH6xHIIHHII", b"8BPS", 1, 4, h, w, 8, 3, 0, len(resources)))
    output.write(resources)
    size = 2 + len(records) + data_size
    padded = size + (size & 1)
    output.write(struct.pack(">IIh", padded + 8, padded, -len(layers)))
    output.write(records)
    for layer, index, counts in channel_data:
        output.write(b"\0\1" if counts else b"\0\0")
        output.write(counts)
        layer.write(index, output)
    output.write(bytes((size & 1) + 4))  # even padding then empty global mask
    output.write(b"\0\1")
    for index in range(4):
        output.write(merged.counts(index)[0])
    for index in range(4):
        merged.write(index, output)


def _write_psd(
    output, ir, *, scale=1, view_profile=None, layer_visibility=None, pen_visibility=None,
    layer_opacity=None, stroke_scale=1., occlusion_mode=None, include_paper_bg=False,
    dpi=144., png_output=None,
):
    from .png_renderer import PngStream

    scale = int(number(scale, 1, 4, "scale", integer=True))
    dpi = float(number(dpi, 1, 2400, "dpi"))
    filters = resolve_display_filters(
        view_profile=view_profile, layer_visibility=layer_visibility, pen_visibility=pen_visibility,
        layer_opacity=layer_opacity, stroke_scale=stroke_scale,
        occlusion_mode=ir.get("occlusion_mode", "full") if occlusion_mode is None else occlusion_mode,
    )
    w, h = int(ir["width"])*scale, int(ir["height"])*scale
    plan = RasterPlan(ir, filters, w, h, scale, paper=include_paper_bg, layers=True)
    # Small documents can be encoded entirely in memory. Large ones share
    # one temporary stream across every channel. It closes on errors too.
    with (TemporaryFile() if w*h > 2_000_000 else nullcontext()) as spool:
        png = PngStream(png_output, w, h) if png_output is not None else None
        _encode_strips(output, plan, dpi, png, spool)


def _encode_strips(output, plan, dpi, png, spool):
    w, h = plan.w, plan.h
    merged = native.RleLayer(w, h, merged=True, paper=plan.paper, spool=spool)
    layers = {}
    if plan.paper:
        layers["Paper"] = native.RleLayer(w, h, merged=True, paper=True)
    for name in GUIDE_LAYERS:
        layers[name] = native.RleLayer(w, h, color=plan.colors[name], spool=spool)

    def collect(name, pixels, left, top):
        layers[name].append(pixels, left, top)

    for y, rgba in plan.strips(on_layer=collect):
        merged.append(rgba, 0, y)
        if png is not None:
            png.append(rgba)
    if png is not None:
        png.finish()
    _write_layers(output, w, h, dpi, plan.filters, layers, merged)


def build_psd_bytes(ir: dict, **kwargs) -> bytes:
    if native is None:
        return _build_reference(ir, **kwargs)
    output = BytesIO()
    _write_psd(output, ir, **kwargs)
    return output.getvalue()


def export_psd(ir: dict, out_path: Path | str, **kwargs) -> Path:
    if native is None:
        return write_bytes_atomic(out_path, _build_reference(ir, **kwargs))
    with atomic_binary_writer(out_path) as output:
        _write_psd(output, ir, **kwargs)
    return Path(out_path)


def export_raster_pair(ir: dict, psd: Path, png: Path, **kwargs):
    """Called only inside a staging directory published as a single unit."""
    with atomic_binary_writer(psd) as psd_file, atomic_binary_writer(png) as png_file:
        _write_psd(psd_file, ir, png_output=png_file, **kwargs)
