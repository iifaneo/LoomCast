"""Optional, CPU-portable extension. Release builds must require the native path."""
import os
from pathlib import Path
import sys

from setuptools import Extension, setup


def extensions():
    if os.environ.get("LOOMCAST_PURE_PYTHON") == "1":
        return []
    from Cython.Build import cythonize

    flags = ["/O2", "/std:c++17", "/fp:precise", "/utf-8"] if sys.platform == "win32" else [
        "-O3", "-ffp-contract=off", "-std=c++17"
    ]
    ext = Extension(
        "loomcast._native", ["native/engine.pyx"], language="c++",
        extra_compile_args=flags,
    )
    targets = [ext]
    if sys.platform == "win32":
        codec = os.environ.get("LOOMCAST_WEBP")
        options = {}
        if codec:
            root = Path(codec).resolve(strict=True)
            options = dict(define_macros=[("LOOMCAST_WEBP", "1")], extra_objects=[str(root / "webp.lib")])
        targets.append(Extension("loomcast._preview", ["native/preview.pyx"], language="c++",
                                 include_dirs=["native"] + ([str(root)] if codec else []),
                                 extra_compile_args=flags, **options))
    # Use native separators so setuptools can exclude build/ from the sdist
    # on Windows. Mixed paths such as build/cython\native bypass prune rules.
    generated = Path(os.environ.get("LOOMCAST_CYTHON_BUILD", "build/cython"))
    modules = cythonize(targets, build_dir=str(generated), language_level=3)
    for module in modules:
        module.optional = os.environ.get("LOOMCAST_REQUIRE_NATIVE") != "1"
    return modules


setup(ext_modules=extensions())
