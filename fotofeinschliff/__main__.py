"""Startpunkt von FotoFeinschliff.

    FotoFeinschliff                       Oberfläche
    FotoFeinschliff ORDNER                Ordner als neues Projekt öffnen
    FotoFeinschliff PROJEKT.ffprojekt     Projekt öffnen
    FotoFeinschliff --selbsttest DATEI    Selbsttest, Ergebnis in DATEI (für den Build)
"""
from __future__ import annotations

import sys


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "--selbsttest":
        from .core.selbsttest import ausfuehren
        ok, zeilen = ausfuehren()
        text = "\n".join(zeilen) + "\n"
        if len(argv) > 1:
            with open(argv[1], "w", encoding="utf-8") as f:
                f.write(text)
        elif sys.stdout:
            sys.stdout.write(text)
        return 0 if ok else 1
    from .gui.hauptfenster import main as gui_main
    return gui_main([sys.argv[0]] + argv)


if __name__ == "__main__":
    sys.exit(main())
