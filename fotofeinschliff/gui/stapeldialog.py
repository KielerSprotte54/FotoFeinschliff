"""Dialoge für Export und Stapelverarbeitung."""
from __future__ import annotations

import os
import threading

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QComboBox, QSpinBox, QCheckBox, QLineEdit,
    QDialogButtonBox, QVBoxLayout, QLabel, QProgressBar, QPushButton,
    QRadioButton, QButtonGroup, QGroupBox, QHBoxLayout, QPlainTextEdit,
    QFileDialog, QMessageBox,
)

from ..core import verarbeitung
from ..core.automatik import STILE
from ..core.loader import RawOptionen
from ..core import geometrie


class ExportDialog(QDialog):
    def __init__(self, eltern, opt: verarbeitung.Exportoptionen, einzel=False):
        super().__init__(eltern)
        self.setWindowTitle("Exportoptionen")
        self.setWhatsThis("Legt Dateiformat, Qualität und Sicherheitsoptionen "
                          "für die gespeicherten Ergebnisse fest.")
        f = QFormLayout(self)
        self.fmt = QComboBox()
        self.fmt.addItem("JPEG (8 Bit, klein)", "jpg")
        self.fmt.addItem("TIFF (16 Bit, verlustfrei)", "tif")
        self.fmt.addItem("PNG (16 Bit, verlustfrei)", "png")
        self.fmt.setCurrentIndex(max(0, self.fmt.findData(opt.format)))
        self.q = QSpinBox()
        self.q.setRange(50, 100)
        self.q.setValue(opt.qualitaet)
        self.q.setToolTip("JPEG-Qualität. 90–95 ist sehr gut; 100 erzeugt große Dateien.")
        self.kante = QSpinBox()
        self.kante.setRange(0, 20000)
        self.kante.setSingleStep(500)
        self.kante.setValue(opt.max_kante)
        self.kante.setSpecialValueText("Originalgröße")
        self.kante.setToolTip("Längste Bildkante in Pixeln (z. B. 2048 für Web/Mail).")
        self.endung = QLineEdit(opt.endung)
        self.endung.setToolTip("Wird an den Dateinamen angehängt, z. B. "
                               "IMG_0001_bearbeitet.jpg")
        self.kopie = QCheckBox("Originale zuerst in »Originalkopien« kopieren und "
                               "nur mit der Kopie arbeiten")
        self.kopie.setChecked(opt.originalkopie)
        self.kopie.setToolTip("Empfohlen. Das Original wird nur einmal gelesen; alle "
                              "Arbeitsschritte laufen auf der Kopie im Ausgabeordner.")
        self.meta = QCheckBox("Metadaten (EXIF) übernehmen")
        self.meta.setChecked(opt.metadaten)
        self.rez = QCheckBox("Rezept (.fotofein.json) speichern")
        self.rez.setChecked(opt.rezept)
        self.rez.setToolTip("Speichert alle Einstellungen neben dem Ergebnis, damit "
                            "Sie es später exakt wiederholen oder anpassen können.")
        f.addRow("Format:", self.fmt)
        f.addRow("JPEG-Qualität:", self.q)
        f.addRow("Größe begrenzen:", self.kante)
        f.addRow("Namenszusatz:", self.endung)
        f.addRow(self.kopie)
        f.addRow(self.meta)
        f.addRow(self.rez)
        if einzel:
            bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            bb.accepted.connect(self.accept)
            bb.rejected.connect(self.reject)
            f.addRow(bb)

    def optionen(self) -> verarbeitung.Exportoptionen:
        return verarbeitung.Exportoptionen(
            format=self.fmt.currentData(), qualitaet=self.q.value(),
            max_kante=self.kante.value(), endung=self.endung.text() or "_bearbeitet",
            originalkopie=self.kopie.isChecked(), metadaten=self.meta.isChecked(),
            rezept=self.rez.isChecked())


class _StapelThread(QThread):
    fortschritt = Signal(int, int, str, str)
    fertig = Signal(list, list)

    def __init__(self, auftrag, lern):
        super().__init__()
        self.auftrag, self.lern = auftrag, lern
        self._stop = threading.Event()

    def run(self):
        erg, fehler = verarbeitung.stapel(
            self.auftrag, self.lern,
            lambda i, n, p, e: self.fortschritt.emit(i, n, p, e or ""),
            self._stop.is_set)
        self.fertig.emit(erg, fehler)

    def stop(self):
        self._stop.set()


