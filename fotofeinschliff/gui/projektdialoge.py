"""Dialoge rund um Projekte: Neues Projekt, Projekt öffnen, Fotos auswählen."""
from __future__ import annotations

import datetime as _dt
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLineEdit, QPushButton,
    QListWidget, QListWidgetItem, QLabel, QDialogButtonBox, QFileDialog,
    QMessageBox, QTreeWidget, QTreeWidgetItem, QAbstractItemView, QHeaderView,
)

from ..core import projekt as pj
from ..core.loader import ALLE_EXT
from ..core.verarbeitung import dateien_im_ordner, AUSGABE_NAMEN

FILTER = "Fotos (" + " ".join(f"*{e} *{e.upper()}" for e in sorted(ALLE_EXT)) + \
    ");;Alle Dateien (*)"


def fotos_waehlen(eltern, startordner="") -> list[str]:
    """Dateiauswahl für einzelne Fotos (Mehrfachauswahl mit Strg/Umschalt)."""
    dateien, _ = QFileDialog.getOpenFileNames(eltern, "Fotos hinzufügen",
                                              startordner, FILTER)
    return dateien


def ordner_waehlen(eltern, startordner="") -> list[str]:
    """Ordner wählen; fragt bei Unterordnern, ob sie einbezogen werden sollen."""
    d = QFileDialog.getExistingDirectory(eltern, "Ordner mit Fotos hinzufügen",
                                         startordner)
    if not d:
        return []
    mit_unter = False
    try:
        hat_unter = any(e.is_dir() and e.name not in AUSGABE_NAMEN
                        for e in os.scandir(d))
    except OSError:
        hat_unter = False
    if hat_unter:
        mit_unter = QMessageBox.question(
            eltern, "Unterordner",
            f"Der Ordner »{os.path.basename(d)}« enthält Unterordner.\n"
            "Sollen auch die Fotos aus den Unterordnern hinzugefügt werden?"
        ) == QMessageBox.Yes
    return dateien_im_ordner(d, mit_unter)


