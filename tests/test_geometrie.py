"""Tests für Zuschnitt, Seitenverhältnis und Gerade-Richten."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from fotofeinschliff.core import geometrie, anpassungen  # noqa: E402
from fotofeinschliff.core.anpassungen import Einstellungen  # noqa: E402


def _bild(h=400, w=600):
    return np.random.default_rng(0).random((h, w, 3)).astype(np.float32)


def test_ohne_zuschnitt_unveraendert():
    img = _bild()
    assert anpassungen.anwenden(img, Einstellungen()).shape == img.shape


def test_format_16_9_quer_und_hoch():
    e = Einstellungen(zuschnitt_format="16:9 (Bildschirm/TV)")
    out = anpassungen.anwenden(_bild(400, 600), e)
    assert abs(out.shape[1] / out.shape[0] - 16 / 9) < 0.01 and out.shape[1] == 600
    # Hochformatfoto: automatisch 9:16
    out = anpassungen.anwenden(_bild(600, 400), e)
    assert abs(out.shape[0] / out.shape[1] - 16 / 9) < 0.01
    # erzwungenes Querformat auf Hochformatfoto
    e.zuschnitt_ausrichtung = "quer"
    out = anpassungen.anwenden(_bild(600, 400), e)
    assert abs(out.shape[1] / out.shape[0] - 16 / 9) < 0.01


def test_freier_zuschnitt_und_unpassender_rahmen():
    e = Einstellungen(zuschnitt_format="Frei", zuschnitt=[0.1, 0.2, 0.5, 0.5])
    out = anpassungen.anwenden(_bild(400, 600), e)
    assert out.shape[:2] == (200, 300)
    # Rahmen passt nicht zu 1:1 -> mittig um denselben Mittelpunkt korrigiert
    e.zuschnitt_format = "1:1 (Quadrat)"
    x, y, b, h = geometrie.rahmen(e, 600, 400)
    assert abs(b * 600 - h * 400) < 1.5
    assert 0 <= x <= 1 - b and 0 <= y <= 1 - h


def test_gerade_richten_ohne_leere_ecken():
    img = np.ones((300, 450, 3), np.float32)
    out = geometrie.drehen(img, 7.5)
    assert out.shape == img.shape and out.min() > 0.99   # Ecken gefüllt


def test_formatname_und_ausgabegroesse():
    assert geometrie.format_name("16:9") == "16:9 (Bildschirm/TV)"
    e = Einstellungen(zuschnitt_format=geometrie.format_name("1:1"))
    assert geometrie.ausgabegroesse(e, 6000, 4000) == (4000, 4000)


def test_speichern_laden():
    e = Einstellungen(zuschnitt_format="Frei", zuschnitt=[0.1, 0.1, 0.5, 0.4], drehung=2.5)
    e2 = Einstellungen.from_dict(e.to_dict())
    assert e2.zuschnitt == [0.1, 0.1, 0.5, 0.4] and e2.drehung == 2.5
    assert e2.kopie().zuschnitt is not e2.zuschnitt
