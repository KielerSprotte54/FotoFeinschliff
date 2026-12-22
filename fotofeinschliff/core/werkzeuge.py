"""Hilfen für Pfade und externe Werkzeuge – im Quellcode wie in der .exe."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

PAKET_ORDNER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def eingefroren() -> bool:
    """True, wenn das Programm als .exe/.app (PyInstaller) läuft."""
    return bool(getattr(sys, "frozen", False))


def ressource(*teile) -> str:
    """Pfad zu einer mitgelieferten Datei (Hilfe, Modelle, Symbol)."""
    return os.path.join(PAKET_ORDNER, *teile)


def programm_ordner() -> str:
    """Ordner, in dem die .exe liegt (bzw. das Projekt im Quellcode)."""
    if eingefroren():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(PAKET_ORDNER)


def exiftool_pfad() -> str | None:
    """Mitgeliefertes ExifTool bevorzugen, sonst eines im Suchpfad."""
    kandidaten = []
    for basis in (getattr(sys, "_MEIPASS", None), programm_ordner()):
        if basis:
            kandidaten += [os.path.join(basis, "exiftool", "exiftool.exe"),
                           os.path.join(basis, "exiftool", "exiftool")]
    for k in kandidaten:
        if os.path.isfile(k):
            return k
    return shutil.which("exiftool")


def starte_still(befehl, **kw):
    """subprocess.run ohne aufblitzendes Konsolenfenster unter Windows."""
    if os.name == "nt":
        kw.setdefault("creationflags", getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return subprocess.run(befehl, **kw)
