"""Laden von Bildern (JPG/PNG/TIFF/WebP) und RAW-Dateien.

Originale werden ausschließlich LESEND geöffnet. RAW-Dateien werden mit
LibRaw (über das freie Paket ``rawpy``) entwickelt; dabei werden die
RAW-spezifischen Möglichkeiten genutzt: Kamera-Weißabgleich, Lichter-
Rekonstruktion, Demosaicing-Verfahren, Rauschminderung vor dem
Demosaicing, Belichtungskorrektur im linearen Sensorraum und 16 Bit
Farbtiefe.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, asdict, field

import cv2
import numpy as np

RAW_EXT = {
    ".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".srf", ".sr2", ".orf",
    ".rw2", ".raf", ".dng", ".pef", ".srw", ".raw", ".rwl", ".3fr", ".iiq",
    ".x3f", ".erf", ".mef", ".mos", ".kdc", ".dcr", ".mrw",
}
STD_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp"}
ALLE_EXT = RAW_EXT | STD_EXT


def ist_raw(pfad: str) -> bool:
    return os.path.splitext(pfad)[1].lower() in RAW_EXT


def ist_bild(pfad: str) -> bool:
    return os.path.splitext(pfad)[1].lower() in ALLE_EXT


@dataclass
class RawOptionen:
    """Einstellungen für die RAW-Entwicklung (nur bei RAW-Dateien wirksam)."""
    weissabgleich: str = "kamera"      # kamera | auto | tageslicht
    lichter: str = "mischen"           # abschneiden | mischen | rekonstruieren
    demosaik: str = "AHD"              # AHD | DCB | VNG | PPG | LINEAR
    rauschen_raw: str = "aus"          # aus | leicht | stark  (FBDD vor Demosaicing)
    belichtung_raw: float = 0.0        # EV im linearen Sensorraum (-2 … +3)
    chromat_aberration: bool = False   # einfache Korrektur rot/blau
    auto_helligkeit: bool = True       # LibRaw-Autohelligkeit (lichterschonend)
    # Objektivkorrektur (Lensfun-Profil oder manuell)
    objektivkorrektur: str = "automatisch"  # automatisch | manuell | aus
    verzeichnung: float = 0.0          # manuell: + Tonne beheben, − Kissen beheben
    objektiv_vignette: bool = True     # Vignettierung laut Profil ausgleichen
    objektiv_ca: bool = True           # Farbsäume (TCA) laut Profil ausgleichen
    objektiv_profil: str = ""          # "Hersteller | Modell", leer = aus EXIF
    brennweite: float = 0.0            # 0 = aus EXIF

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class BildInfo:
    pfad: str
    raw: bool
    breite: int = 0
    hoehe: int = 0
    kamera: str = ""
    iso: float = 0.0
    exif: bytes | None = None
    objektiv: str = ""                 # Ergebnis der Objektivkorrektur
    hinweise: list = field(default_factory=list)


def _lies_bytes(pfad: str) -> np.ndarray:
    # np.fromfile funktioniert auch mit Umlauten im Pfad (Windows)
    with open(pfad, "rb") as f:              # nur lesen!
        return np.frombuffer(f.read(), dtype=np.uint8)


def _exif_lesen(pfad: str, info: BildInfo):
    try:
        from PIL import Image
        with Image.open(pfad) as im:
            ex = im.getexif()
            if ex:
                ex[0x0112] = 1  # Ausrichtung wurde bereits angewendet
                info.exif = ex.tobytes()
                info.kamera = f"{ex.get(0x010F, '')} {ex.get(0x0110, '')}".strip()
                sub = ex.get_ifd(0x8769)
                iso = sub.get(0x8827) if sub else None
                if isinstance(iso, (tuple, list)):
                    iso = iso[0]
                if iso:
                    info.iso = float(iso)
    except Exception:
        pass


def _verkleinern(img: np.ndarray, max_kante: int | None) -> np.ndarray:
    if not max_kante:
        return img
    h, w = img.shape[:2]
    s = max_kante / max(h, w)
    if s >= 1:
        return img
    return cv2.resize(img, (max(1, int(w * s)), max(1, int(h * s))),
                      interpolation=cv2.INTER_AREA)


def lade_standard(pfad: str, max_kante=None):
    info = BildInfo(pfad=pfad, raw=False)
    daten = _lies_bytes(pfad)
    img = cv2.imdecode(daten, cv2.IMREAD_COLOR | cv2.IMREAD_ANYDEPTH)
    if img is None:
        raise ValueError(f"Bild kann nicht gelesen werden: {pfad}")
    img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    if img.dtype == np.uint16:
        img = img.astype(np.float32) / 65535.0
    elif img.dtype == np.uint8:
        img = img.astype(np.float32) / 255.0
    else:
        img = np.clip(img.astype(np.float32), 0, 1)
    info.hoehe, info.breite = img.shape[:2]
    _exif_lesen(pfad, info)
    return _verkleinern(img, max_kante), info


_LICHTER = {"abschneiden": 0, "ignorieren": 1, "mischen": 2, "rekonstruieren": 5}
_RAUSCHEN = {"aus": 0, "leicht": 1, "stark": 2}


def lade_raw(pfad: str, opt: RawOptionen | None = None, max_kante=None,
             schnell: bool = False):
    import rawpy
    opt = opt or RawOptionen()
    info = BildInfo(pfad=pfad, raw=True)
    with rawpy.imread(pfad) as raw:
        try:
            info.kamera = ""  # rawpy liefert keine Kameranamen-API
        except Exception:
            pass
        demo = getattr(rawpy.DemosaicAlgorithm, opt.demosaik.upper(),
                       rawpy.DemosaicAlgorithm.AHD)
        if schnell:
            demo = rawpy.DemosaicAlgorithm.LINEAR
        kw = dict(
            use_camera_wb=opt.weissabgleich == "kamera",
            use_auto_wb=opt.weissabgleich == "auto",
            output_bps=16,
            highlight_mode=_LICHTER.get(opt.lichter, 2),
            demosaic_algorithm=demo,
            fbdd_noise_reduction=rawpy.FBDDNoiseReductionMode(
                _RAUSCHEN.get(opt.rauschen_raw, 0)),
            no_auto_bright=not opt.auto_helligkeit,
            auto_bright_thr=0.001,
            half_size=bool(schnell or (max_kante and max_kante <= 1600)),
        )
        if opt.weissabgleich == "tageslicht":
            kw["use_camera_wb"] = False
            kw["use_auto_wb"] = False
        if abs(opt.belichtung_raw) > 1e-3:
            kw["exp_shift"] = float(np.clip(2 ** opt.belichtung_raw, 0.25, 8.0))
            kw["exp_preserve_highlights"] = 0.8
        if opt.chromat_aberration:
            kw["chromatic_aberration"] = (0.9995, 1.0005)
        try:
            rgb = raw.postprocess(**kw)
        except Exception as e:  # z. B. ältere LibRaw ohne FBDD
            info.hinweise.append(f"RAW-Option ignoriert: {e}")
            kw.pop("fbdd_noise_reduction", None)
            kw.pop("chromatic_aberration", None)
            rgb = raw.postprocess(**kw)
        info.hoehe, info.breite = raw.sizes.height, raw.sizes.width
    img = rgb.astype(np.float32) / 65535.0
    if opt.objektivkorrektur != "aus":
        from .objektiv import korrigieren
        img, info.objektiv = korrigieren(img, pfad, opt)
    return _verkleinern(img, max_kante), info


def lade_bild(pfad: str, raw_opt: RawOptionen | None = None, max_kante=None,
              schnell=False):
    """Lädt ein Bild als float32-RGB (0…1) im sRGB-Farbraum."""
    if ist_raw(pfad):
        return lade_raw(pfad, raw_opt, max_kante, schnell)
    return lade_standard(pfad, max_kante)


def lade_vorschaubild(pfad: str, kante: int = 256) -> np.ndarray:
    """Schnelles Miniaturbild (uint8 RGB). Nutzt bei RAW das eingebettete JPEG."""
    if ist_raw(pfad):
        try:
            import rawpy
            with rawpy.imread(pfad) as raw:
                th = raw.extract_thumb()
                if th.format == rawpy.ThumbFormat.JPEG:
                    img = cv2.imdecode(np.frombuffer(th.data, np.uint8),
                                       cv2.IMREAD_COLOR)
                    img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
                else:
                    img = np.asarray(th.data)
                return (_verkleinern(img.astype(np.float32) / 255.0, kante) * 255
                        ).astype(np.uint8)
        except Exception:
            pass
        img, _ = lade_raw(pfad, max_kante=kante, schnell=True)
    else:
        img = cv2.imdecode(_lies_bytes(pfad), cv2.IMREAD_REDUCED_COLOR_4)
        if img is None:
            img, _ = lade_standard(pfad, kante)
        else:
            img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB).astype(np.float32) / 255
            img = _verkleinern(img, kante)
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)
