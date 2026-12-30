"""Entry point for the LoomCast PureRef-style floating window (loomcast ui / loomcast-ui)."""
import argparse
import os
from pathlib import Path
import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from ..stage.ipc import StageIPCServer
from ..stage.state import StageManager
from ..workspace import Workspace
from .win_hotkeys import GlobalHotkeyManager
from .window import LoomCastWindow


def _default_workspace() -> str:
    env = os.environ.get("LOOMCAST_WORKSPACE")
    if env:
        return env
    # In PyInstaller frozen portable builds, store user data outside the app directory
    # so rebuilding or upgrading the package never wipes user DNAs, presets, or exports.
    if getattr(sys, "frozen", False):
        if os.name == "nt":
            base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
            return str(base / "LoomCast" / "workspace")
        return str(Path.home() / ".loomcast" / "workspace")
    return "workspace"


def launch_app(
    workspace_path: str | Path,
    *,
    dna: str = "基础女",
    model: str = "头像",
    lens: str = "两点",
    port: int = 0,
    enable_ipc: bool = True,
    smoke_test_exit: bool = False,
) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("LoomCast")
    app.setQuitOnLastWindowClosed(True)

    ws = Workspace(workspace_path)
    ws.root.mkdir(parents=True, exist_ok=True)
    manager = StageManager(dna=dna, model=model, lens=lens)

    ipc_server: StageIPCServer | None = None
    if enable_ipc:
        ipc_server = StageIPCServer(ws, manager, port=port)
        ipc_server.start()

    window = LoomCastWindow(ws, manager, ipc_server=ipc_server)
    hotkeys = GlobalHotkeyManager(window.toggle_click_through, window.toggle_topmost)
    app.installNativeEventFilter(hotkeys)
    hotkeys.register()
    if hotkeys.attempted:
        window.set_global_hotkey_status(
            overlay_available=hotkeys.overlay_hotkey_available,
            topmost_available=hotkeys.topmost_hotkey_available,
            native_checked=True,
        )

    window.show()
    if smoke_test_exit:
        QTimer.singleShot(250, app.quit)

    exit_code = 0
    try:
        exit_code = app.exec()
    finally:
        hotkeys.unregister()
        app.removeNativeEventFilter(hotkeys)
        if ipc_server is not None:
            ipc_server.stop()
    return exit_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LoomCast PureRef 形态独立悬浮窗")
    parser.add_argument("--workspace", default=_default_workspace(), help="可写工作区目录")
    parser.add_argument("--dna", default="基础女", help="初始人物 DNA")
    parser.add_argument("--model", default="头像", help="初始模型：头像/手部/半身/全身")
    parser.add_argument("--lens", default="两点", help="初始镜头预设")
    parser.add_argument("--port", type=int, default=0, help="本地 IPC 端口（0 自动分配）")
    parser.add_argument("--no-ipc", action="store_true", help="关闭本地 MCP IPC 服务")
    parser.add_argument("--smoke-test-exit", action="store_true", help="渲染首帧后立即退出（自检用）")
    parser.add_argument("--resume-handle", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.resume_handle is not None and os.name == "nt":
        from ..stage.handoff import resume
        return resume(args.resume_handle)
    return launch_app(
        args.workspace,
        dna=args.dna,
        model=args.model,
        lens=args.lens,
        port=args.port,
        enable_ipc=not args.no_ipc,
        smoke_test_exit=args.smoke_test_exit,
    )


if __name__ == "__main__":
    sys.exit(main())
