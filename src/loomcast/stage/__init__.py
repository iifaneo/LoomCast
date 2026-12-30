"""Stage state hub, localhost IPC, and clipboard utilities."""

from .clipboard import copy_png_bytes
from .ipc import IPC_FILENAME, StageIPCClient, StageIPCServer
from .state import (
    BACKGROUND_MODES,
    EXPORT_PRESETS,
    StageManager,
    get_focal_mm,
    normalize_orbit_camera,
    set_focal_mm,
)

__all__ = [
    "BACKGROUND_MODES",
    "EXPORT_PRESETS",
    "IPC_FILENAME",
    "StageIPCClient",
    "StageIPCServer",
    "StageManager",
    "copy_png_bytes",
    "get_focal_mm",
    "normalize_orbit_camera",
    "set_focal_mm",
]
