"""Bildanalyse: Merkmale, Szenenerkennung und KI-Gesichtserkennung.

Die Gesichtserkennung nutzt das freie neuronale Netz YuNet (OpenCV Model Zoo,
MIT-Lizenz), das dem Programm beiliegt. Die Merkmale dienen der automatischen
Korrektur und dem selbstlernenden Präferenzmodell.
"""
from __future__ import annotations

import os
from functools import lru_cache

import cv2
import numpy as np

from .anpassungen import luminanz

try:  # Infomeldungen des DNN-Moduls unterdrücken
    cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
except Exception:
    pass

from .werkzeuge import ressource

MODELL = ressource("modelle", "face_detection_yunet_2023mar.onnx")

MERKMAL_NAMEN = [
    "hell_mittel", "hell_median", "p01", "p05", "p95", "p99", "hell_std",
    "anteil_ueber", "anteil_unter", "saettigung", "stich_rg", "stich_bg",
    "rauschen", "schaerfe", "himmel", "gruen", "warm", "gesichter",
]

SZENEN = ["Landschaft", "Porträt", "Nacht/Innen", "Strand/Schnee",
          "Sonnenuntergang", "Stadt/Allgemein"]


@lru_cache(maxsize=1)
def _gesichtsdetektor():
    if not os.path.exists(MODELL) or not hasattr(cv2, "FaceDetectorYN"):
        return None
    try:
        return cv2.FaceDetectorYN.create(MODELL, "", (320, 320), 0.7, 0.3, 50)
    except Exception:
        return None


def finde_gesichter(img_rgb_float):
    """Liefert Liste (x, y, w, h) relativ zur Bildgröße (0…1)."""
    det = _gesichtsdetektor()
    if det is None:
        return []
    h, w = img_rgb_float.shape[:2]
    s = 640 / max(h, w)
    klein = cv2.resize(img_rgb_float, (max(1, int(w * s)), max(1, int(h * s))))
    bgr = cv2.cvtColor((np.clip(klein, 0, 1) * 255).astype(np.uint8),
                       cv2.COLOR_RGB2BGR)
    det.setInputSize((bgr.shape[1], bgr.shape[0]))
    try:
        _, faces = det.detect(bgr)
    except Exception:
        return []
    if faces is None:
        return []
    kh, kw = bgr.shape[:2]
    return [(float(f[0] / kw), float(f[1] / kh), float(f[2] / kw),
             float(f[3] / kh)) for f in faces]


def merkmale(img: np.ndarray) -> dict:
    """Berechnet Bildmerkmale auf einer verkleinerten Kopie."""
    h, w = img.shape[:2]
    s = min(1.0, 512 / max(h, w))
    k = cv2.resize(img, (max(1, int(w * s)), max(1, int(h * s))),
                   interpolation=cv2.INTER_AREA) if s < 1 else img
    k = np.clip(k, 0, 1)
    L = luminanz(k)
    p = np.percentile(L, [1, 5, 50, 95, 99])
    mx, mn = k.max(axis=2), k.min(axis=2)
    sat = (mx - mn) / np.maximum(mx, 1e-4)
    r, g, b = k[..., 0], k[..., 1], k[..., 2]
    neutral = (sat < 0.35) & (L > 0.12) & (L < 0.9)
    if neutral.sum() > 50:
        rm, gm, bm = r[neutral].mean(), g[neutral].mean(), b[neutral].mean()
    else:
        rm, gm, bm = r.mean(), g.mean(), b.mean()
    lap = cv2.Laplacian(L, cv2.CV_32F)
    flach = np.abs(cv2.GaussianBlur(L, (0, 0), 2) - L)
    rausch = float(np.median(np.abs(lap[flach < np.percentile(flach, 30)]))) \
        if lap.size else 0.0
    hsv = cv2.cvtColor(k.astype(np.float32), cv2.COLOR_RGB2HSV)
    hue = hsv[..., 0]  # 0…360
    oben = slice(0, max(1, k.shape[0] // 3))
    himmel = ((hue[oben] > 180) & (hue[oben] < 250) & (L[oben] > 0.4)).mean()
    gruen = ((hue > 70) & (hue < 160) & (sat > 0.2)).mean()
    warm = ((hue < 45) & (sat > 0.35) & (L > 0.25)).mean()
    gesichter = finde_gesichter(k)
    gfl = float(sum(f[2] * f[3] for f in gesichter))
    return {
        "hell_mittel": float(L.mean()), "hell_median": float(p[2]),
        "p01": float(p[0]), "p05": float(p[1]), "p95": float(p[3]),
        "p99": float(p[4]), "hell_std": float(L.std()),
        "anteil_ueber": float((mx > 0.985).mean()),
        "anteil_unter": float((L < 0.02).mean()),
        "saettigung": float(sat.mean()),
        "stich_rg": float(np.log((rm + 1e-3) / (gm + 1e-3))),
        "stich_bg": float(np.log((bm + 1e-3) / (gm + 1e-3))),
        "rauschen": rausch, "schaerfe": float(lap.var()),
        "himmel": float(himmel), "gruen": float(gruen), "warm": float(warm),
        "gesichter": gfl, "_gesichter_liste": gesichter,
        "_rgb_neutral": (float(rm), float(gm), float(bm)),
    }


def vektor(m: dict) -> np.ndarray:
    return np.array([m[n] for n in MERKMAL_NAMEN], dtype=np.float64)


def szene(m: dict) -> str:
    if m["gesichter"] > 0.02:
        return "Porträt"
    if m["hell_median"] < 0.18 and m["anteil_unter"] > 0.15:
        return "Nacht/Innen"
    if m["warm"] > 0.25 and m["himmel"] < 0.2:
        return "Sonnenuntergang"
    if m["hell_median"] > 0.6 and m["saettigung"] < 0.25:
        return "Strand/Schnee"
    if m["himmel"] > 0.15 or m["gruen"] > 0.2:
        return "Landschaft"
    return "Stadt/Allgemein"
