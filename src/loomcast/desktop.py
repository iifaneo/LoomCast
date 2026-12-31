"""Optional Windows desktop entry. Keep Qt and IPC imports out of the launcher."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

from .errors import VALIDATION_ERROR, LoomCastError


def configured_desktop() -> Path | None:
    """Only the host or a sibling executable in a frozen bundle may choose LoomCast.exe."""
    if sys.platform != "win32":
        return None
    configured = os.environ.get("LOOMCAST_DESKTOP_EXE")
    if configured:
        exe = Path(configured)
        if not exe.is_absolute() or exe.name.casefold() != "loomcast.exe" or not exe.is_file():
            raise LoomCastError(VALIDATION_ERROR, "Set LOOMCAST_DESKTOP_EXE to the absolute path of LoomCast.exe")
        return exe
    if getattr(sys, "frozen", False):
        sibling = Path(sys.executable).resolve().with_name("LoomCast.exe")
        if sibling.is_file():
            return sibling
    return None


def launch_configured(args) -> int | None:
    exe = configured_desktop()
    if exe is None:
        return None
    cmd = [str(exe), "--workspace", str(Path(args.workspace).resolve()), "--dna", args.dna,
           "--model", args.model, "--lens", args.lens, "--port", str(args.port)]
    if args.no_ipc:
        cmd.append("--no-ipc")
    if args.smoke_test_exit:
        return subprocess.run([*cmd, "--smoke-test-exit"], check=False).returncode
    # Do not keep a Python interpreter alive for the lifetime of the canvas.
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return 0


def main(argv=None):
    """Preserve the standalone loomcast-ui command and its existing arguments."""
    if sys.platform == "win32":
        if os.environ.get("LOOMCAST_DESKTOP_EXE"):
            from .cli import main as cli
            return cli(["ui", *(sys.argv[1:] if argv is None else argv)])
        if configured_desktop() is not None:
            from .cli import main as cli
            return cli(["ui", *(sys.argv[1:] if argv is None else argv)])
    from .ui.app import main as qt_main
    return qt_main(argv)
