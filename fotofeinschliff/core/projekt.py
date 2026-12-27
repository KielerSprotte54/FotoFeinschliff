"""Projekte: eine Sammlung von Fotos aus beliebigen Ordnern samt Bearbeitungsstand.

Ein Projekt speichert für jedes Foto nur den PFAD zum Original und die
Einstellungen – niemals die Fotos selbst. Fotos aus dem Projekt zu entfernen
löscht deshalb nie eine Datei.

Speicherorte (im Datenordner, siehe lernen.datenordner()):
    Projekte/<id>.ffprojekt                 gespeicherter Stand
    Projekte/<id>.ffprojekt.sicherung       automatische Zwischensicherung

Die Zwischensicherung schützt vor Abstürzen, ohne den gespeicherten Stand zu
überschreiben. So bleibt "Schließen ohne Speichern" wirksam.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import uuid
from dataclasses import dataclass, field, asdict

from .anpassungen import Einstellungen
from .loader import RawOptionen, ist_bild
from .lernen import datenordner

ENDUNG = ".ffprojekt"
SICHERUNG = ".sicherung"
VERSION = 1


def projektordner() -> str:
    pfad = os.path.join(datenordner(), "Projekte")
    os.makedirs(pfad, exist_ok=True)
    return pfad


def _jetzt() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def _schluessel(pfad: str) -> str:
    """Vergleichsschlüssel für Pfade (Groß/Klein unter Windows egal)."""
    return os.path.normcase(os.path.abspath(pfad))


def sicherer_name(name: str) -> str:
    """Projektname als Ordnername: nur Buchstaben, Ziffern, Leerzeichen, . _ -"""
    n = re.sub(r"[^\w .\-]", "", name, flags=re.UNICODE).strip(" .")
    return n or "Projekt"


def standard_ausgabe(name: str) -> str:
    """Bilder/FotoFeinschliff/<Projektname> (bzw. Dokumente, falls kein Bilder-Ordner)."""
    home = os.path.expanduser("~")
    for kandidat in ("Pictures", "Bilder", "Documents", "Dokumente"):
        if os.path.isdir(os.path.join(home, kandidat)):
            return os.path.join(home, kandidat, "FotoFeinschliff", sicherer_name(name))
    return os.path.join(home, "FotoFeinschliff", sicherer_name(name))


@dataclass
class FotoEintrag:
    pfad: str
    einstellungen: dict | None = None      # None = noch nicht bearbeitet
    vorschlag_basis: dict | None = None
    stil: str = ""
    raw_opt: dict = field(default_factory=dict)
    uebernommen: bool = False
    bearbeitet: bool = False
    hinzugefuegt: str = field(default_factory=_jetzt)

    @property
    def vorhanden(self) -> bool:
        return os.path.isfile(self.pfad)

    def einstellungen_obj(self) -> Einstellungen | None:
        return Einstellungen.from_dict(self.einstellungen) if self.einstellungen else None

    def raw_obj(self) -> RawOptionen:
        return RawOptionen.from_dict(self.raw_opt)

    @classmethod
    def from_dict(cls, d):
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class Projekt:
    name: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    ausgabeordner: str = ""
    fotos: list = field(default_factory=list)       # list[FotoEintrag]
    aktuelles: str = ""                              # zuletzt geöffnetes Foto
    erstellt: str = field(default_factory=_jetzt)
    geaendert: str = field(default_factory=_jetzt)
    datei: str = ""                                  # nicht gespeichert

    def __post_init__(self):
        if not self.ausgabeordner:
            self.ausgabeordner = standard_ausgabe(self.name)
        if not self.datei:
            self.datei = os.path.join(projektordner(), self.id + ENDUNG)

    # ------------------------------------------------------------ Fotos
    def pfade(self) -> list[str]:
        return [f.pfad for f in self.fotos]

    def eintrag(self, pfad: str) -> FotoEintrag | None:
        s = _schluessel(pfad)
        return next((f for f in self.fotos if _schluessel(f.pfad) == s), None)

    def hinzufuegen(self, pfade) -> list[str]:
        """Fügt Fotos hinzu (doppelte und Nicht-Bilder werden übersprungen).
        Gibt die tatsächlich neu aufgenommenen Pfade zurück."""
        vorhanden = {_schluessel(f.pfad) for f in self.fotos}
        neu = []
        for p in pfade:
            p = os.path.abspath(p)
            s = _schluessel(p)
            if s in vorhanden or not ist_bild(p) or not os.path.isfile(p):
                continue
            vorhanden.add(s)
            self.fotos.append(FotoEintrag(pfad=p))
            neu.append(p)
        return neu

    def entfernen(self, pfade) -> int:
        """Entfernt Fotos nur aus dem Projekt – die Dateien bleiben unberührt."""
        weg = {_schluessel(p) for p in pfade}
        vorher = len(self.fotos)
        self.fotos = [f for f in self.fotos if _schluessel(f.pfad) not in weg]
        if self.aktuelles and _schluessel(self.aktuelles) in weg:
            self.aktuelles = ""
        return vorher - len(self.fotos)

    def quellordner(self) -> set[str]:
        return {os.path.dirname(os.path.abspath(f.pfad)) for f in self.fotos}

    def fehlende(self) -> list[str]:
        return [f.pfad for f in self.fotos if not f.vorhanden]

    # ------------------------------------------------------------ Speichern
    def to_dict(self) -> dict:
        return {"format": "FotoFeinschliff-Projekt", "version": VERSION,
                "id": self.id, "name": self.name, "ausgabeordner": self.ausgabeordner,
                "aktuelles": self.aktuelles, "erstellt": self.erstellt,
                "geaendert": self.geaendert,
                "fotos": [asdict(f) for f in self.fotos]}

    def _schreiben(self, ziel: str):
        tmp = ziel + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=1)
        os.replace(tmp, ziel)   # atomar: nie eine halb geschriebene Datei

    def speichern(self):
        """Speichert den Stand und entfernt die Zwischensicherung."""
        self.geaendert = _jetzt()
        os.makedirs(os.path.dirname(self.datei), exist_ok=True)
        self._schreiben(self.datei)
        self.sicherung_verwerfen()

    def sicherung_schreiben(self):
        """Zwischensicherung gegen Abstürze; ändert den gespeicherten Stand nicht."""
        os.makedirs(os.path.dirname(self.datei), exist_ok=True)
        self._schreiben(self.datei + SICHERUNG)

    def sicherung_verwerfen(self):
        try:
            os.remove(self.datei + SICHERUNG)
        except FileNotFoundError:
            pass

    def hat_sicherung(self) -> bool:
        s = self.datei + SICHERUNG
        return os.path.exists(s) and (not os.path.exists(self.datei) or
                                      os.path.getmtime(s) > os.path.getmtime(self.datei))

    @classmethod
    def from_dict(cls, d: dict, datei: str) -> "Projekt":
        p = cls(name=d.get("name") or "Projekt", id=d.get("id") or uuid.uuid4().hex[:12],
                ausgabeordner=d.get("ausgabeordner", ""), aktuelles=d.get("aktuelles", ""),
                erstellt=d.get("erstellt") or _jetzt(),
                geaendert=d.get("geaendert") or _jetzt(), datei=datei)
        p.fotos = [FotoEintrag.from_dict(f) for f in d.get("fotos", [])]
        return p

    @classmethod
    def laden(cls, datei: str, sicherung: bool = False) -> "Projekt":
        quelle = datei + SICHERUNG if sicherung else datei
        with open(quelle, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("format") != "FotoFeinschliff-Projekt":
            raise ValueError(f"Keine FotoFeinschliff-Projektdatei: {quelle}")
        return cls.from_dict(d, datei)

    @classmethod
    def aus_ordner(cls, ordner: str, name: str | None = None,
                   unterordner: bool = False) -> "Projekt":
        from .verarbeitung import dateien_im_ordner
        p = cls(name=name or os.path.basename(os.path.normpath(ordner)) or "Projekt")
        p.hinzufuegen(dateien_im_ordner(ordner, unterordner))
        return p


# ---------------------------------------------------------------- Verwaltung
def alle_projekte() -> list[dict]:
    """Übersicht der gespeicherten Projekte, zuletzt geänderte zuerst."""
    erg = []
    for n in os.listdir(projektordner()):
        if not n.endswith(ENDUNG):
            continue
        datei = os.path.join(projektordner(), n)
        try:
            with open(datei, encoding="utf-8") as f:
                d = json.load(f)
            erg.append({"datei": datei, "name": d.get("name", n),
                        "fotos": len(d.get("fotos", [])),
                        "bearbeitet": sum(1 for x in d.get("fotos", [])
                                          if x.get("bearbeitet") or x.get("uebernommen")),
                        "geaendert": d.get("geaendert", ""),
                        "ausgabe": d.get("ausgabeordner", "")})
        except Exception:
            continue
    return sorted(erg, key=lambda e: e["geaendert"], reverse=True)


def projekt_loeschen(datei: str):
    """Löscht nur die Projektdatei (und ihre Sicherung) – niemals Fotos."""
    for p in (datei, datei + SICHERUNG):
        try:
            os.remove(p)
        except FileNotFoundError:
            pass


def eindeutiger_name(wunsch: str) -> str:
    namen = {e["name"] for e in alle_projekte()}
    if wunsch not in namen:
        return wunsch
    i = 2
    while f"{wunsch} ({i})" in namen:
        i += 1
    return f"{wunsch} ({i})"
