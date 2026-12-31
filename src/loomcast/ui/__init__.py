"""LoomCast PySide6 PureRef floating stage (optional dependency: loomcast[ui])."""

try:
    from .app import launch_app, main
    from .window import LoomCastWindow
except ModuleNotFoundError as exc:
    if exc.name and exc.name.startswith("PySide6"):
        raise ImportError(
            "The floating stage requires PySide6-Essentials. Install it with "
            'pip install "loomcast[ui]" or pip install -e ".[ui]"'
        ) from exc
    raise

__all__ = ["LoomCastWindow", "launch_app", "main"]
