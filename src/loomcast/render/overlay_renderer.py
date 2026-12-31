"""Pure-Pillow diagnostic overlay renderer for head/neck DNA fitting reports."""
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageOps

from ..core.validation import atomic_binary_writer, file_sha256
from ..errors import VALIDATION_ERROR, LoomCastError


def render_fit_overlay(
    image_path: Path | str,
    expected_size: tuple[int, int] | list[int],
    view_report: dict,
) -> Image.Image:
    """Draw observed targets, projected markers, and optional crown bounds onto a reference image."""
    w, h = int(expected_size[0]), int(expected_size[1])
    image = Image.open(image_path)
    try:
        # Decode RGB once. In-place orientation avoids copying the full
        # raster twice for images that already have the requested layout.
        ImageOps.exif_transpose(image, in_place=True)
        if image.size != (w, h):
            raise LoomCastError(
                VALIDATION_ERROR,
                "The reference image and canvas have different dimensions. Check cropping, orientation and uniform scale",
                details={"image_size": list(image.size), "expected_size": [w, h], "path": str(image_path)},
            )
        if image.mode != "RGB":
            raw = image
            image = raw.convert("RGB")
            raw.close()
        elif getattr(image, "fp", None):
            # Multi-frame inputs keep a file descriptor open after load().
            image.fp.close()
            image.fp = None
    except BaseException:
        image.close()
        raise
    draw = ImageDraw.Draw(image)
    r = max(4, round(min(image.size) * 0.005))
    for item in view_report["points"].values():
        x, y = item["target"]
        draw.ellipse((x - r, y - r, x + r, y + r), outline="#00cbd4", width=2)
        draw.text((x + r + 1, y + r), str(item["id"]), fill="white", stroke_width=1, stroke_fill="#12313a")
        if item["in_frame"]:
            u, v = item["after"]
            color = "#9a899f" if item["blocked_by"] else "#ff5533"
            draw.rectangle((u - r / 2, v - r / 2, u + r / 2, v + r / 2), fill=color, outline="white")
    if "crown" in view_report:
        crown = view_report["crown"]
        for x, y in crown["inferred_segment"]:
            draw.ellipse((x - r, y - r, x + r, y + r), outline="#f4a42d", width=2)
        if crown["projected_cap"]:
            x, y = crown["projected_cap"]
            draw.ellipse((x - r - 2, y - r - 2, x + r + 2, y + r + 2), outline="#2461c8", width=2)
        for name, color in (("outer", "#00cbd4"), ("projected_root", "#7f4bee"), ("projected_hair", "#ff5533")):
            if crown[name]:
                x, y = crown[name]
                draw.rectangle((x - r / 2, y - r / 2, x + r / 2, y + r / 2), fill=color, outline="white")
    return image


def render_fit_overlays_in_memory(views: list[dict], report: dict) -> list[tuple[int, Image.Image]]:
    """Pre-render overlays for all views carrying an image path (validates sizes before disk writes)."""
    rendered: list[tuple[int, Image.Image]] = []
    for i, (view, row) in enumerate(zip(views, report["views"], strict=True), 1):
        img_path = view.get("image")
        if img_path is not None:
            cfg = view["config"]
            img = render_fit_overlay(img_path, (cfg["width"], cfg["height"]), row)
            rendered.append((i, img))
    return rendered


def save_fit_overlays(rendered: list[tuple[int, Image.Image]], out_dir: Path) -> list[dict]:
    """Atomically write pre-rendered overlay images as view-<i>.png and return metadata."""
    entries: list[dict] = []
    for i, image in rendered:
        out_path = out_dir / f"view-{i}.png"
        with atomic_binary_writer(out_path) as stream:
            image.save(stream, format="PNG")
        entries.append({"view": i, "path": str(out_path), "sha256": file_sha256(out_path)})
    return entries


def export_fit_overlays(views: list[dict], report: dict, out_dir: Path) -> list[dict]:
    """Render and atomically save fit diagnostic overlays for every view containing an image."""
    def generate():
        for i, (view, row) in enumerate(zip(views, report["views"], strict=True), 1):
            if view.get("image") is None:
                continue
            cfg = view["config"]
            image = render_fit_overlay(view["image"], (cfg["width"], cfg["height"]), row)
            try:
                yield i, image
            finally:
                image.close()

    out_dir = Path(out_dir)
    if not any(v.get("image") is not None for v in views) and len(views) == len(report["views"]):
        return []
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out_dir.parent, prefix=".overlay-") as tmp:
        entries = save_fit_overlays(generate(), Path(tmp))
        out_dir.mkdir(parents=True, exist_ok=True)
        for entry in entries:
            path = Path(entry["path"])
            target = out_dir / path.name
            path.replace(target)
            entry["path"] = str(target)
        return entries
