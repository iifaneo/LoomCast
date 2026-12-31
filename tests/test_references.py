"""A smaller underlay may never change the calibrated pixel coordinate system."""
import gc
import struct
import sys
from unittest.mock import patch
import zlib

import pytest
from PIL import Image, ImageOps

pytest.importorskip("PySide6")
from loomcast.ui import references as refs  # noqa: E402


def check_preview(path, bounds, original, *, tolerance=1):
    preview, size = refs.load_reference(path, bounds)
    assert size == original.size
    assert preview.width() <= bounds[0] and preview.height() <= bounds[1]
    assert not preview.isNull()
    gc.collect()
    for x, y in [(.25, .25), (.25, .75), (.75, .25), (.75, .75)]:
        a = preview.pixelColor(int(x*preview.width()), int(y*preview.height())).getRgb()
        b = original.getpixel((int(x*original.width), int(y*original.height)))
        assert max(abs(i-j) for i, j in zip(a, b)) <= tolerance, (a, b)
    path.unlink()  # No lingering file or decoder lock, even on Windows.
    return preview


@pytest.mark.parametrize("orientation", range(1, 9))
@pytest.mark.parametrize("fmt", ["PNG", "JPEG"])
def test_scaled_orientation(tmp_path, orientation, fmt):
    path = tmp_path / f"Oriented image 🧭.{fmt}"
    source = Image.new("RGB", (1440, 800), "red")
    for x, y, color in [(0, 400, "green"), (720, 0, "blue"), (720, 400, "yellow")]:
        source.paste(color, (x, y, x + 720, y + 400))
    exif = Image.Exif()
    exif[274] = orientation
    source.save(path, exif=exif)
    with Image.open(path) as img:
        size = refs.oriented_size(img)
        oriented = ImageOps.exif_transpose(img).convert("RGBA")
    assert size == oriented.size
    check_preview(path, (540, 390), oriented, tolerance=3)


@pytest.mark.parametrize("mode,fmt", [
    ("RGB", "BMP"), ("RGB", "PNG"), ("RGBA", "PNG"), ("P", "PNG"), ("L", "PNG"), ("LA", "PNG")
])
def test_preview_does_not_materialize_full_image(tmp_path, mode, fmt):
    path = tmp_path / f"Reference.{fmt}"
    source = Image.new("RGBA", (1280, 960), (123, 45, 67, 210)).convert(mode)
    source.save(path)
    with Image.open(path) as raw:
        with patch.object(raw, "load", side_effect=AssertionError("size must not decode pixels")):
            assert refs.oriented_size(raw) == (1280, 960)
    with Image.open(path) as raw:
        expected = raw.convert("RGBA")
    if sys.platform == "win32" and refs.native is not None:
        pytest.importorskip("loomcast._preview")
        with patch.object(Image.Image, "thumbnail", side_effect=AssertionError("decoded full sized image")):
            preview = check_preview(path, (400, 300), expected, tolerance=3)
    else:
        preview = check_preview(path, (400, 300), expected, tolerance=3)
    assert (preview.width(), preview.height()) == (400, 300)


def test_after_idat_orientation(tmp_path):
    path = tmp_path / "trailing.png"
    Image.new("RGB", (1280, 900), "yellow").save(path)
    exif = Image.Exif()
    exif[274] = 6
    content = b"eXIf" + exif.tobytes()[6:]
    data = path.read_bytes()
    chunk = struct.pack(">I", len(content)-4) + content + struct.pack(">I", zlib.crc32(content))
    path.write_bytes(data[:-12] + chunk + data[-12:])
    with Image.open(path) as img:
        with patch.object(img, "load", side_effect=AssertionError):
            assert refs.oriented_size(img) == (900, 1280)
    preview, size = refs.load_reference(path, (256, 256))
    assert size == (900, 1280) and (preview.width(), preview.height()) == (180, 256)


