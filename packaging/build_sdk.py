"""Produce the Windows wheel (including scaled WebP decoding) from the source archive."""
import argparse
import base64
import csv
from hashlib import sha256
import io
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import sys
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from build_windows import ROOT, compiler, run
from native_deps import webp
from release import __version__, digest, release_staging


def check_names(names):
    if len(names) != len(set(n.casefold() for n in names)):
        raise ValueError("Duplicate distribution member")
    for name in names:
        path = PurePosixPath(name)
        if (path.is_absolute() or ":" in name or "\\" in name or not path.name or
                set(path.parts) & {"..", ".work", ".env", ".git", ".venv", "build", "dist", "workspace", "__pycache__"}
                or path.suffix.lower() in {".exe", ".dll", ".pyc", ".tmp", ".pdb", ".log"}):
            raise ValueError(f"Unexpected distribution member: {name}")


def verify(wheel, source, codec):
    with ZipFile(wheel) as z:
        names = z.namelist()
        check_names(names)
        record, = [n for n in names if n.endswith(".dist-info/RECORD")]
        entries = list(csv.reader(io.TextIOWrapper(z.open(record), encoding="utf-8", newline="")))
        if sorted(e[0] for e in entries) != sorted(names):
            raise ValueError("Wheel contents differ from RECORD")
        for name, signature, length in entries:
            if name == record:
                continue
            data = z.read(name)
            expected = base64.urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode("ascii")
            if signature != "sha256=" + expected or str(len(data)) != length:
                raise ValueError(f"Invalid wheel hash or length for {name}")
        for module in ("_native", "_preview"):
            if not any(n.startswith("loomcast/" + module + ".") and n.endswith(".pyd") for n in names):
                raise ValueError(f"Missing extension {module}")
        for file in (ROOT / "src/loomcast").rglob("*"):
            if file.suffix in (".py", ".json", ".md", ".html") and file.is_file():
                if z.read(file.relative_to(ROOT / "src").as_posix()) != file.read_bytes():
                    raise ValueError(f"Wheel differs from source: {file.name}")
        for key in ("COPYING", "PATENTS"):
            notice, = [n for n in names if n.endswith(f"/licenses/libwebp-{key}.txt")]
            if z.read(notice).splitlines() != (codec / key).read_bytes().splitlines():
                raise ValueError(f"libwebp {key} notice is out of date")
    with tarfile.open(source, "r:gz") as archive:
        names = archive.getnames()
        check_names(names)
        if any(not (m.isfile() or m.isdir()) or m.name.endswith((".pyd", ".so")) for m in archive.getmembers()):
            raise ValueError("Unexpected file type in source archive")
        members = {n.partition("/")[2] for n in names}
        for folder in ("native", "tests", "packaging", "benchmarks", "docs", ".agents/skills"):
            for file in (ROOT / folder).rglob("*"):
                if file.is_file() and "__pycache__" not in file.parts and file.suffix != ".pyc":
                    if file.relative_to(ROOT).as_posix() not in members:
                        raise ValueError(f"Missing from source archive: {file.name}")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dist", type=Path, default=ROOT / "dist")
    args = cli.parse_args()
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64") or sys.maxsize < 2**32:
        cli.error("Requires 64-bit Python on Windows x64")
    destination = args.dist.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / f"LoomCast-{__version__}-python"
    if os.path.lexists(target):
        raise FileExistsError(f"Choose a new --dist directory to avoid replacing {target}")
    compiler()
    os.environ.update(LOOMCAST_PURE_PYTHON="0", LOOMCAST_REQUIRE_NATIVE="1", PYTHONUTF8="1",
                      DISTUTILS_USE_SDK="1", MSSdk="1")
    os.environ.pop("LOOMCAST_CYTHON_BUILD", None)
    (ROOT / "build").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=ROOT / "build", prefix="codec-") as temp:
        codec = webp(Path(temp))
        private_output = Path(temp) / "artifacts"
        # Build the wheel from the sdist so missing sources cannot be masked by the checkout.
        run(sys.executable, "-m", "build", "--no-isolation", "--outdir", private_output)
        wheel, = private_output.glob("*.whl")
        source, = private_output.glob("*.tar.gz")
        verify(wheel, source, codec)
        with release_staging(destination, "sdk") as stage:
            output = stage / target.name
            output.mkdir()
            # Build backends may rename files from a private temporary
            # directory. Recreate the two files with the destination ACL.
            for package in (wheel, source):
                dest = output / package.name
                with package.open("rb") as original, dest.open("xb") as public:
                    shutil.copyfileobj(original, public, length=1024*1024)
                if digest(dest) != digest(package):
                    raise ValueError(f"Package changed during copy: {package.name}")
            sums = "".join(f"{digest(p)}  {p.name}\n" for p in (wheel, source))
            (output / "SHA256SUMS.txt").write_bytes(sums.encode("ascii"))
            output.rename(target)
            print(target, sums, sep="\n")


if __name__ == "__main__":
    main()
