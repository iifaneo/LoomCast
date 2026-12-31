"""Bounded, full-resolution RGBA strips for PNG and Photoshop output.

Pillow calculates the joins once in uncut coordinates. Quantize before moving
commands into a strip, since truncating a negative coordinate *after* moving it
introduces seams. Each strip is independently composited in guide-layer order.
"""
from collections import defaultdict
from math import ceil, floor

from PIL import Image, ImageDraw

from .._backend import native
from ..core.guide_styles import GUIDE_LAYERS
from .raster import _draw_polyline_on_mask, hex_to_rgb, stroke_effective_opacity


class _Recorder(ImageDraw.ImageDraw):
    """Use Pillow's own wide-line joint geometry with an integer command sink."""

    def __init__(self, sink):
        self.draw = sink
        self.mode = "L"
        self.palette = None


class _Mask:
    def __init__(self, items, rgb, opacity, width, height, rows):
        self.rgb = rgb
        self.opacity = opacity
        self.rows = rows
        self.commands = defaultdict(list)
        pad = ceil(max(w for _, w in items)) + 2
        self.left = max(0, floor(min(x for pts, _ in items for x, _ in pts)) - pad)
        self.right = min(width, ceil(max(x for pts, _ in items for x, _ in pts)) + pad)
        self.top = max(0, floor(min(y for pts, _ in items for _, y in pts)) - pad)
        self.bottom = min(height, ceil(max(y for pts, _ in items for _, y in pts)) + pad)
        if self.left >= self.right or self.top >= self.bottom:
            return
        recorder = _Recorder(self)
        for pts, w in items:
            local = [((x - self.left)*2, (y - self.top)*2) for x, y in pts]
            _draw_polyline_on_mask(recorder, local, w * 2)

    @staticmethod
    def draw_ink(ink):
        return ink

    def _record(self, method, xy, pad, args):
        if len(xy) == 2:
            (x, y), (u, v) = xy
            y, v = int(y), int(v)
            points = [(int(x), y), (int(u), v)]
            low, high = min(y, v), max(y, v)
        else:
            points = [(int(x), int(y)) for x, y in xy]
            low, high = min(p[1] for p in points), max(p[1] for p in points)
        lo = max(0, low - pad) // 2 + self.top
        hi = min(self.bottom-1, (high + pad) // 2 + self.top)
        if hi < lo:
            return
        for band in range(lo // self.rows, hi // self.rows + 1):
            shift = 2 * max(0, band*self.rows - self.top)
            if len(points) > 8 and lo // self.rows != hi // self.rows:
                # Clip only whole edges. Let Pillow clip edge endpoints, so
                # its line rasterization stays identical across every strip.
                start = None
                low = shift - pad
                high = ((band + 1)*self.rows-self.top)*2 + pad
                for index in range(len(points)-1):
                    a, b = points[index][1], points[index+1][1]
                    if (a < low and b < low) or (a > high and b > high):
                        if start is not None:
                            local = [(x, y-shift) for x, y in points[start:index+1]]
                            self.commands[band].append((method, local, args))
                            start = None
                    elif start is None:
                        start = index
                if start is None:
                    continue
                local = [(x, y-shift) for x, y in points[start:]]
            else:
                local = [(x, y-shift) for x, y in points] if shift else points
            self.commands[band].append((method, local, args))

    def draw_lines(self, xy, ink, width):
        self._record("draw_lines", xy, width+2, (ink, width))

    def draw_pieslice(self, xy, start, end, ink, fill):
        self._record("draw_pieslice", xy, 2, (start, end, ink, fill))

    def draw_ellipse(self, xy, ink, fill):
        self._record("draw_ellipse", (xy[:2], xy[2:]), 2, (ink, fill))

    def render(self, band, target, left, first, scratch):
        commands = self.commands.pop(band, None)
        if not commands:
            return
        y0 = max(self.top, band*self.rows)
        w = self.right - self.left
        h = min(self.bottom, (band+1)*self.rows) - y0
        # The buffer is private, writable and never recycled until the
        # compositor has finished reading the previous mask.
        raw = scratch[:w*h*4]
        native.clear(raw)
        mask = Image.frombuffer("L", (w*2, h*2), raw, "raw", "L", 0, 1)
        if mask.readonly:
            mask.readonly = 0
        else:
            # Pillow versions that copy on construction must also copy back.
            raw = None
        draw = ImageDraw.Draw(mask).draw
        for method, points, args in commands:
            getattr(draw, method)(points, *args)
        native.paint_mask(target, raw if raw is not None else mask.tobytes(), self.left-left, y0-band*self.rows,
                          w, h, self.rgb, self.opacity, first)


class RasterPlan:
    """One-shot render plan. Consumers can encode a layer before it is released."""

    strip_pixels = 98304

    def __init__(self, ir, filters, width, height, scale, *, offset=(0., 0.), paper=False, layers=False):
        self.w, self.h = width, height
        self.paper = paper
        self.filters = filters
        if width <= 0 or height <= 0:
            raise ValueError("Canvas dimensions must be positive")
        self.rows = max(1, min(height, self.strip_pixels // width))
        ox, oy = offset
        groups = {name: {} for name in GUIDE_LAYERS}
        mode = filters["occlusion_mode"]
        for stroke in ir["strokes"]:
            name = stroke["layer"]
            if name not in groups or not filters["pen_visibility"].get(stroke["pen"], True):
                continue
            if not layers and (not filters["layer_visibility"][name] or filters["layer_opacity"][name] == 0.):
                continue
            if mode == "visible_only" and stroke.get("occluded"):
                continue
            op = stroke_effective_opacity(stroke, mode)
            if op <= 0. or len(stroke.get("points", ())) < 2:
                continue
            key = hex_to_rgb(stroke["color"]), round(op, 4)
            pts = [((x-ox)*scale, (y-oy)*scale) for x, y in stroke["points"]]
            size = max(.5, float(stroke["width"])*filters["stroke_scale"]*scale)
            groups[name].setdefault(key, []).append((pts, size))

        self.layers = {}
        self.colors = {}
        for name, grouped in groups.items():
            masks = [_Mask(items, rgb, op, width, height, self.rows) for (rgb, op), items in grouped.items()]
            self.colors[name] = masks[0].rgb if len(masks) == 1 else None
            self.layers[name] = [m for m in masks if m.commands]

    def strips(self, *, on_layer=None, canvas=None):
        """Yield (y, RGBA) in top-down order, keeping at most one uncompressed layer strip."""
        capacity = self.w*self.rows*4
        scratch = memoryview(bytearray(capacity))
        buf = memoryview(bytearray(capacity))
        target = memoryview(bytearray(capacity)) if canvas is None else memoryview(canvas)
        for band, top in enumerate(range(0, self.h, self.rows)):
            h = min(self.rows, self.h-top)
            if canvas is None:
                block = target[:h*self.w*4]
                native.clear(block, self.paper)
            else:
                block = target[top*self.w*4:(top+h)*self.w*4]
                if self.paper:
                    native.clear(block, True)
            dest = block.cast('B', (h, self.w, 4))
            for name, masks in self.layers.items():
                active = [m for m in masks if band in m.commands]
                if not active:
                    continue
                left = min(m.left for m in active)
                right = max(m.right for m in active)
                raw = buf[:h*(right-left)*4]
                native.clear(raw)
                layer = raw.cast('B', (h, right-left, 4))
                for mask in active:
                    mask.render(band, layer, left, mask is masks[0], scratch)
                if on_layer:
                    on_layer(name, layer, left, top)
                op = self.filters["layer_opacity"][name]
                if self.filters["layer_visibility"][name] and op > 0.:
                    native.composite(dest, layer, left, 0, op)
                del layer
            yield top, dest

    def image(self):
        canvas = bytearray(self.h*self.w*4)
        for _ in self.strips(canvas=canvas):
            pass
        return Image.frombuffer("RGBA", (self.w, self.h), canvas, "raw", "RGBA", 0, 1)