def test_full_size_exact_and_decoder_fallback(tmp_path):
    path = tmp_path / "full.png"
    im = Image.new("RGBA", (1024, 1024), (11, 21, 139, 127))
    im.save(path)
    preview, size = refs.load_reference(path)
    assert size == im.size and preview.pixelColor(700, 732).getRgb() == (11, 21, 139, 127)
    with patch.object(refs, "_decode_preview", return_value=None):
        check_preview(path, (380, 300), im, tolerance=3)


def test_corrupt_and_oversized_header(tmp_path):
    path = tmp_path / "bad.png"
    Image.new("RGB", (16385, 1)).save(path)
    with pytest.raises(ValueError, match="16,?384"):
        refs.load_reference(path, (128, 100))
    Image.new("RGB", (1456, 1024), "cyan").save(path)
    path.write_bytes(path.read_bytes()[:128])
    with pytest.raises((OSError, ValueError, SyntaxError, struct.error)):
        refs.load_reference(path, (128, 100))


def test_native_preview_validation(tmp_path):
    if refs.native is None:
        pytest.skip("native disabled")
    preview = pytest.importorskip("loomcast._preview")
    path = tmp_path / "ref.bmp"
    Image.new("RGB", (1600, 800)).save(path)
    for kind, dims in [(1, (1, 1, 0, 1)), (3, (1, 1, 1, 1)), (1, (16000, 9000, 16, 16))]:
        with pytest.raises(ValueError):
            preview.decode(str(path), kind, *dims)
    assert preview.decode(str(path), 2, 1599, 800, 50, 50) is None
    assert preview.decode(str(path), 1, 1600, 800, 50, 50) is None
    assert preview.decode(str(path), 2, 1600, 800, 50, 50) == b"\x00\x00\x00\xff" * 2500

@pytest.mark.parametrize("lossless", [True, False])
@pytest.mark.parametrize("orientation", [1, 5, 6, 8])
def test_webp_preview(tmp_path, lossless, orientation):
    path = tmp_path / "Unusual extension.img"
    source = Image.new("RGBA", (1440, 800), (24, 50, 100, 140))
    source.paste((80, 125, 40, 188), (0, 0, 720, 800))
    source.paste((0, 0, 100, 255), (0, 400, 1440, 800))
    exif = Image.Exif()
    exif[274] = orientation
    source.save(path, "WEBP", exif=exif, lossless=lossless, quality=90)
    with Image.open(path) as img:
        expected = ImageOps.exif_transpose(img).convert("RGBA")
    assert refs.reference_size(path) == expected.size
    from contextlib import nullcontext
    guard = nullcontext()
    if refs.native is not None and sys.platform == "win32":
        codec = pytest.importorskip("loomcast._preview")
        if codec.supports_webp:
            guard = patch.object(Image, "open", side_effect=AssertionError("full WebP decoder used"))
    with guard:
        preview = check_preview(path, (415, 415), expected, tolerance=4)
    assert max(preview.width(), preview.height()) == 415


def test_animated_webp_keeps_first_frame(tmp_path):
    path = tmp_path / "animation.webp"
    first = Image.new("RGB", (1256, 1024), (255, 0, 0))
    second = Image.new("RGB", first.size, (0, 0, 255))
    first.save(path, append_images=[second], save_all=True, lossless=True, duration=200)
    assert refs.reference_size(path) == first.size
    check_preview(path, (320, 240), first.convert("RGBA"))


def test_webp_decoder_limits(tmp_path):
    if refs.native is None:
        pytest.skip("native disabled")
    codec = pytest.importorskip("loomcast._preview")
    assert codec.webp_info(b"") is None
    assert codec.webp_info(b"RIFF" + bytes(4) + b"WEBP") is None
    if not codec.supports_webp:
        pytest.skip("libwebp not linked")
    path = tmp_path / "image.webp"
    Image.new("L", (100, 80)).save(path)
    src = path.read_bytes()
    assert codec.webp_info(src) == (100, 80, {})
    assert codec.webp_decode(src, 101, 80, 50, 40) is None
    with pytest.raises(ValueError):
        codec.webp_decode(src, 100, 80, 50, 50000)
