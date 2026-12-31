"""Keep calibration coordinates in original pixels, decode only the visible underlay."""
import mmap
from pathlib import Path

from PIL import Image, PngImagePlugin
from PySide6.QtGui import QImage

from .._backend import native

_TRANSFORMS = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}


def _png_orientation(image):
    # Pillow normally decodes the whole PNG to read metadata following the IDAT
    # chunks. Seek past pixel data while keeping late EXIF and XMP usable.
    fp = image.fp
    position = fp.tell()
    try:
        fp.seek(8)
        after_pixels = False
        with PngImagePlugin.PngStream(fp) as chunks:
            while True:
                tag, offset, size = chunks.read()
                if tag == b"IEND":
                    break
                if tag == b"IDAT":
                    after_pixels = True
                if after_pixels and tag in (b"eXIf", b"tEXt", b"zTXt", b"iTXt"):
                    if size > PngImagePlugin.MAX_TEXT_MEMORY:
                        raise ValueError("Reference image metadata is too large")
                    if tag == b"eXIf" or fp.read(min(size, 32)).split(b"\0", 1)[0] in (
                        b"Raw profile type exif", b"XML:com.adobe.xmp", b"exif", b"xmp"
                    ):
                        fp.seek(offset)
                        chunks.call(tag, offset, size)
                fp.seek(offset + size + 4)
            image.info.update(chunks.im_info)
    finally:
        fp.seek(position)
    return Image.Image.getexif(image).get(274, 1)


def _check_size(width, height):
    if width * height > 40_000_000 or max(width, height) > 16384:
        raise ValueError("Reference images must be at most 40 million pixels and 16,384 pixels per side")


def _orientation(image):
    _check_size(*image.size)
    if (image.format == "PNG" and "exif" not in image.info and image.fp
            and not getattr(image, "is_animated", False)):
        return _png_orientation(image)
    return image.getexif().get(274, 1)


def oriented_size(image):
    return image.size[::-1] if _orientation(image) in (5, 6, 7, 8) else image.size


def _decode_preview(path, raw, target):
    if (native is None or raw.format not in ("PNG", "BMP") or raw.width * raw.height < 1_000_000
            or raw.mode not in ("RGB", "RGBA", "P", "L", "LA") or getattr(raw, "is_animated", False)):
        return None
    ratio = min(target[0] / raw.width, target[1] / raw.height)
    if ratio >= 1:
        return None
    try:
        from .._preview import decode
    except ImportError:
        return None
    w, h = (max(1, round(v * ratio)) for v in raw.size)
    pixels = decode(str(path), 1 if raw.format == "PNG" else 2, *raw.size, w, h)
    if pixels is not None:
        return pixels, w, h
    return None


def _webp_reference(path, bounds):
    # Pillow opens even a static WebP through an animation decoder with two
    # full-resolution canvases. Read the container before selecting the decoder.
    if native is None:
        return None
    with path.open("rb") as fp:
        head = fp.read(12)
        if head[:4] != b"RIFF" or head[8:] != b"WEBP":
            return None
        try:
            from .. import _preview
        except ImportError:
            return None
        if not _preview.supports_webp:
            return None
        with mmap.mmap(fp.fileno(), 0, access=mmap.ACCESS_READ) as data:
            header = _preview.webp_info(data)
            if header is None:  # e.g. animation, use the original first-frame path
                return None
            sw, sh, info = header
            _check_size(sw, sh)
            orientation = 1
            if info:
                with Image.new("L", (1, 1)) as metadata:
                    metadata.info = info
                    orientation = metadata.getexif().get(274, 1)
            rotated = orientation in (5, 6, 7, 8)
            size = (sh, sw) if rotated else (sw, sh)
            if bounds is None:
                return None, size
            ratio = min(bounds[0] / size[0], bounds[1] / size[1])
            if ratio >= 1 or sw * sh < 1_000_000:
                return None
            w, h = max(1, round(sw * ratio)), max(1, round(sh * ratio))
            pixels = _preview.webp_decode(data, sw, sh, w, h)
            if pixels is not None:
                return _qimage(pixels, w, h, orientation), size
    return None


def _qimage(pixels, w, h, orientation=1):
    if orientation in _TRANSFORMS:
        image = Image.frombytes("RGBA", (w, h), pixels).transpose(_TRANSFORMS[orientation])
        pixels, (w, h) = image.tobytes(), image.size
    # PySide keeps a reference to the immutable pixel buffer.
    return QImage(pixels, w, h, w * 4, QImage.Format.Format_RGBA8888)


def reference_size(path):
    path = Path(path)
    result = _webp_reference(path, None)
    if result is not None:
        return result[1]
    with Image.open(path) as header:
        return oriented_size(header)


def load_reference(path: Path, bounds=None) -> tuple[QImage, tuple[int, int]]:
    path = Path(path)
    if bounds:
        result = _webp_reference(path, bounds)
        if result is not None:
            return result
    with Image.open(path) as raw:
        orientation = _orientation(raw)
        rotated = orientation in (5, 6, 7, 8)
        size = raw.size[::-1] if rotated else raw.size
        image = raw
        if bounds:
            target = bounds[::-1] if rotated else bounds
            preview = _decode_preview(path, raw, target)
            if preview is not None:
                return _qimage(*preview, orientation), size
            # JPEG supports smaller DCT levels before the thumbnail resize.
            raw.draft(None, target)
            raw.thumbnail(target, Image.Resampling.LANCZOS)
        if orientation in _TRANSFORMS:
            image = image.transpose(_TRANSFORMS[orientation])
        if image.mode != "RGBA":
            image = image.convert("RGBA")
        return _qimage(image.tobytes(), *image.size), size
