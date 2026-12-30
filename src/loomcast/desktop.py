"""Optional Windows desktop entry. Keep Qt and IPC imports out of the launcher."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

from .errors import VALIDATION_ERROR, LoomCastError


def configured_desktop() -> Path | None:
    """Only the host may choose a binary. Never search workspace files or PATH."""
    configured = os.environ.get("LOOMCAST_DESKTOP_EXE") if sys.platform == "win32" else None
    if not configured:
        return None
    exe = Path(configured)
    if not exe.is_absolute() or exe.name.casefold() != "loomcast.exe" or not exe.is_file():
        raise LoomCastError(VALIDATION_ERROR, "LOOMCAST_DESKTOP_EXE 需要指向 LoomCast.exe 的绝对路径")
    return exe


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
    if sys.platform != "win32" or not os.environ.get("LOOMCAST_DESKTOP_EXE"):
        from .ui.app import main as qt_main
        return qt_main(argv)
    from .cli import main as cli
    return cli(["ui", *(sys.argv[1:] if argv is None else argv)])
