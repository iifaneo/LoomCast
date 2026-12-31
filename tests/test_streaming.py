"""Decoded-image parity, including every pixel on both sides of a strip boundary."""
from io import BytesIO
import random
from xml.sax.saxutils import quoteattr

import numpy as np
from PIL import Image
from psd_tools import PSDImage
import pytest

from loomcast._backend import native
from loomcast.core import compile_projection, load_builtin_dna, make_scene
from loomcast.core.validation import atomic_binary_writer
from loomcast.render import png_renderer as png, psd_exporter as psd
from loomcast.render.bands import RasterPlan
from loomcast.render.overlay_renderer import export_fit_overlays
from loomcast.render.svg_exporter import quoteattr as svg_attr


@pytest.fixture(scope="module")
def portrait():
    w, h = 481, 579
    scene = make_scene("portrait", "fisheye", w, h)
    scene.update(gaze={}, detail_marks=["Eyelids", "Lips", "NoseAndEar"])
    return compile_projection(w, h, scene, load_builtin_dna("base_female"), occlusion_mode="dim_occluded")


def assert_pixels(left, right):
    assert left.size == right.size and left.mode == right.mode
    assert left.tobytes() == right.tobytes()


@pytest.mark.parametrize("options", [
    {},
    {"scale": 2, "transparent": False, "stroke_scale": 1.7},
    {"layer_visibility": {"Perspective": False}, "occlusion_mode": "visible_only"},
    {"zoom": 3.5, "box": [114.8, 27.5, 187.1, 260.2], "layer_opacity": {"Structure": .51}},
    {"box": [-3.3, -15.7, 402.7, 514.4], "zoom": 2, "layers": ["Structure", "Planes"]},
    {"layers": []},
])
def test_streamed_png_matches_reference(portrait, options):
    ir, _ = portrait
    filters, w, h, scale, offset = png._layout(ir, **options)
    ref = png._render_reference(ir, w, h, filters, scale, offset, options.get("transparent", True))
    assert_pixels(ref, png.render_png(ir, **options))
    with Image.open(BytesIO(png.render_png_bytes(ir, **options))) as actual:
        assert_pixels(ref, actual)


def test_labels_legend_and_overlaps(portrait, monkeypatch):
    ir, snap = portrait
    anchors = dict(snap["projection"]["anchors"])
    for i, y in enumerate((0, .8, 3.2, 22, 49.2, 86.4, 89, 100, 177.3, 279.5, 578.1)):
        anchors[f"Mark{i}"] = dict(in_frame=True, screen=(183.5 if i % 2 else 412., y))
    kwargs = dict(anchors=anchors, show_labels=True, show_legend=True, transparent=False)
    original = png.native
    monkeypatch.setattr(png, "native", None)
    expected = png.render_png(ir, **kwargs)
    monkeypatch.setattr(png, "native", original)
    with Image.open(BytesIO(png.render_png_bytes(ir, **kwargs))) as actual:
        assert_pixels(expected, actual)


@pytest.mark.skipif(native is None, reason="strip renderer")
def test_short_bands_wide_joins_and_clipped_endpoints(portrait, monkeypatch):
    ir, _ = portrait
    rng = random.Random(7132)
    strokes = []
    for i, stroke in enumerate(ir["strokes"][:24]):
        pts = [(rng.uniform(-70, 296), rng.uniform(-42, 280)) for _ in range(11)]
        strokes.append(dict(stroke, points=pts, width=1+i%9, opacity=.59))
    custom = dict(ir, width=227, height=219, strokes=strokes)
    f, w, h, k, offset = png._layout(custom)
    expected = png._render_reference(custom, w, h, f, k, offset, True)
    monkeypatch.setattr(RasterPlan, "strip_pixels", w*7)
    plan = RasterPlan(custom, f, w, h, k)
    assert plan.rows == 7
    assert_pixels(expected, plan.image())


@pytest.mark.parametrize("options", [
    {"scale": 3, "layer_visibility": {"Structure": False}, "layer_opacity": {"Perspective": .23}},
    {"include_paper_bg": True, "stroke_scale": 1.4},
    {"pen_visibility": {"Perspective": False}, "occlusion_mode": "visible_only"},
])
def test_decoded_psd_planes_and_composite(portrait, options):
    ir, _ = portrait
    old = PSDImage.open(BytesIO(psd._build_reference(ir, **options)))
    new = PSDImage.open(BytesIO(psd.build_psd_bytes(ir, **options)))
    assert len(old) == len(new)
    for a, b in zip(old, new, strict=True):
        assert (a.name, a.bbox, a.opacity, a.visible) == (b.name, b.bbox, b.opacity, b.visible)
        if a.width:
            np.testing.assert_array_equal(a.numpy(), b.numpy())
    assert_pixels(old.topil(), new.topil())


