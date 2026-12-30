"""PyInstaller entry shim for the bundled CLI and MCP Server (loomcast-cli.exe)."""
import os
import sys

os.environ["LOOMCAST_REQUIRE_NATIVE"] = "1"
os.environ["LOOMCAST_PURE_PYTHON"] = "0"
os.environ["PYTHONUTF8"] = "1"

for _stream_name in ("stdin", "stdout", "stderr"):
    _stream = getattr(sys, _stream_name, None)
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8")
        except (OSError, ValueError):
            pass


def main():
    from loomcast.cli import main as cli_main
    return cli_main()


if __name__ == "__main__":
    sys.exit(main())
