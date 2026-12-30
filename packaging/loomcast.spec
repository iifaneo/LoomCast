# -*- mode: python ; coding: utf-8 -*-
"""All-in-one Windows bundle: on-demand Qt editor + headless CLI/MCP Server."""
from pathlib import Path
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
ENTRY_UI = str(ROOT / "packaging" / "entry_ui.py")
ENTRY_CLI = str(ROOT / "packaging" / "entry_cli.py")
SOURCE = Path(os.environ["LOOMCAST_BUILD_SOURCE"])
ASSETS = str(SOURCE / "loomcast" / "assets")
RESOURCE_DIR = Path(os.environ["LOOMCAST_RESOURCE_DIR"])

block_cipher = None

LOOMCAST_CORE_HIDDEN = [
    "loomcast._backend",
    "loomcast._native",
    "loomcast._preview",
    "loomcast.core",
    "loomcast.core.aperture",
    "loomcast.core.construction",
    "loomcast.core.details",
    "loomcast.core.dna",
    "loomcast.core.eyes",
    "loomcast.core.face_metrics",
    "loomcast.core.guide_styles",
    "loomcast.core.lids",
    "loomcast.core.models",
    "loomcast.core.neck",
    "loomcast.core.planes",
    "loomcast.core.projection",
    "loomcast.core.scene",
    "loomcast.core.solids",
    "loomcast.core.space",
    "loomcast.core.validation",
    "loomcast.render",
    "loomcast.render.atlas_exporter",
    "loomcast.render.bands",
    "loomcast.render.overlay_renderer",
    "loomcast.render.png_renderer",
    "loomcast.render.psd_exporter",
    "loomcast.render.raster",
    "loomcast.render.svg_exporter",
    "loomcast.services",
    "loomcast.services.atlas_service",
    "loomcast.services.audit_service",
    "loomcast.services.compare_service",
    "loomcast.services.dna_service",
    "loomcast.services.fitting_service",
    "loomcast.services.presets_service",
    "loomcast.services.projection_service",
    "loomcast.stage",
    "loomcast.stage.bindings",
    "loomcast.stage.calculation",
    "loomcast.stage.calibration_options",
    "loomcast.stage.clipboard",
    "loomcast.stage.handoff",
    "loomcast.stage.ipc",
    "loomcast.stage.portable",
    "loomcast.stage.print_data",
    "loomcast.stage.runtime_rig",
    "loomcast.stage.state",
    "win32clipboard",
]

# ── On-demand Qt editor (kept lean, zero MCP/CLI imports) ─────────────────────
a_editor = Analysis(
    [ENTRY_UI],
    pathex=[str(SOURCE)],
    binaries=[],
    datas=[
        (ASSETS, "loomcast/assets"),
    ],
    hiddenimports=[
        *LOOMCAST_CORE_HIDDEN,
        "loomcast.ui.portable",
        "loomcast.ui.calibration",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "loomcast.cli",
        "loomcast.mcp_server",
        "mcp",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtPdf",
        "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets",
        "PySide6.QtQuick",
        "PySide6.QtQml",
        "PySide6.Qt3DCore",
        "PySide6.QtCharts",
        "PySide6.QtDataVisualization",
        "PySide6.QtSql",
        "PySide6.QtBluetooth",
        "PySide6.QtNfc",
        "PySide6.QtPositioning",
        "PySide6.QtSensors",
        "PySide6.QtSerialPort",
        "PySide6.QtTest",
        "PySide6.QtXml",
        "tkinter",
        "unittest",
        "pytest",
        "psd_tools",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz_editor = PYZ(a_editor.pure, a_editor.zipped_data, cipher=block_cipher)

exe_editor = EXE(
    pyz_editor,
    a_editor.scripts,
    [],
    exclude_binaries=True,
    name="LoomCastEditor",
    icon=str(RESOURCE_DIR / "LoomCast.ico"),
    version=str(RESOURCE_DIR / "editor-version.txt"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

# ── Headless CLI & MCP Server (zero Qt imports) ───────────────────────────────
a_cli = Analysis(
    [ENTRY_CLI],
    pathex=[str(SOURCE)],
    binaries=[],
    datas=[
        (ASSETS, "loomcast/assets"),
        *collect_data_files("jsonschema_specifications"),
        *collect_data_files("certifi"),
    ],
    hiddenimports=[
        *LOOMCAST_CORE_HIDDEN,
        "loomcast.cli",
        "loomcast.desktop",
        "loomcast.mcp_server",
        *collect_submodules("mcp", filter=lambda name: not name.startswith("mcp.cli")),
        *collect_submodules("uvicorn"),
        "anyio._backends._asyncio",
        "pydantic.deprecated.decorator",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "mcp.cli",
        "PySide6",
        "shiboken6",
        "loomcast.ui",
        "tkinter",
        "unittest",
        "pytest",
        "psd_tools",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz_cli = PYZ(a_cli.pure, a_cli.zipped_data, cipher=block_cipher)

exe_cli = EXE(
    pyz_cli,
    a_cli.scripts,
    [("X utf8", None, "OPTION")],
    exclude_binaries=True,
    name="loomcast-cli",
    icon=str(RESOURCE_DIR / "LoomCast.ico"),
    version=str(RESOURCE_DIR / "cli-version.txt"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe_editor,
    a_editor.binaries,
    a_editor.zipfiles,
    a_editor.datas,
    exe_cli,
    a_cli.binaries,
    a_cli.zipfiles,
    a_cli.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="LoomCast",
)
