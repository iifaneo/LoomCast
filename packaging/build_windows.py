"""Build into a unique staging directory. Never mutate an installed workspace."""
import argparse
from importlib.util import find_spec
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from native_deps import canvas_libs, webp  # noqa: E402
from release import NAME, manifest, publish, resources  # noqa: E402


def compiler():
    env = os.environ
    if (env.get("VSCMD_ARG_TGT_ARCH") == "x64" and shutil.which("cl") and
            shutil.which("rc") and env.get("INCLUDE") and env.get("LIB")):
        return
    pf = Path(env["ProgramFiles"])
    pf86 = Path(env["ProgramFiles(x86)"])
    vswhere = pf86 / "Microsoft Visual Studio/Installer/vswhere.exe"
    locations = []
    if vswhere.exists():
        location = subprocess.check_output(
            [vswhere, "-latest", "-products", "*", "-requires",
             "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath", "-utf8"],
            encoding="utf-8",
        ).strip()
        if location:
            locations.append(Path(location))
    for base in (pf, pf86):
        locations.extend((base / "Microsoft Visual Studio").glob("*/*"))

    def newest(candidates, requirements):
        options = [p for p in candidates if all(n.isdecimal() for n in p.name.split("."))
                   and all((p / r).is_file() for r in requirements)]
        if not options:
            raise RuntimeError("Install Visual Studio 2022 Desktop development with C++ and a Windows 10/11 SDK")
        return max(options, key=lambda p: tuple(map(int, p.name.split("."))))

    vc = newest((p for vs in locations for p in (vs / "VC/Tools/MSVC").glob("*")),
                ["bin/Hostx64/x64/cl.exe", "lib/x64/libcmt.lib"])
    sdk = pf86 / "Windows Kits/10"
    kit = newest((p for p in (sdk / "Include").glob("*") if
                  (sdk / "bin" / p.name / "x64/rc.exe").exists() and
                  (sdk / "Lib" / p.name / "um/x64/user32.lib").exists()),
                 ["um/Windows.h", "ucrt/stdio.h"])
    lib = sdk / "Lib" / kit.name
    env["PATH"] = os.pathsep.join(map(str, [vc/"bin/Hostx64/x64", sdk/"bin"/kit.name/"x64", env["PATH"]]))
    env["INCLUDE"] = os.pathsep.join(map(str, [vc/"include", kit/"ucrt", kit/"shared", kit/"um"]))
    env["LIB"] = os.pathsep.join(map(str, [vc/"lib/x64", lib/"ucrt/x64", lib/"um/x64"]))
    print(f"MSVC {vc.name} / Windows SDK {kit.name}", flush=True)


def run(*args, **kwargs):
    subprocess.run(list(map(str, args)), cwd=ROOT, check=True, **kwargs)


def build_canvas(stage, data):
    compiler()
    graphics = canvas_libs(stage)
    webp_root = webp(stage, static_runtime=True)
    headers = Path(find_spec("nlohmann_json").origin).parent / "include"
    if not (headers / "nlohmann/json.hpp").is_file():
        raise RuntimeError("Install the build extra for nlohmann_json")
    resources(data)
    run("rc.exe", "/nologo", "/i", data, "/fo", data/"LoomCast.res", data/"LoomCast.rc")
    run("cl.exe", "/nologo", "/EHsc", "/std:c++17", "/utf-8", "/O2", "/GL", "/MT",
        "/fp:precise", "/DNDEBUG", "/W3", "/DLOOMCAST_WEBP", f"/I{webp_root}", webp_root/"webp.lib", f"/I{headers}", "/I" + str(graphics / "zlib"), f"/Fo{stage / 'canvas.obj'}",
        f"/Fe{stage / 'LoomCast.exe'}", "native/stage/main.cpp", data/"LoomCast.res", graphics / "graphics.lib",
        "/link", "delayimp.lib", "/DELAYLOAD:ole32.dll", "/DELAYLOAD:comdlg32.dll", "/SUBSYSTEM:WINDOWS", "/OPT:REF", "/OPT:ICF", "/MANIFEST:EMBED",
        "/MANIFESTINPUT:native/stage/LoomCast.manifest")