class NeuesProjektDialog(QDialog):
    """Name, Ausgabeordner und Fotos aus beliebig vielen Ordnern."""

    def __init__(self, eltern, startordner=""):
        super().__init__(eltern)
        self.setWindowTitle("Neues Projekt")
        self.resize(720, 560)
        self.startordner = startordner
        self.pfade: list[str] = []
        lay = QVBoxLayout(self)
        form = QFormLayout()
        heute = _dt.date.today().strftime("%d.%m.%Y")
        self.name = QLineEdit(pj.eindeutiger_name(f"Projekt {heute}"))
        self.name.setToolTip("Unter diesem Namen finden Sie das Projekt später wieder, "
                             "z. B. »Kreta 2026«.")
        self.name.textEdited.connect(self._name_geaendert)
        form.addRow("Name:", self.name)
        zeile = QHBoxLayout()
        self.ausgabe = QLineEdit(pj.standard_ausgabe(self.name.text()))
        self.ausgabe.setToolTip("Hier landen die bearbeiteten Fotos. Der Ordner darf "
                                "keiner der Ordner mit Originalen sein.")
        self._ausgabe_angepasst = False
        self.ausgabe.textEdited.connect(lambda _: setattr(self, "_ausgabe_angepasst", True))
        knopf = QPushButton("…")
        knopf.setFixedWidth(32)
        knopf.clicked.connect(self._ausgabe_waehlen)
        zeile.addWidget(self.ausgabe)
        zeile.addWidget(knopf)
        form.addRow("Ausgabeordner:", zeile)
        lay.addLayout(form)

        lay.addWidget(QLabel("<b>Fotos</b> – aus beliebig vielen Ordnern. Sie können "
                             "auch Dateien oder Ordner in diese Liste ziehen."))
        self.liste = QListWidget()
        self.liste.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.liste.setAcceptDrops(True)
        self.liste.dragEnterEvent = self._drag
        self.liste.dragMoveEvent = self._drag
        self.liste.dropEvent = self._drop
        lay.addWidget(self.liste, 1)
        zeile = QHBoxLayout()
        b1 = QPushButton("+ Fotos …")
        b1.clicked.connect(lambda: self._hinzu(fotos_waehlen(self, self.startordner)))
        b2 = QPushButton("+ Ordner …")
        b2.clicked.connect(lambda: self._hinzu(ordner_waehlen(self, self.startordner)))
        b3 = QPushButton("− Entfernen")
        b3.clicked.connect(self._entfernen)
        self.zaehler = QLabel("0 Fotos")
        for b in (b1, b2, b3):
            zeile.addWidget(b)
        zeile.addStretch()
        zeile.addWidget(self.zaehler)
        lay.addLayout(zeile)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Projekt anlegen")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _name_geaendert(self, t):
        if not self._ausgabe_angepasst:
            self.ausgabe.setText(pj.standard_ausgabe(t or "Projekt"))

    def _ausgabe_waehlen(self):
        d = QFileDialog.getExistingDirectory(self, "Ausgabeordner", self.ausgabe.text())
        if d:
            self.ausgabe.setText(d)
            self._ausgabe_angepasst = True

    def _hinzu(self, pfade):
        bekannt = {os.path.normcase(p) for p in self.pfade}
        for p in pfade:
            p = os.path.abspath(p)
            if os.path.normcase(p) in bekannt:
                continue
            bekannt.add(os.path.normcase(p))
            self.pfade.append(p)
            it = QListWidgetItem(p)
            self.liste.addItem(it)
            self.startordner = os.path.dirname(p)
        self.zaehler.setText(f"{len(self.pfade)} Fotos aus "
                             f"{len({os.path.dirname(p) for p in self.pfade})} Ordner(n)")

    def _entfernen(self):
        weg = {it.text() for it in self.liste.selectedItems()}
        self.pfade = [p for p in self.pfade if p not in weg]
        for it in self.liste.selectedItems():
            self.liste.takeItem(self.liste.row(it))
        self._hinzu([])

    def _drag(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def _drop(self, e):
        self._hinzu(pfade_aus_drop(e.mimeData().urls(), self))

    def _ok(self):
        aus = os.path.abspath(self.ausgabe.text().strip())
        quellen = {os.path.normcase(os.path.dirname(p)) for p in self.pfade}
        if os.path.normcase(aus) in quellen:
            QMessageBox.warning(self, "Ausgabeordner",
                                "Der Ausgabeordner ist zugleich ein Ordner mit "
                                "Originalen. Bitte einen eigenen Ordner wählen.")
            return
        if not self.name.text().strip():
            QMessageBox.warning(self, "Name", "Bitte einen Projektnamen eingeben.")
            return
        self.accept()

    def projekt(self) -> pj.Projekt:
        p = pj.Projekt(name=self.name.text().strip(),
                       ausgabeordner=os.path.abspath(self.ausgabe.text().strip()))
        p.hinzufuegen(self.pfade)
        return p


def pfade_aus_drop(urls, eltern) -> list[str]:
    """Abgelegte Dateien und Ordner in Fotopfade umwandeln."""
    pfade = []
    for u in urls:
        p = u.toLocalFile()
        if not p:
            continue
        if os.path.isdir(p):
            mit_unter = any(e.is_dir() and e.name not in AUSGABE_NAMEN
                            for e in os.scandir(p)) and QMessageBox.question(
                eltern, "Unterordner",
                f"Auch Fotos aus den Unterordnern von »{os.path.basename(p)}« "
                "hinzufügen?") == QMessageBox.Yes
            pfade += dateien_im_ordner(p, mit_unter)
        else:
            pfade.append(p)
    return pfade


class ProjektOeffnenDialog(QDialog):
    """Liste der gespeicherten Projekte: öffnen, umbenennen, löschen."""

    def __init__(self, eltern, offene_dateien=()):
        super().__init__(eltern)
        self.setWindowTitle("Projekt öffnen")
        self.resize(760, 460)
        self.offene = {os.path.normcase(d) for d in offene_dateien}
        self.gewaehlt: list[str] = []
        lay = QVBoxLayout(self)
        self.baum = QTreeWidget()
        self.baum.setHeaderLabels(["Projekt", "Fotos", "bearbeitet", "zuletzt geändert",
                                   "Ausgabeordner"])
        self.baum.setRootIsDecorated(False)
        self.baum.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.baum.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.baum.itemDoubleClicked.connect(lambda *_: self._oeffnen())
        lay.addWidget(self.baum, 1)
        zeile = QHBoxLayout()
        b_datei = QPushButton("Projektdatei von anderswo …")
        b_datei.setToolTip("Eine .ffprojekt-Datei öffnen, z. B. von einem anderen Rechner.")
        b_datei.clicked.connect(self._datei)
        b_loeschen = QPushButton("Löschen …")
        b_loeschen.setToolTip("Löscht nur das Projekt (die Liste und den "
                              "Bearbeitungsstand), niemals Ihre Fotos.")
        b_loeschen.clicked.connect(self._loeschen)
        zeile.addWidget(b_datei)
        zeile.addWidget(b_loeschen)
        zeile.addStretch()
        b_ok = QPushButton("Öffnen")
        b_ok.setDefault(True)
        b_ok.clicked.connect(self._oeffnen)
        b_ab = QPushButton("Abbrechen")
        b_ab.clicked.connect(self.reject)
        zeile.addWidget(b_ok)
        zeile.addWidget(b_ab)
        lay.addLayout(zeile)
        self._fuellen()

    def _fuellen(self):
        self.baum.clear()
        for e in pj.alle_projekte():
            try:
                zeit = _dt.datetime.fromisoformat(e["geaendert"]).strftime("%d.%m.%Y %H:%M")
            except Exception:
                zeit = e["geaendert"]
            name = e["name"] + ("   (geöffnet)" if os.path.normcase(e["datei"])
                                in self.offene else "")
            it = QTreeWidgetItem([name, str(e["fotos"]), str(e["bearbeitet"]), zeit,
                                  e["ausgabe"]])
            it.setData(0, Qt.UserRole, e["datei"])
            it.setTextAlignment(1, Qt.AlignRight)
            it.setTextAlignment(2, Qt.AlignRight)
            self.baum.addTopLevelItem(it)
        if self.baum.topLevelItemCount():
            self.baum.setCurrentItem(self.baum.topLevelItem(0))

    def _oeffnen(self):
        self.gewaehlt = [it.data(0, Qt.UserRole) for it in self.baum.selectedItems()]
        if self.gewaehlt:
            self.accept()

    def _datei(self):
        p, _ = QFileDialog.getOpenFileName(self, "Projektdatei öffnen", "",
                                           "FotoFeinschliff-Projekte (*.ffprojekt)")
        if p:
            self.gewaehlt = [p]
            self.accept()

    def _loeschen(self):
        its = self.baum.selectedItems()
        if not its:
            return
        offen = [it for it in its if os.path.normcase(it.data(0, Qt.UserRole)) in self.offene]
        if offen:
            QMessageBox.information(self, "Löschen", "Geöffnete Projekte bitte zuerst "
                                    "schließen.")
            return
        namen = "\n".join("• " + it.text(0) for it in its)
        if QMessageBox.question(
                self, "Projekte löschen",
                f"Diese Projekte endgültig löschen?\n\n{namen}\n\nIhre Fotos und "
                "bereits exportierten Ergebnisse bleiben erhalten; verloren geht nur "
                "die Fotoliste mit dem Bearbeitungsstand.") == QMessageBox.Yes:
            for it in its:
                pj.projekt_loeschen(it.data(0, Qt.UserRole))
            self._fuellen()
