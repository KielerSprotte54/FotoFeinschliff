# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller-Bauplan für FotoFeinschliff.

Erzeugt einen Programmordner mit zwei Programmen:
  FotoFeinschliff(.exe)      – Oberfläche, ohne Konsolenfenster
  fotofeinschliff-cli(.exe)  – Kommandozeile (Stapel, Analyse, Lernprofil)

Aufruf (im Hauptordner des Repositorys):
  pyinstaller --noconfirm packaging/fotofeinschliff.spec
"""
import os
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import (collect_data_files, collect_dynamic_libs,
                                     collect_submodules)

WURZEL = Path(SPECPATH).parent
PAKET = WURZEL / "fotofeinschliff"
IST_MAC = sys.platform == "darwin"
VERSION = re.search(r'__version__ = "(.+?)"',
                    (PAKET / "__init__.py").read_text(encoding="utf-8")).group(1)
_teile = [int(x) for x in re.findall(r"\d+", VERSION)][:3] + [0, 0, 0]
VERSION4 = tuple(_teile[:3] + [0])

datas = [
    (str(PAKET / "hilfe"), "fotofeinschliff/hilfe"),
    (str(PAKET / "modelle"), "fotofeinschliff/modelle"),
    (str(PAKET / "symbol.png"), "fotofeinschliff"),
    (str(WURZEL / "LIZENZEN.txt"), "."),
]
datas += collect_data_files("lensfunpy")          # Objektiv-Datenbank (XML)

binaries = collect_dynamic_libs("rawpy") + collect_dynamic_libs("lensfunpy")
# Linux/macOS-Wheels legen Bibliotheken in "<paket>.libs" bzw. ".dylibs" ab
import site
for sp in site.getsitepackages() + [site.getusersitepackages()]:
    for paket in ("rawpy", "lensfunpy"):
        libs = Path(sp) / f"{paket}.libs"
        if libs.is_dir():
            binaries += [(str(f), f"{paket}.libs") for f in libs.iterdir()]

# Mitgeliefertes ExifTool (vom Build-Workflow nach packaging/exiftool geladen)
exiftool = Path(SPECPATH) / "exiftool"
if exiftool.is_dir():
    datas.append((str(exiftool), "exiftool"))

hiddenimports = collect_submodules("exifread")

excludes = ["tkinter", "matplotlib", "IPython", "pytest", "skimage", "scipy", "sklearn", "pandas",
            "lxml", "PIL.ImageQt", "PyQt5", "PyQt6",
            "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
            "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtMultimedia", "PySide6.QtCharts",
            "PySide6.QtDataVisualization", "PySide6.QtPdf", "PySide6.QtBluetooth"]

symbol = str(Path(SPECPATH) / ("symbol.ico" if not IST_MAC else "../fotofeinschliff/symbol.png"))


def _versionsinfo():
    """Schreibt die Windows-Dateieigenschaften (Rechtsklick → Eigenschaften →
    Details) mit der aktuellen Version und gibt den Dateipfad zurück."""
    v = ".".join(map(str, VERSION4[:3]))
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={VERSION4}, prodvers={VERSION4}, mask=0x3f, flags=0x0,
                    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040704B0', [
      StringStruct('CompanyName', 'Michael Fischer'),
      StringStruct('LegalCopyright', '(c) Michael Fischer'),
      StringStruct('FileDescription', 'FotoFeinschliff - selbstlernende Fotoverbesserung'),
      StringStruct('FileVersion', '{v}'),
      StringStruct('InternalName', 'FotoFeinschliff'),
      StringStruct('OriginalFilename', 'FotoFeinschliff.exe'),
      StringStruct('ProductName', 'FotoFeinschliff'),
      StringStruct('ProductVersion', '{v}')])]),
    VarFileInfo([VarStruct('Translation', [0x0407, 1200])])
  ]
)
"""
    ziel = Path(workpath) / "version_info.txt"
    ziel.parent.mkdir(parents=True, exist_ok=True)
    ziel.write_text(text, encoding="utf-8")
    return str(ziel)


def analyse(skript):
    return Analysis([str(Path(SPECPATH) / skript)], pathex=[str(WURZEL)],
                    binaries=binaries, datas=datas, hiddenimports=hiddenimports,
                    excludes=excludes, noarchive=False)


a_gui = analyse("start_gui.py")
a_cli = analyse("start_cli.py")

exe_gui = EXE(PYZ(a_gui.pure), a_gui.scripts, [], exclude_binaries=True,
              name="FotoFeinschliff", console=False, icon=symbol,
              version=_versionsinfo() if os.name == "nt" else None,
              upx=False)
exe_cli = EXE(PYZ(a_cli.pure), a_cli.scripts, [], exclude_binaries=True,
              name="fotofeinschliff-cli", console=True, icon=symbol, upx=False)

ordner = COLLECT(exe_gui, a_gui.binaries, a_gui.datas,
                 exe_cli, a_cli.binaries, a_cli.datas,
                 name="FotoFeinschliff", upx=False)

if IST_MAC:
    app = BUNDLE(ordner, name="FotoFeinschliff.app", icon=symbol,
                 bundle_identifier="de.fotofeinschliff.app",
                 info_plist={"CFBundleShortVersionString": VERSION,
                             "NSHumanReadableCopyright": "© Michael Fischer",
                             "NSHighResolutionCapable": True})
