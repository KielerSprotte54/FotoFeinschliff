"""Automatische Grundkorrektur und Stil-Varianten."""
from __future__ import annotations

import numpy as np

from .anpassungen import Einstellungen, begrenzen
from .analyse import szene as szene_von


def auto_einstellungen(m: dict) -> Einstellungen:
    """Leitet aus den Bildmerkmalen eine ausgewogene Grundkorrektur ab."""
    e = Einstellungen()
    sz = szene_von(m)

    # Weißabgleich (Grauwelt auf neutralen Mitteltönen, nur teilweise)
    rm, gm, bm = m["_rgb_neutral"]
    staerke = 0.55
    if sz == "Sonnenuntergang":
        staerke = 0.15           # Stimmung erhalten
    elif sz == "Nacht/Innen":
        staerke = 0.35
    rl, gl, bl = (max(v, 1e-3) ** 2.2 for v in (rm, gm, bm))
    temp = np.log(bl / rl) / 0.006
    r2, b2 = rl * np.exp(0.003 * temp), bl * np.exp(-0.003 * temp)
    tint = np.log(gl / ((r2 + b2) / 2)) / 0.002
    e.temperatur = float(np.clip(temp * staerke, -45, 45))
    e.toenung = float(np.clip(tint * staerke, -35, 35))

    # Belichtung: Median Richtung 0,42 (Nacht dunkler lassen)
    ziel = {"Nacht/Innen": 0.30, "Strand/Schnee": 0.58}.get(sz, 0.42)
    med = max(m["hell_median"], 0.01)
    ev = 2.2 * np.log2(ziel / med) * 0.65
    if m["p99"] > 0.97 and ev > 0:
        ev *= 0.5
    e.belichtung = float(np.clip(ev, -1.5, 1.8))

    # Lichter / Tiefen
    if m["anteil_ueber"] > 0.005 or m["p99"] > 0.96:
        e.lichter = float(-np.clip(30 + m["anteil_ueber"] * 1500, 30, 75))
    if m["p05"] < 0.06 or m["hell_mittel"] < 0.3:
        e.tiefen = float(np.clip(25 + (0.3 - m["hell_mittel"]) * 120, 15, 60))

    # Weiß- / Schwarzpunkt strecken
    if m["p99"] < 0.88:
        e.weiss = float(np.clip((0.95 - m["p99"]) * 200, 0, 40))
    if m["p01"] > 0.05:
        e.schwarz = float(-np.clip(m["p01"] * 250, 0, 35))

    # Kontrast auf Ziel-Streuung
    e.kontrast = float(np.clip((0.21 - m["hell_std"]) / 0.21 * 80, -15, 30))

    # Dunst: helle Schwarzwerte + wenig Kontrast
    if m["p05"] > 0.12 and m["hell_std"] < 0.17:
        e.dunst = float(np.clip((m["p05"] - 0.1) * 200, 10, 35))

    # Farbe
    e.dynamik = float(np.clip((0.35 - m["saettigung"]) * 90, 5, 35))
    if sz == "Porträt":
        e.dynamik = min(e.dynamik, 12)
    # Klarheit / Schärfe / Rauschen
    e.klarheit = {"Landschaft": 18, "Porträt": 0, "Stadt/Allgemein": 12}.get(sz, 8)
    e.schaerfe = 15 if sz == "Porträt" else 28
    e.rauschen = float(np.clip((m["rauschen"] - 0.004) * 4000, 0, 60))
    if e.rauschen > 30:
        e.schaerfe *= 0.6
    return begrenzen(e)


# Stile als Änderungen gegenüber der Grundkorrektur
STILE = {
    "Natürlich": {},
    "Lebendig": {"dynamik": 30, "saettigung": 10, "kontrast": 15,
                 "klarheit": 15, "dunst": 10, "schwarz": -8},
    "Dramatisch": {"kontrast": 25, "klarheit": 30, "dunst": 18, "lichter": -20,
                   "tiefen": 10, "vignette": -30, "saettigung": -5,
                   "belichtung": -0.15, "hdr": 30},
    "Weich & warm": {"kontrast": -22, "klarheit": -25, "temperatur": 25,
                     "tiefen": 20, "lichter": -15, "dynamik": 5,
                     "schwarz": 12, "schaerfe": -15},
    "Schwarzweiß": {"_sw": True, "kontrast": 20, "klarheit": 20, "schwarz": -10,
                    "vignette": -15},
}


def stil_anwenden(basis: Einstellungen, stil: str) -> Einstellungen:
    e = basis.kopie()
    for k, v in STILE.get(stil, {}).items():
        if k == "_sw":
            e.schwarzweiss = bool(v)
        else:
            setattr(e, k, getattr(e, k) + v)
    return begrenzen(e)
