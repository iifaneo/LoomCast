"""Build the Windows resident canvas assets from the application and system UI font."""
import argparse
import os
from pathlib import Path
import struct

from PIL import Image, ImageDraw, ImageFont

from loomcast.stage.portable import build_catalog

LABELS = (
    "↗  拖出 SVG", "↗  拖出 4-SVG", "↗  拖出 PSD", "↗  拖出 PNG",
    "控制台", "校准", "置顶", "穿透", "底色", "×",
    "穿透叠图中  ·  Ctrl+Shift+O 恢复交互",
    "热键被占用，已停用鼠标穿透",
    "正在打开编辑器…", "已重置视角", "编辑器启动失败，画布已恢复",
    "拖出文件至绘画软件  ·  右键切换格式", "微调控制台  ·  Tab",
    "参考图校准  ·  Ctrl+Shift+C", "窗口置顶  ·  Ctrl+Shift+T",
    "临时穿透叠图  ·  Ctrl+Shift+O", "透明 / 白纸 / 灰底 / 棋盘", "关闭窗口",
    "正在更新画布…", "置顶热键被占用，请使用工具栏",
    "注视点须在头部前方且位于眼球外",
)


def render_labels(out, font_path):
    # Store only the finished toolbar artwork, never package a font file.
    for dpi in (96, 120, 144, 168, 192, 240, 288):
        font = ImageFont.truetype(str(font_path), round(12*dpi/96))
        with (out / f"toolbar-{dpi}.bin").open("wb") as stream:
            for label in LABELS:
                x, y, r, b = font.getbbox(label)
                with Image.new("L", (r-x, b-y)) as image:
                    ImageDraw.Draw(image).text((-x, -y), label, font=font, fill=255)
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
