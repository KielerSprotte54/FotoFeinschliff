"""Objektivkorrektur: Verzeichnung, Vignettierung und Farbsäume (TCA).

Automatisch: Kamera und Objektiv werden aus den EXIF-Daten gelesen und in der
freien Lensfun-Datenbank (über ``lensfunpy``) gesucht. Gefundene Profile
liefern die exakte Korrektur für Brennweite und Blende der Aufnahme.

Manuell: Ein einfacher radialer Regler entfernt Tonnen- (+) bzw.
Kissenverzeichnung (−), wenn kein Profil existiert.

Die Geometrie wird immer mit automatischer Skalierung korrigiert, damit keine
schwarzen Ränder entstehen.
"""
from __future__ import annotations

import os
import re
from functools import lru_cache

import cv2
import numpy as np

from .werkzeuge import exiftool_pfad, starte_still

MODI = ["automatisch", "manuell", "aus"]


# ----------------------------------------------------------------- EXIF
def _zahl(v):
    try:
        if hasattr(v, "values"):
            v = v.values[0]
        if hasattr(v, "num"):
            return float(v.num) / float(v.den) if v.den else None
        s = str(v)
        if "/" in s:
            a, b = s.split("/")[:2]
            return float(a) / float(b) if float(b) else None
        return float(re.findall(r"[\d.]+", s)[0])
    except Exception:
        return None


def lies_objektivdaten(pfad: str) -> dict:
    """Liest Hersteller, Kamera, Objektiv, Brennweite, Blende, Distanz.

    Reihenfolge: exifread (reines Python) → ExifTool (falls installiert).
    """
    d = {"hersteller": "", "kamera": "", "objektiv": "", "brennweite": None,
         "blende": None, "distanz": None}
    try:
        import exifread
        with open(pfad, "rb") as f:
            t = exifread.process_file(f, details=False)
        g = lambda *ks: next((t[k] for k in ks if k in t), None)
        d["hersteller"] = str(g("Image Make") or "").strip()
        d["kamera"] = str(g("Image Model") or "").strip()
        d["objektiv"] = str(g("EXIF LensModel", "MakerNote LensModel",
                              "EXIF LensSpecification") or "").strip()
        d["brennweite"] = _zahl(g("EXIF FocalLength")) if g("EXIF FocalLength") else None
        d["blende"] = _zahl(g("EXIF FNumber")) if g("EXIF FNumber") else None
        dist = g("EXIF SubjectDistance")
        d["distanz"] = _zahl(dist) if dist else None
    except Exception:
        pass
    exe = exiftool_pfad()
    if (not d["objektiv"] or not d["brennweite"]) and exe:
        try:
            # -f: fehlende Werte als "-" ausgeben, damit die Zeilen passen
            out = starte_still(
                [exe, "-f", "-s", "-s", "-s", "-Make", "-Model", "-LensModel",
                 "-LensID", "-FocalLength#", "-FNumber#", "-FocusDistance#", pfad],
                capture_output=True, text=True, timeout=30).stdout.splitlines()
            out = [("" if z.strip() == "-" else z) for z in out] + [""] * 8
            make, model, lmodel, lid, foc, fn, dist = out[:7]
            d["hersteller"] = d["hersteller"] or make.strip()
            d["kamera"] = d["kamera"] or model.strip()
            d["objektiv"] = d["objektiv"] or lmodel.strip() or lid.strip()
            d["brennweite"] = d["brennweite"] or _zahl(foc)
            d["blende"] = d["blende"] or _zahl(fn)
            d["distanz"] = d["distanz"] or _zahl(dist)
        except Exception:
            pass
    return d


# ----------------------------------------------------------------- Lensfun
@lru_cache(maxsize=1)
def _datenbank():
    try:
        import lensfunpy
        return lensfunpy.Database()
    except Exception:
        return None


def lensfun_verfuegbar() -> bool:
    return _datenbank() is not None


