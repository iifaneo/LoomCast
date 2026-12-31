"""Build Windows canvas assets and bake bilingual toolbar labels from system fonts."""
import argparse
import json
import os
import re
from pathlib import Path
import struct

from PIL import Image, ImageDraw, ImageFont

from loomcast.localization import CATALOG_DIR
from loomcast.stage.portable import build_catalog

LABELS = (
    "↗  Drag SVG", "↗  Drag 3 SVGs", "↗  Drag PSD", "↗  Drag PNG",
    "Controls", "Calibrate", "Pin", "Overlay", "BG", "×",
    "Click-through on · Ctrl+Shift+O to exit",
    "Shortcut busy. Click-through disabled",
    "Opening editor…", "View reset", "Editor unavailable. Canvas restored",
    "Drag to your art app · Right-click for formats", "Controls  ·  Tab",
    "Calibrate  ·  Ctrl+Shift+C", "Always on top  ·  Ctrl+Shift+T",
    "Click-through overlay  ·  Ctrl+Shift+O", "Transparent / White / Gray / Checker", "Close window",
    "Updating canvas…", "Pin shortcut busy. Use the toolbar",
    "Aim in front of the head, outside the eyes",
    "Chinese", "Switch to Chinese  ·  Ctrl+Shift+L",
)
DPIS = (96, 120, 144, 168, 192, 240, 288)


def build_languages(out):
    def read(name):
        return json.loads((CATALOG_DIR / f"{name}.json").read_text(encoding="utf-8"))

    native = read("zh_native")
    names = read("zh_names")
    ui = {**names, **read("zh_ui"), **native}
    aliases = {value: key for key, value in names.items()}
    if len(aliases) != len(names):
        raise ValueError("Duplicate legacy identifier")
    # Split once at build time. Most specific templates match first.
    messages = []
    for source, translation in read("zh_messages").items():
        if source == "View {0}":
            continue
        parts = re.split(r"\{([0-9]+)\}", source)
        messages.append([parts[::2], [int(n) for n in parts[1::2]], translation])
    messages.sort(key=lambda row: sum(map(len, row[0])), reverse=True)
    data = {"en": read("en_names"), "zh": ui, "aliases": aliases, "messages": messages}
    (out / "language.json").write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    return native


def render_labels(out, font_path):
    # Store only finished toolbar artwork. Keep font files on the build host.
    native = build_languages(out)
    for language in ("en", "zh"):
        labels = (*LABELS[:-2], native["Chinese"], LABELS[-1]) if language == "en" else (
            *(native[text] for text in LABELS[:-2]), "EN", native[LABELS[-1]]
        )
        for dpi in DPIS:
            font = ImageFont.truetype(str(font_path), round(12*dpi/96))
            with (out / f"toolbar-{language}-{dpi}.bin").open("wb") as stream:
                for text in labels:
                    x, y, r, b = font.getbbox(text)
                    with Image.new("L", (r-x, b-y)) as image:
                        ImageDraw.Draw(image).text((-x, -y), text, font=font, fill=255)
                        stream.write(struct.pack("<HH", *image.size))
                        stream.write(image.tobytes())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--font", type=Path, default=Path(os.environ["WINDIR"]) / "Fonts" / "msyh.ttc")
    args = parser.parse_args()
    count = build_catalog(args.out)
    render_labels(args.out, args.font)
    print(f"Built {count} shared geometry records in {args.out}")


if __name__ == "__main__":
    main()
