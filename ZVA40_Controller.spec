# -*- mode: python ; coding: utf-8 -*-
# Gera dist\ZVA40_Controller\ (pasta com ZVA40_Controller.exe + _internal\).
# O NI-VISA NÃO vai dentro do programa: o instalador cuida dele.
# Use tools\release.ps1, ou:  .venv\Scripts\pyinstaller --noconfirm --clean ZVA40_Controller.spec

import os
import re

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

ROOT = os.path.abspath(SPECPATH)
with open(os.path.join(ROOT, 'zva40ctl', '__init__.py'), encoding='utf-8') as f:
    VERSION = re.search(r'__version__\s*=\s*"([^"]+)"', f.read()).group(1)
nums = (tuple(int(x) for x in re.findall(r'\d+', VERSION)[:3]) + (0, 0, 0, 0))[:4]

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=nums, prodvers=nums),
    kids=[
        StringFileInfo([StringTable('041604B0', [
            StringStruct('CompanyName', 'Brian Lahr'),
            StringStruct('FileDescription', 'ZVA40 Controller'),
            StringStruct('FileVersion', VERSION),
            StringStruct('InternalName', 'ZVA40_Controller'),
            StringStruct('OriginalFilename', 'ZVA40_Controller.exe'),
            StringStruct('ProductName', 'ZVA40 Controller'),
            StringStruct('ProductVersion', VERSION),
        ])]),
        VarFileInfo([VarStruct('Translation', [0x0416, 1200])]),
    ],
)

a = Analysis(
    ['run_zva40.py'],
    pathex=[ROOT],
    binaries=[],
    datas=[('assets', 'assets')],
    hiddenimports=['pyvisa_py'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PyQt5', 'PyQt6', 'tkinter', 'pytest', 'pyqtgraph.opengl'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='ZVA40_Controller',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets\\icon.ico'],
    version=version_info,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='ZVA40_Controller',
)
