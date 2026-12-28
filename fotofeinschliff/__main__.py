"""Startpunkt: ohne Argumente (oder mit Ordner) startet die Oberfläche,
mit Unterbefehl arbeitet das Programm auf der Kommandozeile.

    python -m fotofeinschliff                    # Oberfläche
    python -m fotofeinschliff D:\\Urlaub          # Oberfläche mit Ordner
    python -m fotofeinschliff stapel EIN AUS …   # Stapel ohne Oberfläche
    python -m fotofeinschliff lernen --statistik
    python -m fotofeinschliff analyse FOTO.jpg
    python -m fotofeinschliff objektive 24-105        # Lensfun-Objektive suchen
    python -m fotofeinschliff stapel --hilfe
"""
from __future__ import annotations

import argparse
import os
import sys


def _cli(argv):
    # Windows-Konsolen können nicht jedes Zeichen darstellen: nie abstürzen
    for strom in (sys.stdout, sys.stderr):
        try:
            strom.reconfigure(errors="replace")
        except Exception:
            pass
    from .core import verarbeitung, analyse, automatik
    from .core.lernen import Lernmodell
    from .core.loader import RawOptionen, lade_bild

    p = argparse.ArgumentParser(
        prog="fotofeinschliff", add_help=False,
        description="FotoFeinschliff – selbstlernende Fotoverbesserung "
                    "(Kommandozeile). Originale werden nie verändert.")
    p.add_argument("-h", "--hilfe", "--help", action="help",
                   help="Diese Hilfe anzeigen")
    sub = p.add_subparsers(dest="befehl", required=True)

    s = sub.add_parser("stapel", add_help=False,
                       help="Viele Fotos auf einmal bearbeiten")
    s.add_argument("-h", "--hilfe", "--help", action="help", help="Hilfe anzeigen")
    s.add_argument("eingabe", help="Ordner mit den Originalfotos")
    s.add_argument("ausgabe", help="Zielordner (darf nicht der Eingabeordner sein)")
    s.add_argument("--modus", default="gelernt",
                   choices=["gelernt", "stil", "varianten", "einstellungen"],
                   help="gelernt = Automatik + Ihr Lernprofil (Standard); stil = "
                        "fester Stil; varianten = alle Varianten exportieren; "
                        "einstellungen = Werte aus --rezept übernehmen")
    s.add_argument("--stil", default="Natürlich", choices=list(automatik.STILE))
    s.add_argument("--rezept", help=".fotofein.json-Datei für --modus einstellungen")
    s.add_argument("--format", default="jpg", choices=["jpg", "tif", "png"])
    s.add_argument("--qualitaet", type=int, default=92, help="JPEG-Qualität 50–100")
    s.add_argument("--max-kante", type=int, default=0,
                   help="Längste Kante in Pixeln (0 = Originalgröße)")
    s.add_argument("--endung", default="_bearbeitet", help="Namenszusatz")
    s.add_argument("--keine-kopie", action="store_true",
                   help="Originale nicht zuerst nach 'Originalkopien' kopieren")
    s.add_argument("--rekursiv", action="store_true", help="Unterordner einbeziehen")
    s.add_argument("--seitenverhaeltnis", default="",
                   help="Alle Fotos auf ein Seitenverhältnis zuschneiden, z. B. 16:9, "
                        "3:2, 1:1, 4:3 (mittiger Zuschnitt)")
    s.add_argument("--ausrichtung", default="auto", choices=["auto", "quer", "hoch"],
                   help="zu --seitenverhaeltnis: wie das Foto (auto), Quer- oder Hochformat")
    s.add_argument("--parallel", type=int, default=2, help="Fotos gleichzeitig")
    s.add_argument("--raw-wb", default="kamera", choices=["kamera", "auto", "tageslicht"])
    s.add_argument("--raw-lichter", default="mischen",
                   choices=["mischen", "rekonstruieren", "abschneiden"])
    s.add_argument("--raw-rauschen", default="aus", choices=["aus", "leicht", "stark"])
    s.add_argument("--objektiv", default="automatisch",
                   choices=["automatisch", "manuell", "aus"],
                   help="Objektivkorrektur bei RAW: Lensfun-Profil aus EXIF, "
                        "manueller Wert oder aus")
    s.add_argument("--verzeichnung", type=float, default=0.0,
                   help="Manuelle Verzeichnung -100…100 (+ = Tonne beheben); bei "
                        "'automatisch' nur, wenn kein Profil gefunden wird")
    s.add_argument("--objektiv-profil", default="",
                   help="Objektiv fest vorgeben: 'Hersteller | Modell' wie in "
                        "'fotofeinschliff objektive' angezeigt")
    s.add_argument("--keine-vignette", action="store_true",
                   help="Vignettierung nicht laut Profil ausgleichen")
    s.add_argument("--keine-farbsaeume", action="store_true",
                   help="Farbsäume (TCA) nicht laut Profil ausgleichen")

    st = sub.add_parser("selbsttest", add_help=False,
                        help="Prüft, ob alle Bestandteile vorhanden sind")
    st.add_argument("-h", "--hilfe", "--help", action="help", help="Hilfe anzeigen")

    ob = sub.add_parser("objektive", add_help=False,
                        help="Objektive der Lensfun-Datenbank auflisten/suchen")
    ob.add_argument("-h", "--hilfe", "--help", action="help", help="Hilfe anzeigen")
    ob.add_argument("suche", nargs="*", help="Suchwörter, z. B. 24-105 canon")
    ob.add_argument("--foto", help="Erkanntes Profil für dieses RAW-Foto anzeigen")

    l = sub.add_parser("lernen", add_help=False, help="Lernprofil verwalten")
    l.add_argument("-h", "--hilfe", "--help", action="help", help="Hilfe anzeigen")
    g = l.add_mutually_exclusive_group(required=True)
    g.add_argument("--statistik", action="store_true")
    g.add_argument("--zuruecksetzen", action="store_true")
    g.add_argument("--export", metavar="DATEI")
    g.add_argument("--import", dest="imp", metavar="DATEI")

    a = sub.add_parser("analyse", add_help=False,
                       help="Merkmale, Szene und Vorschlag für ein Foto anzeigen")
    a.add_argument("-h", "--hilfe", "--help", action="help", help="Hilfe anzeigen")
    a.add_argument("datei")

    args = p.parse_args(argv)
    lern = Lernmodell()

    if args.befehl == "selbsttest":
        return _selbsttest()

    if args.befehl == "objektive":
        from .core import objektiv
        if not objektiv.lensfun_verfuegbar():
            print("Lensfun (lensfunpy) ist nicht installiert.")
            return 1
        if args.foto:
            d = objektiv.lies_objektivdaten(args.foto)
            print("EXIF:", d)
            print("Profil:", objektiv.finde_profil(d)[2])
            return 0
        woerter = [w.lower() for w in args.suche]
        treffer = [n for n in objektiv.alle_objektive()
                   if all(w in n.lower() for w in woerter)]
        print("\n".join(treffer) or "Keine Treffer.")
        print(f"({len(treffer)} Objektive)")
        return 0

    if args.befehl == "lernen":
        if args.statistik:
            for k, v in lern.statistik().items():
                print(f"{k:15s} {v}")
            print(f"{'datei':15s} {lern.pfad}")
        elif args.zuruecksetzen:
            if input("Lernprofil wirklich löschen? (ja/nein) ").strip().lower() == "ja":
                lern.zuruecksetzen()
                print("Zurückgesetzt.")
        elif args.export:
            lern.exportieren(args.export)
            print("Exportiert nach", args.export)
        else:
            lern.importieren(args.imp)
            print("Importiert. Beispiele jetzt:", lern.anzahl)
        return 0

    if args.befehl == "analyse":
        img, info = lade_bild(args.datei, max_kante=1400)
        m = analyse.merkmale(img)
        print(f"Szene: {analyse.szene(m)}   Gesichter: {len(m['_gesichter_liste'])}")
        for k in analyse.MERKMAL_NAMEN:
            print(f"  {k:14s} {m[k]:.4f}")
        print("Vorschläge:")
        for v in verarbeitung.vorschlaege(m, lern):
            werte = {k: round(x, 2) for k, x in v.einstellungen.to_dict().items() if x}
            print(f"  {v.stil:24s} {werte}")
        return 0

    # stapel
    dateien = verarbeitung.dateien_im_ordner(args.eingabe, args.rekursiv)
    if not dateien:
        print("Keine Fotos gefunden.")
        return 1
    auftrag = verarbeitung.Stapelauftrag(
        dateien=dateien, ausgabeordner=args.ausgabe, modus=args.modus,
        stil=args.stil, parallel=args.parallel,
        export=verarbeitung.Exportoptionen(
            format=args.format, qualitaet=args.qualitaet, max_kante=args.max_kante,
            endung=args.endung, originalkopie=not args.keine_kopie),
        raw=RawOptionen(weissabgleich=args.raw_wb, lichter=args.raw_lichter,
                        rauschen_raw=args.raw_rauschen,
                        objektivkorrektur=args.objektiv,
                        verzeichnung=args.verzeichnung,
                        objektiv_profil=args.objektiv_profil,
                        objektiv_vignette=not args.keine_vignette,
                        objektiv_ca=not args.keine_farbsaeume))
    if args.seitenverhaeltnis:
        from .core import geometrie
        try:
            auftrag.format_erzwingen = geometrie.format_name(args.seitenverhaeltnis)
        except ValueError as e:
            print(e, "– möglich:", ", ".join(n.split(" ")[0] for n in geometrie.FORMATE
                                             if n not in ("Original", "Frei")))
            return 2
        auftrag.ausrichtung_erzwingen = args.ausrichtung
    if args.modus == "einstellungen":
        if not args.rezept:
            print("--modus einstellungen braucht --rezept DATEI")
            return 2
        auftrag.einstellungen, raw, _ = verarbeitung.rezept_laden(args.rezept)
        auftrag.raw = raw
    print(f"{len(dateien)} Fotos → {args.ausgabe}  ({verarbeitung.MODI[args.modus]})")

    def fort(i, n, pfad, fehler):
        print(f"[{i}/{n}] {os.path.basename(pfad)}"
              + (f"  FEHLER: {fehler}" if fehler else "  OK"), flush=True)
    erg, fehler = verarbeitung.stapel(auftrag, lern, fort)
    print(f"Fertig: {len(erg)} Dateien, {len(fehler)} Fehler.")
    return 1 if fehler else 0


