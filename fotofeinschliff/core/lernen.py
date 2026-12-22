"""Selbstlernendes Präferenzmodell.

Jedes Mal, wenn Sie ein Foto mit "Übernehmen" bestätigen, merkt sich das
Programm
  * die Bildmerkmale (Helligkeit, Farbe, Szene, Gesichter …),
  * welchen Stil Sie gewählt haben und
  * wie Sie die Regler gegenüber dem Vorschlag verändert haben.

Daraus lernt es zwei Dinge:
  1. Stil-Vorlieben je Szene (Häufigkeitsmodell mit Glättung).
  2. Ihre typischen Reglerkorrekturen in Abhängigkeit vom Bildinhalt
     (gewichtete Ridge-Regression; ab 40 Beispielen zusätzlich ein
     k-Nächste-Nachbarn-Modell).
Neuere Entscheidungen zählen stärker als ältere, damit sich das Modell an
veränderte Vorlieben anpasst. Alle Daten bleiben lokal auf Ihrem Rechner.
"""
from __future__ import annotations

import json
import os
import time

import numpy as np

from .anpassungen import Einstellungen, NUMERISCHE, begrenzen
from .analyse import MERKMAL_NAMEN, vektor, szene as szene_von
from .automatik import STILE


def datenordner() -> str:
    basis = os.environ.get("APPDATA") or os.path.expanduser("~")
    name = "FotoFeinschliff" if os.environ.get("APPDATA") else ".fotofeinschliff"
    pfad = os.environ.get("FOTOFEINSCHLIFF_DATEN") or os.path.join(basis, name)
    os.makedirs(pfad, exist_ok=True)
    return pfad


class Lernmodell:
    MIN_BEISPIELE = 5
    HALBWERTSZEIT = 150  # Anzahl Beispiele, nach denen ein Beispiel halb zählt

    def __init__(self, pfad: str | None = None):
        self.pfad = pfad or os.path.join(datenordner(), "lernprofil.json")
        self.beispiele: list[dict] = []
        self.aktiv = True
        self._modell = None
        self._knn = None
        self.laden()

    # ------------------------------------------------------------ Speicher
    def laden(self):
        if os.path.exists(self.pfad):
            try:
                with open(self.pfad, encoding="utf-8") as f:
                    d = json.load(f)
                self.beispiele = d.get("beispiele", [])
                self.aktiv = d.get("aktiv", True)
            except Exception:
                self.beispiele = []
        self._modell = None

    def speichern(self):
        tmp = self.pfad + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "aktiv": self.aktiv,
                       "merkmale": MERKMAL_NAMEN,
                       "beispiele": self.beispiele}, f)
        os.replace(tmp, self.pfad)

    def zuruecksetzen(self):
        self.beispiele = []
        self._modell = None
        self.speichern()

    def exportieren(self, ziel: str):
        with open(ziel, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "beispiele": self.beispiele}, f, indent=1)

    def importieren(self, quelle: str, zusammenfuehren=True):
        with open(quelle, encoding="utf-8") as f:
            neu = json.load(f).get("beispiele", [])
        self.beispiele = (self.beispiele + neu) if zusammenfuehren else neu
        self._modell = None
        self.speichern()

    # ------------------------------------------------------------ Lernen
    def merken(self, m: dict, vorschlag: Einstellungen, ergebnis: Einstellungen,
               stil: str):
        """Speichert eine Nutzerentscheidung als Lernbeispiel."""
        if not self.aktiv:
            return
        delta = {k: float(getattr(ergebnis, k) - getattr(vorschlag, k))
                 for k in NUMERISCHE}
        self.beispiele.append({
            "x": vektor(m).tolist(), "delta": delta, "stil": stil,
            "szene": szene_von(m), "zeit": time.time(),
        })
        self._modell = None
        self.speichern()

    @property
    def anzahl(self):
        return len(self.beispiele)

    def _trainieren(self):
        n = len(self.beispiele)
        if n < self.MIN_BEISPIELE:
            self._modell = None
            return
        X = np.array([b["x"] for b in self.beispiele], float)
        Y = np.array([[b["delta"].get(k, 0.0) for k in NUMERISCHE]
                      for b in self.beispiele], float)
        alter = np.arange(n)[::-1]
        gew = 0.5 ** (alter / self.HALBWERTSZEIT)
        mu, sd = X.mean(0), X.std(0) + 1e-6
        Z = (X - mu) / sd
        Z1 = np.hstack([Z, np.ones((n, 1))])
        D = gew[:, None]
        lam = 3.0 * np.eye(Z1.shape[1])
        lam[-1, -1] = 1e-3  # Achsenabschnitt kaum bestrafen
        W = np.linalg.solve(Z1.T @ (Z1 * D) + lam, Z1.T @ (Y * D))
        self._modell = (mu, sd, W)
        self._knn = None
        if n >= 40:
            self._knn = (Z, Y)   # k-Nächste-Nachbarn: Trainingsdaten merken

    def _knn_vorhersage(self, z, k=7):
        """Distanzgewichtetes Mittel der k ähnlichsten gelernten Fotos."""
        Z, Y = self._knn
        d = np.sqrt(((Z - z) ** 2).sum(axis=1))
        idx = np.argsort(d)[:min(k, len(d))]
        if d[idx[0]] < 1e-9:          # identisches Foto schon gelernt
            return Y[idx[0]]
        w = 1.0 / d[idx]
        return (Y[idx] * w[:, None]).sum(axis=0) / w.sum()

    def vorhersage(self, m: dict) -> dict:
        """Erwartete Reglerkorrektur (Delta) für ein neues Bild."""
        if not self.aktiv:
            return {}
        if self._modell is None:
            self._trainieren()
        if self._modell is None:
            return {}
        mu, sd, W = self._modell
        z = (vektor(m) - mu) / sd
        y = np.append(z, 1.0) @ W
        if self._knn is not None:
            y = 0.5 * y + 0.5 * self._knn_vorhersage(z)
        vertrauen = self.anzahl / (self.anzahl + 10)
        return {k: float(v * vertrauen) for k, v in zip(NUMERISCHE, y)}

    def stil_rangliste(self, sz: str) -> list[tuple[str, float]]:
        """Stile nach Wahrscheinlichkeit, dass Sie sie für diese Szene wählen."""
        stile = list(STILE)
        punkte = {s: 1.0 for s in stile}           # Glättung
        punkte["Natürlich"] += 0.5                  # leichte Startvorliebe
        n = len(self.beispiele)
        for i, b in enumerate(self.beispiele):
            if b["stil"] not in punkte:
                continue
            w = 0.5 ** ((n - 1 - i) / self.HALBWERTSZEIT)
            punkte[b["stil"]] += w * (3.0 if b["szene"] == sz else 0.7)
        summe = sum(punkte.values())
        return sorted(((s, p / summe) for s, p in punkte.items()),
                      key=lambda t: -t[1])

    def bevorzugter_stil(self, sz: str) -> str:
        return self.stil_rangliste(sz)[0][0]

    def anwenden(self, basis: Einstellungen, m: dict) -> Einstellungen:
        e = basis.kopie()
        for k, v in self.vorhersage(m).items():
            setattr(e, k, getattr(e, k) + v)
        return begrenzen(e)

    def statistik(self) -> dict:
        from collections import Counter
        return {
            "beispiele": self.anzahl,
            "aktiv": self.aktiv,
            "stile": dict(Counter(b["stil"] for b in self.beispiele)),
            "szenen": dict(Counter(b["szene"] for b in self.beispiele)),
            "modell_bereit": self.anzahl >= self.MIN_BEISPIELE,
        }
