"""Startdatei der Programmversion mit Oberfläche (FotoFeinschliff.exe)."""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from fotofeinschliff.gui.hauptfenster import main
    sys.exit(main(sys.argv))
