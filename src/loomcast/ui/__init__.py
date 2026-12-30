"""LoomCast PySide6 PureRef floating stage (optional dependency: loomcast[ui])."""

try:
    from .app import launch_app, main
    from .window import LoomCastWindow
except ModuleNotFoundError as exc:
    if exc.name and exc.name.startswith("PySide6"):
        raise ImportError(
            "桌面悬浮窗需要可选依赖 PySide6-Essentials，请先安装："
            'pip install "loomcast[ui]" 或 pip install -e ".[ui]"'
        ) from exc
    raise

__all__ = ["LoomCastWindow", "launch_app", "main"]
