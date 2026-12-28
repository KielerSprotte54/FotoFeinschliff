"""Zuschnitt, Seitenverhältnis (Ausgabeformat) und Gerade-Richten.

Gespeichert wird alles relativ (0…1), damit derselbe Zuschnitt für die
Vorschau und den Export in voller Auflösung gilt:

  e.drehung               Gerade richten in Grad (−45 … +45), Bild wird so
                          vergrößert, dass keine leeren Ecken entstehen
  e.zuschnitt_format      Name aus FORMATE (z. B. "16:9"), "Original" oder "Frei"
  e.zuschnitt_ausrichtung "auto" (wie das Foto), "quer" oder "hoch"
  e.zuschnitt             [x, y, b, h] relativ zum (gedrehten) Bild oder None

Passt ein gespeicherter Rahmen nicht zum gewählten Seitenverhältnis (z. B.
nach dem Übertragen von einem Quer- auf ein Hochformatfoto), wird automatisch
der größtmögliche mittige Rahmen verwendet.
"""
from __future__ import annotations

import math

import cv2
import numpy as np

# Anzeigename -> Breite/Höhe im Querformat (None = Bildformat bzw. frei)
FORMATE = {
    "Original": None,
    "Frei": None,
    "1:1 (Quadrat)": 1.0,
    "5:4": 5 / 4,
    "4:3": 4 / 3,
    "3:2 (Kleinbild)": 3 / 2,
    "16:10": 16 / 10,
    "16:9 (Bildschirm/TV)": 16 / 9,
    "2:1": 2.0,
    "21:9 (Kino)": 21 / 9,
    "3:1 (Panorama)": 3.0,
    "DIN A (√2:1)": math.sqrt(2),
}
AUSRICHTUNGEN = {"auto": "wie das Foto", "quer": "Querformat", "hoch": "Hochformat"}


def format_name(kurz: str) -> str:
    """Erlaubt Kurzformen wie '16:9' (z. B. auf der Kommandozeile)."""
    if kurz in FORMATE:
        return kurz
    for name in FORMATE:
        if name.split(" ")[0].lower() == kurz.lower():
            return name
    raise ValueError(f"Unbekanntes Format: {kurz}")


def hat_geometrie(e) -> bool:
    return bool(abs(getattr(e, "drehung", 0.0)) > 0.01 or getattr(e, "zuschnitt", None)
                or getattr(e, "zuschnitt_format", "Original") not in ("Original", "Frei"))


def verhaeltnis(e, breite: int, hoehe: int) -> float | None:
    """Gewünschtes Verhältnis Breite/Höhe des Rahmens in Pixeln (None = frei)."""
    fmt = getattr(e, "zuschnitt_format", "Original")
    if fmt == "Frei":
        return None
    r = FORMATE.get(fmt)
    if r is None:                       # Original
        r = breite / hoehe
        return r if e.zuschnitt_ausrichtung == "auto" else (
            max(r, 1 / r) if e.zuschnitt_ausrichtung == "quer" else min(r, 1 / r))
    hoch = (e.zuschnitt_ausrichtung == "hoch" or
            (e.zuschnitt_ausrichtung == "auto" and hoehe > breite))
    return 1 / r if hoch and r != 1 else r


def mittiger_rahmen(r: float | None, breite: int, hoehe: int, mitte=(0.5, 0.5)):
    """Größter Rahmen mit Verhältnis r (relativ 0…1), um 'mitte' zentriert."""
    if r is None:
        return [0.0, 0.0, 1.0, 1.0]
    bild = breite / hoehe
    if r >= bild:
        b, h = 1.0, bild / r
    else:
        b, h = r / bild, 1.0
    x = min(max(mitte[0] - b / 2, 0.0), 1.0 - b)
    y = min(max(mitte[1] - h / 2, 0.0), 1.0 - h)
    return [x, y, b, h]


def rahmen(e, breite: int, hoehe: int):
    """Gültiger Zuschnittrahmen [x, y, b, h] für ein (gedrehtes) Bild dieser Größe."""
    r = verhaeltnis(e, breite, hoehe)
    z = getattr(e, "zuschnitt", None)
    if z and len(z) == 4:
        x, y, b, h = (float(v) for v in z)
        b, h = max(0.01, min(b, 1.0)), max(0.01, min(h, 1.0))
        x, y = min(max(x, 0.0), 1.0 - b), min(max(y, 0.0), 1.0 - h)
        if r is None or abs((b * breite) / (h * hoehe) / r - 1) < 0.02:
            return [x, y, b, h]
        return mittiger_rahmen(r, breite, hoehe, (x + b / 2, y + h / 2))
    if getattr(e, "zuschnitt_format", "Original") in ("Original", "Frei") and \
            getattr(e, "zuschnitt_ausrichtung", "auto") == "auto":
        return [0.0, 0.0, 1.0, 1.0]
    return mittiger_rahmen(r, breite, hoehe)


def drehen(img: np.ndarray, winkel: float) -> np.ndarray:
    """Dreht um 'winkel' Grad (positiv = im Uhrzeigersinn) und vergrößert so,
    dass das Bild ohne leere Ecken ausgefüllt bleibt."""
    if abs(winkel) < 0.01:
        return img
    h, w = img.shape[:2]
    a = math.radians(abs(winkel))
    s = max((w * math.cos(a) + h * math.sin(a)) / w,
            (w * math.sin(a) + h * math.cos(a)) / h)
    m = cv2.getRotationMatrix2D((w / 2, h / 2), -winkel, s)
    return cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_REFLECT)


def zuschneiden(img: np.ndarray, e) -> np.ndarray:
    h, w = img.shape[:2]
    x, y, b, hh = rahmen(e, w, h)
    x0, y0 = int(round(x * w)), int(round(y * h))
    x1, y1 = int(round((x + b) * w)), int(round((y + hh) * h))
    x1, y1 = max(x1, x0 + 1), max(y1, y0 + 1)
    if (x0, y0, x1, y1) == (0, 0, w, h):
        return img
    return img[y0:y1, x0:x1].copy()


def anwenden(img: np.ndarray, e, zuschnitt: bool = True) -> np.ndarray:
    """Gerade richten und (optional) zuschneiden."""
    out = drehen(img, getattr(e, "drehung", 0.0))
    return zuschneiden(out, e) if zuschnitt else out


def ausgabegroesse(e, breite: int, hoehe: int) -> tuple[int, int]:
    """Pixelmaße des Ergebnisses bei einem Original dieser Größe."""
    x, y, b, h = rahmen(e, breite, hoehe)
    return max(1, round(b * breite)), max(1, round(h * hoehe))


def uebertragen(von, nach):
    """Zuschnitt-Einstellungen von einem Einstellungs-Objekt auf ein anderes kopieren."""
    for k in ("drehung", "zuschnitt_format", "zuschnitt_ausrichtung"):
        setattr(nach, k, getattr(von, k))
    nach.zuschnitt = list(von.zuschnitt) if von.zuschnitt else None
    return nach
