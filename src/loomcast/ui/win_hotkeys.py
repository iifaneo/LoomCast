"""Windows global hotkeys (Ctrl+Shift+O / Ctrl+Shift+T) and click-through overlay helpers."""
import ctypes
from ctypes import wintypes
import sys
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QTimer, Qt
from PySide6.QtWidgets import QWidget

MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312

VK_O = 0x4F
VK_T = 0x54

HOTKEY_ID_OVERLAY = 0x7101
HOTKEY_ID_TOPMOST = 0x7102

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_STYLE_REFRESH = SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED

_USER32_API: dict[str, object] | None = None


def _win32_user32() -> dict[str, object]:
    global _USER32_API
    if _USER32_API is not None:
        return _USER32_API
    user32 = ctypes.windll.user32
    get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
    get_long.argtypes = [wintypes.HWND, ctypes.c_int]
    get_long.restype = ctypes.c_ssize_t

    set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
    set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    set_long.restype = ctypes.c_ssize_t

    set_win_pos = user32.SetWindowPos
    set_win_pos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    set_win_pos.restype = wintypes.BOOL

    register_hotkey = user32.RegisterHotKey
    register_hotkey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    register_hotkey.restype = wintypes.BOOL

    unregister_hotkey = user32.UnregisterHotKey
    unregister_hotkey.argtypes = [wintypes.HWND, ctypes.c_int]
    unregister_hotkey.restype = wintypes.BOOL

    _USER32_API = {
        "get_long": get_long,
        "set_long": set_long,
        "set_win_pos": set_win_pos,
        "register_hotkey": register_hotkey,
        "unregister_hotkey": unregister_hotkey,
    }
    return _USER32_API


def _is_native_win32() -> bool:
    if sys.platform != "win32":
        return False
    try:
        from PySide6.QtGui import QGuiApplication
        return QGuiApplication.platformName().lower() == "windows"
    except Exception:
        return False


def set_win32_click_through(widget: QWidget, enabled: bool) -> bool:
    """Toggle OS-level click-through while staying safe on offscreen/non-Windows platforms."""
    enabled = bool(enabled)
    widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, enabled)
    wh = widget.windowHandle()
    if wh is not None:
        wh.setFlag(Qt.WindowType.WindowTransparentForInput, enabled)
    if not _is_native_win32():
        return False
    try:
        api = _win32_user32()
        get_long = api["get_long"]
        set_long = api["set_long"]
        set_win_pos = api["set_win_pos"]
        hwnd = int(widget.winId())
        ex_style = int(get_long(hwnd, GWL_EXSTYLE))
        if enabled:
            ex_style |= WS_EX_LAYERED | WS_EX_TRANSPARENT
        else:
            ex_style &= ~WS_EX_TRANSPARENT
        set_long(hwnd, GWL_EXSTYLE, ex_style)
        set_win_pos(hwnd, None, 0, 0, 0, 0, SWP_STYLE_REFRESH)
        return True
    except Exception:
        return False


class GlobalHotkeyManager(QAbstractNativeEventFilter):
    """Registers Windows system-wide hotkeys so click-through overlay can always be exited."""

    def __init__(self, on_toggle_overlay: Callable[[], None], on_toggle_topmost: Callable[[], None]):
        super().__init__()
        self._on_overlay = on_toggle_overlay
        self._on_topmost = on_toggle_topmost
        self.attempted: list[int] = []
        self._registered: list[int] = []
        self._sink: QWidget | None = None
        self._sink_hwnd: int | None = None

    @property
    def overlay_hotkey_available(self) -> bool:
        return HOTKEY_ID_OVERLAY in self._registered

    @property
    def topmost_hotkey_available(self) -> bool:
        return HOTKEY_ID_TOPMOST in self._registered

    @property
    def failed_hotkeys(self) -> list[int]:
        return [hk for hk in self.attempted if hk not in self._registered]

    def _cleanup_sink(self) -> None:
        self._sink_hwnd = None
        if self._sink is not None:
            self._sink.deleteLater()
            self._sink = None

    def register(self) -> list[int]:
        if not _is_native_win32():
            self.attempted = []
            self._registered.clear()
            self._cleanup_sink()
            return []
        if self._registered or self._sink is not None:
            self.unregister()
        register_hotkey = _win32_user32()["register_hotkey"]
        self._sink = QWidget()
        self._sink_hwnd = int(self._sink.winId())
        self.attempted = [HOTKEY_ID_OVERLAY, HOTKEY_ID_TOPMOST]
        self._registered.clear()
        for hk_id, vk in ((HOTKEY_ID_OVERLAY, VK_O), (HOTKEY_ID_TOPMOST, VK_T)):
            if register_hotkey(self._sink_hwnd, hk_id, MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, vk):
                self._registered.append(hk_id)
        if not self._registered:
            self._cleanup_sink()
        return list(self._registered)

    def unregister(self) -> None:
        if _is_native_win32() and self._registered:
            unregister_hotkey = _win32_user32()["unregister_hotkey"]
            hwnd = self._sink_hwnd
            for hk_id in self._registered:
                try:
                    unregister_hotkey(hwnd, hk_id)
                except Exception:
                    pass
        self._registered.clear()
        self._cleanup_sink()

    def nativeEventFilter(self, eventType, message):
        if not self._registered:
            return False, 0
        if eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.hWnd in (None, 0, self._sink_hwnd):
                    if msg.wParam == HOTKEY_ID_OVERLAY:
                        QTimer.singleShot(0, self._on_overlay)
                        return True, 0
                    if msg.wParam == HOTKEY_ID_TOPMOST:
                        QTimer.singleShot(0, self._on_topmost)
                        return True, 0
            except Exception:
                return False, 0
        return False, 0
