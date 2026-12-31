"""Pinned, source-only dependencies for the Windows distribution.

Only explicit release builds download archives. A local, verified build/downloads
cache works offline. Ordinary pip installs use Pillow if the extra codec is absent.
"""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
WEBP = (
    "https://storage.googleapis.com/downloads.webmproject.org/releases/webp/libwebp-1.6.0.tar.gz",
    "e4ab7009bf0629fd11982d4c2aa83964cf244cffba7347ecd39019a9e38c4564",
)


def source(archive, directory, paths):
    url, digest = archive
    cache = ROOT / "build/downloads"
    cache.mkdir(parents=True, exist_ok=True)
    name = url.rsplit("/", 1)[1]
    destination = cache / name

    def verify(path):
        checksum = sha256()
        with path.open("rb") as stream:
            for data in iter(lambda: stream.read(1024 * 1024), b""):
                checksum.update(data)
        if checksum.hexdigest() != digest:
            raise RuntimeError(f"Unexpected SHA-256 for {name}")

    if not destination.exists():
        print(f"Downloading {url}", flush=True)
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            current = Path(tmp) / name
            with urlopen(url, timeout=60) as response, current.open("wb") as output:
                shutil.copyfileobj(response, output)
            verify(current)
            current.replace(destination)
    else:
        verify(destination)
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    prefix = name.removesuffix(".tar.gz") + "/"
    with tarfile.open(destination, "r:gz") as tree:
        for member in tree:
            if not member.isfile() or not member.name.startswith(prefix):
                continue
            relative = member.name[len(prefix):]
            if not relative.startswith(paths):
                continue
            dest = (directory / relative).resolve()
            if not dest.is_relative_to(directory):
                raise RuntimeError("Invalid path in source archive")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tree.extractfile(member) as data, dest.open("wb") as output:
                shutil.copyfileobj(data, output)
    return directory


def webp(directory, *, static_runtime=False):
    root = source(WEBP, directory / ("webp_mt" if static_runtime else "webp"), ("src/", "COPYING", "PATENTS"))
    src = root / "src"
    # Decoder half of upstream Makefile.vc, x64 with runtime SIMD dispatch.
    dsp = ("alpha_processing cpu dec dec_clip_tables filters lossless rescaler upsampling yuv "
           "alpha_processing_sse2 alpha_processing_sse41 dec_sse2 dec_sse41 filters_sse2 "
           "lossless_sse2 lossless_sse41 lossless_avx2 rescaler_sse2 upsampling_sse2 "
           "upsampling_sse41 yuv_sse2 yuv_sse41")
    utils = ("bit_reader_utils color_cache_utils filters_utils huffman_utils palette "
             "quant_levels_dec_utils rescaler_utils random_utils thread_utils utils")
    files = [*sorted((src / "dec").glob("*_dec.c")), src / "demux/demux.c"]
    for subdir, modules in [("dsp", dsp), ("utils", utils)]:
        files.extend(src / subdir / (s + ".c") for s in modules.split())
    subprocess.run(["cl.exe", "/nologo", "/MP4", "/MT" if static_runtime else "/MD", "/c", "/O2", "/DNDEBUG",
                    f"/I{root}", *files], cwd=root, check=True)
    subprocess.run(["lib.exe", "/nologo", "/OUT:webp.lib",
                    *(p.stem + ".obj" for p in files)], cwd=root, check=True)
    if not static_runtime:
        os.environ["LOOMCAST_WEBP"] = str(root)
    return root

PILLOW = (
    "https://files.pythonhosted.org/packages/ce/a4/9cc30690a394a8305e8be4c9036aa16d0dfddadd09079860b582f562496d/pillow-13.0.0.tar.gz",
    "cdcd1ba258178f7356d74170c9a81ba4eab6a5d55748bc402a5a2a6fe6be3510",
)
ZLIB = (
    "https://www.zlib.net/zlib-1.4.tar.gz",
    "02dd159783677a749c04adbdd02b55b8a2bcc7e054f51b76b549199a916ad584",
)


def canvas_libs(directory):
    """Compile C drawing primitives and the streaming zlib codec."""
    root = directory.resolve() / "graphics"
    pil = source(PILLOW, root, ("src/libImaging/", "LICENSE")) / "src/libImaging"
    zlib = source(ZLIB, root / "zlib", ("",))
    zfiles = [zlib / (name + ".c") for name in (
        "adler32", "crc32", "deflate", "trees", "zutil", "inflate", "inftrees", "inffast", "uncompr",
    )]
    files = [pil / "Draw.c", pil / "Mode.c", ROOT / "native/stage/mask.c", *zfiles]
    # Pillow includes Python.h for types only. Before Python 3.14, pyconfig.h
    # needs Py_NO_ENABLE_SHARED to suppress MSVC's automatic pythonXY.lib link.
    no_python_lib = "/DPy_NO_LINK_LIB" if sys.version_info >= (3, 14) else "/DPy_NO_ENABLE_SHARED"
    subprocess.run(["cl.exe", "/nologo", "/MP4", "/MT", "/c", "/O2", "/Gy", "/DNDEBUG",
                    no_python_lib, "/D_CRT_SECURE_NO_WARNINGS", f"/I{pil}",
                    "/I" + sysconfig.get_path("include"), *files], cwd=root, check=True)
    subprocess.run(["lib.exe", "/nologo", "/OUT:graphics.lib",
                    *(p.stem + ".obj" for p in files)], cwd=root, check=True)
    os.environ["LOOMCAST_GRAPHICS"] = str(root)
    return root