def smoke_tests(stage, bundle):
    import json

    from loomcast.stage.portable import validate_calibration_catalog

    validate_calibration_catalog(bundle / "geometry")
    for exe in ("LoomCast.exe", "LoomCastEditor.exe"):
        workspace = stage / ("smoke_" + exe[:-4])
        run(bundle/exe, "--smoke-test-exit", "--workspace", workspace,
            creationflags=subprocess.CREATE_NO_WINDOW, timeout=60)
        if not workspace.is_dir() or (workspace / ".stage_ipc.json").exists():
            raise RuntimeError(f"Invalid smoke test workspace for {exe}")

    cli_exe = bundle / "loomcast-cli.exe"
    cli_ws = stage / "smoke_cli"
    env = {k: v for k, v in os.environ.items() if k.upper() != "LOOMCAST_DESKTOP_EXE"}
    env["PYTHONUTF8"] = "1"

    def run_cli(*args):
        res = subprocess.run(
            [str(cli_exe), *map(str, args)],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW, timeout=60, check=True,
        )
        return res.stdout

    doctor = json.loads(run_cli("doctor", "--workspace", cli_ws))
    if (not doctor.get("ok") or doctor.get("install_mode") != "portable_windows"
            or doctor.get("desktop_mode") != "native_win32"
            or Path(doctor.get("desktop_exe", "")).resolve() != (bundle / "LoomCast.exe").resolve()
            or not doctor.get("native_acceleration")):
        raise RuntimeError(f"Unexpected doctor output: {doctor}")

    dnas = json.loads(run_cli("dna", "list", "--workspace", cli_ws))
    dna_names = {item["name"] for item in dnas}
    if not {"base_female", "base_male"}.issubset(dna_names):
        raise RuntimeError(f"Missing builtin DNA in cli dna list: {dna_names}")

    run_cli("atlas", "--out-name", "smoke_atlas", "--workspace", cli_ws)
    atlas_file = cli_ws / "atlas" / "smoke_atlas.html"
    if not atlas_file.is_file() or atlas_file.stat().st_size <= 10000:
        raise RuntimeError(f"Invalid smoke atlas output: {atlas_file}")

    run_cli("ui", "--smoke-test-exit", "--workspace", cli_ws)
    if (cli_ws / ".stage_ipc.json").exists():
        raise RuntimeError("Leftover .stage_ipc.json after loomcast-cli ui smoke test")

    # MCP stdio handshake check against the frozen CLI executable.
    mcp_check = (
        "import asyncio, json, sys\n"
        "from mcp import ClientSession, StdioServerParameters\n"
        "from mcp.client.stdio import stdio_client\n"
        "async def main():\n"
        "    params = StdioServerParameters(command=sys.argv[1], args=['mcp', '--workspace', sys.argv[2]])\n"
        "    async with stdio_client(params) as streams, ClientSession(*streams) as session:\n"
        "        await session.initialize()\n"
        "        tools = await session.list_tools()\n"
        "        assert len(tools.tools) == 23, f'expected 23 tools, got {len(tools.tools)}'\n"
        "        r1 = await session.call_tool('dna_list', {})\n"
        "        assert not r1.isError and 'base_female' in r1.content[0].text\n"
        "        r2 = await session.call_tool('stage_get', {})\n"
        "        assert not r2.isError and json.loads(r2.content[0].text)['stage_mode'] == 'headless'\n"
        "asyncio.run(main())\n"
    )
    subprocess.run(
        [sys.executable, "-X", "utf8", "-c", mcp_check, str(cli_exe), str(cli_ws)],
        cwd=ROOT, env=env, creationflags=subprocess.CREATE_NO_WINDOW, timeout=60, check=True,
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dist", type=Path, default=ROOT/"dist")
    cli.add_argument("--stage-only", action="store_true")
    args = cli.parse_args()
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64") or sys.maxsize < 2**32:
        cli.error("Requires 64-bit Python on Windows x64")
    out = args.dist.resolve()
    if not args.stage_only:
        for suffix in ("", ".zip", ".zip.sha256"):
            if (out / (NAME + suffix)).exists():
                raise FileExistsError(f"Already exists: {out / (NAME + suffix)}. Choose another -Destination.")
    stage = ROOT / "build" / ("portable_" + uuid.uuid4().hex)
    stage.mkdir(parents=True)
    data = stage / "resources"
    bundle = stage / "bin/LoomCast"
    # PyInstaller and the catalog builder must use exactly the same extension.
    # Do not replace the module loaded by a running source editor or test suite.
    python_source = stage / "python"
    shutil.copytree(ROOT / "src/loomcast", python_source / "loomcast",
                    ignore=shutil.ignore_patterns("*.pyd", "*.so", "__pycache__", "*.pyc"))
    print(f"Building in {stage}", flush=True)
    os.environ.update(
        PYTHONUTF8="1", PYTHONPATH=os.pathsep.join([str(python_source), os.environ.get("PYTHONPATH", "")]),
        LOOMCAST_BUILD_SOURCE=str(python_source), LOOMCAST_CYTHON_BUILD=str(stage / "cython"),
        LOOMCAST_REQUIRE_NATIVE="1", LOOMCAST_PURE_PYTHON="0", DISTUTILS_USE_SDK="1", MSSdk="1",
        QT_QPA_PLATFORM="offscreen", LOOMCAST_RESOURCE_DIR=str(data), PYINSTALLER_CONFIG_DIR=str(stage/"cache"),
    )
    build_canvas(stage, data)
    webp(stage)
    py = sys.executable
    run(py, "setup.py", "build_ext", "--build-lib", python_source, "--build-temp", stage/"obj", "--force")
    run(py, "-c", "from loomcast._preview import supports_webp; assert supports_webp")
    run(py, "-c", "from loomcast._backend import native; from pathlib import Path; import os; "
        "print(native.__file__); assert Path(native.__file__).resolve().is_relative_to(os.environ['LOOMCAST_BUILD_SOURCE'])")
    run(py, "-m", "PyInstaller", "packaging/loomcast.spec", "--distpath", stage/"bin", "--workpath", stage/"work")
    shutil.copyfile(stage/"LoomCast.exe", bundle/"LoomCast.exe")
    run(py, "packaging/build_geometry.py", bundle/"geometry")
    manifest(bundle)
    smoke_tests(stage, bundle)
    if args.stage_only:
        print(f"Staged bundle: {bundle}", flush=True)
    else:
        publish(bundle, out)


if __name__ == "__main__":
    main()
