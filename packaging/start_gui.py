"""Startdatei von FotoFeinschliff.exe (Oberfläche; --selbsttest DATEI für den Build)."""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from fotofeinschliff.__main__ import main
    sys.exit(main())