@pytest.mark.skipif(native is None, reason="native PackBits")
def test_spooled_rows_preserve_byte_stream_and_detect_corruption():
    rng = np.random.default_rng(4711)
    data = rng.integers(0, 256, size=(177, 1025, 4), dtype=np.uint8)
    stream = BytesIO()
    cached = native.RleLayer(1025, 177)
    spooled = native.RleLayer(1025, 177, spool=stream)
    for layer in (cached, spooled):
        for top in range(0, len(data), 16):
            layer.append(data[top:top+16], 0, top)
        with pytest.raises(ValueError):
            layer.append(data, 0, 0)
    for k in range(4):
        a, b = BytesIO(), BytesIO()
        assert cached.counts(k) == spooled.counts(k)
        cached.write(k, a)
        spooled.write(k, b)
        assert a.getvalue() == b.getvalue()
    stream.truncate(0)
    with pytest.raises(OSError):
        spooled.write(0, BytesIO())


@pytest.mark.skipif(native is None, reason="native buffers")
def test_native_bounds():
    pixels = np.zeros((10, 8, 4), dtype=np.uint8)
    with pytest.raises(ValueError):
        native.paint_mask(pixels, b"\0"*4, 8, 1, 1, 1, (0, 0, 0), 1., False)
    with pytest.raises(ValueError):
        native.composite(pixels, pixels, -1, 0, 1.)
    with pytest.raises(ValueError):
        native.png_rows(pixels, bytearray(3))
    with pytest.raises(ValueError):
        native.RleLayer(65537, 1)


def test_output_failure_never_publishes_partial_data(portrait, tmp_path, monkeypatch):
    target = tmp_path / "output.png"
    target.write_bytes(b"old")
    with pytest.raises(OSError):
        with atomic_binary_writer(target) as stream:
            stream.write(b"half")
            raise OSError("disk full")
    if native is not None:
        def fail(self, pixels):
            raise OSError("encoder failed")
        monkeypatch.setattr(png.PngStream, "append", fail)
        with pytest.raises(OSError):
            png.export_png(portrait[0], target)
    assert list(tmp_path.iterdir()) == [target] and target.read_bytes() == b"old"


def test_no_partial_overlays_when_late_input_is_corrupt(tmp_path):
    good, bad = tmp_path / "good.png", tmp_path / "bad.png"
    Image.new("RGB", (96, 72), "navy").save(good)
    bad.write_bytes(good.read_bytes()[:45])
    views = [dict(config=dict(width=96, height=72), image=p) for p in (good, bad)]
    out = tmp_path / "overlays"
    out.mkdir()
    prior = out / "view-1.png"
    prior.write_bytes(b"prior")
    with pytest.raises(OSError):
        export_fit_overlays(views, {"views": [{"points": {}}, {"points": {}}]}, out)
    assert prior.read_bytes() == b"prior"
    assert not list(tmp_path.glob(".overlay-*"))


@pytest.mark.parametrize("text", ["Angle", "'<a&b>\t\n", '"', 'Quotes"\'\r'])
def test_svg_attribute_escaping(text):
    assert quoteattr(text) == svg_attr(text)


@pytest.mark.parametrize("points", [
    [[0., .29887, .3228], [0., -.023, -.4756], [.002, -.56377, .032]],
    [[0., -.021, .237], [.421, .235, -.102], [.5, -.1234, .333]],
    [[-0., .111111, .032], [0., 0., 0.], [.01, .13, .4321]],
])
def test_link_sampling_preserves_rounding_and_signed_zero(points):
    from loomcast.core.planes import ConstructionGuides

    pts = np.asarray(points)
    samples = np.linspace(pts[:-1], pts[1:], 24, axis=1, endpoint=False)
    expected = np.vstack((samples.reshape(-1, 3), pts[-1]))
    assert expected.tobytes() == np.asarray(ConstructionGuides.sample(points)).tobytes()


def test_svg_coordinates_match_python_on_decimal_boundaries():
    import math
    from loomcast.render.svg_exporter import _fmt_num

    if native is None:
        pytest.skip("optional accelerator")
    rng = random.Random(17538)
    values = [0., -0., 10., 0.00005, -0.00005, 1e-100, 1e100, -1.5001, 100.99999, 4.005]
    for _ in range(1024):
        v = (rng.randint(-300_000_000, 300_000_000)+.5)/10000
        values.extend([v, math.nextafter(v, 0), math.nextafter(v, math.inf), rng.random()])
    points = list(zip(values, reversed(values)))
    assert native.svg_points(points) == " ".join(f"{_fmt_num(x)},{_fmt_num(y)}" for x, y in points)


