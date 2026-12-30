# -*- mode: python ; coding: utf-8 -*-
"""Full editor, loaded on demand by the native desktop canvas."""
from pathlib import Path
import os

ROOT = Path(SPECPATH).resolve().parent
ENTRY = str(ROOT / "packaging" / "entry_ui.py")
SOURCE = Path(os.environ["LOOMCAST_BUILD_SOURCE"])
ASSETS = str(SOURCE / "loomcast" / "assets")
RESOURCE_DIR = Path(os.environ["LOOMCAST_RESOURCE_DIR"])

block_cipher = None

a = Analysis(
    [ENTRY],
    pathex=[str(SOURCE)],
    binaries=[],
    datas=[
        (ASSETS, "loomcast/assets"),
    ],
    hiddenimports=[
        "loomcast._native",
        "loomcast._preview",
        "loomcast.ui.portable",
        "loomcast.stage.portable",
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
        "loomcast.render.overlay_renderer",
        "loomcast.render.png_renderer",
        "loomcast.render.psd_exporter",
        "loomcast.render.raster",
        "loomcast.render.svg_exporter",
        "loomcast.services",
        "loomcast.services.atlas_service",
        "loomcast.services.dna_service",
        "loomcast.services.fitting_service",
        "loomcast.services.presets_service",
        "loomcast.services.projection_service",
        "loomcast.stage",
        "loomcast.stage.clipboard",
        "loomcast.stage.ipc",
        "loomcast.stage.state",
        "loomcast.ui.calibration",
        "win32clipboard",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Only the Python distribution provides the CLI and standalone MCP host.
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

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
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

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="LoomCast",
)
