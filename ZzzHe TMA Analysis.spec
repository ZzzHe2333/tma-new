# -*- mode: python ; coding: utf-8 -*-


from PyInstaller.utils.hooks import copy_metadata
from pathlib import Path
import json
import subprocess
import sys

native_modules = json.loads(subprocess.check_output(
    [sys.executable, str(Path(SPECPATH) / "tools/build_native_modules.py")], text=True
))
native_names = {'tma_app.' + name for name in native_modules}
# Matplotlib imports these dynamically from the requested file extension.
vector_backends = ('matplotlib.backends.backend_svg', 'matplotlib.backends.backend_pdf')
a = Analysis(
    ['run.py'],
    pathex=[],
    binaries=[(path, 'tma_app') for path in native_modules.values()],
    datas=[('tma_app\\assets', 'tma_app\\assets')] + copy_metadata('mcp'),
    hiddenimports=['uvicorn.loops.asyncio', 'uvicorn.protocols.http.h11_impl', 'uvicorn.lifespan.on',
                   *vector_backends, *sorted(native_names)],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'PyQt5', 'PyQt6', 'PySide2', 'torch', 'pandas', 'IPython', 'notebook', 'jupyterlab'],
    noarchive=False,
    optimize=0,
)
missing = set(vector_backends).difference(name for name, _, _ in a.pure)
if missing:
    raise RuntimeError('Missing plot export backends: ' + ', '.join(sorted(missing)))
# Directory workers must not create matplotlib temporary folders before run.py
# can dispatch them: forced cancellation cannot run that hook's atexit cleanup.
# Retain normal GUI cache isolation with a conditional version of that hook.
if sum(name == 'pyi_rth_mplconfig' for name, _, _ in a.scripts) != 1:
    raise RuntimeError('Expected exactly one matplotlib runtime hook')
a.scripts = [(name, str(Path(SPECPATH) / 'tools/runtime_mpl_config.py'), kind)
             if name == 'pyi_rth_mplconfig' else (name, path, kind)
             for name, path, kind in a.scripts]
# Analyze the Python source for its dependencies, then ship its compiled extension.
a.pure[:] = [entry for entry in a.pure if entry[0] not in native_names]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='ZzzHe TMA Analysis',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    uac_admin=True,
    icon='tma_app/assets/cute/app.ico',
    version='tma_app/assets/cute/version_info.txt',
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='ZzzHe TMA Analysis',
)
