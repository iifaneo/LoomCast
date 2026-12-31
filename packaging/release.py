"""Create version resources and assemble an immutable portable release from a clean build."""
import argparse
from contextlib import contextmanager
import os
from hashlib import sha256
from importlib import metadata
from pathlib import Path
import shutil
import sys
import stat
import uuid
from zipfile import ZipFile, ZIP_DEFLATED

from loomcast import __version__

ROOT = Path(__file__).resolve().parents[1]
VERSION = tuple(map(int, __version__.split("."))) + (0,)
NAME = f"LoomCast-{__version__}-win-x64"


def resources(folder):
    from PIL import Image, ImageDraw

    folder.mkdir(parents=True, exist_ok=True)
    # Original artwork, supersampled independently of the screen's current DPI.
    icon = Image.new("RGBA", (1024, 1024))
    pen = ImageDraw.Draw(icon)
    pen.rounded_rectangle((12, 12, 1011, 1011), 208, fill="#142038", outline="#324462", width=12)
    light, accent = "#e9f5ff", "#68e0c6"
    pen.line([(177, 448), (512, 257), (847, 448), (847, 699), (512, 883), (177, 699), (177, 448)],
             "#486685", width=23, joint="curve")
    pen.line([(177, 448), (512, 632), (847, 448)], "#486685", width=23)
    pen.line([(512, 632), (512, 879)], "#486685", width=23)
    pen.line([(185, 335), (512, 523), (827, 343)], light, width=59, joint="curve")
    pen.line([(187, 338), (512, 152), (836, 338)], accent, width=59, joint="curve")
    pen.line([(187, 335), (187, 575), (512, 758), (835, 575)], light, width=59, joint="curve")
    for x, y in [(187, 335), (512, 152), (837, 335), (512, 758)]:
        pen.ellipse((x-53, y-53, x+53, y+53), fill=accent)
    icon.save(folder / "LoomCast.ico", sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
    fields = {
        "CompanyName": "LoomCast Contributors", "ProductName": "LoomCast",
        "ProductVersion": __version__, "FileVersion": __version__,
        "LegalCopyright": "Copyright (c) 2026 LoomCast Contributors",
        "FileDescription": "LoomCast Desktop Canvas", "OriginalFilename": "LoomCast.exe",
        "InternalName": "LoomCast",
    }
    rc = ['101 ICON "LoomCast.ico"', '1 VERSIONINFO', 'FILEVERSION ' + ",".join(map(str, VERSION)),
          'PRODUCTVERSION ' + ",".join(map(str, VERSION)), 'FILEOS 0x40004L', 'FILETYPE 0x1L',
          'BEGIN', 'BLOCK "StringFileInfo"', 'BEGIN', 'BLOCK "040904B0"', 'BEGIN']
    rc.extend(f'VALUE "{k}", "{v}\\0"' for k, v in fields.items())
    rc.extend(['END', 'END', 'BLOCK "VarFileInfo"', 'BEGIN',
               'VALUE "Translation", 0x409, 1200', 'END', 'END', ''])
    (folder / "LoomCast.rc").write_text("\n".join(rc), encoding="ascii")
    def write_version_info(filename, internal_name, original_filename, description):
        entry_fields = {
            **fields,
            "InternalName": internal_name,
            "OriginalFilename": original_filename,
            "FileDescription": description,
        }
        strings = ", ".join(f"StringStruct({k!r}, {v!r})" for k, v in entry_fields.items())
        version = (
            f"VSVersionInfo(ffi=FixedFileInfo(filevers={VERSION}, prodvers={VERSION}, "
            "mask=63, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0,0)), "
            f"kids=[StringFileInfo([StringTable('040904B0', [{strings}])]), "
            "VarFileInfo([VarStruct('Translation', [1033, 1200])])])"
        )
        (folder / filename).write_text(version, encoding="ascii")

    write_version_info("editor-version.txt", "LoomCastEditor", "LoomCastEditor.exe", "LoomCast Editor")
    write_version_info("cli-version.txt", "loomcast-cli", "loomcast-cli.exe", "LoomCast CLI & MCP Server")


def notices(folder):
    licenses = folder / "licenses"
    shutil.copytree(ROOT / "packaging" / "licenses", licenses)
    graphics = Path(os.environ["LOOMCAST_GRAPHICS"])
    shutil.copyfile(graphics / "LICENSE", licenses / "Pillow-Draw.txt")
    shutil.copyfile(graphics / "zlib/LICENSE", licenses / "zlib.txt")
    webp = Path(os.environ["LOOMCAST_WEBP"])
    for item in ("COPYING", "PATENTS"):
        shutil.copyfile(webp / item, licenses / f"libwebp-{item}.txt")
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", licenses / "Python.txt")
    mcp_deps = [
        "mcp", "pydantic", "pydantic-core", "pydantic-settings", "starlette",
        "sse-starlette", "uvicorn", "anyio", "httpx", "httpcore", "httpx-sse",
        "h11", "click", "jsonschema", "jsonschema-specifications", "referencing",
        "rpds-py", "attrs", "idna", "certifi", "python-dotenv",
        "python-multipart", "pyjwt", "typing-extensions", "typing-inspection",
        "annotated-types",
    ]
    deps = ["Pillow", "numpy", "pywin32", "PyInstaller", "PySide6-Essentials", "shiboken6",
            "Cython", "nlohmann_json", *mcp_deps]
    versions = {pkg: metadata.version(pkg) for pkg in deps}
    for pkg in [*deps[:4], *mcp_deps]:
        dist = metadata.distribution(pkg)
        texts = [f for f in dist.files or [] if ".dist-info/licenses/" in str(f).replace("\\", "/")
                 or (".dist-info/" in str(f).replace("\\", "/")
                     and f.name.upper().startswith(("LICENSE", "COPYING", "NOTICE")))]
        if not texts:
            raise RuntimeError(f"No copyright notices found for {pkg}")
        for f in texts:
            target = licenses / pkg / Path(*f.parts[1:])
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(dist.locate_file(f), target)
    qt = versions["PySide6-Essentials"]
    branch = qt.rsplit(".", 1)[0]
    notes = f"""LoomCast {__version__}   |   Third-party notices

Python {sys.version.split()[0]}
""" + "".join(f"{k} {v}\n" for k, v in versions.items()) + f"""
LoomCast is MIT licensed. See LICENSE and docs/DNA_LICENSE.md.
Copyright and redistribution terms for bundled libraries are in licenses/.
The native canvas uses JSON for Modern C++ by Niels Lohmann (MIT).
The canvas includes the Pillow 13.0.0 drawing routines (MIT-CMU) for exact
line rendering and zlib 1.4 (zlib license) for incremental PNG output.
https://pypi.org/project/pillow/13.0.0/
https://www.zlib.net/
The Windows preview module uses libwebp 1.6.0 (BSD-3-Clause).
https://developers.google.com/speed/webp/download
The editor uses CPython, Pillow, NumPy and pywin32. The bundled CLI and MCP
server additionally include mcp, pydantic, starlette, uvicorn, and their
runtime dependencies (licenses copied into licenses/). The PyInstaller
bootloader is distributed under its GPL license with the bootloader
exception. Cython is a build tool. OpenSSL 3 uses Apache-2.0.

Qt and Qt for Python (PySide6 Essentials and shiboken6) are distributed as
unmodified, dynamically linked libraries under the GNU LGPL version 3.
Copyright The Qt Company Ltd. and contributors. Copies of the GNU LGPL v3
and GNU GPL v3 are included. You may replace these libraries and debug
modifications to them, including reverse engineering for that purpose.
Close both programs, back up the package and replace the matching binaries
in _internal/PySide6 and _internal/shiboken6 with ABI-compatible builds.

Upstream source for this distribution:
https://download.qt.io/archive/qt/{branch}/{qt}/single/
https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-{qt}-src/
https://code.qt.io/cgit/pyside/pyside-setup.git/?h=v{qt}
https://doc.qt.io/qt-6/licenses-used-in-qt.html
https://www.qt.io/development/open-source-lgpl-obligations

Microsoft Visual C++ runtime and Universal CRT are redistributable
components from Microsoft. Windows is a registered trademark of Microsoft.
"""
    (folder / "THIRD-PARTY-NOTICES.txt").write_text(notes, encoding="utf-8")


MANUALS = ("README.md", "README.en.md", "docs/DNA_LICENSE.md", "docs/PERFORMANCE.md",
           "docs/PRD.md", "docs/DEVLOG.md", "docs/ROADMAP.md")
ASSETS = "_internal/loomcast/assets"


def copy_docs(folder):
    """Keep the introductory guides, fitting references and examples usable offline."""
    dest = folder / "docs"
    dest.mkdir(exist_ok=True)
    for name in MANUALS:
        text = (ROOT / name).read_text(encoding="utf-8")
        text = (text.replace("packaging/USER_GUIDE.txt", "USER_GUIDE.txt")
                .replace("](.agents/skills/", f"]({ASSETS}/skills/")
                .replace("](../.github/workflows/",
                         "](https://github.com/iifaneo/LoomCast/blob/main/.github/workflows/"))
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    example = Path("examples/synthetic_character_calibration")
    (dest / example).mkdir(parents=True, exist_ok=True)
    for name in ("README.md", "run_example.py", "step1_jaw_and_nose.json",
                 "step1_yaw86.json", "step1_yaw86_register.json", "step2_eyes.json", "step3_gaze_iris.json"):
        shutil.copyfile(ROOT / "docs" / example / name, dest / example / name)


def manifest(folder):
    shutil.copyfile(ROOT / "LICENSE", folder / "LICENSE")
    shutil.copyfile(ROOT / "packaging" / "USER_GUIDE.txt", folder / "USER_GUIDE.txt")
    copy_docs(folder)
    notices(folder)
    write_manifest(folder)


SUMS = "SHA256SUMS.txt"
REQUIRED = ("LoomCast.exe", "LoomCastEditor.exe", "loomcast-cli.exe",
            "geometry/index.json", "geometry/controls.json", "geometry/language.json",
            *(f"geometry/toolbar-{lang}-{dpi}.bin" for lang in ("en", "zh")
              for dpi in (96, 120, 144, 168, 192, 240, 288)),
            "geometry/calibration.json", "geometry/check.json", "geometry/word.json",
            "LICENSE", "THIRD-PARTY-NOTICES.txt", "USER_GUIDE.txt", *MANUALS,
            "docs/examples/synthetic_character_calibration/README.md",
            *(f"{ASSETS}/dna/{name}.json" for name in ("base_female", "base_male")),
            *(f"{ASSETS}/i18n/{name}.json" for name in ("en_names", "zh_names", "zh_native", "zh_ui", "zh_messages")),
            f"{ASSETS}/guides/head_neck.json", f"{ASSETS}/skills/fit-head-neck-dna/SKILL.md",
            *(f"{ASSETS}/skills/fit-head-neck-dna/references/{name}.md"
              for name in ("eyes", "fitting", "landmarks", "measurements")),
            "licenses/libwebp-COPYING.txt", "licenses/libwebp-PATENTS.txt")
FORBIDDEN = frozenset(("workspace", ".stage_ipc.json", ".ui_settings.json", ".env", ".git",
                       "__pycache__", ".drag_cache", ".locks", "canvas-error.json",
                       "canvas-inspect.json", "canvas.bgra"))


def digest_stream(stream):
    h = sha256()
    for chunk in iter(lambda: stream.read(1048576), b""):
        h.update(chunk)
    return h.hexdigest()


def digest(path):
    with path.open("rb") as stream:
        return digest_stream(stream)


def _files(folder):
    """Reject symlinks, junctions and runtime files before opening descendants."""
    def walk(path):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise RuntimeError(f"Bundle contains a link: {path}")
        if path != folder:
            name = path.name.casefold()
            if (name in FORBIDDEN or "webengine" in name or name.startswith(".canvas-")
                    or path.suffix.lower() in (".log", ".tmp", ".pdb") or "\n" in name or "\r" in name):
                raise RuntimeError(f"Unexpected bundle entry {path}")
        if stat.S_ISDIR(info.st_mode):
            for child in sorted(path.iterdir()):
                yield from walk(child)
        elif stat.S_ISREG(info.st_mode):
            yield path.relative_to(folder).as_posix()
        else:
            raise RuntimeError(f"Not a regular file: {path}")

    names = list(walk(folder))
    missing = sorted(set(REQUIRED).difference(names))
    if missing:
        raise RuntimeError(f"Missing package files: {missing}")
    return names


def _checksums(folder):
    return {name: digest(folder / name) for name in _files(folder) if name != SUMS}


def _manifest_bytes(checksums):
    return "".join(f"{value}  {name}\n" for name, value in checksums.items()).encode("utf-8")


def write_manifest(folder):
    data = _manifest_bytes(_checksums(folder))
    (folder / SUMS).write_bytes(data)


def verify(folder):
    checksums = _checksums(folder)
    expected = _manifest_bytes(checksums)
    if not (folder / SUMS).is_file() or (folder / SUMS).read_bytes() != expected:
        raise RuntimeError("Bundle contents differ from the build manifest")
    checksums[SUMS] = sha256(expected).hexdigest()
    return checksums


def verify_archive(archive, checksums):
    expected = {NAME + "/" + name: value for name, value in checksums.items()}
    with ZipFile(archive) as bundle:
        if sorted(bundle.namelist()) != sorted(expected):
            raise RuntimeError("Archive members differ from the build manifest")
        for member, value in expected.items():
            with bundle.open(member) as stream:
                if digest_stream(stream) != value:
                    raise RuntimeError(f"Corrupt zip member: {member}")


@contextmanager
def release_staging(destination, prefix):
    """Inherit the output folder's ACL for files published by renaming.

    On Windows Python 3.13+ creates TemporaryDirectory with a private DACL.
    Renaming a finished artifact on the same volume can preserve that ACL.
    Only distributable files belong here. Keep private build inputs elsewhere.
    """
    parent = destination.resolve(strict=True)
    if not prefix.isalpha():
        raise ValueError("Invalid staging prefix")
    path = parent / f".loomcast-{prefix}-{uuid.uuid4().hex}"
    path.mkdir()
    created = path.stat()
    try:
        yield path
    finally:
        if path.resolve(strict=True).parent != parent or not os.path.samestat(created, path.stat()):
            raise RuntimeError("Release staging folder was replaced")
        shutil.rmtree(path)


def publish(folder, destination):
    checksums = verify(folder)
    if destination.resolve().is_relative_to(folder.resolve()):
        raise ValueError("The release directory must be outside the staged bundle")
    destination.mkdir(exist_ok=True, parents=True)
    target = destination / NAME
    archive = destination / (NAME + ".zip")
    checks = destination / (NAME + ".zip.sha256")
    for entry in (target, archive, checks):
        if os.path.lexists(entry):
            raise FileExistsError(f"Refusing to replace an existing release: {entry}")
    # Finish and verify both copies on the destination volume before exposing
    # any of the public filenames. Copy only files present in the manifest.
    with release_staging(destination, "release") as stage:
        copied = stage / NAME
        for name in checksums:
            dest = copied / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(folder / name, dest, follow_symlinks=False)
        if verify(copied) != checksums:
            raise RuntimeError("Release copy differs from the staged build")
        staged_zip = stage / archive.name
        with ZipFile(staged_zip, "x", compression=ZIP_DEFLATED, compresslevel=6) as bundle:
            for name in checksums:
                bundle.write(copied / name, NAME + "/" + name)
        verify_archive(staged_zip, checksums)
        checksum = digest(staged_zip)
        (stage / checks.name).write_bytes(f"{checksum}  {archive.name}\n".encode("ascii"))
        copied.rename(target)
        staged_zip.rename(archive)
        (stage / checks.name).rename(checks)
    print(f"Ready: {archive}\nSHA256: {checksum}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("resources", "manifest", "verify", "publish"))
    cli.add_argument("folder", type=Path)
    cli.add_argument("--dist", type=Path, default=ROOT / "dist")
    args = cli.parse_args()
    if args.action == "publish":
        publish(args.folder, args.dist)
    elif args.action == "verify":
        result = verify(args.folder)
        print(f"Verified {len(result)} files")
    elif args.action == "resources":
        resources(args.folder)
    else:
        manifest(args.folder)
