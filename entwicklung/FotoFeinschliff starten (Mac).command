#!/bin/bash
# FotoFeinschliff – Start unter macOS. Beim ersten Start wird alles eingerichtet.
cd "$(dirname "$0")/.."
if [ ! -x .venv/bin/python ]; then
  echo "Erster Start: Richte FotoFeinschliff ein. Das dauert einige Minuten ..."
  python3 -m venv .venv || { echo "Bitte Python 3.10+ von https://www.python.org installieren."; read; exit 1; }
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt || { echo "Einrichtung fehlgeschlagen."; read; exit 1; }
fi
exec .venv/bin/python -m fotofeinschliff "$@"
