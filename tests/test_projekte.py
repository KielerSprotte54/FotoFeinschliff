"""Tests für Projekte:  python -m pytest tests"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


@pytest.fixture
def umgebung(tmp_path, monkeypatch):
    monkeypatch.setenv("FOTOFEINSCHLIFF_DATEN", str(tmp_path / "daten"))
    from PIL import Image
    pfade = []
    for ordner, name in (("a", "x.jpg"), ("b", "x.jpg"), ("b", "y.jpg")):
        d = tmp_path / ordner
        d.mkdir(exist_ok=True)
        p = d / name
        Image.fromarray((np.random.default_rng(len(pfade)).random((60, 90, 3)) * 255)
                        .astype("uint8")).save(p)
        pfade.append(str(p))
    return tmp_path, pfade


def test_fotos_aus_verschiedenen_ordnern(umgebung):
    from fotofeinschliff.core import projekt as pj
    tmp, pfade = umgebung
    p = pj.Projekt(name="Test", ausgabeordner=str(tmp / "aus"))
    assert p.hinzufuegen(pfade + [pfade[0], str(tmp / "fehlt.jpg"), str(tmp / "a")]) == pfade
    assert len(p.quellordner()) == 2
    assert p.entfernen([pfade[1]]) == 1
    assert os.path.exists(pfade[1])            # Datei bleibt erhalten
    assert [os.path.basename(f.pfad) for f in p.fotos] == ["x.jpg", "y.jpg"]


def test_speichern_laden_und_sicherung(umgebung):
    from fotofeinschliff.core import projekt as pj
    tmp, pfade = umgebung
    p = pj.Projekt(name="Kreta", ausgabeordner=str(tmp / "aus"))
    p.hinzufuegen(pfade)
    p.fotos[0].einstellungen = {"belichtung": 0.5}
    p.fotos[0].bearbeitet = True
    p.speichern()
    q = pj.Projekt.laden(p.datei)
    assert q.name == "Kreta" and len(q.fotos) == 3
    assert q.fotos[0].einstellungen_obj().belichtung == 0.5
    # Zwischensicherung verändert den gespeicherten Stand nicht
    q.fotos[0].einstellungen = {"belichtung": 1.5}
    q.sicherung_schreiben()
    assert pj.Projekt.laden(p.datei).fotos[0].einstellungen["belichtung"] == 0.5
    assert q.hat_sicherung()
    assert pj.Projekt.laden(p.datei, sicherung=True).fotos[0].einstellungen["belichtung"] == 1.5
    q.speichern()
    assert not q.hat_sicherung()
    assert [e["name"] for e in pj.alle_projekte()] == ["Kreta"]
    assert pj.eindeutiger_name("Kreta") == "Kreta (2)"
    pj.projekt_loeschen(p.datei)
    assert pj.alle_projekte() == [] and all(os.path.exists(x) for x in pfade)


def test_stapel_modus_projekt(umgebung):
    from fotofeinschliff.core import verarbeitung
    from fotofeinschliff.core.anpassungen import Einstellungen
    from fotofeinschliff.core.loader import RawOptionen
    tmp, pfade = umgebung
    aus = str(tmp / "aus")
    a = verarbeitung.Stapelauftrag(dateien=pfade, ausgabeordner=aus, modus="projekt",
                                   parallel=1)
    a.einzel[pfade[0]] = (Einstellungen(belichtung=1.2, schwarzweiss=True),
                          RawOptionen(), "Schwarzweiß")
    erg, fehler = verarbeitung.stapel(a)
    assert not fehler and len(erg) == 3
    namen = sorted(os.path.basename(e) for e in erg)
    assert namen == ["x_bearbeitet.jpg", "x_bearbeitet_2.jpg", "y_bearbeitet.jpg"]
    from PIL import Image

    def grau(datei):
        b = np.asarray(Image.open(datei).convert("RGB"), np.int16)
        return int(np.abs(b[..., 0] - b[..., 2]).max()) <= 2
    nach_name = {os.path.basename(e): e for e in erg}
    assert grau(nach_name["x_bearbeitet.jpg"])          # pfade[0]: Schwarzweiß
    assert not grau(nach_name["x_bearbeitet_2.jpg"])    # pfade[1]: Automatik
    # Ausgabe in einen der Quellordner ist erlaubt; nichts wird überschrieben
    vorher = {p: open(p, "rb").read() for p in pfade}
    erg2, fehler2 = verarbeitung.stapel(verarbeitung.Stapelauftrag(
        dateien=pfade, ausgabeordner=str(tmp / "b")))
    assert not fehler2 and len(erg2) == 3
    assert all(open(p, "rb").read() == v for p, v in vorher.items())
