# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files

datas = [('D:\\Projets\\RockTranslate\\src\\rocktranslate\\assets', 'rocktranslate\\assets')]
datas += collect_data_files('litellm')


a = Analysis(
    ['D:\\Projets\\RockTranslate\\src\\rocktranslate\\web_gui.py'],
    pathex=['D:\\Projets\\RockTranslate\\src'],
    binaries=[],
    datas=datas,
    hiddenimports=['tiktoken_ext.openai_public', 'tiktoken_ext', 'clr', 'webview.platforms.winforms', 'webview.platforms.cocoa'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # numpy and onnxruntime are never bundled: the offline OCR downloads them on demand (core/ocr_local.py)
    excludes=['PySide6', 'shiboken6', 'pyside6_essentials', 'PySide2', 'PyQt6', 'PyQt5', 'fitz', 'pymupdf',
              'numpy', 'onnxruntime'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='RockTranslate',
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
    icon=['D:\\Projets\\RockTranslate\\src\\rocktranslate\\assets\\rocktranslate_icon.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='RockTranslate',
)
