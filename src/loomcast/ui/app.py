"""Entry point for the LoomCast PureRef-style floating window (loomcast ui / loomcast-ui)."""
import argparse
import os
from pathlib import Path
import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from ..stage.ipc import StageIPCServer
from ..stage.state import StageManager
from ..workspace import Workspace, default_workspace
from .win_hotkeys import GlobalHotkeyManager
from .window import LoomCastWindow


def _default_workspace() -> str:
    return default_workspace()


def launch_app(
    workspace_path: str | Path,
    *,
    dna: str = "base_female",
    model: str = "portrait",
    lens: str = "two_point",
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
    parser = argparse.ArgumentParser(description="LoomCast floating desktop stage")
    parser.add_argument("--workspace", default=_default_workspace(), help="Writable workspace directory")
    parser.add_argument("--dna", default="base_female", help="Initial character DNA")
    parser.add_argument("--model", default="portrait", help="Initial model (portrait, hand, half_body or full_body)")
    parser.add_argument("--lens", default="two_point", help="Initial lens preset")
    parser.add_argument("--port", type=int, default=0, help="Local IPC port. Use 0 for an available port")
    parser.add_argument("--no-ipc", action="store_true", help="Disable local stage IPC")
    parser.add_argument("--smoke-test-exit", action="store_true", help="Exit after the first frame for a smoke test")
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
