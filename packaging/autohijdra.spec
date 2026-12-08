# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir build for the AutoHijdra desktop reviewer."""
import os
import sys
from pathlib import Path

from PyInstaller.config import CONF
from PyInstaller.utils.hooks import collect_all, collect_data_files

if sys.platform == "win32":
    # Hosted runners put unrelated Java/LLVM toolchains on PATH. PyInstaller
    # searches it for native dependencies, which can import their UCRT copies.
    # Bound build lookup to this interpreter and the Windows system directory.
    import ctypes
    function = ctypes.WinDLL("kernel32", use_last_error=True).GetSystemDirectoryW
    function.argtypes = [ctypes.c_wchar_p, ctypes.c_uint]
    function.restype = ctypes.c_uint
    buffer = ctypes.create_unicode_buffer(32768)
    length = function(buffer, len(buffer))
    if not length or length >= len(buffer):
        raise ValueError("Windows system directory unavailable")
    base = Path(sys.base_prefix).resolve()
    os.environ["PATH"] = os.pathsep.join(map(str, (
        base, base / "DLLs", base / "Scripts", Path(buffer.value).resolve())))

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
ENTRY = os.path.join(SPECPATH, "autohijdra_app.py")
APP_NAME = "AutoHijdra"

sys.path.insert(0, SPECPATH)
try:
    from collect_licenses import license_datas, collect_analysis_licenses
    from sync_version import read_version
    APP_VERSION = read_version(ROOT)
finally:
    sys.path.remove(SPECPATH)

datas = collect_data_files("autohijdra")
# Licence texts of everything the bundle redistributes: AutoHijdra's LICENSE,
# NOTICE and THIRD_PARTY_NOTICES.md, each bundled distribution's own licence
# files, and the LGPL-3.0/GPL-3.0 texts for Qt for Python. They land in the
# "licenses" folder of the application directory.
datas += license_datas()
binaries = []
hiddenimports = ["PySide6.QtSvg", "PySide6.QtPrintSupport"]
for package in ("nibabel", "pydicom", "pyqtgraph"):
    package_data, package_binaries, package_hidden = collect_all(package)
    datas += package_data
    binaries += package_binaries
    hiddenimports += package_hidden
# AutoHijdra imports only scipy.ndimage. Let PyInstaller's SciPy hooks collect
# its compiled dependencies without recursively bundling SciPy's test suite.
hiddenimports += ["scipy.ndimage"]

# The same executable runs the command line when it is given arguments
# (packaging/autohijdra_app.py), so the atlas builder and the synthetic demo
# are reachable from an installer; they import these lazily.
hiddenimports += [
    "autohijdra.cli",
    "autohijdra.application.assets",
    "autohijdra.application.atlas_builder",
    "autohijdra.application.demo",
    "autohijdra.application.estimates",
]

# nnU-Net and the Charité research weights are deliberately external. The user
# supplies a licensed local runtime, model file, and SHA-256 when needed.
excludes = [
    "torch",
    "torchvision",
    "nnunet",
    "nnunetv2",
    "tensorflow",
    "pytest",
    "IPython",
    "jupyter",
    "PyQt5",
    "PyQt6",
]

a = Analysis(
    [ENTRY],
    pathex=[os.path.join(ROOT, "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
# Hooks may select packages and native libraries not in the declared dependency
# graph. Attribute the actual TOCs after Analysis, including runtime hooks.
if sys.platform == "win32":
    for destination, source, kind in a.binaries:
        if os.path.basename(source).lower() == "ucrtbase.dll":
            print("Selected Windows UCRT provenance:", source, flush=True)
a.datas += collect_analysis_licenses(a, Path(CONF["workpath"]) / "attribution")
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    console=False,
    debug=False,
    strip=False,
    upx=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=APP_NAME,
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        bundle_identifier="org.autohijdra.desktop",
        info_plist={
            "CFBundleName": APP_NAME,
            "CFBundleDisplayName": APP_NAME,
            "CFBundleShortVersionString": APP_VERSION,
            "CFBundleVersion": APP_VERSION,
            "NSHighResolutionCapable": True,
            "NSHumanReadableCopyright": "Research use only; not a medical device.",
        },
    )
