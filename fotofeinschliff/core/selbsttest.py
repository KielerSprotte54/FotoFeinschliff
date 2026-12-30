"""Selbsttest: prüft, ob alle Bestandteile des Programms vorhanden sind.

Aufruf über das Menü Hilfe → Selbsttest oder beim Bauen automatisch mit
    FotoFeinschliff.exe --selbsttest ERGEBNIS.txt
"""
from __future__ import annotations

import os


def ausfuehren() -> tuple[bool, list[str]]:
    """Prüft alle Bestandteile. Gibt (alles_ok, Zeilen) zurück."""
    import numpy as np
    from . import analyse, objektiv, werkzeuge, verarbeitung
    ergebnisse = []

    def pruefe(name, fn, pflicht=True):
        try:
            info = fn()
            ergebnisse.append((True, name, info or "ok"))
        except Exception as e:
            ergebnisse.append((not pflicht, name,
                               f"{'FEHLT' if pflicht else 'optional, fehlt'}: {e}"))

    def hilfe():
        from ..gui.hilfe import THEMEN, HILFE_ORDNER
        fehlend = [k for k, _ in THEMEN
                   if not os.path.isfile(os.path.join(HILFE_ORDNER, k + ".html"))]
        assert not fehlend, f"Hilfeseiten fehlen: {fehlend}"
        return f"{len(THEMEN)} Hilfeseiten"

    def gesichter():
        assert analyse._gesichtsdetektor() is not None, "Modell nicht ladbar"
        analyse.finde_gesichter(np.zeros((200, 300, 3), np.float32))
        return "YuNet geladen"

    def lensfun():
        n = len(objektiv.alle_objektive())
        assert n > 100, "Datenbank leer"
        return f"{n} Objektive"

    def raw():
        import rawpy
        return f"rawpy {rawpy.__version__}, LibRaw {rawpy.libraw_version}"

    def qt():
        from PySide6 import QtWidgets, __version__ as v  # noqa: F401
        return f"PySide6 {v}"

    def verarbeitung_test():
        from .anpassungen import Einstellungen, anwenden
        img = np.random.default_rng(0).random((120, 160, 3)).astype(np.float32)
        m = analyse.merkmale(img)
        vs = verarbeitung.vorschlaege(m)
        anwenden(img, vs[1].einstellungen)
        return f"{len(vs)} Varianten berechnet"

    def uebersetzung():
        from PySide6.QtCore import QTranslator, QLibraryInfo
        t = QTranslator()
        assert t.load("qtbase_de", QLibraryInfo.path(QLibraryInfo.TranslationsPath)), \
            "qtbase_de.qm nicht gefunden"
        return "deutsch"

    def projekte():
        from . import projekt as pj
        return f"{len(pj.alle_projekte())} gespeichert in {pj.projektordner()}"

    def export_test():
        import tempfile
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            quelle = os.path.join(tmp, "test.jpg")
            Image.fromarray((np.random.default_rng(1).random((300, 450, 3)) * 255)
                            .astype("uint8")).save(quelle)
            auftrag = verarbeitung.Stapelauftrag([quelle], os.path.join(tmp, "aus"))
            erg, fehler = verarbeitung.stapel(auftrag)
            assert not fehler and erg and os.path.getsize(erg[0]) > 0, fehler
            with Image.open(erg[0]) as im:
                groesse = im.size
            assert groesse == (450, 300), groesse
        return f"Stapel-Export ok, parallel: {verarbeitung.sinnvolle_parallelitaet([quelle])}"

    def exiftool():
        p = werkzeuge.exiftool_pfad()
        assert p, "nicht gefunden"
        return p

    pruefe("Hilfe", hilfe)
    pruefe("Gesichtserkennung", gesichter)
    pruefe("Lensfun", lensfun)
    pruefe("RAW (LibRaw)", raw)
    pruefe("Oberfläche (Qt)", qt)
    pruefe("Bildverarbeitung", verarbeitung_test)
    pruefe("Projekte", projekte)
    pruefe("Export (JPEG)", export_test)
    pruefe("Qt-Übersetzung", uebersetzung, pflicht=False)
    pruefe("ExifTool", exiftool, pflicht=False)
    zeilen = [f"{'OK    ' if ok else 'FEHLER'} {name:20s} {info}"
              for ok, name, info in ergebnisse]
    alles_ok = all(ok for ok, _, _ in ergebnisse)
    zeilen.append("Selbsttest bestanden." if alles_ok else "Selbsttest FEHLGESCHLAGEN.")
    return alles_ok, zeilen

