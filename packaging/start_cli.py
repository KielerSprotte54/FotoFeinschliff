"""Startdatei der Kommandozeilen-Version (fotofeinschliff-cli.exe).

    fotofeinschliff-cli stapel EINGABE AUSGABE [Optionen]
    fotofeinschliff-cli --hilfe
"""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from fotofeinschliff.__main__ import main
    sys.exit(main())