@lru_cache(maxsize=1)
def alle_objektive() -> list[str]:
    """Alle Objektivnamen der Datenbank (für die manuelle Auswahl)."""
    db = _datenbank()
    if db is None:
        return []
    return sorted({f"{l.maker} | {l.model}" for l in db.lenses})


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9.]", "", t.lower())


def _suche_ohne_kamera(db, name: str):
    """Einfache Textsuche, falls die Kamera nicht in Lensfun steht."""
    n = _norm(name)
    if len(n) < 4:
        return []
    treffer = [l for l in db.lenses if _norm(l.model) == n]
    if not treffer:
        treffer = [l for l in db.lenses if n in _norm(l.model) or _norm(l.model) in n]
    return sorted(treffer, key=lambda l: abs(len(_norm(l.model)) - len(n)))


def finde_profil(daten: dict, objektiv_name: str = ""):
    """Liefert (kamera, objektiv, beschreibung) oder (None, None, grund)."""
    db = _datenbank()
    if db is None:
        return None, None, "Lensfun nicht installiert"
    kamera = None
    if daten.get("kamera"):
        kameras = db.find_cameras(daten.get("hersteller") or None,
                                  daten["kamera"], loose_search=True)
        kamera = kameras[0] if kameras else None
    objektive = []
    if objektiv_name:                       # vom Nutzer gewählt
        maker, _, model = objektiv_name.partition(" | ")
        objektive = [l for l in db.lenses if l.maker == maker and l.model == model]
    elif daten.get("objektiv"):
        if kamera is not None:
            objektive = db.find_lenses(kamera, None, daten["objektiv"],
                                       loose_search=True)
        if not objektive:
            objektive = _suche_ohne_kamera(db, daten["objektiv"])
    if not objektive and kamera is not None and not objektiv_name:
        # Kompaktkameras: fest verbautes Objektiv
        fest = db.find_lenses(kamera, None, None)
        if len(fest) == 1:
            objektive = fest
    if not objektive:
        wer = daten.get("objektiv") or objektiv_name or "unbekanntes Objektiv"
        return kamera, None, f"Kein Lensfun-Profil für »{wer}«"
    o = objektive[0]
    k = kamera.model if kamera else "Kamera unbekannt"
    oname = o.model if o.model.lower().startswith(o.maker.lower()) \
        else f"{o.maker} {o.model}"
    return kamera, o, f"{k} · {oname}"


def _profil_korrektur(img, kamera, objektiv, daten, verzeichnung, vignette, ca):
    """Lensfun-Korrektur. Die Korrekturfelder werden auf einem groben Raster
    berechnet und weich hochskaliert: exakt (die Felder sind glatt), aber
    schnell und speicherschonend auch bei 50-Megapixel-Bildern."""
    import lensfunpy
    h, w = img.shape[:2]
    f = max(1, int(np.ceil(max(w, h) / 1500)))
    ws, hs = int(np.ceil(w / f)), int(np.ceil(h / f))
    crop = kamera.crop_factor if kamera is not None else objektiv.crop_factor
    brenn = daten.get("brennweite") or objektiv.min_focal or 50.0
    blende = daten.get("blende") or objektiv.min_aperture or 5.6
    dist = daten.get("distanz") or 1000.0
    F = lensfunpy.ModifyFlags
    flags = 0
    if verzeichnung:
        flags |= int(F.DISTORTION) | int(F.SCALE)
    if ca:
        flags |= int(F.TCA)
    if vignette:
        flags |= int(F.VIGNETTING)
    if not flags:
        return img
    mod = lensfunpy.Modifier(objektiv, crop, ws, hs)
    mod.initialize(float(brenn), float(blende), float(dist), 0.0,
                   lensfunpy.LensType.RECTILINEAR, np.float32, flags)
    out = np.asarray(img, dtype=np.float32)
    if vignette:
        gain = np.ones((hs, ws, 3), np.float32)
        if mod.apply_color_modification(gain):     # Verstärkung je Bildstelle
            gain = cv2.resize(gain, (w, h), interpolation=cv2.INTER_LINEAR)
            lin = cv2.pow(np.clip(out, 0, None), 2.2) * gain   # im linearen Licht
            out = cv2.pow(np.clip(lin, 0, None), 1 / 2.2)
    if verzeichnung or ca:
        coords = mod.apply_subpixel_geometry_distortion()
        if coords is not None:
            sx, sy = w / ws, h / hs
            kanaele = []
            for c in range(3):
                mx = cv2.resize(np.ascontiguousarray(coords[:, :, c, 0]), (w, h),
                                interpolation=cv2.INTER_LINEAR)
                my = cv2.resize(np.ascontiguousarray(coords[:, :, c, 1]), (w, h),
                                interpolation=cv2.INTER_LINEAR)
                mx = (mx + 0.5) * sx - 0.5
                my = (my + 0.5) * sy - 0.5
                kanaele.append(cv2.remap(np.ascontiguousarray(out[..., c]), mx, my,
                                         cv2.INTER_CUBIC,
                                         borderMode=cv2.BORDER_REFLECT))
            out = cv2.merge(kanaele)
    return np.clip(out, 0, 1.0).astype(np.float32)


