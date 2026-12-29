"""Vorschläge, Varianten, nicht-destruktiver Export und Stapelverarbeitung."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import cv2
import numpy as np

from . import analyse, geometrie
from .anpassungen import Einstellungen, anwenden, NUMERISCHE, begrenzen
from .automatik import auto_einstellungen, stil_anwenden, STILE
from .werkzeuge import exiftool_pfad, starte_still
from .loader import lade_bild, ist_bild, ist_raw, RawOptionen

PROGRAMM = "FotoFeinschliff"
VERSION = "1.5"
AUTOR = "Michael Fischer"
REZEPT_ENDUNG = ".fotofein.json"
_DATEI_SPERRE = threading.Lock()   # verhindert Namenskollisionen im Stapel
AUSGABE_NAMEN = {"FotoFeinschliff", "FotoFeinschliff_Ausgabe", "Originalkopien", "Varianten"}


# --------------------------------------------------------------- Vorschläge
@dataclass
class Vorschlag:
    stil: str
    einstellungen: Einstellungen
    wahrscheinlichkeit: float = 0.0
    empfohlen: bool = False       # Lieblingsstil laut Lernprofil (steht vorn)


def vorschlaege(m: dict, lernmodell=None) -> list[Vorschlag]:
    """Erzeugt die Auswahl an Ergebnis-Varianten für ein Foto.

    Alle Varianten enthalten bereits die gelernten Feinkorrekturen. Ist genug
    gelernt, stehen sie nach Wahrscheinlichkeit sortiert; die erste ist dann als
    empfohlen markiert (Ihr Lieblingsstil für diese Szene).
    """
    basis = auto_einstellungen(m)
    sz = analyse.szene(m)
    rang = dict(lernmodell.stil_rangliste(sz)) if lernmodell else {}
    liste = []
    for stil in STILE:
        e = stil_anwenden(basis, stil)
        if lernmodell:
            e = lernmodell.anwenden(e, m)
        liste.append(Vorschlag(stil, e, rang.get(stil, 0.0)))
    if lernmodell and lernmodell.anzahl >= lernmodell.MIN_BEISPIELE:
        liste.sort(key=lambda v: -v.wahrscheinlichkeit)
        liste[0].empfohlen = True
    return liste


def stilname(v: str) -> str:
    """'Für Sie (Lebendig)' -> 'Lebendig' (Bezeichnung älterer Versionen)."""
    if v.startswith("Für Sie (") and v.endswith(")"):
        return v[9:-1]
    return v


# --------------------------------------------------------------- Ausgabe
@dataclass
class Exportoptionen:
    format: str = "jpg"            # jpg | tif | png
    qualitaet: int = 92            # nur JPEG
    max_kante: int = 0             # 0 = Originalgröße
    endung: str = "_bearbeitet"
    originalkopie: bool = True     # Original zuerst in Arbeitsordner kopieren
    metadaten: bool = True
    rezept: bool = True            # Einstellungen als JSON daneben


def _sicherer_zielpfad(quelle: str, ausgabeordner: str, endung: str,
                       fmt: str) -> str:
    quelle_abs = os.path.abspath(quelle)
    os.makedirs(ausgabeordner, exist_ok=True)
    name = os.path.splitext(os.path.basename(quelle))[0] + endung
    ext = {"jpg": ".jpg", "tif": ".tif", "png": ".png"}[fmt]
    ziel = os.path.join(ausgabeordner, name + ext)
    i = 2
    with _DATEI_SPERRE:
        while os.path.exists(ziel) or os.path.abspath(ziel) == quelle_abs:
            ziel = os.path.join(ausgabeordner, f"{name}_{i}{ext}")
            i += 1
        open(ziel, "xb").close()   # Namen sofort reservieren (nie überschreiben)
    return ziel


def pruefe_ausgabeordner(eingabe: str, ausgabe: str):
    """Verhindert, dass Ergebnisse unbemerkt zwischen den Originalen landen."""
    if os.path.abspath(eingabe) == os.path.abspath(ausgabe):
        raise ValueError("Der Ausgabeordner darf nicht der Ordner der Originale "
                         "sein. Bitte einen eigenen Ordner wählen.")


def originalkopie_anlegen(quelle: str, ausgabeordner: str) -> str:
    with _DATEI_SPERRE:
        return _originalkopie(quelle, ausgabeordner)


def _originalkopie(quelle: str, ausgabeordner: str) -> str:
    ordner = os.path.join(ausgabeordner, "Originalkopien")
    os.makedirs(ordner, exist_ok=True)
    name, ext = os.path.splitext(os.path.basename(quelle))
    groesse, zeit = os.path.getsize(quelle), int(os.path.getmtime(quelle))
    ziel, i = os.path.join(ordner, name + ext), 2
    while os.path.exists(ziel):
        if (os.path.getsize(ziel) == groesse
                and int(os.path.getmtime(ziel)) == zeit):
            return ziel                      # diese Kopie gibt es schon
        ziel = os.path.join(ordner, f"{name}_{i}{ext}")  # gleicher Name, anderes Foto
        i += 1
    shutil.copy2(quelle, ziel)  # liest das Original nur, schreibt eine Kopie
    return ziel


def _dateihash(pfad: str) -> str:
    h = hashlib.sha256()
    with open(pfad, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _schreibe(img: np.ndarray, ziel: str, opt: Exportoptionen, exif: bytes | None):
    if opt.max_kante and max(img.shape[:2]) > opt.max_kante:
        s = opt.max_kante / max(img.shape[:2])
        img = cv2.resize(img, (int(img.shape[1] * s), int(img.shape[0] * s)),
                         interpolation=cv2.INTER_AREA)
    if opt.format == "jpg":
        from PIL import Image
        arr = (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)
        kw = {"quality": int(opt.qualitaet), "subsampling": 0 if opt.qualitaet >= 90 else 2}
        if exif and opt.metadaten:
            kw["exif"] = exif
        Image.fromarray(arr).save(ziel, "JPEG", **kw)
    else:
        arr = (np.clip(img, 0, 1) * 65535 + 0.5).astype(np.uint16)
        ok, buf = cv2.imencode("." + opt.format,
                               cv2.cvtColor(arr, cv2.COLOR_RGB2BGR))
        if not ok:
            raise IOError(f"Konnte {ziel} nicht schreiben")
        buf.tofile(ziel)


def _metadaten_mit_exiftool(quelle: str, ziel: str):
    exe = exiftool_pfad()
    if not exe:
        return False
    try:
        starte_still([exe, "-q", "-q", "-overwrite_original", "-TagsFromFile",
                        quelle, "-all:all", "-Orientation=1", "-n", ziel],
                       check=False, timeout=60,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def exportiere(quelle: str, ausgabeordner: str, e: Einstellungen,
               opt: Exportoptionen | None = None,
               raw_opt: RawOptionen | None = None, stil: str = "",
               bild=None, info=None) -> str:
    """Bearbeitet EIN Foto und speichert das Ergebnis als neue Datei."""
    opt = opt or Exportoptionen()
    pruefe_ausgabeordner(os.path.dirname(os.path.abspath(quelle)), ausgabeordner)
    arbeitsdatei = originalkopie_anlegen(quelle, ausgabeordner) \
        if opt.originalkopie else quelle
    if bild is None:
        bild, info = lade_bild(arbeitsdatei, raw_opt)
    ergebnis = anwenden(bild, e)
    ziel = _sicherer_zielpfad(quelle, ausgabeordner, opt.endung, opt.format)
    _schreibe(ergebnis, ziel, opt, info.exif if info else None)
    if opt.metadaten and (ist_raw(quelle) or opt.format != "jpg"):
        _metadaten_mit_exiftool(arbeitsdatei, ziel)
    if opt.rezept:
        rezept = {
            "programm": f"{PROGRAMM} {VERSION}",
            "erstellt": _dt.datetime.now().isoformat(timespec="seconds"),
            "original": os.path.abspath(quelle),
            "arbeitskopie": os.path.abspath(arbeitsdatei),
            "original_sha256": _dateihash(arbeitsdatei),
            "stil": stil,
            "einstellungen": e.to_dict(),
            "raw_optionen": (raw_opt or RawOptionen()).to_dict()
            if ist_raw(quelle) else None,
            "export": opt.__dict__,
        }
        with open(os.path.splitext(ziel)[0] + REZEPT_ENDUNG, "w",
                  encoding="utf-8") as f:
            json.dump(rezept, f, indent=2, ensure_ascii=False)
    return ziel


def rezept_laden(pfad: str):
    with open(pfad, encoding="utf-8") as f:
        d = json.load(f)
    return (Einstellungen.from_dict(d.get("einstellungen")),
            RawOptionen.from_dict(d.get("raw_optionen")), d)


# --------------------------------------------------------------- Stapel
MODI = {
    "projekt": "Projektstand je Foto (bearbeitete wie eingestellt, übrige automatisch)",
    "gelernt": "Automatik + Gelerntes (bevorzugter Stil je Szene)",
    "stil": "Fester Stil für alle Fotos",
    "einstellungen": "Gleiche Einstellungen für alle Fotos",
    "relativ": "Einstellungen als Abweichung zur Automatik",
    "varianten": "Alle Varianten exportieren (zum späteren Auswählen)",
}


@dataclass
class Stapelauftrag:
    dateien: list
    ausgabeordner: str
    modus: str = "gelernt"
    stil: str = "Natürlich"
    einstellungen: Einstellungen | None = None
    referenz: Einstellungen | None = None   # Automatik des Referenzfotos (relativ)
    export: Exportoptionen = field(default_factory=Exportoptionen)
    raw: RawOptionen = field(default_factory=RawOptionen)
    parallel: int = 2
    # Modus "projekt": pfad -> (Einstellungen, RawOptionen, Stil) bearbeiteter Fotos
    einzel: dict = field(default_factory=dict)
    # Seitenverhältnis für alle Fotos erzwingen ("" = jedes Foto wie eingestellt)
    format_erzwingen: str = ""
    ausrichtung_erzwingen: str = "auto"

    def formatiert(self, e: Einstellungen) -> Einstellungen:
        if not self.format_erzwingen:
            return e
        e = e.kopie()
        e.zuschnitt_format = self.format_erzwingen
        e.zuschnitt_ausrichtung = self.ausrichtung_erzwingen
        return e     # geometrie.rahmen() passt einen unpassenden Rahmen mittig an

    def raw_fuer(self, pfad: str) -> RawOptionen:
        if self.modus == "projekt" and pfad in self.einzel:
            return self.einzel[pfad][1]
        return self.raw


def dateien_im_ordner(ordner: str, unterordner=False) -> list[str]:
    erg = []
    if unterordner:
        for wurzel, ordner_namen, namen in os.walk(ordner):
            # eigene Ausgabeordner nie erneut verarbeiten
            ordner_namen[:] = [d for d in ordner_namen if d not in AUSGABE_NAMEN]
            erg += [os.path.join(wurzel, n) for n in namen if ist_bild(n)]
    else:
        erg = [os.path.join(ordner, n) for n in os.listdir(ordner)
               if ist_bild(n) and os.path.isfile(os.path.join(ordner, n))]
    return sorted(erg)


def _ein_foto(pfad: str, a: Stapelauftrag, lernmodell):
    lesen = originalkopie_anlegen(pfad, a.ausgabeordner) \
        if a.export.originalkopie else pfad
    raw = a.raw_fuer(pfad)
    bild, info = lade_bild(lesen, raw)
    if a.modus == "projekt" and pfad in a.einzel:
        e, raw, stil = a.einzel[pfad]
        return [exportiere(pfad, a.ausgabeordner, a.formatiert(e), a.export, raw, stil or "Projekt",
                           bild, info)]
    if a.modus == "einstellungen" and a.einstellungen:
        return [exportiere(pfad, a.ausgabeordner, a.formatiert(a.einstellungen), a.export, a.raw,
                           "Eigene", bild, info)]
    m = analyse.merkmale(bild)
    if a.modus == "relativ" and a.einstellungen and a.referenz:
        e = auto_einstellungen(m)
        for k in NUMERISCHE:
            setattr(e, k, getattr(e, k) + getattr(a.einstellungen, k)
                    - getattr(a.referenz, k))
        e.schwarzweiss = a.einstellungen.schwarzweiss
        geometrie.uebertragen(a.einstellungen, e)
        return [exportiere(pfad, a.ausgabeordner, a.formatiert(begrenzen(e)), a.export, a.raw,
                           "Relativ", bild, info)]
    vs = vorschlaege(m, lernmodell)
    if a.modus == "varianten":
        ziele = []
        for v in vs:
            unter = os.path.join(a.ausgabeordner, "Varianten",
                                 stilname(v.stil).replace("&", "und").replace(" ", "_"))
            ziele.append(exportiere(pfad, unter, a.formatiert(v.einstellungen),
                                    _ohne_kopie(a.export), a.raw, v.stil, bild, info))
        return ziele
    if a.modus == "stil":
        wahl = next(v for v in vs if v.stil == a.stil)
    else:  # gelernt
        wahl = vs[0]
    return [exportiere(pfad, a.ausgabeordner, a.formatiert(wahl.einstellungen), a.export, a.raw,
                       wahl.stil, bild, info)]


def _ohne_kopie(opt: Exportoptionen) -> Exportoptionen:
    o = Exportoptionen(**opt.__dict__)
    o.originalkopie = False
    return o


def stapel(a: Stapelauftrag, lernmodell=None, fortschritt=None,
           abbrechen=lambda: False):
    """Verarbeitet viele Fotos. fortschritt(i, n, datei, fehler|None)."""
    for ordner in {os.path.dirname(os.path.abspath(p)) for p in a.dateien}:
        pruefe_ausgabeordner(ordner, a.ausgabeordner)   # nie in einen Originalordner
    if a.modus == "varianten" and a.export.originalkopie:
        for p in a.dateien:
            originalkopie_anlegen(p, a.ausgabeordner)
    n = len(a.dateien)
    ergebnisse, fehler = [], []
    fertig = 0

    def job(p):
        if abbrechen():
            return p, None, "abgebrochen"
        try:
            return p, _ein_foto(p, a, lernmodell), None
        except Exception as ex:  # pragma: no cover
            return p, None, str(ex)

    with ThreadPoolExecutor(max_workers=max(1, a.parallel)) as pool:
        for p, erg, err in pool.map(job, a.dateien):
            fertig += 1
            if err:
                fehler.append((p, err))
            else:
                ergebnisse += erg
            if fortschritt:
                fortschritt(fertig, n, p, err)
    protokoll = os.path.join(a.ausgabeordner, "Protokoll.txt")
    with open(protokoll, "a", encoding="utf-8") as f:
        f.write(f"\n=== {PROGRAMM} {VERSION} – "
                f"{_dt.datetime.now():%d.%m.%Y %H:%M} – Modus: {MODI.get(a.modus)}\n")
        for z in ergebnisse:
            f.write(f"OK     {z}\n")
        for p, err in fehler:
            f.write(f"FEHLER {p}: {err}\n")
    return ergebnisse, fehler