class StapelDialog(QDialog):
    def __init__(self, eltern, alle, ausgewaehlt, ausgabe, export_opt, lern, aktuell,
                 fotos=None):
        super().__init__(eltern)
        self.setWindowTitle("Stapelverarbeitung")
        self.resize(640, 640)
        self.alle, self.ausgewaehlt, self.lern, self.aktuell = \
            alle, ausgewaehlt, lern, aktuell
        self.fotos = fotos or {}       # Bearbeitungsstand je Foto (Projekt)
        lay = QVBoxLayout(self)

        box = QGroupBox("Welche Fotos?")
        bl = QVBoxLayout(box)
        self.r_alle = QRadioButton(f"Alle Fotos im Projekt ({len(alle)})")
        self.r_ausw = QRadioButton(f"Nur ausgewählte Fotos ({len(ausgewaehlt)})")
        self.r_offen = QRadioButton("Nur noch nicht übernommene Fotos")
        (self.r_ausw if len(ausgewaehlt) > 1 else self.r_alle).setChecked(True)
        self.r_ausw.setEnabled(len(ausgewaehlt) > 0)
        for r in (self.r_alle, self.r_ausw, self.r_offen):
            bl.addWidget(r)
        lay.addWidget(box)

        box = QGroupBox("Wie bearbeiten?")
        bl = QVBoxLayout(box)
        self.modus = QButtonGroup(self)
        hinweise = {
            "projekt": "Für jedes Foto gilt sein Stand im Projekt: Fotos, die Sie "
                       "bearbeitet oder übernommen haben, werden genau so exportiert. "
                       "Alle übrigen erhalten Automatik + Gelerntes.",
            "gelernt": "Jedes Foto wird analysiert. Es erhält die Automatik-"
                       "Korrektur, Ihren laut Lernprofil bevorzugten Stil für die "
                       "erkannte Szene und Ihre gelernten Feinkorrekturen.",
            "stil": "Alle Fotos erhalten die Automatik-Korrektur plus den unten "
                    "gewählten Stil (und gelernte Feinkorrekturen).",
            "einstellungen": "Die Reglerwerte des aktuell geöffneten Fotos werden "
                             "1:1 auf alle Fotos übertragen (gut für Serien mit "
                             "gleichem Licht).",
            "relativ": "Ihre Änderungen am aktuellen Foto (gegenüber dessen "
                       "Automatik) werden auf die Automatik jedes anderen Fotos "
                       "aufgerechnet. Ideal für Serien mit wechselndem Licht.",
            "varianten": "Für jedes Foto werden alle Stil-Varianten in Unterordner "
                         "exportiert. So können Sie später in Ruhe auswählen.",
        }
        for i, (k, t) in enumerate(verarbeitung.MODI.items()):
            r = QRadioButton(t)
            r.setToolTip(hinweise[k])
            r.setProperty("modus", k)
            self.modus.addButton(r, i)
            bl.addWidget(r)
            if k == "projekt":
                r.setChecked(True)
            if k in ("einstellungen", "relativ") and not (aktuell and aktuell.einstellungen):
                r.setEnabled(False)
        zeile = QHBoxLayout()
        zeile.addWidget(QLabel("Stil:"))
        self.stil = QComboBox()
        self.stil.addItems(list(STILE))
        zeile.addWidget(self.stil)
        zeile.addStretch()
        bl.addLayout(zeile)
        self.erklaerung = QLabel(hinweise["projekt"])
        self.erklaerung.setWordWrap(True)
        self.erklaerung.setStyleSheet("color:#555;")
        bl.addWidget(self.erklaerung)
        self.modus.buttonClicked.connect(
            lambda b: self.erklaerung.setText(hinweise[b.property("modus")]))
        lay.addWidget(box)

        box = QGroupBox("Ausgabe")
        bl = QVBoxLayout(box)
        zeile = QHBoxLayout()
        self.ziel = QLineEdit(ausgabe)
        knopf = QPushButton("…")
        knopf.clicked.connect(self._ziel_waehlen)
        zeile.addWidget(QLabel("Ordner:"))
        zeile.addWidget(self.ziel)
        zeile.addWidget(knopf)
        bl.addLayout(zeile)
        self.export = ExportDialog(self, export_opt)
        bl.addWidget(self.export)
        zeile = QHBoxLayout()
        zeile.addWidget(QLabel("Seitenverhältnis für alle Fotos:"))
        self.sv = QComboBox()
        self.sv.addItem("wie je Foto eingestellt", "")
        for name in geometrie.FORMATE:
            if name != "Frei":
                self.sv.addItem(name, name)
        self.sv.setToolTip("Schneidet alle Fotos auf dieses Format zu, z. B. 16:9 für "
                           "eine Diaschau am Fernseher. Fotos mit eigenem Zuschnitt "
                           "behalten dessen Mitte; alle übrigen werden mittig "
                           "zugeschnitten.")
        self.sv_ausr = QComboBox()
        for k, t in geometrie.AUSRICHTUNGEN.items():
            self.sv_ausr.addItem(t, k)
        self.sv_ausr.setEnabled(False)
        self.sv.currentIndexChanged.connect(
            lambda _: self.sv_ausr.setEnabled(bool(self.sv.currentData())))
        zeile.addWidget(self.sv)
        zeile.addWidget(self.sv_ausr)
        zeile.addStretch()
        bl.addLayout(zeile)
        zeile = QHBoxLayout()
        zeile.addWidget(QLabel("Gleichzeitig bearbeiten:"))
        self.parallel = QSpinBox()
        self.parallel.setRange(1, max(1, (os.cpu_count() or 2)))
        self.parallel.setValue(min(2, self.parallel.maximum()))
        self.parallel.setToolTip("Mehr = schneller, braucht aber mehr Arbeitsspeicher "
                                 "(bei RAW ca. 1 GB je Foto).")
        zeile.addWidget(self.parallel)
        zeile.addStretch()
        bl.addLayout(zeile)
        lay.addWidget(box)

        self.balken = QProgressBar()
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(2000)
        lay.addWidget(self.balken)
        lay.addWidget(self.log, 1)
        zeile = QHBoxLayout()
        self.start = QPushButton("Start")
        self.start.setDefault(True)
        self.start.clicked.connect(self._start)
        self.abbruch = QPushButton("Schließen")
        self.abbruch.clicked.connect(self._abbrechen)
        zeile.addStretch()
        zeile.addWidget(self.start)
        zeile.addWidget(self.abbruch)
        lay.addLayout(zeile)
        self.thread = None

    def _ziel_waehlen(self):
        d = QFileDialog.getExistingDirectory(self, "Ausgabeordner", self.ziel.text())
        if d:
            self.ziel.setText(d)

    def _dateien(self):
        if self.r_ausw.isChecked():
            return list(self.ausgewaehlt)
        if self.r_offen.isChecked():
            fotos = self.fotos
            return [p for p in self.alle if not fotos[p].uebernommen]
        return list(self.alle)

    def _start(self):
        dateien = self._dateien()
        if not dateien:
            QMessageBox.information(self, "Stapel", "Keine Fotos ausgewählt.")
            return
        modus = self.modus.checkedButton().property("modus")
        a = verarbeitung.Stapelauftrag(
            dateien=dateien, ausgabeordner=self.ziel.text(), modus=modus,
            stil=self.stil.currentText(), export=self.export.optionen(),
            parallel=self.parallel.value(), raw=RawOptionen(),
            format_erzwingen=self.sv.currentData() or "",
            ausrichtung_erzwingen=self.sv_ausr.currentData())
        if modus == "projekt":
            for p in dateien:
                z = self.fotos.get(p)
                if z and (z.bearbeitet or z.uebernommen) and z.einstellungen:
                    a.einzel[p] = (z.einstellungen.kopie(), z.raw_opt,
                                   verarbeitung.stilname(z.stil) if z.stil else "")
        if modus in ("einstellungen", "relativ"):
            a.einstellungen = self.aktuell.einstellungen.kopie()
            a.referenz = next((v.einstellungen for v in self.aktuell.vorschlaege
                               if v.stil == "Natürlich"), None)
            a.raw = self.aktuell.raw_opt
        try:
            verarbeitung.pruefe_ausgabeordner(os.path.dirname(dateien[0]),
                                              a.ausgabeordner)
        except ValueError as e:
            QMessageBox.warning(self, "Ausgabeordner", str(e))
            return
        self.balken.setRange(0, len(dateien))
        self.balken.setValue(0)
        self.log.appendPlainText(f"Starte: {len(dateien)} Fotos – "
                                 f"{verarbeitung.MODI[modus]}")
        self.start.setEnabled(False)
        self.abbruch.setText("Abbrechen")
        eltern = self.parent()
        if hasattr(eltern, "export_opt"):
            eltern.export_opt = a.export
            eltern._export_opt_speichern()
        self.thread = _StapelThread(a, self.lern)
        self.thread.fortschritt.connect(self._fort)
        self.thread.fertig.connect(self._fertig)
        self.thread.start()

    def _fort(self, i, n, p, fehler):
        self.balken.setValue(i)
        self.log.appendPlainText(f"[{i}/{n}] {os.path.basename(p)}"
                                 + (f"  FEHLER: {fehler}" if fehler else "  ✔"))

    def _fertig(self, erg, fehler):
        self.log.appendPlainText(f"\nFertig: {len(erg)} Dateien erzeugt, "
                                 f"{len(fehler)} Fehler. Ein Protokoll liegt im "
                                 f"Ausgabeordner (Protokoll.txt).")
        self.start.setEnabled(True)
        self.abbruch.setText("Schließen")
        self.thread = None

    def _abbrechen(self):
        if self.thread:
            self.thread.stop()
            self.log.appendPlainText("Abbruch angefordert – laufende Fotos werden "
                                     "noch fertiggestellt …")
        else:
            self.accept()

    def closeEvent(self, e):
        if self.thread:
            self.thread.stop()
            self.thread.wait()
        super().closeEvent(e)