def manuelle_verzeichnung(img, staerke: float):
    """Radiale Korrektur. +: Tonnenverzeichnung beheben, −: Kissen beheben."""
    if abs(staerke) < 0.5:
        return img
    h, w = img.shape[:2]
    k = -staerke / 100 * 0.12
    y, x = np.indices((h, w), dtype=np.float32)
    cx, cy = (w - 1) / 2, (h - 1) / 2
    norm = np.hypot(cx, cy)
    xn, yn = (x - cx) / norm, (y - cy) / norm
    r2 = xn * xn + yn * yn
    # Skalierung so wählen, dass keine leeren Ränder entstehen
    rand = 1 + k * 1.0
    s = min(1.0, 1 / rand) if k > 0 else 1.0
    faktor = (1 + k * r2 * s * s) * s
    map_x = (xn * faktor * norm + cx).astype(np.float32)
    map_y = (yn * faktor * norm + cy).astype(np.float32)
    return cv2.remap(img, map_x, map_y, cv2.INTER_CUBIC,
                     borderMode=cv2.BORDER_REFLECT)


def korrigieren(img, pfad, opt, info=None):
    """Wendet die Objektivkorrektur laut RawOptionen an. Gibt (bild, text) zurück."""
    modus = getattr(opt, "objektivkorrektur", "aus")
    if modus == "aus":
        return img, "Objektivkorrektur aus"
    if modus == "manuell":
        return manuelle_verzeichnung(img, opt.verzeichnung), \
            f"Manuelle Verzeichnung {opt.verzeichnung:+.0f}"
    daten = lies_objektivdaten(pfad)
    if opt.brennweite:
        daten["brennweite"] = opt.brennweite
    kamera, objektiv, text = finde_profil(daten, opt.objektiv_profil)
    if objektiv is None:
        # kein Profil: manuellen Wert als Rückfall nutzen, sofern gesetzt
        if abs(opt.verzeichnung) >= 0.5:
            return manuelle_verzeichnung(img, opt.verzeichnung), \
                text + " – manueller Wert verwendet"
        return img, text
    try:
        out = _profil_korrektur(img, kamera, objektiv, daten, True,
                                opt.objektiv_vignette, opt.objektiv_ca)
    except Exception as e:  # pragma: no cover
        return img, f"Objektivkorrektur fehlgeschlagen: {e}"
    if daten.get("brennweite"):
        text += f" · {daten['brennweite']:.0f} mm"
    if daten.get("blende"):
        text += f" · f/{daten['blende']:.1f}"
    return out, text
