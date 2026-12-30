"""Die Bearbeitungs-Pipeline (alle Regler) – rein rechnerisch, nicht-destruktiv.

Alle Funktionen erhalten ein float32-RGB-Bild (0…1, sRGB) und liefern ein
neues Bild zurück. Das Eingangsbild wird nie verändert.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

import cv2
import numpy as np


@dataclass
class Einstellungen:
    # Farbe
    temperatur: float = 0.0     # -100 (kühler) … +100 (wärmer)
    toenung: float = 0.0        # -100 (grün) … +100 (magenta)
    # Licht
    belichtung: float = 0.0     # EV, -3 … +3
    kontrast: float = 0.0       # -100 … +100
    lichter: float = 0.0        # -100 … +100
    tiefen: float = 0.0         # -100 … +100
    weiss: float = 0.0          # -100 … +100
    schwarz: float = 0.0        # -100 … +100
    # Präsenz
    dynamik: float = 0.0        # Vibrance, -100 … +100
    saettigung: float = 0.0     # -100 … +100
    klarheit: float = 0.0       # -100 … +100
    dunst: float = 0.0          # Dunst entfernen, -100 … +100
    # Details
    rauschen: float = 0.0       # 0 … 100
    schaerfe: float = 0.0       # 0 … 100
    # Effekte
    vignette: float = 0.0       # -100 (dunkel) … +100 (hell)
    hdr: float = 0.0            # Pseudo-HDR, 0 … 100
    schwarzweiss: bool = False
    # Zuschnitt & Format (siehe geometrie.py)
    drehung: float = 0.0                 # Gerade richten, Grad
    zuschnitt_format: str = "Original"   # Seitenverhältnis
    zuschnitt_ausrichtung: str = "auto"  # auto | quer | hoch
    zuschnitt: list | None = None        # [x, y, b, h] relativ, None = automatisch

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        e = cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})
        if e.zuschnitt is not None:
            e.zuschnitt = [float(v) for v in e.zuschnitt]
        return e

    def kopie(self):
        return Einstellungen.from_dict(self.to_dict())


# Wertebereiche der Regler: (min, max, Standardschritt)
BEREICHE = {
    "temperatur": (-100, 100), "toenung": (-100, 100),
    "belichtung": (-3, 3), "kontrast": (-100, 100),
    "lichter": (-100, 100), "tiefen": (-100, 100),
    "weiss": (-100, 100), "schwarz": (-100, 100),
    "dynamik": (-100, 100), "saettigung": (-100, 100),
    "klarheit": (-100, 100), "dunst": (-100, 100),
    "rauschen": (0, 100), "schaerfe": (0, 100),
    "vignette": (-100, 100), "hdr": (0, 100),
}
# Regler, die gelernt und als Abweichung übertragen werden (ohne Zuschnitt)
NUMERISCHE = list(BEREICHE)


def begrenzen(e: Einstellungen) -> Einstellungen:
    for k, (lo, hi) in BEREICHE.items():
        setattr(e, k, float(np.clip(getattr(e, k), lo, hi)))
    return e


# ---------------------------------------------------------------- Hilfen
LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)


def luminanz(img):
    return cv2.transform(img, LUMA.reshape(1, 3)).reshape(img.shape[:2])


def _zu_linear(x):
    return cv2.pow(np.maximum(x, 0), 2.2)


def _zu_gamma(x):
    return cv2.pow(np.maximum(x, 0), 1 / 2.2)


def _weich_blur(kanal, sigma_rel):
    """Großer Weichzeichner, aus Geschwindigkeitsgründen auf kleinerer Stufe."""
    h, w = kanal.shape[:2]
    skal = min(1.0, 512 / max(h, w))
    klein = cv2.resize(kanal, (max(1, int(w * skal)), max(1, int(h * skal))),
                       interpolation=cv2.INTER_AREA)
    sigma = max(0.8, sigma_rel * max(klein.shape[:2]))
    klein = cv2.GaussianBlur(klein, (0, 0), sigma)
    return cv2.resize(klein, (w, h), interpolation=cv2.INTER_LINEAR)


def _mit_luminanz(img, L_alt, L_neu, max_ratio=4.0):
    ratio = L_neu / np.maximum(L_alt, 1e-4)
    ratio = np.clip(ratio, 0.0, max_ratio)
    return img * ratio[..., None]


def _kurve(x, lut_x, lut_y):
    return np.interp(x, lut_x, lut_y).astype(np.float32)


# ---------------------------------------------------------------- Schritte
def weissabgleich(img, temp, tint):
    if abs(temp) < 0.5 and abs(tint) < 0.5:
        return img
    r = np.exp(temp * 0.003)
    b = np.exp(-temp * 0.003)
    g = np.exp(-tint * 0.002)
    lin = _zu_linear(img) * np.array([r, g, b], np.float32)
    return _zu_gamma(lin)


def belichtung(img, ev):
    if abs(ev) < 1e-3:
        return img
    lin = _zu_linear(img) * np.float32(2 ** ev)
    # weiche Schulter statt hartem Abschneiden
    lin = np.where(lin > 0.9, 0.9 + 0.1 * np.tanh((lin - 0.9) / 0.1), lin)
    return _zu_gamma(lin.astype(np.float32))


def tonwerte(img, lichter, tiefen, weiss, schwarz):
    if all(abs(v) < 0.5 for v in (lichter, tiefen, weiss, schwarz)):
        return img
    L = luminanz(img)
    if abs(lichter) >= 0.5 or abs(tiefen) >= 0.5:
        Lb = _weich_blur(L, 0.02)  # lokale Helligkeit -> natürlicher
        ws = np.clip(1 - Lb / 0.55, 0, 1) ** 2
        wh = np.clip((Lb - 0.45) / 0.55, 0, 1) ** 2
        delta = (tiefen / 100) * 0.30 * ws * (1 - L) + (lichter / 100) * 0.30 * wh * L
        L_neu = np.clip(L + delta, 0, 1)
        img = _mit_luminanz(img, L, L_neu)
    if abs(weiss) >= 0.5 or abs(schwarz) >= 0.5:
        b0 = -schwarz / 100 * 0.08
        w0 = 1 - weiss / 100 * 0.15
        img = (img - b0) / max(w0 - b0, 0.2)
    return np.clip(img, 0, 1.2)


def kontrast(img, k):
    if abs(k) < 0.5:
        return img
    k = k / 100
    x = np.linspace(0, 1.2, 1025, dtype=np.float32)
    if k > 0:
        s = 1 / (1 + np.exp(-(x - 0.5) * 8))
        s = (s - s[0]) / (1 / (1 + np.exp(-4)) - s[0])  # 0…1 auf [0,1]
        y = x + k * 0.6 * (s - x)
    else:
        y = 0.5 + (x - 0.5) * (1 + k * 0.5)
    L = luminanz(img)
    return _mit_luminanz(img, L, _kurve(L, x, y))


def dunst_entfernen(img, staerke):
    if abs(staerke) < 0.5:
        return img
    a = staerke / 100
    dunkel = cv2.erode(img.min(axis=2), np.ones((15, 15), np.uint8))
    dunkel = _weich_blur(dunkel, 0.01)
    flach = dunkel.reshape(-1)
    idx = np.argsort(flach)[-max(1, flach.size // 1000):]
    A = np.clip(img.reshape(-1, 3)[idx].mean(axis=0), 0.6, 1.0).astype(np.float32)
    if a > 0:
        t = np.clip(1 - 0.85 * a * dunkel / A.mean(), 0.25, 1)[..., None]
        out = (img - A) / t + A
        return np.clip(out, 0, 1.2)
    return img * (1 + a * 0.4) - A * a * 0.4


def _guided(I, p, r, eps):
    """Kantenerhaltender Weichzeichner (Guided Filter, He et al. 2010); O(n)."""
    k = (2 * r + 1, 2 * r + 1)
    box = lambda x: cv2.boxFilter(x, -1, k, borderType=cv2.BORDER_REFLECT)
    m_i, m_p = box(I), box(p)
    cov = box(I * p) - m_i * m_p
    var = box(I * I) - m_i * m_i
    a = cov / (var + eps)
    b = m_p - a * m_i
    return box(a) * I + box(b)


def pseudo_hdr(img, staerke):
    """Pseudo-HDR aus einem einzelnen Foto (lokale Tonwertkompression).

    Die Helligkeit wird logarithmisch in eine großflächige Basis und feine Details
    zerlegt (kantenerhaltend, daher ohne Lichthöfe). Der Helligkeitsumfang der Basis
    wird verringert – Schatten heller, Lichter dunkler –, die Details werden
    verstärkt. Farben bleiben erhalten und werden leicht kräftiger. Alle Radien
    hängen von der Bildgröße ab, damit Vorschau und Export gleich aussehen."""
    if staerke < 0.5:
        return img
    s = float(staerke) / 100
    L = luminanz(np.clip(img, 0, None))
    logL = np.log2(L + 1 / 256).astype(np.float32)
    h, w = L.shape
    radius = max(2, int(round(0.012 * max(h, w))))
    basis = _guided(logL, logL, radius, 0.35)
    detail = logL - basis
    # Drehpunkt mittleres Grau: Schatten werden deutlich angehoben, Lichter
    # behutsamer abgesenkt (sonst wirkt das Bild insgesamt dunkler)
    dreh = np.float32(np.log2(0.35))
    faktor = np.where(basis < dreh, 1 - 0.6 * s, 1 - 0.4 * s).astype(np.float32)
    basis_neu = dreh + (basis - dreh) * faktor
    logL_neu = basis_neu + detail * (1 + 1.4 * s)
    L_neu = np.exp2(logL_neu) - 1 / 256
    # sanfte Schulter gegen ausgefressene Lichter
    L_neu = np.where(L_neu > 0.8, 0.8 + (L_neu - 0.8) / (1 + 2.5 * (L_neu - 0.8)), L_neu)
    out = _mit_luminanz(img, L, np.clip(L_neu, 0, 1.1).astype(np.float32), 6.0)
    return farbe(out, 18 * s, 4 * s)


def klarheit(img, k):
    if abs(k) < 0.5:
        return img
    L = luminanz(img)
    detail = L - _weich_blur(L, 0.015)
    mitte = 1 - (2 * L - 1) ** 2  # Mitteltöne stärker
    L_neu = np.clip(L + (k / 100) * 0.9 * detail * mitte, 0, 1.2)
    return _mit_luminanz(img, L, L_neu, 2.5)


def farbe(img, dynamik, saett):
    if abs(dynamik) < 0.5 and abs(saett) < 0.5:
        return img
    L = luminanz(img)[..., None]
    chroma = img - L
    sat = (img.max(axis=2) - img.min(axis=2))[..., None]
    faktor = np.float32(1 + saett / 100)
    if abs(dynamik) >= 0.5:
        # Hauttöne (rot-orange) schützen
        r, g, b = img[..., 0:1], img[..., 1:2], img[..., 2:3]
        haut = ((r > g) & (g > b) & ((r - b) < 0.45)).astype(np.float32)
        schutz = 1 - 0.5 * haut
        faktor = faktor + (dynamik / 100) * (1 - np.clip(sat * 1.6, 0, 1)) * schutz
    return np.clip(L + chroma * faktor, 0, 1.2)


def entrauschen(img, staerke):
    if staerke < 1:
        return img
    s = staerke / 100
    ycc = cv2.cvtColor(np.clip(img, 0, 1), cv2.COLOR_RGB2YCrCb)
    y, cr, cb = cv2.split(ycc)
    sig_c = 1 + 6 * s
    cr = cv2.GaussianBlur(cr, (0, 0), sig_c)
    cb = cv2.GaussianBlur(cb, (0, 0), sig_c)
    y_f = cv2.bilateralFilter(y, 7, 0.02 + 0.10 * s, 3)
    y = cv2.addWeighted(y, 1 - 0.85 * s, y_f, 0.85 * s, 0)
    return cv2.cvtColor(cv2.merge([y, cr, cb]), cv2.COLOR_YCrCb2RGB)


def schaerfen(img, staerke):
    if staerke < 1:
        return img
    s = staerke / 100
    L = luminanz(img)
    blur = cv2.GaussianBlur(L, (0, 0), 1.0)
    detail = L - blur
    maske = np.clip((np.abs(detail) - 0.004) / 0.02, 0, 1)  # Rauschen schonen
    L_neu = L + 1.6 * s * detail * maske
    return _mit_luminanz(img, L, np.clip(L_neu, 0, 1.2), 2.0)


def vignette(img, v):
    if abs(v) < 0.5:
        return img
    h, w = img.shape[:2]
    y, x = np.ogrid[-1:1:complex(0, h), -1:1:complex(0, w)]
    r = np.sqrt(x * x + y * y) / np.sqrt(2)
    maske = np.clip((r - 0.35) / 0.65, 0, 1) ** 2
    gain = 1 + (v / 100) * 0.6 * maske
    return img * gain[..., None].astype(np.float32)


def schwarzweiss(img):
    mix = np.array([0.30, 0.59, 0.11], np.float32)
    g = cv2.transform(np.clip(img, 0, 1.2), mix.reshape(1, 3))
    g = g.reshape(img.shape[0], img.shape[1], 1)
    return np.repeat(g, 3, axis=2)


# ---------------------------------------------------------------- Gesamt
def anwenden(img: np.ndarray, e: Einstellungen, zuschnitt: bool = True) -> np.ndarray:
    """Wendet alle Einstellungen in sinnvoller Reihenfolge an.

    Zuerst wird gerade gerichtet und zugeschnitten (spart beim Export Rechenzeit),
    dann folgen die Regler. zuschnitt=False liefert das gedrehte, aber nicht
    zugeschnittene Bild – für das Zuschneide-Werkzeug."""
    from . import geometrie
    out = geometrie.anwenden(img, e, zuschnitt).astype(np.float32, copy=True)
    out = weissabgleich(out, e.temperatur, e.toenung)
    out = belichtung(out, e.belichtung)
    out = entrauschen(np.clip(out, 0, 1), e.rauschen)
    out = dunst_entfernen(out, e.dunst)
    out = pseudo_hdr(out, e.hdr)
    out = tonwerte(out, e.lichter, e.tiefen, e.weiss, e.schwarz)
    out = kontrast(out, e.kontrast)
    out = klarheit(out, e.klarheit)
    if e.schwarzweiss:
        out = schwarzweiss(out)
    else:
        out = farbe(out, e.dynamik, e.saettigung)
    out = schaerfen(out, e.schaerfe)
    out = vignette(out, e.vignette)
    return np.clip(out, 0, 1).astype(np.float32)
