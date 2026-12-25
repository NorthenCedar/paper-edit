# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files
from PyInstaller.utils.hooks import collect_dynamic_libs

datas = [('练习册.pdf', '.'), ('表格练习.pdf', '.'), ('paper.png', '.'), ('bundled_fonts', 'bundled_fonts'), ('models/lama_fp32.onnx', 'models')]
binaries = []
datas += collect_data_files('rapidocr_onnxruntime')
binaries += collect_dynamic_libs('pymupdf')
binaries += collect_dynamic_libs('onnxruntime')


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=['fontTools.subset', 'fontTools.agl', 'fontTools.ttLib', 'glyph_cutout', 'scan_blend', 'stamps', 'ui_polish', 'annotations'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='PaperEdit',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['paper.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='PaperEdit',
)
