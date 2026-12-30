"""One switch for the optional accelerator. The reference path stays testable."""
import os
from importlib import import_module


native = None
if os.environ.get("LOOMCAST_PURE_PYTHON") != "1":
    try:
        native = import_module("loomcast._native")
    except ModuleNotFoundError as exc:
        if exc.name != "loomcast._native":
            raise
if native is None and os.environ.get("LOOMCAST_REQUIRE_NATIVE") == "1":
    raise RuntimeError("The requested LoomCast native engine has not been built.")