def _selbsttest() -> int:
    """Prüft alle Bestandteile; wird auch vom Build-Workflow aufgerufen."""
    import numpy as np
    from .core import analyse, objektiv, werkzeuge, verarbeitung
    ergebnisse = []

    def pruefe(name, fn, pflicht=True):
        try:
            info = fn()
            ergebnisse.append((True, name, info or "ok"))
        except Exception as e:
            ergebnisse.append((not pflicht, name,
                               f"{'FEHLT' if pflicht else 'optional, fehlt'}: {e}"))

    def hilfe():
        from .gui.hilfe import THEMEN, HILFE_ORDNER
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
        from .core.anpassungen import Einstellungen, anwenden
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
        from .core import projekt as pj
        return f"{len(pj.alle_projekte())} gespeichert in {pj.projektordner()}"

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
    pruefe("Qt-Übersetzung", uebersetzung, pflicht=False)
    pruefe("ExifTool", exiftool, pflicht=False)
    for ok, name, info in ergebnisse:
        print(f"{'OK    ' if ok else 'FEHLER'} {name:20s} {info}")
    alles_ok = all(ok for ok, _, _ in ergebnisse)
    print("Selbsttest bestanden." if alles_ok else "Selbsttest FEHLGESCHLAGEN.")
    return 0 if alles_ok else 1


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("stapel", "lernen", "analyse", "objektive", "selbsttest", "-h", "--hilfe", "--help"):
        return _cli(argv)
    from .gui.hauptfenster import main as gui_main
    return gui_main([sys.argv[0]] + argv)


if __name__ == "__main__":
    sys.exit(main())
