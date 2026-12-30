"""PyInstaller entry shim launching loomcast.ui.app with proper package context."""
import os
import sys

os.environ["LOOMCAST_REQUIRE_NATIVE"] = "1"
os.environ["LOOMCAST_PURE_PYTHON"] = "0"

def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--resume-handle":
        from loomcast.stage.handoff import resume
        return resume(int(sys.argv[2]))
    from loomcast.ui.app import main as launch
    return launch()

if __name__ == "__main__":
    sys.exit(main())
