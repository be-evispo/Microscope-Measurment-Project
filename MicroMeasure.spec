# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for packaging MicroMeasure as a Windows desktop application."""

from pathlib import Path

project_root = Path(SPECPATH).resolve()

datas = [
    (str(project_root / "resources" / "icons"), "resources/icons"),
    (str(project_root / "resources" / "styles"), "resources/styles"),
]

hiddenimports = [
    "PySide6.QtSvg",
    "sqlalchemy.sql.default_comparator",
    "openpyxl",
    "reportlab",
]

a = Analysis(
    [str(project_root / "main.py")],
    pathex=[str(project_root)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MicroMeasure",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="MicroMeasure",
)
