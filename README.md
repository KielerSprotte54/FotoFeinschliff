# FotoFeinschliff

Selbstlernende Fotoverbesserung für JPG und RAW: Projekte mit Fotos aus beliebigen
Ordnern (mehrere parallel, Stand wird beim Schließen gespeichert), Varianten zur Auswahl je Foto,
Stapelverarbeitung, Objektivkorrektur (Lensfun), eingebaute Hilfe (F1) und
streng nicht-destruktive Arbeitsweise – Originale werden nie verändert.

## Installieren (ohne Python)

Fertige Programme liegen unter **[Releases](../../releases)**:

| System | Datei | Hinweis |
| --- | --- | --- |
| Windows 10/11 | `FotoFeinschliff-<Version>-Setup.exe` | Installer, keine Administratorrechte nötig |
| Windows, ohne Installation | `FotoFeinschliff-<Version>-Windows-portabel.zip` | entpacken, `FotoFeinschliff.exe` starten (auch vom USB-Stick) |
| macOS 15+ mit Apple-Chip (M1 und neuer) | `FotoFeinschliff-<Version>-macOS-Apple-Chip.zip` | entpacken, App nach „Programme“ ziehen |
| macOS 15+ mit Intel-Prozessor | `FotoFeinschliff-<Version>-macOS-Intel.zip` | entpacken, App nach „Programme“ ziehen |

Das Programm ist nicht kostenpflichtig signiert. Beim ersten Start zeigt Windows deshalb
eventuell „Der Computer wurde durch Windows geschützt“ → **Weitere Informationen →
Trotzdem ausführen**. Unter macOS: nach dem ersten Startversuch **Systemeinstellungen → Datenschutz & Sicherheit → Trotzdem öffnen**.

Alles wird in der Oberfläche bedient; eine Kommandozeile ist nicht nötig. Den
Selbsttest gibt es unter **Hilfe → Selbsttest**.

## Neue Version veröffentlichen

1. Änderungen committen und pushen. Jeder Push baut automatisch Windows- und
   macOS-Pakete – herunterladbar unter **Actions → letzter Lauf → Artifacts**.
2. Für ein offizielles Release die Version in `fotofeinschliff/__init__.py` erhöhen
   (z. B. `__version__ = "1.2"`), committen und einen passenden Tag pushen:

       git tag v1.2.0
       git push origin v1.2.0

   GitHub baut dann Installer, portable ZIP und macOS-App und legt sie unter
   **Releases** ab.

## Entwickeln mit Python

    python -m venv .venv
    .venv\Scripts\pip install -r requirements.txt pytest pyinstaller   (Windows)
    .venv\Scripts\python -m fotofeinschliff                            Oberfläche
    .venv\Scripts\python -m pytest tests                               Tests
    .venv\Scripts\pyinstaller --noconfirm packaging\fotofeinschliff.spec   exe lokal bauen

Alternativ richten die Startdateien im Ordner `entwicklung/` alles automatisch ein.

## Aufbau

    fotofeinschliff/core/      Bildverarbeitung, Analyse, KI, Lernen, Objektivkorrektur, Export
    fotofeinschliff/gui/       Oberfläche (PySide6), Stapel- und Hilfedialoge
    fotofeinschliff/hilfe/     Hilfeseiten (HTML)
    fotofeinschliff/modelle/   Gesichtserkennung (YuNet, MIT)
    packaging/                 PyInstaller-Bauplan, Inno-Setup-Installer, Symbol
    .github/workflows/         automatischer Build (Windows, macOS) und Releases
    tests/                     automatische Tests
    entwicklung/               Startdateien für den Betrieb mit Python

Autor: Michael Fischer · Lizenzen der verwendeten freien Bausteine: siehe `LIZENZEN.txt`.
