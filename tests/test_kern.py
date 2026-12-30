"""Grundlegende Tests:  python -m pytest tests"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from fotofeinschliff.core import anpassungen, analyse, automatik, verarbeitung  # noqa
from fotofeinschliff.core.lernen import Lernmodell  # noqa


def _bild(seed=0, hell=0.3):
    rng = np.random.default_rng(seed)
    y = np.linspace(0, 1, 200)[:, None, None]
    img = np.concatenate([np.full((200, 300, 1), hell), hell * (1 - y) * np.ones((200, 300, 1)),
                          np.full((200, 300, 1), hell * 1.2)], axis=2)
    return np.clip(img + rng.normal(0, 0.02, img.shape), 0, 1).astype(np.float32)


def test_neutral_veraendert_nichts():
    img = _bild()
    out = anpassungen.anwenden(img, anpassungen.Einstellungen())
    assert np.abs(out - img).max() < 1e-5


def test_eingang_bleibt_unveraendert():
    img = _bild()
    kopie = img.copy()
    e = anpassungen.Einstellungen(belichtung=1, kontrast=50, klarheit=40, dunst=30,
                                  rauschen=50, schaerfe=50, vignette=-50)
    anpassungen.anwenden(img, e)
    assert np.array_equal(img, kopie)


def test_belichtung_hellt_auf():
    img = _bild(hell=0.2)
    out = anpassungen.anwenden(img, anpassungen.Einstellungen(belichtung=1))
    assert out.mean() > img.mean() * 1.3


def test_automatik_hellt_dunkles_bild_auf():
    m = analyse.merkmale(_bild(hell=0.12))
    assert automatik.auto_einstellungen(m).belichtung > 0.3


def test_alle_stile_und_sw():
    m = analyse.merkmale(_bild())
    vs = verarbeitung.vorschlaege(m)
    assert {v.stil for v in vs} == set(automatik.STILE)
    sw = next(v for v in vs if v.stil == "Schwarzweiß")
    out = anpassungen.anwenden(_bild(), sw.einstellungen)
    assert np.abs(out[..., 0] - out[..., 1]).max() < 1e-5


def test_lernmodell_lernt_belichtung(tmp_path):
    lm = Lernmodell(str(tmp_path / "p.json"))
    for i in range(20):
        m = analyse.merkmale(_bild(i, hell=0.2 + 0.02 * i))
        vor = automatik.auto_einstellungen(m)
        nach = vor.kopie()
        nach.belichtung += 0.5          # Nutzer mag es immer heller
        lm.merken(m, vor, nach, "Lebendig")
    m = analyse.merkmale(_bild(99, hell=0.3))
    assert lm.vorhersage(m)["belichtung"] > 0.25
    assert lm.bevorzugter_stil("Stadt/Allgemein") == "Lebendig" or \
        lm.stil_rangliste(analyse.szene(m))[0][0] == "Lebendig"


def test_export_ist_nicht_destruktiv(tmp_path):
    from PIL import Image
    ein = tmp_path / "ein"
    ein.mkdir()
    quelle = ein / "foto.jpg"
    Image.fromarray((_bild() * 255).astype(np.uint8)).save(quelle)
    vorher = quelle.read_bytes()
    aus = tmp_path / "aus"
    z1 = verarbeitung.exportiere(str(quelle), str(aus),
                                 anpassungen.Einstellungen(belichtung=1))
    z2 = verarbeitung.exportiere(str(quelle), str(aus),
                                 anpassungen.Einstellungen(belichtung=1))
    assert quelle.read_bytes() == vorher
    assert z1 != z2 and os.path.exists(z1) and os.path.exists(z2)
    assert (aus / "Originalkopien" / "foto.jpg").exists()
    assert not list(aus.glob("*.json"))              # keine Rezeptdateien mehr
    with Image.open(z1) as im, Image.open(quelle) as orig:
        assert im.format == "JPEG" and im.size == orig.size      # immer Originalgröße
    # Ausgabe in den Ordner der Originale ist erlaubt – das Original bleibt unberührt
    z3 = verarbeitung.exportiere(str(quelle), str(ein), anpassungen.Einstellungen())
    assert os.path.dirname(z3) == str(ein) and quelle.read_bytes() == vorher


def test_parallelitaet_automatisch(monkeypatch):
    monkeypatch.setattr(verarbeitung.os, "cpu_count", lambda: 16)
    monkeypatch.setattr(verarbeitung, "arbeitsspeicher_gb", lambda: 32)
    assert verarbeitung.sinnvolle_parallelitaet(["a.jpg"] * 50) == 6
    assert verarbeitung.sinnvolle_parallelitaet(["a.nef"] * 50) == 6
    assert verarbeitung.sinnvolle_parallelitaet(["a.jpg"] * 2) == 2
    monkeypatch.setattr(verarbeitung, "arbeitsspeicher_gb", lambda: 8)
    assert verarbeitung.sinnvolle_parallelitaet(["a.jpg"] * 50) == 5
    assert verarbeitung.sinnvolle_parallelitaet(["a.nef"] * 50) == 2
    monkeypatch.setattr(verarbeitung.os, "cpu_count", lambda: 1)
    assert verarbeitung.sinnvolle_parallelitaet(["a.jpg"] * 50) == 1


# ------------------------------------------------------------ Objektivkorrektur
def _gitter(h=600, w=900):
    g = np.full((h, w, 3), 0.8, np.float32)
    g[:, ::60] = 0.1
    g[::60, :] = 0.1
    return g


def test_manuelle_verzeichnung_richtung():
    from fotofeinschliff.core import objektiv
    g = _gitter()
    tonne_behoben = objektiv.manuelle_verzeichnung(g, 50)   # zieht Ecken nach außen
    kissen_behoben = objektiv.manuelle_verzeichnung(g, -50)
    assert tonne_behoben.shape == g.shape
    assert not np.allclose(tonne_behoben, g) and not np.allclose(kissen_behoben, g)
    assert np.allclose(objektiv.manuelle_verzeichnung(g, 0), g)


def test_lensfun_profil_und_korrektur():
    from fotofeinschliff.core import objektiv
    if not objektiv.lensfun_verfuegbar():
        pytest.skip("lensfunpy nicht installiert")
    d = {"hersteller": "Canon", "kamera": "Canon EOS 5D Mark II",
         "objektiv": "EF24-105mm f/4L IS USM", "brennweite": 24, "blende": 8}
    kamera, obj, text = objektiv.finde_profil(d)
    assert obj is not None and "24-105" in text
    out = objektiv._profil_korrektur(_gitter(), kamera, obj, d, True, True, True)
    assert out.shape == (600, 900, 3) and np.isfinite(out).all()
    _, obj2, text2 = objektiv.finde_profil({"hersteller": "X", "kamera": "Y",
                                           "objektiv": ""})
    assert obj2 is None and "Kein Lensfun-Profil" in text2


def test_lernmodell_mit_naechsten_nachbarn(tmp_path):
    lm = Lernmodell(str(tmp_path / "p.json"))
    for i in range(45):
        m = analyse.merkmale(_bild(i, hell=0.15 + 0.01 * i))
        vor = automatik.auto_einstellungen(m)
        nach = vor.kopie()
        nach.kontrast += 20
        lm.merken(m, vor, nach, "Natürlich")
    d = lm.vorhersage(analyse.merkmale(_bild(7, hell=0.25)))
    assert lm._knn is not None and d["kontrast"] > 10


def test_pseudo_hdr():
    rng = np.random.default_rng(3)
    img = (rng.random((300, 400, 3)) * 0.3 + 0.35).astype(np.float32)
    img[150:] *= 0.15                                   # dunkle untere Hälfte
    aus = anpassungen.anwenden(img, anpassungen.Einstellungen(hdr=80))
    assert aus[150:].mean() > img[150:].mean() * 1.3   # Schatten deutlich heller
    assert aus[:150].mean() > img[:150].mean() * 0.85  # Lichter nicht stumpf
    # lokaler Kontrast (Details) steigt
    assert (aus[:150] - aus[:150].mean()).std() > (img[:150] - img[:150].mean()).std()
    assert np.isfinite(aus).all() and aus.max() <= 1.0
    # 0 = keine Wirkung
    assert np.allclose(anpassungen.anwenden(img, anpassungen.Einstellungen(hdr=0)), img)
