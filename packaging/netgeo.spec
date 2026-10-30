# PyInstaller spec — NetGeo desktop launcher (C1-a skeleton, onedir build).
#
# Bundles packaging/launcher.py + backend/app + the built frontend
# (frontend/dist) + app icons into one onedir bundle.
#
# ponytail: onedir (not onefile) — faster startup, easier to inspect; NSIS/
# AppImage wrapping is a later slice (C2/C3), not this one.
#
# Build: cd packaging && ../backend/.venv/bin/pyinstaller netgeo.spec
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(SPECPATH).resolve().parent
BACKEND = REPO_ROOT / "backend"
FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"
ICONS = REPO_ROOT / "packaging" / "icons"

datas = [(str(BACKEND / "app"), "app"), (str(ICONS), "icons")]
datas += [(str(REPO_ROOT / "config-gen" / "templates"), "config-gen/templates"),
          (str(REPO_ROOT / "config-gen" / "targets.yaml"), "config-gen"),
          (str(REPO_ROOT / "network" / "devices"), "network/devices")]
if FRONTEND_DIST.is_dir():
    datas.append((str(FRONTEND_DIST), "frontend_dist"))

icon_path = str(ICONS / "netgeo.ico") if sys.platform == "win32" else None


def _windows_version_info():
    """Windows file-version resource (ProductName/ProductVersion/...).

    Needed for code signing: SignPath Foundation requires the product name to
    equal the project name and a consistent product version in the signed
    binary's metadata (https://signpath.org/terms). Version = APP_VERSION from
    backend/app/core/config.py (single source of truth).
    """
    import re

    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
        VarStruct, VSVersionInfo,
    )

    text = (BACKEND / "app" / "core" / "config.py").read_text(encoding="utf-8")
    version = re.search(r'^APP_VERSION = "([^"]+)"', text, re.M).group(1)
    nums = [int(x) for x in re.findall(r"\d+", version)[:4]]
    nums += [0] * (4 - len(nums))
    tup = tuple(nums)
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=tup, prodvers=tup, mask=0x3F, flags=0x0,
                          OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("CompanyName", "NetGeo project"),
                StringStruct("FileDescription", "NetGeo"),
                StringStruct("FileVersion", version),
                StringStruct("InternalName", "netgeo"),
                StringStruct("LegalCopyright", "Apache-2.0"),
                StringStruct("OriginalFilename", "netgeo.exe"),
                StringStruct("ProductName", "NetGeo"),
                StringStruct("ProductVersion", version),
            ])]),
            VarFileInfo([VarStruct("Translation", [0x409, 1200])]),
        ],
    )


version_info = _windows_version_info() if sys.platform == "win32" else None

a = Analysis(
    [str(REPO_ROOT / "packaging" / "launcher.py")],
    pathex=[str(BACKEND)],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "uvicorn.lifespan.on",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.loops.auto",
        # Native window (Qt backend): pywebview's platforms/qt.py imports
        # `qtpy`, which picks its real Qt binding (PySide6 here) at runtime
        # via its own probing, not a static import PyInstaller's analysis can
        # follow. Listing the concrete PySide6 submodules makes PyInstaller
        # treat them as reachable, which is what makes it run its own bundled
        # hook-PySide6.QtWebEngineCore.py (collects the QtWebEngineProcess
        # helper binary + resources/translations) — confirmed present in
        # pyinstaller==6.22.2's hooks/ dir. GTK/gi has no equivalent hook,
        # which is why that path was abandoned (see packaging/README.md).
        "qtpy",
        "qtpy.QtCore",
        "qtpy.QtGui",
        "qtpy.QtWidgets",
        "PySide6.QtCore",
        "PySide6.QtGui",
        "PySide6.QtWidgets",
        "PySide6.QtNetwork",
        "PySide6.QtPrintSupport",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
    ],
    hookspath=[],
    runtime_hooks=[str(REPO_ROOT / "packaging" / "windowed_stdio.py")],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="netgeo",
    console=sys.platform != "win32",
    icon=icon_path,
    version=version_info,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name="netgeo",
)
