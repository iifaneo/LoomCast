"""Cross-platform PNG clipboard writer (Qt when active, Windows CF_DIB+PNG fallback)."""
from io import BytesIO
import sys


def copy_png_bytes(png_bytes: bytes) -> dict:
    """Copy PNG image bytes to the system clipboard, preserving alpha channel where supported."""
    # Prefer active Qt clipboard when running inside the PySide6 UI process.
    if "PySide6.QtWidgets" in sys.modules:
        try:
            from PySide6.QtCore import QByteArray, QMimeData
            from PySide6.QtGui import QGuiApplication, QImage
            from PySide6.QtWidgets import QApplication

            if QApplication.instance() is not None:
                mime = QMimeData()
                mime.setData("image/png", QByteArray(png_bytes))
                qimg = QImage.fromData(png_bytes, "PNG")
                if not qimg.isNull():
                    mime.setImageData(qimg)
                QGuiApplication.clipboard().setMimeData(mime)
                return {"copied": True, "backend": "qt", "bytes": len(png_bytes)}
        except Exception as exc:
            return {"copied": False, "backend": "qt", "error": str(exc)}

    if sys.platform == "win32":
        try:
            import win32clipboard

            from PIL import Image
            img = Image.open(BytesIO(png_bytes)).convert("RGBA")
            # Composite over white only for legacy CF_DIB fallback; raw PNG keeps transparency.
            bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
            flat = Image.alpha_composite(bg, img).convert("RGB")
            bmp_buf = BytesIO()
            flat.save(bmp_buf, format="BMP")
            dib_data = bmp_buf.getvalue()[14:]  # Strip 14-byte BITMAPFILEHEADER

            png_fmt = win32clipboard.RegisterClipboardFormat("PNG")
            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardData(png_fmt, png_bytes)
                win32clipboard.SetClipboardData(win32clipboard.CF_DIB, dib_data)
            finally:
                win32clipboard.CloseClipboard()
            return {"copied": True, "backend": "win32", "bytes": len(png_bytes)}
        except Exception as exc:
            return {"copied": False, "backend": "win32", "error": str(exc)}

    return {"copied": False, "backend": "none", "error": "No clipboard backend is available on this platform"}
