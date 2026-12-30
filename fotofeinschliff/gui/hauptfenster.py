"""Grafische Oberfläche (PySide6 / Qt)."""
from __future__ import annotations

import json
import os
import sys
import traceback

import numpy as np
from PySide6.QtCore import (Qt, QObject, QRunnable, QThreadPool, Signal, QTimer,
                            QSize, QSettings, QUrl)
from PySide6.QtGui import (QAction, QImage, QPixmap, QIcon, QKeySequence, QShortcut,
                           QDesktopServices, QColor, QBrush)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QListWidget, QListWidgetItem,
    QSplitter, QVBoxLayout, QHBoxLayout, QGridLayout, QPushButton, QSlider,
    QScrollArea, QGroupBox, QComboBox, QCheckBox, QFileDialog, QMessageBox,
    QWhatsThis, QAbstractItemView, QToolButton,
    QTabWidget, QStackedWidget, QInputDialog, QMenu,
)

from ..core import analyse, anpassungen, verarbeitung
from ..core import projekt as pj
from ..core import geometrie
from ..core.anpassungen import Einstellungen, BEREICHE
from ..core.lernen import Lernmodell
from ..core.loader import (lade_bild, lade_vorschaubild, ist_raw, RawOptionen)
from .hilfe import HilfeDialog, ERKLAERUNGEN, zeige_kurzanleitung
from .stapeldialog import StapelDialog
from .vergleich import VergleichsAnsicht, MODI as ANSICHTEN
from .projektdialoge import (NeuesProjektDialog, ProjektOeffnenDialog, fotos_waehlen,
                             ordner_waehlen, pfade_aus_drop)

VORSCHAU_KANTE = 1400
VARIANTE_KANTE = 220
VORSCHAU_CACHE = 8          # so viele Vorschaubilder je Projekt im Speicher halten
SICHERUNG_MS = 60_000       # Zwischensicherung offener Projekte jede Minute


# --------------------------------------------------------------- Hilfsfunktionen
def zu_pixmap(img) -> QPixmap:
    if img.dtype != np.uint8:
        img = (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)
    img = np.ascontiguousarray(img)
    h, w = img.shape[:2]
    q = QImage(img.data, w, h, 3 * w, QImage.Format_RGB888)
    return QPixmap.fromImage(q.copy())


class _Signale(QObject):
    fertig = Signal(object)
    fehler = Signal(str)


class Aufgabe(QRunnable):
    """Führt eine Funktion im Hintergrund aus."""

    def __init__(self, fn, *args):
        super().__init__()
        self.fn, self.args = fn, args
        self.signale = _Signale()

    def run(self):
        try:
            erg = self.fn(*self.args)
        except Exception:
            try:
                self.signale.fehler.emit(traceback.format_exc())
            except RuntimeError:
                pass        # Fenster/Projekt wurde inzwischen geschlossen
            return
        try:
            self.signale.fertig.emit(erg)
        except RuntimeError:
            pass            # Fenster/Projekt wurde inzwischen geschlossen


class FotoZustand:
    """Bearbeitungsstand eines Fotos im Speicher (wird im Projekt gesichert)."""

    @classmethod
    def aus_eintrag(cls, e: pj.FotoEintrag) -> "FotoZustand":
        z = cls(e.pfad)
        z.raw_opt = e.raw_obj()
        z.einstellungen = e.einstellungen_obj()
        z.vorschlag_basis = (Einstellungen.from_dict(e.vorschlag_basis)
                             if e.vorschlag_basis else None)
        z.stil = e.stil
        z.uebernommen = e.uebernommen
        z.bearbeitet = e.bearbeitet
        # Unbearbeitete Fotos bekommen beim Öffnen frische Vorschläge
        if not (z.bearbeitet or z.uebernommen):
            z.einstellungen = None
        return z

    def in_eintrag(self, e: pj.FotoEintrag):
        merken = self.bearbeitet or self.uebernommen
        e.einstellungen = self.einstellungen.to_dict() if (merken and self.einstellungen) else None
        e.vorschlag_basis = (self.vorschlag_basis.to_dict()
                             if (merken and self.vorschlag_basis) else None)
        e.stil = self.stil if merken else ""
        e.raw_opt = self.raw_opt.to_dict()
        e.uebernommen = self.uebernommen
        e.bearbeitet = self.bearbeitet

    @property
    def vorhanden(self):
        return os.path.isfile(self.pfad)

    def __init__(self, pfad):
        self.pfad = pfad
        self.raw_opt = RawOptionen()
        self.einstellungen: Einstellungen | None = None
        self.vorschlag_basis: Einstellungen | None = None  # für das Lernen
        self.stil = ""
        self.merkmale = None
        self.vorschlaege = []
        self.uebernommen = False
        self.objektiv_text = ""
        self.bearbeitet = False  # vom Nutzer verändert
        self.vorschau = None   # float-Bild in Vorschaugröße


# --------------------------------------------------------------- Regler
class Regler(QWidget):
    geaendert = Signal()

    def __init__(self, name, titel, lo, hi, faktor=1):
        super().__init__()
        self.name, self.faktor = name, faktor
        lay = QGridLayout(self)
        # oben und unten etwas Rand: so groß ist der Bereich, in dem das Mausrad
        # diesen Regler verstellt (Titel, Wert, Schieber und die Lücken dazwischen)
        lay.setContentsMargins(0, 6, 0, 6)
        lay.setVerticalSpacing(2)
        self.titel = QLabel(titel)
        self.wert = QLabel("0")
        self.wert.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.wert.setMinimumWidth(42)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(int(lo * faktor), int(hi * faktor))
        self.slider.valueChanged.connect(self._neu)
        lay.addWidget(self.titel, 0, 0)
        lay.addWidget(self.wert, 0, 1)
        lay.addWidget(self.slider, 1, 0, 1, 2)
        text = ERKLAERUNGEN.get(name, "")
        for w in (self, self.slider, self.titel):
            w.setToolTip(f"<b>{titel}</b><br>{text}<br><i>Doppelklick auf den "
                         f"Namen setzt auf 0 zurück.</i>")
            w.setWhatsThis(f"<b>{titel}</b><p>{text}</p>")
        self.titel.mouseDoubleClickEvent = lambda e: self.setze(0, True)

    def _neu(self, v):
        self.wert.setText(f"{v / self.faktor:+.2f}" if self.faktor > 1
                          else f"{v:+d}")
        self.geaendert.emit()

    def wert_lesen(self):
        return self.slider.value() / self.faktor

    def setze(self, v, signal=False):
        self.slider.blockSignals(not signal)
        self.slider.setValue(int(round(v * self.faktor)))
        self.wert.setText(f"{v:+.2f}" if self.faktor > 1 else f"{int(round(v)):+d}")
        self.slider.blockSignals(False)
        if signal:
            self.geaendert.emit()


GRUPPEN = [
    ("Weißabgleich", [("temperatur", "Temperatur"), ("toenung", "Tönung")]),
    ("Licht", [("belichtung", "Belichtung (EV)"), ("kontrast", "Kontrast"),
               ("lichter", "Lichter"), ("tiefen", "Tiefen"),
               ("weiss", "Weiß"), ("schwarz", "Schwarz")]),
    ("Präsenz", [("dynamik", "Dynamik"), ("saettigung", "Sättigung"),
                 ("klarheit", "Klarheit"), ("dunst", "Dunst entfernen")]),
    ("Details", [("rauschen", "Rauschminderung"), ("schaerfe", "Schärfen")]),
    ("Effekte", [("hdr", "Pseudo-HDR"), ("vignette", "Vignette")]),
]


# --------------------------------------------------------------- Projektansicht
class ProjektAnsicht(QWidget):
    """Ein geöffnetes Projekt (eine Registerkarte): Fotoliste, Vorschau, Regler."""

    def __init__(self, haupt: "Hauptfenster", projekt: pj.Projekt):
        super().__init__()
        self.haupt = haupt
        self.projekt = projekt
        self.fotos: dict[str, FotoZustand] = {}
        self.aktuell: FotoZustand | None = None
        self._render_nr = 0
        self._laden_nr = 0
        self._vollbild = None          # Vollbild-Fenster (bei Bedarf erzeugt)
        self._vb_nr = 0
        self._vb_schluessel = None     # wofür das Vollbild zuletzt gerechnet wurde
        self._vb_bilder = None
        self._cache: list[str] = []
        self._baue_oberflaeche()
        self.setAcceptDrops(True)
        self.render_timer = QTimer(self, singleShot=True, interval=120)
        self.render_timer.timeout.connect(self._rendern)
        for e in projekt.fotos:
            self._foto_eintragen(FotoZustand.aus_eintrag(e))
        self._zaehler()
        self._gespeichert = self._stand()
        self._gesichert = self._gespeichert
        start = projekt.aktuelles if projekt.aktuelles in self.fotos else None
        if self.liste.count():
            zeile = self._zeile(start) if start else 0
            self.liste.setCurrentRow(max(0, zeile))

    # ------------------------------------------------------------ Gemeinsames
    lern = property(lambda self: self.haupt.lern)
    qs = property(lambda self: self.haupt.qs)
    ausgabe = property(lambda self: self.projekt.ausgabeordner)

    @property
    def export_opt(self):
        return self.haupt.export_opt

    @export_opt.setter
    def export_opt(self, wert):
        self.haupt.export_opt = wert

    def _starte(self, fn, *args, fertig=None, fehler=None):
        self.haupt._starte(fn, *args, fertig=fertig, fehler=fehler)

    def _status(self, text=None):
        self.haupt._status(text)

    def _fehler(self, text):
        self.haupt._fehler(text)

    def _export_opt_speichern(self):
        self.haupt._export_opt_speichern()

    def _ausgabe_sicherstellen(self) -> bool:
        return bool(self.projekt.ausgabeordner)

    # ------------------------------------------------------------ Speichern
    def _uebertragen(self):
        """Bearbeitungsstand aller Fotos ins Projekt schreiben."""
        for e in self.projekt.fotos:
            z = self.fotos.get(e.pfad)
            if z:
                z.in_eintrag(e)

    def _stand(self) -> str:
        self._uebertragen()
        d = self.projekt.to_dict()
        d.pop("geaendert", None)
        return json.dumps(d, sort_keys=True)

    @property
    def ungespeichert(self) -> bool:
        return self._stand() != self._gespeichert

    def speichern(self):
        stand = self._stand()
        self.projekt.speichern()
        self._gespeichert = self._gesichert = stand

    def zwischensichern(self):
        """Absturzsicherung, nur wenn sich seit dem Speichern etwas geändert hat."""
        stand = self._stand()
        if stand != self._gespeichert and stand != self._gesichert:
            self.projekt.sicherung_schreiben()
            self._gesichert = stand

    def titel(self) -> str:
        return self.projekt.name + (" *" if self.ungespeichert else "")

    # ------------------------------------------------------------ Fotoliste
    def _zeile(self, pfad) -> int:
        for i in range(self.liste.count()):
            if self.liste.item(i).data(Qt.UserRole) == pfad:
                return i
        return -1

    def _beschriftung(self, z: FotoZustand) -> str:
        name = os.path.basename(z.pfad)
        if not z.vorhanden:
            return "⚠ " + name + " (fehlt)"
        return ("✔ " if z.uebernommen else ("✎ " if z.bearbeitet else "")) + name

    def _foto_eintragen(self, z: FotoZustand):
        self.fotos[z.pfad] = z
        platzhalter = QPixmap(150, 110)
        platzhalter.fill(Qt.darkGray)
        it = QListWidgetItem(QIcon(platzhalter), self._beschriftung(z))
        it.setData(Qt.UserRole, z.pfad)
        ordner = os.path.dirname(z.pfad)
        it.setToolTip(f"{os.path.basename(z.pfad)}\nOrdner: {ordner}")
        if not z.vorhanden:
            it.setForeground(QBrush(QColor("#a33")))
        self.liste.addItem(it)
        if z.vorhanden:
            self._starte(lade_vorschaubild, z.pfad, 220,
                         fertig=lambda img, it=it: self._icon_setzen(it, img),
                         fehler=lambda _: None)

    def _icon_setzen(self, it, img):
        try:
            it.setIcon(QIcon(zu_pixmap(img)))
        except RuntimeError:
            pass   # Eintrag wurde inzwischen entfernt

    def _zaehler(self):
        n = len(self.fotos)
        fertig = sum(1 for z in self.fotos.values() if z.uebernommen)
        bearbeitet = sum(1 for z in self.fotos.values() if z.bearbeitet and not z.uebernommen)
        fehlen = sum(1 for z in self.fotos.values() if not z.vorhanden)
        ordner = len({os.path.dirname(p) for p in self.fotos})
        t = f"{n} Fotos aus {ordner} Ordner(n) · ✔ {fertig} · ✎ {bearbeitet}"
        if fehlen:
            t += f" · ⚠ {fehlen} fehlen"
        self.zaehler.setText(t)

    def _beschriftung_aktualisieren(self, z):
        i = self._zeile(z.pfad)
        if i >= 0:
            self.liste.item(i).setText(self._beschriftung(z))
        self._zaehler()

    def fotos_hinzufuegen(self, pfade) -> int:
        neu = self.projekt.hinzufuegen(pfade)
        for p in neu:
            self._foto_eintragen(FotoZustand(p))
        self._zaehler()
        if neu and self.liste.currentRow() < 0:
            self.liste.setCurrentRow(0)
        uebersprungen = len(list(pfade)) - len(neu) if isinstance(pfade, list) else 0
        self._status(f"{len(neu)} Fotos hinzugefügt"
                     + (f", {uebersprungen} übersprungen (schon im Projekt oder kein "
                        "Foto)" if uebersprungen > 0 else "") + ".")
        self.haupt._titel_aktualisieren()
        return len(neu)

    def fotos_hinzufuegen_dialog(self):
        start = os.path.dirname(self.aktuell.pfad) if self.aktuell else \
            self.qs.value("ordner", "")
        pfade = fotos_waehlen(self, start)
        if pfade:
            self.qs.setValue("ordner", os.path.dirname(pfade[0]))
            self.fotos_hinzufuegen(pfade)

    def ordner_hinzufuegen_dialog(self):
        pfade = ordner_waehlen(self, self.qs.value("ordner", ""))
        if pfade:
            self.qs.setValue("ordner", os.path.dirname(pfade[0]))
            self.fotos_hinzufuegen(pfade)

    def auswahl_entfernen(self):
        """Nimmt die ausgewählten Fotos aus dem Projekt (Dateien bleiben erhalten)."""
        pfade = [it.data(Qt.UserRole) for it in self.liste.selectedItems()]
        if not pfade:
            return
        bearbeitet = sum(1 for p in pfade if self.fotos[p].bearbeitet or
                         self.fotos[p].uebernommen)
        if bearbeitet and QMessageBox.question(
                self, "Aus dem Projekt entfernen",
                f"{len(pfade)} Foto(s) aus dem Projekt entfernen?\n\n"
                f"Bei {bearbeitet} davon geht der Bearbeitungsstand verloren. "
                "Die Fotodateien selbst bleiben unverändert.") != QMessageBox.Yes:
            return
        zeile = min(self._zeile(p) for p in pfade)
        self.liste.blockSignals(True)
        for p in pfade:
            i = self._zeile(p)
            if i >= 0:
                self.liste.takeItem(i)
            self.fotos.pop(p, None)
            if p in self._cache:
                self._cache.remove(p)
        self.liste.blockSignals(False)
        self.projekt.entfernen(pfade)
        if self.aktuell and self.aktuell.pfad in pfade:
            self.aktuell = None
            self.varianten.clear()
            self.vorschau.zeige_text("")
        self._zaehler()
        if self.liste.count():
            self.liste.setCurrentRow(min(zeile, self.liste.count() - 1))
        self._status(f"{len(pfade)} Foto(s) aus dem Projekt entfernt – die Dateien "
                     "bleiben erhalten.")
        self.haupt._titel_aktualisieren()

    def _kontextmenue(self, pos):
        m = QMenu(self)
        m.addAction("Fotos hinzufügen …", self.fotos_hinzufuegen_dialog)
        m.addAction("Ordner hinzufügen …", self.ordner_hinzufuegen_dialog)
        m.addSeparator()
        n = len(self.liste.selectedItems())
        a = m.addAction(f"{n} Foto(s) aus dem Projekt entfernen\tEntf",
                        self.auswahl_entfernen)
        a.setEnabled(n > 0)
        it = self.liste.itemAt(pos)
        if it:
            ordner = os.path.dirname(it.data(Qt.UserRole))
            m.addAction("Ordner des Fotos öffnen",
                        lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(ordner)))
        m.exec(self.liste.mapToGlobal(pos))

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.fotos_hinzufuegen(pfade_aus_drop(e.mimeData().urls(), self))

    def _merke_vorschau(self, z):
        """Begrenzt den Speicherbedarf: nur die letzten Vorschaubilder behalten."""
        if z.pfad in self._cache:
            self._cache.remove(z.pfad)
        self._cache.append(z.pfad)
        while len(self._cache) > VORSCHAU_CACHE:
            alt = self.fotos.get(self._cache.pop(0))
            if alt is not None and alt is not self.aktuell:
                alt.vorschau = None
                alt._gerendert = None
                alt._pm_original = None

    # ------------------------------------------------------------ Ausgabe
    def ausgabe_waehlen(self):
        d = QFileDialog.getExistingDirectory(self, "Ausgabeordner für dieses Projekt",
                                             self.projekt.ausgabeordner)
        if not d:
            return
        self.projekt.ausgabeordner = d
        self._status()
        self.haupt._titel_aktualisieren()

    def ausgabe_anzeigen(self):
        os.makedirs(self.projekt.ausgabeordner, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.projekt.ausgabeordner))

    def _baue_oberflaeche(self):
        split = QSplitter(Qt.Horizontal)
        # links: Werkzeugleiste + Fotoliste des Projekts
        links = QWidget()
        ll = QVBoxLayout(links)
        ll.setContentsMargins(0, 0, 0, 0)
        werkzeuge = QHBoxLayout()
        for text, tipp, fn in (
                ("+ Fotos", "Einzelne Fotos aus beliebigen Ordnern hinzufügen (Strg+I)",
                 self.fotos_hinzufuegen_dialog),
                ("+ Ordner", "Alle Fotos eines Ordners hinzufügen",
                 self.ordner_hinzufuegen_dialog),
                ("− Entfernen", "Ausgewählte Fotos aus dem Projekt nehmen (Entf). "
                 "Die Dateien selbst bleiben unverändert.", self.auswahl_entfernen)):
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tipp)
            b.clicked.connect(fn)
            werkzeuge.addWidget(b)
        werkzeuge.addStretch()
        ll.addLayout(werkzeuge)
        self.liste = QListWidget()
        self.liste.setViewMode(QListWidget.IconMode)
        self.liste.setIconSize(QSize(150, 110))
        self.liste.setResizeMode(QListWidget.Adjust)
        self.liste.setMovement(QListWidget.Static)
        self.liste.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.liste.setGridSize(QSize(165, 140))
        self.liste.setWordWrap(True)
        self.liste.currentItemChanged.connect(self._foto_gewaehlt)
        self.liste.setWhatsThis(ERKLAERUNGEN["liste"])
        self.liste.setMinimumWidth(190)
        self.liste.setContextMenuPolicy(Qt.CustomContextMenu)
        self.liste.customContextMenuRequested.connect(self._kontextmenue)
        QShortcut(QKeySequence(Qt.Key_Delete), self.liste, self.auswahl_entfernen,
                  context=Qt.WidgetShortcut)
        if sys.platform == "darwin":     # Mac-Tastaturen: Rücktaste ⌫ statt Entf
            QShortcut(QKeySequence(Qt.Key_Backspace), self.liste, self.auswahl_entfernen,
                      context=Qt.WidgetShortcut)
        self.zaehler = QLabel("")
        self.zaehler.setStyleSheet("color:#666;")
        ll.addWidget(self.liste, 1)
        ll.addWidget(self.zaehler)
        split.addWidget(links)

        # Mitte: Vorschau + Varianten
        mitte = QWidget()
        ml = QVBoxLayout(mitte)
        leiste = QHBoxLayout()
        leiste.addWidget(QLabel("Ansicht:"))
        from PySide6.QtWidgets import QButtonGroup
        self.ansicht_knoepfe = QButtonGroup(self)
        self.ansicht_knoepfe.setExclusive(True)
        for modus, (text, kurz) in {
                "nebeneinander": ("Nebeneinander", "Y"),
                "umschalten": ("Umschalten", "B"),
                "vorhang": ("Vorhang", "Umschalt+Y")}.items():
            b = QToolButton()
            b.setText(f"{text} ({kurz})")
            b.setCheckable(True)
            b.setToolButtonStyle(Qt.ToolButtonTextOnly)
            b.setToolTip(ERKLAERUNGEN["ansicht_" + modus])
            b.setWhatsThis(ERKLAERUNGEN["ansicht_" + modus])
            b.setProperty("modus", modus)
            b.setStyleSheet("QToolButton{padding:3px 9px;}"
                            "QToolButton:checked{background:#1e6ec8;color:white;"
                            "border:1px solid #1a5ca8;border-radius:4px;font-weight:bold;}")
            self.ansicht_knoepfe.addButton(b)
            leiste.addWidget(b)
        self.ansicht_knoepfe.buttonClicked.connect(
            lambda b: self.haupt.setze_ansicht(b.property("modus")))
        b = QToolButton()
        b.setText("Vollbild (F)")
        b.setToolButtonStyle(Qt.ToolButtonTextOnly)
        b.setToolTip(ERKLAERUNGEN["vollbild"])
        b.setWhatsThis(ERKLAERUNGEN["vollbild"])
        b.setStyleSheet("QToolButton{padding:3px 9px;margin-left:10px;}")
        b.clicked.connect(self.vollbild_oeffnen)
        self.btn_vollbild = b
        leiste.addWidget(b)
        self.info = QLabel("")
        leiste.addStretch()
        leiste.addWidget(self.info)
        ml.addLayout(leiste)
        self.vorschau = VergleichsAnsicht()
        self.vorschau.zeige_text("Fügen Sie Fotos hinzu: Knopf »+ Fotos« oder »+ Ordner«\n"
                                 "oder Dateien und Ordner hierher ziehen.")
        self.vorschau.modus_geaendert.connect(self.haupt.setze_ansicht)
        self.vorschau.zuschnitt_geaendert.connect(self._zuschnitt_geaendert)
        self.vorschau.doppelklick.connect(self.vollbild_oeffnen)
        self.vorschau.setWhatsThis(ERKLAERUNGEN["vorschau"])
        ml.addWidget(self.vorschau, 1)
        self.ansicht_anzeigen(self.haupt.ansicht_modus)
        lbl = QLabel("<b>Varianten</b> – klicken zum Auswählen, Enter zum Übernehmen. "
                     "Die gewählte Variante ist blau umrandet. Die Prozentzahl zeigt, wie "
                     "wahrscheinlich Sie diesen Stil laut Lernprofil wählen; ★ markiert "
                     "Ihren Lieblingsstil für diese Szene.")
        lbl.setWordWrap(True)
        ml.addWidget(lbl)
        self.varianten = QListWidget()
        self.varianten.setViewMode(QListWidget.IconMode)
        self.varianten.setFlow(QListWidget.LeftToRight)
        self.varianten.setWrapping(False)
        self.varianten.setIconSize(QSize(VARIANTE_KANTE, 150))
        self.varianten.setGridSize(QSize(VARIANTE_KANTE + 16, 185))
        self.varianten.setWordWrap(True)
        self.varianten.setFixedHeight(210)
        self.varianten.setMovement(QListWidget.Static)
        self.varianten.setStyleSheet(
            "QListWidget::item{border:3px solid transparent;border-radius:6px;padding:2px;}"
            "QListWidget::item:selected,QListWidget::item:selected:!active{"
            "border:3px solid #1e6ec8;background:rgba(30,110,200,40);color:palette(text);}")
        self.varianten.itemClicked.connect(self._variante_gewaehlt)
        self.varianten.setWhatsThis(ERKLAERUNGEN["varianten"])
        ml.addWidget(self.varianten)
        split.addWidget(mitte)

        # rechts: Regler
        rechts = QWidget()
        rl = QVBoxLayout(rechts)
        knoepfe = QGridLayout()
        self.btn_ueb = QPushButton("✔ Übernehmen && lernen (Enter)")
        self.btn_ueb.setStyleSheet("font-weight:bold;padding:6px;")
        self.btn_ueb.clicked.connect(self.uebernehmen)
        self.btn_ueb.setToolTip(ERKLAERUNGEN["uebernehmen"])
        b_auto = QPushButton("Automatik (A)")
        b_auto.clicked.connect(self.automatik)
        b_auto.setToolTip(ERKLAERUNGEN["automatik"])
        b_null = QPushButton("Alle Regler auf Null")
        b_null.clicked.connect(self.zuruecksetzen)
        knoepfe.addWidget(self.btn_ueb, 0, 0, 1, 2)
        knoepfe.addWidget(b_auto, 1, 0)
        knoepfe.addWidget(b_null, 1, 1)
        rl.addLayout(knoepfe)

        scroll = QScrollArea()
        scroll.setProperty("reglerspalte", True)     # Mausrad-Regeln: RadSperre
        scroll.setWidgetResizable(True)
        inhalt = QWidget()
        il = QVBoxLayout(inhalt)
        self.regler: dict[str, Regler] = {}
        # Reihenfolge wie im Arbeitsablauf: RAW-Entwicklung, Zuschnitt, dann Regler
        il.addWidget(self._baue_raw_gruppe())
        il.addWidget(self._baue_zuschnitt_gruppe())
        for gruppe, eintraege in GRUPPEN:
            box = QGroupBox(gruppe)
            bl = QVBoxLayout(box)
            for name, titel in eintraege:
                lo, hi = BEREICHE[name]
                r = Regler(name, titel, lo, hi, 100 if name == "belichtung" else 1)
                r.geaendert.connect(self._regler_geaendert)
                self.regler[name] = r
                bl.addWidget(r)
            if gruppe == "Effekte":
                self.chk_sw = QCheckBox("Schwarzweiß")
                self.chk_sw.setToolTip(ERKLAERUNGEN["schwarzweiss"])
                self.chk_sw.toggled.connect(self._regler_geaendert)
                bl.addWidget(self.chk_sw)
            il.addWidget(box)
        il.addStretch()
        scroll.setWidget(inhalt)
        rl.addWidget(scroll, 1)
        rechts.setMinimumWidth(300)
        split.addWidget(rechts)
        split.setSizes([230, 900, 330])
        aussen = QVBoxLayout(self)
        aussen.setContentsMargins(0, 0, 0, 0)
        aussen.addWidget(split)

    def _baue_raw_gruppe(self):
        self.raw_box = QGroupBox("RAW-Entwicklung && Objektivkorrektur")
        self.raw_box.setWhatsThis(ERKLAERUNGEN["raw"])
        self.raw_box.setToolTip(ERKLAERUNGEN["raw"])
        g = QGridLayout(self.raw_box)
        self.raw_wb = QComboBox()
        self.raw_wb.addItems(["kamera", "auto", "tageslicht"])
        self.raw_li = QComboBox()
        self.raw_li.addItems(["mischen", "rekonstruieren", "abschneiden"])
        self.raw_de = QComboBox()
        self.raw_de.addItems(["AHD", "DCB", "VNG", "PPG", "LINEAR"])
        self.raw_rs = QComboBox()
        self.raw_rs.addItems(["aus", "leicht", "stark"])
        self.raw_ev = Regler("raw_belichtung", "Belichtung im RAW (EV)", -2, 3, 100)
        self.raw_ca = QCheckBox("Farbsäume pauschal mindern (ohne Profil)")
        self.raw_ah = QCheckBox("Autohelligkeit von LibRaw")
        self.raw_ah.setChecked(True)
        for i, (t, w, key) in enumerate([
                ("Weißabgleich", self.raw_wb, "raw_wb"),
                ("Lichter", self.raw_li, "raw_lichter"),
                ("Demosaicing", self.raw_de, "raw_demosaik"),
                ("Rauschen (Sensor)", self.raw_rs, "raw_rauschen")]):
            lab = QLabel(t)
            lab.setToolTip(ERKLAERUNGEN[key])
            w.setToolTip(ERKLAERUNGEN[key])
            g.addWidget(lab, i, 0)
            g.addWidget(w, i, 1)
            w.currentIndexChanged.connect(self._raw_geaendert)
        g.addWidget(self.raw_ev, 4, 0, 1, 2)
        g.addWidget(self.raw_ca, 5, 0, 1, 2)
        g.addWidget(self.raw_ah, 6, 0, 1, 2)
        self.raw_ev.slider.sliderReleased.connect(self._raw_geaendert)
        self.raw_ca.toggled.connect(self._raw_geaendert)
        self.raw_ah.toggled.connect(self._raw_geaendert)

        # --- Objektivkorrektur
        titel = QLabel("<b>Objektivkorrektur</b>")
        titel.setToolTip(ERKLAERUNGEN["objektiv"])
        g.addWidget(titel, 7, 0, 1, 2)
        self.obj_modus = QComboBox()
        self.obj_modus.addItems(["automatisch", "manuell", "aus"])
        self.obj_modus.setToolTip(ERKLAERUNGEN["objektiv"])
        self.obj_modus.setWhatsThis(ERKLAERUNGEN["objektiv"])
        g.addWidget(QLabel("Modus"), 8, 0)
        g.addWidget(self.obj_modus, 8, 1)
        self.obj_profil = QLabel("–")
        self.obj_profil.setWordWrap(True)
        self.obj_profil.setStyleSheet("color:#555;")
        self.obj_profil.setToolTip("Gefundenes Lensfun-Profil (Kamera · Objektiv · "
                                   "Brennweite · Blende)")
        g.addWidget(self.obj_profil, 9, 0, 1, 2)
        self.obj_waehlen = QPushButton("Objektiv wählen …")
        self.obj_waehlen.setToolTip(ERKLAERUNGEN["objektiv_waehlen"])
        self.obj_waehlen.clicked.connect(self._objektiv_waehlen)
        self.obj_exif = QPushButton("Aus EXIF")
        self.obj_exif.setToolTip("Gewähltes Objektiv verwerfen und wieder die "
                                 "Angaben aus den EXIF-Daten verwenden.")
        self.obj_exif.clicked.connect(lambda: self._objektiv_setzen(""))
        zeile = QHBoxLayout()
        zeile.addWidget(self.obj_waehlen)
        zeile.addWidget(self.obj_exif)
        g.addLayout(zeile, 10, 0, 1, 2)
        self.obj_verz = Regler("verzeichnung", "Verzeichnung (manuell)", -100, 100)
        g.addWidget(self.obj_verz, 11, 0, 1, 2)
        self.obj_vig = QCheckBox("Vignettierung laut Profil ausgleichen")
        self.obj_vig.setChecked(True)
        self.obj_tca = QCheckBox("Farbsäume laut Profil ausgleichen")
        self.obj_tca.setChecked(True)
        for w in (self.obj_vig, self.obj_tca):
            w.setToolTip(ERKLAERUNGEN["objektiv_extras"])
        g.addWidget(self.obj_vig, 12, 0, 1, 2)
        g.addWidget(self.obj_tca, 13, 0, 1, 2)
        self.obj_modus.currentIndexChanged.connect(self._raw_geaendert)
        self.obj_verz.slider.sliderReleased.connect(self._raw_geaendert)
        self.obj_vig.toggled.connect(self._raw_geaendert)
        self.obj_tca.toggled.connect(self._raw_geaendert)
        self.raw_box.setVisible(False)    # nur bei RAW-Fotos sichtbar
        return self.raw_box

    def _objektiv_waehlen(self):
        """Objektiv aus der Lensfun-Datenbank wählen (wenn EXIF fehlt/falsch ist)."""
        from ..core import objektiv
        namen = objektiv.alle_objektive()
        if not namen:
            QMessageBox.information(self, "Objektiv wählen",
                                    "Die Lensfun-Datenbank ist nicht installiert. "
                                    "Bitte 'lensfunpy' nachinstallieren.")
            return
        from PySide6.QtWidgets import QDialog, QLineEdit, QDialogButtonBox
        dlg = QDialog(self)
        dlg.setWindowTitle("Objektiv wählen (Lensfun-Datenbank)")
        dlg.resize(520, 520)
        lay = QVBoxLayout(dlg)
        such = QLineEdit()
        such.setPlaceholderText("Suchen, z. B. 24-105 oder Sigma 18-35")
        liste = QListWidget()
        liste.addItems(namen)
        lay.addWidget(QLabel(f"{len(namen)} Objektive in der Datenbank"))
        lay.addWidget(such)
        lay.addWidget(liste, 1)
        zeile = QHBoxLayout()
        zeile.addWidget(QLabel("Brennweite (mm, 0 = aus EXIF):"))
        from PySide6.QtWidgets import QDoubleSpinBox
        brenn = QDoubleSpinBox()
        brenn.setRange(0, 2000)
        if self.aktuell:
            brenn.setValue(self.aktuell.raw_opt.brennweite)
        zeile.addWidget(brenn)
        lay.addLayout(zeile)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)

        def filtern(t):
            woerter = t.lower().split()
            for i in range(liste.count()):
                it = liste.item(i)
                it.setHidden(not all(w in it.text().lower() for w in woerter))
        such.textChanged.connect(filtern)
        liste.itemDoubleClicked.connect(lambda _: dlg.accept())
        if dlg.exec() and liste.currentItem():
            self._objektiv_setzen(liste.currentItem().text(), brenn.value())

    def _objektiv_setzen(self, name, brennweite=0.0):
        z = self.aktuell
        if not z or not ist_raw(z.pfad):
            return
        z.raw_opt.objektiv_profil = name
        z.raw_opt.brennweite = float(brennweite)
        z.raw_opt.objektivkorrektur = "automatisch"
        self._raw_in_gui(z.raw_opt)
        self.vorschau.zeige_text("RAW wird neu entwickelt …")
        self._lade_vorschau(z)

    # ------------------------------------------------------------ Foto laden
    def _foto_gewaehlt(self, item, _alt=None):
        if not item:
            return
        if self.vorschau.zuschnitt_aktiv:       # beim Fotowechsel übernehmen
            self.zuschnitt_fertig(neu_zeichnen=False)
        z = self.fotos[item.data(Qt.UserRole)]
        self.aktuell = z
        self.projekt.aktuelles = z.pfad
        if not z.vorhanden:
            self.raw_box.setVisible(False)
            self.varianten.clear()
            self.vorschau.zeige_text(f"Datei nicht gefunden:\n{z.pfad}\n\nWurde sie "
                                  "verschoben, umbenannt oder gelöscht? Sie können das "
                                  "Foto mit »− Entfernen« aus dem Projekt nehmen.")
            self.info.setText(os.path.basename(z.pfad) + "  ·  fehlt")
            return
        self.raw_box.setVisible(ist_raw(z.pfad))
        self._raw_in_gui(z.raw_opt)
        self.info.setText(os.path.basename(z.pfad) + (" (RAW)" if ist_raw(z.pfad) else ""))
        if z.vorschau is not None:
            self._zeige_zustand(z)
            return
        self.vorschau.zeige_text("Lade und analysiere …")
        self._lade_vorschau(z)

    def _lade_vorschau(self, z: FotoZustand):
        self._laden_nr += 1
        nr = self._laden_nr

        def arbeit():
            img, info = lade_bild(z.pfad, z.raw_opt, max_kante=VORSCHAU_KANTE)
            m = analyse.merkmale(img)
            return img, m, verarbeitung.vorschlaege(m, self.lern), info

        def fertig(erg):
            img, m, vs, info = erg
            z.vorschau, z.merkmale, z.vorschlaege = img, m, vs
            self._merke_vorschau(z)
            z.objektiv_text = info.objektiv
            z.groesse = (info.breite or img.shape[1], info.hoehe or img.shape[0])
            if z is self.aktuell:
                self.obj_profil.setText(info.objektiv or "–")
            if z.einstellungen is None:
                z.einstellungen = vs[0].einstellungen.kopie()
                z.vorschlag_basis = vs[0].einstellungen.kopie()
                z.stil = vs[0].stil
            if nr == self._laden_nr and z is self.aktuell:
                self._zeige_zustand(z)
        self._starte(arbeit, fertig=fertig)

    def _zeige_zustand(self, z: FotoZustand):
        self._einstellungen_in_gui(z.einstellungen)
        self._info_aktualisieren(z)
        self._varianten_fuellen(z)
        self._rendern()

    def _info_aktualisieren(self, z):
        sz = analyse.szene(z.merkmale)
        g = len(z.merkmale.get("_gesichter_liste", []))
        e = z.einstellungen
        fmt = ""
        if e is not None and geometrie.hat_geometrie(e):
            fmt = "  ·  " + self._zuschnitt_text(z)
        self.info.setText(f"{os.path.basename(z.pfad)}"
                          f"{' (RAW)' if ist_raw(z.pfad) else ''}  ·  Szene: {sz}"
                          f"{f'  ·  {g} Gesicht(er)' if g else ''}  ·  Stil: {z.stil}"
                          f"{fmt}{'  ·  ✔ übernommen' if z.uebernommen else ''}")

    def _varianten_fuellen(self, z):
        self.varianten.clear()
        klein = z.vorschau
        h, w = klein.shape[:2]
        s = VARIANTE_KANTE / max(h, w)
        import cv2
        klein = cv2.resize(klein, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
        for v in z.vorschlaege:
            proz = f"  {v.wahrscheinlichkeit * 100:.0f} %" if v.wahrscheinlichkeit else ""
            it = QListWidgetItem(("★ " if v.empfohlen else "") + v.stil + proz)
            it.setData(Qt.UserRole, v)
            if v.empfohlen:
                it.setToolTip("★ Ihr Lieblingsstil für diese Szene laut Lernprofil")
            self.varianten.addItem(it)
            ev = v.einstellungen.kopie()
            if z.einstellungen is not None:      # Varianten im aktuellen Zuschnitt zeigen
                geometrie.uebertragen(z.einstellungen, ev)
            self._starte(anpassungen.anwenden, klein, ev,
                         fertig=lambda img, it=it: it.setIcon(QIcon(zu_pixmap(img))))
        self._variante_markieren(z)

    def _variante_markieren(self, z):
        """Hebt die Variante hervor, auf der die aktuelle Bearbeitung beruht."""
        aktiv = verarbeitung.stilname(z.stil or "")
        self.varianten.blockSignals(True)
        self.varianten.clearSelection()
        for i in range(self.varianten.count()):
            it = self.varianten.item(i)
            gewaehlt = it.data(Qt.UserRole).stil == aktiv
            f = it.font()
            f.setBold(gewaehlt)
            it.setFont(f)
            it.setSelected(gewaehlt)
            if gewaehlt:
                self.varianten.setCurrentItem(it)
                self.varianten.scrollToItem(it)
        self.varianten.blockSignals(False)


    # ------------------------------------------------------------ Zuschnitt & Format
    def _baue_zuschnitt_gruppe(self):
        box = QGroupBox("Zuschnitt && Format")
        box.setToolTip(ERKLAERUNGEN["zuschnitt"])
        box.setWhatsThis(ERKLAERUNGEN["zuschnitt"])
        g = QGridLayout(box)
        g.addWidget(QLabel("Seitenverhältnis"), 0, 0)
        self.zs_format = QComboBox()
        self.zs_format.addItems(list(geometrie.FORMATE))
        self.zs_format.setToolTip(ERKLAERUNGEN["zuschnitt_format"])
        self.zs_format.currentTextChanged.connect(self._format_geaendert)
        g.addWidget(self.zs_format, 0, 1)
        g.addWidget(QLabel("Ausrichtung"), 1, 0)
        self.zs_ausrichtung = QComboBox()
        for k, t in geometrie.AUSRICHTUNGEN.items():
            self.zs_ausrichtung.addItem(t, k)
        self.zs_ausrichtung.setToolTip("Hoch- oder Querformat des Rahmens. Taste X tauscht.")
        self.zs_ausrichtung.currentIndexChanged.connect(self._format_geaendert)
        g.addWidget(self.zs_ausrichtung, 1, 1)
        self.zs_drehung = Regler("drehung", "Gerade richten (°)", -15, 15, 10)
        self.zs_drehung.geaendert.connect(self._drehung_geaendert)
        g.addWidget(self.zs_drehung, 2, 0, 1, 2)
        self.zs_knopf = QPushButton("Zuschneiden … (R)")
        self.zs_knopf.setCheckable(True)
        self.zs_knopf.setToolTip("Rahmen im Bild einstellen. Enter oder R = fertig, "
                                 "Esc = abbrechen.")
        self.zs_knopf.clicked.connect(self.zuschneiden_umschalten)
        zur = QPushButton("Zurücksetzen")
        zur.setToolTip("Zuschnitt, Format und Gerade-Richten zurücksetzen")
        zur.clicked.connect(self.zuschnitt_zuruecksetzen)
        g.addWidget(self.zs_knopf, 3, 0)
        g.addWidget(zur, 3, 1)
        self.zs_info = QLabel("Ergebnis: ganzes Foto")
        self.zs_info.setStyleSheet("color:#555;")
        self.zs_info.setWordWrap(True)
        g.addWidget(self.zs_info, 4, 0, 1, 2)
        return box

    def _zuschnitt_in_gui(self, e):
        self.zs_format.blockSignals(True)
        self.zs_format.setCurrentText(e.zuschnitt_format)
        self.zs_format.blockSignals(False)
        self.zs_ausrichtung.blockSignals(True)
        self.zs_ausrichtung.setCurrentIndex(
            max(0, self.zs_ausrichtung.findData(e.zuschnitt_ausrichtung)))
        self.zs_ausrichtung.blockSignals(False)
        self.zs_drehung.setze(e.drehung)
        self._zuschnitt_info_zeigen()

    def _zuschnitt_text(self, z) -> str:
        e = z.einstellungen
        fmt = e.zuschnitt_format.split(" ")[0]
        teile = []
        if fmt != "Original" or e.zuschnitt or e.zuschnitt_ausrichtung != "auto":
            teile.append(f"Format {fmt}")
        groesse = getattr(z, "groesse", None)
        if groesse:
            b, h = geometrie.ausgabegroesse(e, *groesse)
            teile.append(f"{b} × {h} px")
        if abs(e.drehung) > 0.01:
            teile.append(f"gedreht {e.drehung:+.1f}°")
        return "  ·  ".join(teile)

    def _zuschnitt_info_zeigen(self):
        z = self.aktuell
        if not z or z.einstellungen is None:
            return
        if geometrie.hat_geometrie(z.einstellungen):
            text = self._zuschnitt_text(z)
        else:
            gr = getattr(z, "groesse", None)
            text = "ganzes Foto" + (f"  ·  {gr[0]} × {gr[1]} px" if gr else "")
        self.zs_info.setText("Ergebnis: " + text)
        if self.vorschau.zuschnitt_aktiv:
            self.vorschau.zuschnitt_info(text)

    def _geometrie_geaendert(self, z):
        z.uebernommen = False
        if not z.bearbeitet:
            z.bearbeitet = True
        self._beschriftung_aktualisieren(z)
        self._zuschnitt_info_zeigen()
        if z.merkmale is not None:
            self._info_aktualisieren(z)

    def _format_geaendert(self, *_):
        z = self.aktuell
        if not z or z.einstellungen is None or z.vorschau is None:
            return
        e = z.einstellungen
        e.zuschnitt_format = self.zs_format.currentText()
        e.zuschnitt_ausrichtung = self.zs_ausrichtung.currentData()
        h, w = z.vorschau.shape[:2]
        r = geometrie.verhaeltnis(e, w, h)
        if self.vorschau.zuschnitt_aktiv:
            x, y, b, hh = self.vorschau.zuschnitt_rahmen()
            e.zuschnitt = geometrie.mittiger_rahmen(r, w, h, (x + b / 2, y + hh / 2)) \
                if r else [x, y, b, hh]
            self.vorschau.zuschnitt_setzen(e.zuschnitt, r)
        else:
            e.zuschnitt = None           # größter mittiger Rahmen
        self._geometrie_geaendert(z)
        if not self.vorschau.zuschnitt_aktiv:
            self.render_timer.start()

    def ausrichtung_tauschen(self):
        """Taste X: Rahmen zwischen Hoch- und Querformat wechseln."""
        z = self.aktuell
        if not z or z.vorschau is None or z.einstellungen is None:
            return
        h, w = z.vorschau.shape[:2]
        r = geometrie.verhaeltnis(z.einstellungen, w, h) or (w / h)
        neu = "hoch" if r >= 1 else "quer"
        self.zs_ausrichtung.setCurrentIndex(self.zs_ausrichtung.findData(neu))

    def _drehung_geaendert(self):
        z = self.aktuell
        if not z or z.einstellungen is None or z.vorschau is None:
            return
        z.einstellungen.drehung = self.zs_drehung.wert_lesen()
        self._geometrie_geaendert(z)
        self.render_timer.start()

    def zuschneiden_umschalten(self):
        if self.vorschau.zuschnitt_aktiv:
            self.zuschnitt_fertig()
        else:
            self.zuschnitt_starten()

    def zuschnitt_starten(self):
        z = self.aktuell
        if not z or z.vorschau is None or z.einstellungen is None:
            self.zs_knopf.setChecked(False)
            return
        e = z.einstellungen
        self._zs_vorher = e.kopie()
        h, w = z.vorschau.shape[:2]
        r = geometrie.verhaeltnis(e, w, h)
        rahmen = geometrie.rahmen(e, w, h)
        start = zu_pixmap(geometrie.anwenden(z.vorschau, e, zuschnitt=False))
        self.vorschau.zuschnitt_starten(start, rahmen, r, self._zuschnitt_text(z))
        self.zs_knopf.setChecked(True)
        self._rendern()                   # bearbeitetes, unbeschnittenes Bild nachladen

    def _zuschnitt_geaendert(self, rahmen):
        z = self.aktuell
        if not z or z.einstellungen is None:
            return
        z.einstellungen.zuschnitt = rahmen
        self._geometrie_geaendert(z)

    def zuschnitt_fertig(self, neu_zeichnen=True):
        z = self.aktuell
        if not self.vorschau.zuschnitt_aktiv:
            return
        if z and z.einstellungen is not None:
            rahmen = self.vorschau.zuschnitt_rahmen()
            voll = all(abs(a - b) < 1e-3 for a, b in zip(rahmen, (0, 0, 1, 1)))
            z.einstellungen.zuschnitt = None if voll else rahmen
            self._geometrie_geaendert(z)
        self.vorschau.zuschnitt_beenden()
        self.zs_knopf.setChecked(False)
        if neu_zeichnen and z:
            z._gerendert = None
            self._rendern()

    def zuschnitt_abbrechen(self):
        z = self.aktuell
        if not self.vorschau.zuschnitt_aktiv:
            return
        if z and getattr(self, "_zs_vorher", None) is not None:
            geometrie.uebertragen(self._zs_vorher, z.einstellungen)
            self._zuschnitt_in_gui(z.einstellungen)
            if z.merkmale is not None:
                self._info_aktualisieren(z)
        self.vorschau.zuschnitt_beenden()
        self.zs_knopf.setChecked(False)
        self._rendern()

    def zuschnitt_zuruecksetzen(self):
        z = self.aktuell
        if not z or z.einstellungen is None:
            return
        geometrie.uebertragen(Einstellungen(), z.einstellungen)
        self._zuschnitt_in_gui(z.einstellungen)
        if self.vorschau.zuschnitt_aktiv:
            self.vorschau.zuschnitt_setzen([0, 0, 1, 1], None)
        self._geometrie_geaendert(z)
        self._rendern()

    # ------------------------------------------------------------ Regler <-> GUI
    def _einstellungen_in_gui(self, e: Einstellungen):
        self._zuschnitt_in_gui(e)
        for k, r in self.regler.items():
            r.setze(getattr(e, k))
        self.chk_sw.blockSignals(True)
        self.chk_sw.setChecked(e.schwarzweiss)
        self.chk_sw.blockSignals(False)

    def _gui_zu_einstellungen(self) -> Einstellungen:
        e = Einstellungen()
        for k, r in self.regler.items():
            setattr(e, k, r.wert_lesen())
        e.schwarzweiss = self.chk_sw.isChecked()
        if self.aktuell and self.aktuell.einstellungen:   # Zuschnitt bleibt erhalten
            geometrie.uebertragen(self.aktuell.einstellungen, e)
        return e

    def _raw_in_gui(self, o: RawOptionen):
        for w, v in ((self.raw_wb, o.weissabgleich), (self.raw_li, o.lichter),
                     (self.raw_de, o.demosaik), (self.raw_rs, o.rauschen_raw)):
            w.blockSignals(True)
            w.setCurrentText(v)
            w.blockSignals(False)
        self.raw_ev.setze(o.belichtung_raw)
        for w, v in ((self.raw_ca, o.chromat_aberration),
                     (self.raw_ah, o.auto_helligkeit),
                     (self.obj_vig, o.objektiv_vignette),
                     (self.obj_tca, o.objektiv_ca)):
            w.blockSignals(True)
            w.setChecked(v)
            w.blockSignals(False)
        self.obj_modus.blockSignals(True)
        self.obj_modus.setCurrentText(o.objektivkorrektur)
        self.obj_modus.blockSignals(False)
        self.obj_verz.setze(o.verzeichnung)
        z = self.aktuell
        self.obj_profil.setText((z.objektiv_text if z else "") or "–")

    def _raw_geaendert(self, *_):
        z = self.aktuell
        if not z or not ist_raw(z.pfad):
            return
        alt = z.raw_opt
        z.raw_opt = RawOptionen(
            weissabgleich=self.raw_wb.currentText(), lichter=self.raw_li.currentText(),
            demosaik=self.raw_de.currentText(), rauschen_raw=self.raw_rs.currentText(),
            belichtung_raw=self.raw_ev.wert_lesen(),
            chromat_aberration=self.raw_ca.isChecked(),
            auto_helligkeit=self.raw_ah.isChecked(),
            objektivkorrektur=self.obj_modus.currentText(),
            verzeichnung=self.obj_verz.wert_lesen(),
            objektiv_vignette=self.obj_vig.isChecked(),
            objektiv_ca=self.obj_tca.isChecked(),
            objektiv_profil=alt.objektiv_profil, brennweite=alt.brennweite)
        self.vorschau.zeige_text("RAW wird neu entwickelt …")
        self._lade_vorschau(z)

    def _regler_geaendert(self, *_):
        if self.aktuell and self.aktuell.vorschau is not None:
            self.aktuell.einstellungen = self._gui_zu_einstellungen()
            self.aktuell.uebernommen = False
            if not self.aktuell.bearbeitet:
                self.aktuell.bearbeitet = True
                self._beschriftung_aktualisieren(self.aktuell)
            self.render_timer.start()

    # ------------------------------------------------------------ Rendern
    def _rendern(self):
        z = self.aktuell
        if not z or z.vorschau is None:
            return
        self._render_nr += 1
        nr = self._render_nr
        e = z.einstellungen.kopie()
        if self.vorschau.zuschnitt_aktiv:
            # Zuschneide-Werkzeug: gedrehtes, aber nicht beschnittenes Bild zeigen
            def fertig_zs(img):
                if nr == self._render_nr and z is self.aktuell and \
                        self.vorschau.zuschnitt_aktiv:
                    self.vorschau.zuschnitt_bild(zu_pixmap(img))
            self._starte(lambda: anpassungen.anwenden(z.vorschau, e, zuschnitt=False),
                         fertig=fertig_zs)
            return

        def fertig(img):
            if nr == self._render_nr and z is self.aktuell:
                z._gerendert = img
                self._zeige_vorschau()
        self._starte(anpassungen.anwenden, z.vorschau, e, fertig=fertig)

    def _zeige_vorschau(self):
        z = self.aktuell
        if not z or z.vorschau is None:
            return
        # Original im selben Ausschnitt zeigen; nur bei Änderungen neu umwandeln
        e = z.einstellungen
        schluessel = (e.drehung, e.zuschnitt_format, e.zuschnitt_ausrichtung,
                      tuple(e.zuschnitt or ())) if e else ()
        cache = getattr(z, "_pm_original", None)
        if cache is None or cache[0] is not z.vorschau or cache[2] != schluessel:
            orig = geometrie.anwenden(z.vorschau, e) if e else z.vorschau
            z._pm_original = (z.vorschau, zu_pixmap(orig), schluessel)
        nach = getattr(z, "_gerendert", None)
        fertig = nach is not None
        self.vorschau.setze_bilder(z._pm_original[1],
                                   zu_pixmap(nach) if fertig else z._pm_original[1],
                                   fertig)
        if self.vollbild_offen():
            self._vollbild_aktualisieren()

    def ansicht_anzeigen(self, modus):
        """Knöpfe und Bild auf die gewählte Ansicht setzen (vom Hauptfenster)."""
        for b in self.ansicht_knoepfe.buttons():
            b.setChecked(b.property("modus") == modus)
        self.vorschau.blockSignals(True)
        self.vorschau.setze_modus(modus)
        self.vorschau.blockSignals(False)

    # ------------------------------------------------------------ Aktionen
    def _variante_gewaehlt(self, item):
        z = self.aktuell
        if not z:
            return
        v: verarbeitung.Vorschlag = item.data(Qt.UserRole)
        alt = z.einstellungen
        z.einstellungen = v.einstellungen.kopie()
        if alt is not None:                       # Zuschnitt bleibt beim Stilwechsel
            geometrie.uebertragen(alt, z.einstellungen)
        z.vorschlag_basis = v.einstellungen.kopie()
        z.stil = v.stil
        z.uebernommen = False
        z.bearbeitet = True
        self._beschriftung_aktualisieren(z)
        self._zeige_zustand(z)

    def _variante_nr(self, i):
        if i < self.varianten.count():
            it = self.varianten.item(i)
            self.varianten.setCurrentItem(it)
            self._variante_gewaehlt(it)

    def automatik(self):
        z = self.aktuell
        if z and z.vorschlaege:
            nat = next(v for v in z.vorschlaege if v.stil == "Natürlich")
            alt = z.einstellungen
            z.einstellungen = nat.einstellungen.kopie()
            if alt is not None:
                geometrie.uebertragen(alt, z.einstellungen)
            z.vorschlag_basis = nat.einstellungen.kopie()
            z.stil = "Natürlich"
            self._zeige_zustand(z)

    def zuruecksetzen(self):
        z = self.aktuell
        if z and z.vorschau is not None:
            alt = z.einstellungen
            z.einstellungen = Einstellungen()
            if alt is not None:          # »Alle Regler auf Null« betrifft nur die Regler
                geometrie.uebertragen(alt, z.einstellungen)
            self._einstellungen_in_gui(z.einstellungen)
            self._rendern()

    def uebernehmen(self):
        """Bestätigt das Ergebnis, lernt daraus und springt zum nächsten Foto."""
        z = self.aktuell
        if not z or z.merkmale is None:
            return
        if self.vorschau.zuschnitt_aktiv:      # Enter beendet zuerst das Zuschneiden
            self.zuschnitt_fertig()
            return
        self.lern.merken(z.merkmale, z.vorschlag_basis or z.einstellungen,
                         z.einstellungen, verarbeitung.stilname(z.stil))
        z.uebernommen = True
        self._beschriftung_aktualisieren(z)
        # Vorschläge der noch nicht geöffneten Fotos aktualisieren sich beim Laden
        for anderes in self.fotos.values():
            if anderes is not z and not anderes.uebernommen and not anderes.bearbeitet:
                anderes.vorschau = None
                anderes.einstellungen = None
        self._status()
        self._blaettern(1)

    def _blaettern(self, d):
        r = self.liste.currentRow() + d
        if 0 <= r < self.liste.count():
            self.liste.setCurrentRow(r)

    # ------------------------------------------------------------ Vollbild
    def vollbild_offen(self) -> bool:
        return self._vollbild is not None and self._vollbild.isVisible()

    def vollbild_oeffnen(self):
        if self.vorschau.zuschnitt_aktiv or not self.aktuell:
            return
        if self._vollbild is None:
            from .vollbild import Vollbild
            self._vollbild = Vollbild(self.window())
            self._vollbild.blaettern.connect(self._vollbild_blaettern)
            self._vollbild.geschlossen.connect(self._vollbild_geschlossen)
        self._vb_schluessel = None
        self._vollbild.oeffnen(self.window().screen())
        self._vollbild_aktualisieren()

    def _vollbild_geschlossen(self):
        self._vb_bilder = None           # Speicher freigeben
        self._vb_schluessel = None
        self.window().activateWindow()

    def _vollbild_blaettern(self, d):
        r = self.liste.currentRow() + d
        if 0 <= r < self.liste.count():
            self.liste.setCurrentRow(r)
            self._vollbild_aktualisieren()

    def _vollbild_kante(self) -> int:
        bs = self._vollbild.screen() if self._vollbild else self.screen()
        g = bs.geometry()
        return int(max(g.width(), g.height()) * (bs.devicePixelRatio() or 1))

    def _vollbild_aktualisieren(self):
        """Sofort die Vorschau zeigen, dann in Bildschirmauflösung nachrechnen."""
        z, vb = self.aktuell, self._vollbild
        if not z or vb is None:
            return
        name = os.path.basename(z.pfad)
        if not z.vorhanden:
            vb.zeige_text(f"Datei nicht gefunden:\n{z.pfad}", name)
            return
        if z.vorschau is None or z.einstellungen is None:
            vb.zeige_text("Lade und analysiere …", name)
            return
        e = z.einstellungen.kopie()
        schluessel = (z.pfad, json.dumps(e.to_dict(), sort_keys=True),
                      json.dumps(z.raw_opt.to_dict(), sort_keys=True) if ist_raw(z.pfad)
                      else "")
        if schluessel == self._vb_schluessel and self._vb_bilder:
            vb.setze_bilder(*self._vb_bilder, name=name, berechnet=True)
            return
        cache = getattr(z, "_pm_original", None)
        nach = getattr(z, "_gerendert", None)
        if cache is not None:
            vb.setze_bilder(cache[1], zu_pixmap(nach) if nach is not None else cache[1],
                            name=name, berechnet=False)
        self._vb_nr += 1
        nr, kante, raw_opt, pfad = self._vb_nr, self._vollbild_kante(), z.raw_opt, z.pfad

        def arbeit():
            img, _ = lade_bild(pfad, raw_opt, max_kante=kante)
            return geometrie.anwenden(img, e), anpassungen.anwenden(img, e)

        def fertig(erg):
            if nr != self._vb_nr or not self.vollbild_offen():
                return
            self._vb_schluessel = schluessel
            self._vb_bilder = (zu_pixmap(erg[0]), zu_pixmap(erg[1]))
            if self.aktuell is z:
                self._vollbild.setze_bilder(*self._vb_bilder, name=name, berechnet=True)
        self._starte(arbeit, fertig=fertig)

    def stapel_dialog(self):
        vorhanden = [p for p, z in self.fotos.items() if z.vorhanden]
        if not vorhanden:
            QMessageBox.information(self, "Export", "Das Projekt enthält noch keine "
                                    "(vorhandenen) Fotos.")
            return
        ausgewaehlt = [it.data(Qt.UserRole) for it in self.liste.selectedItems()
                       if self.fotos[it.data(Qt.UserRole)].vorhanden]
        dlg = StapelDialog(self.haupt, vorhanden, ausgewaehlt, self.projekt.ausgabeordner,
                           self.export_opt, self.lern, self.aktuell, self.fotos)
        dlg.exec()
        self._status()


# --------------------------------------------------------------- Startseite
class Startseite(QWidget):
    def __init__(self, haupt):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.addStretch(2)
        titel = QLabel(f"<h1>{verarbeitung.PROGRAMM}</h1>"
                       "<p>Projekte bündeln Fotos aus beliebigen Ordnern. Mehrere "
                       "Projekte können gleichzeitig geöffnet sein; beim Schließen wird "
                       "der Bearbeitungsstand automatisch gespeichert.</p>")
        titel.setAlignment(Qt.AlignCenter)
        titel.setWordWrap(True)
        lay.addWidget(titel)
        zeile = QHBoxLayout()
        zeile.addStretch()
        for text, fn in (("Neues Projekt …", haupt.projekt_neu),
                         ("Projekt öffnen …", haupt.projekt_oeffnen),
                         ("Ordner als Projekt öffnen …", haupt.ordner_als_projekt)):
            b = QPushButton(text)
            b.setMinimumHeight(44)
            b.setMinimumWidth(200)
            b.clicked.connect(fn)
            zeile.addWidget(b)
        zeile.addStretch()
        lay.addLayout(zeile)
        self.zuletzt = QLabel("")
        self.zuletzt.setAlignment(Qt.AlignCenter)
        self.zuletzt.setOpenExternalLinks(False)
        self.zuletzt.linkActivated.connect(haupt.oeffne_projektdatei)
        lay.addWidget(self.zuletzt)
        lay.addStretch(3)
        self.aktualisieren()

    def aktualisieren(self):
        liste = pj.alle_projekte()[:6]
        if not liste:
            self.zuletzt.setText("")
            return
        zeilen = "".join(
            f"<a href='{e['datei']}'>{e['name']}</a> "
            f"<span style='color:#777'>({e['fotos']} Fotos)</span><br>" for e in liste)
        self.zuletzt.setText(f"<p><b>Zuletzt bearbeitet</b><br>{zeilen}</p>")


# --------------------------------------------------------------- Hauptfenster
class Hauptfenster(QMainWindow):
    def __init__(self, offene_wiederherstellen=True):
        super().__init__()
        self.setWindowTitle(f"{verarbeitung.PROGRAMM} {verarbeitung.VERSION}")
        self.resize(1500, 920)
        self.qs = QSettings("FotoFeinschliff", "FotoFeinschliff")
        self.pool = QThreadPool.globalInstance()
        self.lern = Lernmodell()
        self._aufgaben = []          # Referenzen halten
        self.ansicht_modus = self.qs.value("ansicht", "umschalten")
        if self.ansicht_modus not in ANSICHTEN:
            self.ansicht_modus = "umschalten"
        self.export_opt = verarbeitung.Exportoptionen(
            qualitaet=int(self.qs.value("qualitaet", 92)),
            endung=self.qs.value("endung", "_bearbeitet"))

        self.stapel = QStackedWidget()
        self.startseite = Startseite(self)
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(lambda i: self.projekt_schliessen(i))
        self.tabs.currentChanged.connect(lambda _: (self._status(), self._menues_an()))
        self.stapel.addWidget(self.startseite)
        self.stapel.addWidget(self.tabs)
        self.setCentralWidget(self.stapel)
        self._baue_menues()
        self.prueftimer = QTimer(self, interval=1500)
        self.prueftimer.timeout.connect(self._titel_aktualisieren)
        self.prueftimer.start()
        self.sicherungstimer = QTimer(self, interval=SICHERUNG_MS)
        self.sicherungstimer.timeout.connect(self._zwischensichern)
        self.sicherungstimer.start()
        self._menues_an()
        self._status()
        if offene_wiederherstellen:
            for datei in self.qs.value("offene_projekte", []) or []:
                if os.path.exists(datei):
                    self.oeffne_projektdatei(datei, still=True)
            aktiv = self.qs.value("aktives_projekt", "")
            for i in range(self.tabs.count()):
                if self.tabs.widget(i).projekt.datei == aktiv:
                    self.tabs.setCurrentIndex(i)
        if self.qs.value("kurzanleitung_gezeigt", "false") != "true":
            QTimer.singleShot(400, self._erststart)

    # ------------------------------------------------------------ Hilfsmittel
    def ansicht(self) -> ProjektAnsicht | None:
        w = self.tabs.currentWidget()
        return w if isinstance(w, ProjektAnsicht) else None

    def ansichten(self) -> list[ProjektAnsicht]:
        return [self.tabs.widget(i) for i in range(self.tabs.count())]

    def _a(self, name, *args):
        """Menübefehl an das aktuelle Projekt weiterreichen."""
        def ausfuehren(*_):
            a = self.ansicht()
            if a is None:
                self._status("Bitte zuerst ein Projekt anlegen oder öffnen.")
                return
            getattr(a, name)(*args)
        return ausfuehren

    def _starte(self, fn, *args, fertig=None, fehler=None):
        a = Aufgabe(fn, *args)
        if fertig:
            def sicher(erg, fertig=fertig):
                try:
                    fertig(erg)
                except RuntimeError:
                    pass    # Ziel (z. B. ein geschlossenes Projekt) gibt es nicht mehr
            a.signale.fertig.connect(sicher)
        a.signale.fehler.connect(fehler or self._fehler)
        self._aufgaben.append(a)
        a.signale.fertig.connect(lambda _: self._aufraeumen(a))
        a.signale.fehler.connect(lambda _: self._aufraeumen(a))
        self.pool.start(a)

    def _aufraeumen(self, a):
        if a in self._aufgaben:
            self._aufgaben.remove(a)

    def _fehler(self, text):
        QMessageBox.warning(self, "Fehler", text[-1500:])

    def _status(self, text=None):
        st = self.lern.statistik()
        lern = (f"Lernprofil: {st['beispiele']} Beispiele"
                + ("" if st["modell_bereit"] else
                   f" (persönliche Vorschläge ab {self.lern.MIN_BEISPIELE})"))
        if not self.lern.aktiv:
            lern += " – Lernen AUS"
        a = self.ansicht()
        if a:
            info = f"Projekt »{a.projekt.name}«   |   Ausgabe: {a.projekt.ausgabeordner}"
        else:
            info = "Kein Projekt geöffnet"
        self.statusBar().showMessage(text or f"{lern}   |   {info}")

    def _titel_aktualisieren(self):
        for i, a in enumerate(self.ansichten()):
            t = a.titel()
            if self.tabs.tabText(i) != t:
                self.tabs.setTabText(i, t)
            self.tabs.setTabToolTip(i, f"{a.projekt.name}\n{len(a.fotos)} Fotos\n"
                                       f"Ausgabe: {a.projekt.ausgabeordner}")

    def _zwischensichern(self):
        for a in self.ansichten():
            try:
                a.zwischensichern()
            except Exception:
                pass

    def _menues_an(self):
        an = self.ansicht() is not None
        for akt in getattr(self, "_projekt_aktionen", []):
            akt.setEnabled(an)
        self.stapel.setCurrentWidget(self.tabs if an else self.startseite)
        if not an:
            self.startseite.aktualisieren()

    def _aktion(self, menue, text, fn, kurz=None, tipp=None, projekt=False):
        a = QAction(text, self)
        if kurz:
            a.setShortcut(QKeySequence(kurz))
        if tipp:
            a.setStatusTip(tipp)
        a.triggered.connect(fn)
        menue.addAction(a)
        if projekt:
            self._projekt_aktionen.append(a)
        return a

    def _baue_menues(self):
        self._projekt_aktionen = []
        mb = self.menuBar()
        m = mb.addMenu("&Projekt")
        self._aktion(m, "Neues Projekt …", self.projekt_neu, "Ctrl+N")
        self._aktion(m, "Projekt öffnen …", self.projekt_oeffnen, "Ctrl+O")
        self._aktion(m, "Ordner als neues Projekt öffnen …", self.ordner_als_projekt,
                     "Ctrl+Shift+O")
        m.addSeparator()
        self._aktion(m, "Projekt speichern", self.projekt_speichern, "Ctrl+S", projekt=True)
        self._aktion(m, "Projekt umbenennen …", self.projekt_umbenennen, projekt=True)
        self._aktion(m, "Projekt schließen (speichert)", lambda: self.projekt_schliessen(),
                     "Ctrl+W", projekt=True)
        self._aktion(m, "Projekt schließen ohne zu speichern …",
                     self.schliessen_ohne_speichern, projekt=True)
        self._aktion(m, "Projekt löschen …", self.projekt_loeschen, projekt=True,
                     tipp="Schließt das Projekt und löscht es; Fotos und Ergebnisse "
                          "bleiben erhalten")
        m.addSeparator()
        self._aktion(m, "Ausgabeordner festlegen …", self._a("ausgabe_waehlen"),
                     projekt=True)
        self._aktion(m, "Ausgabeordner im Dateimanager öffnen",
                     self._a("ausgabe_anzeigen"), projekt=True)
        m.addSeparator()
        self._aktion(m, "Beenden", self.close, "Ctrl+Q")

        # Ohne eigenes Menü: diese Befehle gibt es als Knöpfe im Fenster; die
        # Tastenkürzel bleiben über unsichtbare Aktionen des Hauptfensters erhalten.
        t = self
        self._aktion(t, "Fotos hinzufügen", self._a("fotos_hinzufuegen_dialog"),
                     "Ctrl+I", projekt=True)
        self._aktion(t, "Ordner hinzufügen", self._a("ordner_hinzufuegen_dialog"),
                     "Ctrl+Shift+I", projekt=True)
        self._aktion(t, "Automatik anwenden", self._a("automatik"), "A", projekt=True)
        self._aktion(t, "Zuschneiden ein/aus", self._a("zuschneiden_umschalten"), "R",
                     projekt=True)
        self._aktion(t, "Zuschneiden abbrechen", self._a("zuschnitt_abbrechen"), "Esc",
                     projekt=True)
        self._aktion(t, "Hoch-/Querformat tauschen", self._a("ausrichtung_tauschen"), "X",
                     projekt=True)
        self._aktion(t, "Übernehmen & lernen", self._a("uebernehmen"), "Return",
                     projekt=True)
        self._aktion(t, "Nächstes Foto", self._a("_blaettern", 1), "Right", projekt=True)
        self._aktion(t, "Vorheriges Foto", self._a("_blaettern", -1), "Left",
                     projekt=True)
        for i in range(1, 6):
            self._aktion(t, f"Variante {i} wählen", self._a("_variante_nr", i - 1),
                         str(i), projekt=True)
        self._aktion(t, "Nächstes Projekt", lambda: self.tabs.setCurrentIndex(
            (self.tabs.currentIndex() + 1) % max(1, self.tabs.count())), "Ctrl+Tab")
        for modus, kurz in (("nebeneinander", ["Y", "V"]), ("vorhang", ["Shift+Y"])):
            a = QAction(modus, self)
            a.setShortcuts([QKeySequence(k) for k in kurz])
            a.triggered.connect(lambda _=False, m_=modus: self.setze_ansicht(m_))
            t.addAction(a)
            self._projekt_aktionen.append(a)
        a = QAction("Original ⇄ Bearbeitung umschalten", self)
        a.setShortcuts([QKeySequence("B"), QKeySequence("\\")])
        a.triggered.connect(lambda: self.ansicht() and self.ansicht().vorschau.umschalten())
        t.addAction(a)
        self._projekt_aktionen.append(a)
        self._aktion(t, "Vollbild", self._a("vollbild_oeffnen"), "F", projekt=True)

        m = mb.addMenu("E&xport")
        a = self._aktion(m, "Fotos exportieren …", self._a("stapel_dialog"), "Ctrl+E",
                         "Fotos des Projekts als JPEG in den Ausgabeordner speichern",
                         projekt=True)
        a.setShortcuts([QKeySequence("Ctrl+E"), QKeySequence("Ctrl+B")])

        m = mb.addMenu("&KI && Lernen")
        self.akt_lernen = self._aktion(m, "Lernen aktiv", self._lernen_umschalten)
        self.akt_lernen.setCheckable(True)
        self.akt_lernen.setChecked(self.lern.aktiv)
        self._aktion(m, "Lernstatistik anzeigen", self.lernstatistik)
        m.addSeparator()
        self._aktion(m, "Lernprofil exportieren …", self.profil_export)
        self._aktion(m, "Lernprofil importieren …", self.profil_import)
        self._aktion(m, "Lernprofil zurücksetzen …", self.profil_reset)

        m = mb.addMenu("&Hilfe")
        self._aktion(m, "Hilfe", lambda: self.hilfe(), "F1")
        self._aktion(m, "Was ist das?", QWhatsThis.enterWhatsThisMode, "Shift+F1")
        self._aktion(m, "Projekte", lambda: self.hilfe("projekte"))
        self._aktion(m, "Kurzanleitung", lambda: zeige_kurzanleitung(self))
        self._aktion(m, "Tastenkürzel", lambda: self.hilfe("tastenkuerzel"))
        self._aktion(m, "Fragen & Probleme", lambda: self.hilfe("probleme"))
        m.addSeparator()
        self._aktion(m, "Selbsttest …", self.selbsttest,
                     tipp="Prüft, ob alle Programmbestandteile vorhanden sind")
        self._aktion(m, "Über FotoFeinschliff", self.ueber)

    # ------------------------------------------------------------ Projekte
    def _hinzufuegen_tab(self, projekt: pj.Projekt) -> ProjektAnsicht:
        a = ProjektAnsicht(self, projekt)
        i = self.tabs.addTab(a, a.titel())
        self.tabs.setCurrentIndex(i)
        self._menues_an()
        self._titel_aktualisieren()
        self._status()
        return a

    def _offen(self, datei) -> int:
        for i, a in enumerate(self.ansichten()):
            if os.path.normcase(a.projekt.datei) == os.path.normcase(datei):
                return i
        return -1

    def projekt_neu(self):
        dlg = NeuesProjektDialog(self, self.qs.value("ordner", ""))
        if not dlg.exec():
            return
        p = dlg.projekt()
        p.speichern()
        a = self._hinzufuegen_tab(p)
        a._gespeichert = a._gesichert = a._stand()
        self._offene_merken()

    def ordner_als_projekt(self, ordner=None):
        ordner = ordner or QFileDialog.getExistingDirectory(
            self, "Ordner mit Fotos als Projekt öffnen", self.qs.value("ordner", ""))
        if not ordner:
            return
        self.qs.setValue("ordner", ordner)
        p = pj.Projekt.aus_ordner(ordner, pj.eindeutiger_name(
            os.path.basename(os.path.normpath(ordner)) or "Projekt"))
        if not p.fotos:
            QMessageBox.information(self, "Ordner", "In diesem Ordner wurden keine Fotos "
                                    "gefunden.")
            return
        p.speichern()
        a = self._hinzufuegen_tab(p)
        a._gespeichert = a._gesichert = a._stand()
        self._offene_merken()

    def projekt_oeffnen(self):
        dlg = ProjektOeffnenDialog(self, [a.projekt.datei for a in self.ansichten()])
        if dlg.exec():
            for datei in dlg.gewaehlt:
                self.oeffne_projektdatei(datei)

    def oeffne_projektdatei(self, datei, still=False):
        i = self._offen(datei)
        if i >= 0:
            self.tabs.setCurrentIndex(i)
            return
        sicherung = False
        try:
            if pj.Projekt(name="x", datei=datei).hat_sicherung():
                if still:
                    sicherung = True
                else:
                    sicherung = QMessageBox.question(
                        self, "Wiederherstellen",
                        "Für dieses Projekt gibt es einen neueren, nicht gespeicherten "
                        "Stand (z. B. nach einem Absturz).\n\nDiesen Stand "
                        "wiederherstellen?") == QMessageBox.Yes
            p = pj.Projekt.laden(datei, sicherung=sicherung)
        except Exception as e:
            if not still:
                QMessageBox.warning(self, "Projekt öffnen", f"Konnte nicht geöffnet "
                                    f"werden:\n{datei}\n\n{e}")
            return
        a = self._hinzufuegen_tab(p)
        if sicherung:
            a._gespeichert = ""        # wiederhergestellt = noch nicht gespeichert
        fehlen = p.fehlende()
        if fehlen and not still:
            QMessageBox.information(
                self, "Fehlende Fotos",
                f"{len(fehlen)} Foto(s) dieses Projekts wurden nicht gefunden (verschoben, "
                "umbenannt oder auf einem nicht angeschlossenen Laufwerk). Sie sind in der "
                "Liste mit ⚠ markiert.")
        self._offene_merken()

    def projekt_speichern(self):
        a = self.ansicht()
        if a:
            a.speichern()
            self._titel_aktualisieren()
            self._status(f"Projekt »{a.projekt.name}« gespeichert.")

    def projekt_schliessen(self, index=None, speichern=True):
        i = self.tabs.currentIndex() if index is None else index
        a = self.tabs.widget(i)
        if not isinstance(a, ProjektAnsicht):
            return
        if speichern:
            try:
                a.speichern()
            except Exception as e:
                if QMessageBox.warning(
                        self, "Speichern fehlgeschlagen",
                        f"Das Projekt konnte nicht gespeichert werden:\n{e}\n\n"
                        "Trotzdem schließen?", QMessageBox.Yes | QMessageBox.No
                ) != QMessageBox.Yes:
                    return
        else:
            a.projekt.sicherung_verwerfen()
        self.tabs.removeTab(i)
        a.deleteLater()
        self._menues_an()
        self._offene_merken()
        self._status()

    def projekt_loeschen(self):
        """Aktuelles Projekt schließen und löschen (nur die Projektdatei)."""
        a = self.ansicht()
        if not a:
            return
        if QMessageBox.question(
                self, "Projekt löschen",
                f"Projekt »{a.projekt.name}« schließen und endgültig löschen?\n\n"
                "Ihre Fotos und bereits exportierten Ergebnisse bleiben erhalten; "
                "verloren gehen nur die Fotoliste und der Bearbeitungsstand.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        datei, name = a.projekt.datei, a.projekt.name
        self.projekt_schliessen(speichern=False)
        pj.projekt_loeschen(datei)
        self._offene_merken()            # wird beim nächsten Start nicht geöffnet
        self.startseite.aktualisieren()  # nicht mehr unter »Zuletzt bearbeitet«
        self._status(f"Projekt »{name}« gelöscht.")

    def schliessen_ohne_speichern(self):
        a = self.ansicht()
        if not a:
            return
        if not a.ungespeichert:
            self.projekt_schliessen(speichern=False)
            return
        if QMessageBox.question(
                self, "Ohne Speichern schließen",
                f"Projekt »{a.projekt.name}« schließen und alle Änderungen seit dem "
                "letzten Speichern verwerfen?", QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No) == QMessageBox.Yes:
            self.projekt_schliessen(speichern=False)

    def projekt_umbenennen(self):
        a = self.ansicht()
        if not a:
            return
        name, ok = QInputDialog.getText(self, "Projekt umbenennen", "Neuer Name:",
                                        text=a.projekt.name)
        if ok and name.strip():
            a.projekt.name = name.strip()
            self._titel_aktualisieren()
            self._status()

    def _offene_merken(self):
        self.qs.setValue("offene_projekte", [a.projekt.datei for a in self.ansichten()])
        a = self.ansicht()
        self.qs.setValue("aktives_projekt", a.projekt.datei if a else "")

    def closeEvent(self, e):
        """Beim Beenden alle offenen Projekte speichern und beim nächsten Start
        wieder öffnen."""
        self._offene_merken()
        for a in self.ansichten():
            try:
                a.speichern()
            except Exception as ex:
                if QMessageBox.warning(
                        self, "Speichern fehlgeschlagen",
                        f"»{a.projekt.name}« konnte nicht gespeichert werden:\n{ex}\n\n"
                        "Trotzdem beenden?", QMessageBox.Yes | QMessageBox.No
                ) != QMessageBox.Yes:
                    e.ignore()
                    return
        super().closeEvent(e)

    def setze_ansicht(self, modus):
        """Ansicht für alle offenen Projekte gleich setzen und merken."""
        if modus not in ANSICHTEN:
            return
        self.ansicht_modus = modus
        self.qs.setValue("ansicht", modus)
        for a in self.ansichten():
            a.ansicht_anzeigen(modus)

    def _export_opt_speichern(self):
        o = self.export_opt
        for k in ("qualitaet", "endung"):
            self.qs.setValue(k, getattr(o, k))

    # ------------------------------------------------------------ Lernen
    def _lernen_umschalten(self, an):
        self.lern.aktiv = bool(an)
        self.lern.speichern()
        self._status()

    def lernstatistik(self):
        st = self.lern.statistik()
        stile = "".join(f"<li>{k}: {v}×</li>" for k, v in
                        sorted(st["stile"].items(), key=lambda t: -t[1])) or "<li>–</li>"
        szenen = "".join(f"<li>{k}: {v}</li>" for k, v in st["szenen"].items()) or "<li>–</li>"
        vorlieben = ""
        for sz in analyse.SZENEN:
            rang = self.lern.stil_rangliste(sz)[:2]
            vorlieben += (f"<li>{sz}: {rang[0][0]} ({rang[0][1]*100:.0f} %), "
                          f"dann {rang[1][0]}</li>")
        QMessageBox.information(self, "Lernstatistik", f"""
            <h3>Ihr Lernprofil</h3>
            <p>Gespeicherte Entscheidungen: <b>{st['beispiele']}</b><br>
            Persönliches Korrekturmodell: <b>{'aktiv' if st['modell_bereit'] else
            f'ab {self.lern.MIN_BEISPIELE} Entscheidungen'}</b><br>
            Lernen: <b>{'ein' if st['aktiv'] else 'aus'}</b></p>
            <p><b>Gewählte Stile</b></p><ul>{stile}</ul>
            <p><b>Bearbeitete Szenen</b></p><ul>{szenen}</ul>
            <p><b>Erwarteter Lieblingsstil je Szene</b></p><ul>{vorlieben}</ul>
            <p><small>Gespeichert in: {self.lern.pfad}</small></p>""")

    def profil_export(self):
        p, _ = QFileDialog.getSaveFileName(self, "Lernprofil exportieren",
                                           "lernprofil.json", "JSON (*.json)")
        if p:
            self.lern.exportieren(p)

    def profil_import(self):
        p, _ = QFileDialog.getOpenFileName(self, "Lernprofil importieren", "",
                                           "JSON (*.json)")
        if p:
            self.lern.importieren(p, zusammenfuehren=True)
            self._status()

    def profil_reset(self):
        if QMessageBox.question(
                self, "Lernprofil zurücksetzen",
                "Alle gelernten Vorlieben werden gelöscht. Das lässt sich nicht "
                "rückgängig machen. Fortfahren?") == QMessageBox.Yes:
            self.lern.zuruecksetzen()
            self._status()

    # ------------------------------------------------------------ Hilfe
    def hilfe(self, thema="start"):
        if not hasattr(self, "_hilfe") or self._hilfe is None:
            self._hilfe = HilfeDialog(self)
        self._hilfe.zeige(thema)

    def _erststart(self):
        self.qs.setValue("kurzanleitung_gezeigt", "true")
        zeige_kurzanleitung(self)

    def selbsttest(self):
        from ..core.selbsttest import ausfuehren
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            ok, zeilen = ausfuehren()
        finally:
            QApplication.restoreOverrideCursor()
        box = QMessageBox(QMessageBox.Information if ok else QMessageBox.Warning,
                          "Selbsttest", zeilen[-1], parent=self)
        box.setInformativeText("Einzelheiten über »Details anzeigen«. "
                               "»optional, fehlt« ist kein Fehler.")
        box.setDetailedText("\n".join(zeilen[:-1]))
        box.exec()

    def ueber(self):
        QMessageBox.about(self, "Über FotoFeinschliff", f"""
            <h3>{verarbeitung.PROGRAMM} {verarbeitung.VERSION}</h3>
            <p>Autor: <b>{verarbeitung.AUTOR}</b></p>
            <p>Selbstlernende Fotoverbesserung mit Stapel-Export für JPG und RAW.
            Arbeitet ausschließlich mit Kopien – Ihre Originale bleiben unberührt.</p>
            <p>Verwendete freie Bausteine: Qt/PySide6 (LGPL), LibRaw/rawpy (LGPL/MIT),
            OpenCV (Apache 2.0), NumPy (BSD), Pillow (HPND), Lensfun (LGPL), ExifRead (BSD), ExifTool (Artistic/GPL),
            YuNet-Gesichtserkennung aus dem OpenCV Model Zoo (MIT).</p>""")


class RadSperre(QObject):
    """Mausrad eindeutig machen.

    In der Reglerspalte rechts gilt:
    - über einem Regler (Titel, Wert, Schieber und ein Rand darüber und darunter)
      verstellt das Rad diesen Regler,
    - über der Bildlaufleiste scrollt es die Spalte,
    - überall sonst (Auswahllisten, Kästchen, Beschriftungen, Lücken) tut es nichts.
    Anderswo (z. B. in Dialogen) verstellt das Rad keine Auswahllisten und
    Zahlenfelder, sondern scrollt den umgebenden Bereich weiter."""

    _weiterleiten = False

    def eventFilter(self, obj, ereignis):
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import (QComboBox, QAbstractSpinBox, QScrollArea,
                                       QScrollBar)
        if ereignis.type() != QEvent.Wheel or self._weiterleiten \
                or not isinstance(obj, QWidget):
            return False
        regler, leiste, spalte, w = None, None, None, obj
        while w is not None:
            if regler is None and isinstance(w, Regler):
                regler = w
            if leiste is None and isinstance(w, QScrollBar):
                leiste = w
            if isinstance(w, QScrollArea) and w.property("reglerspalte"):
                spalte = w
                break
            w = w.parentWidget()
        if spalte is not None:
            if leiste is not None:
                return False                 # Bildlaufleiste: normal scrollen
            if regler is not None and regler.isEnabled():
                if obj is not regler.slider:
                    self._weiterleiten = True
                    try:
                        QApplication.sendEvent(regler.slider, ereignis)
                    finally:
                        self._weiterleiten = False
                    return True
                return False                 # der Schieber selbst
            return True                      # alles andere: Rad ohne Wirkung
        if isinstance(obj, (QComboBox, QAbstractSpinBox)):
            w = obj.parentWidget()
            while w is not None and not isinstance(w, QScrollArea):
                w = w.parentWidget()
            if w is not None:                # umgebenden Bereich weiterscrollen
                self._weiterleiten = True
                try:
                    QApplication.sendEvent(w.verticalScrollBar(), ereignis)
                finally:
                    self._weiterleiten = False
            return True
        return False


def main(argv=None):
    import sys
    argv = argv or sys.argv
    app = QApplication(argv)
    app.setApplicationName("FotoFeinschliff")
    app.setStyle("Fusion")
    app._radsperre = RadSperre(app)
    app.installEventFilter(app._radsperre)
    # Deutsche Beschriftung der Standardknöpfe (Abbrechen, Ja, Nein …)
    from PySide6.QtCore import QTranslator, QLibraryInfo, QLocale
    app._uebersetzer = []
    for name in ("qtbase_de", "qt_de"):
        t = QTranslator(app)
        if t.load(name, QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
            app.installTranslator(t)
            app._uebersetzer.append(t)
    QLocale.setDefault(QLocale(QLocale.German, QLocale.Germany))
    from ..core.werkzeuge import ressource
    symbol = ressource("symbol.png")
    if os.path.exists(symbol):
        app.setWindowIcon(QIcon(symbol))
    f = Hauptfenster()
    f.show()
    for arg in argv[1:]:
        if os.path.isdir(arg):
            f.ordner_als_projekt(arg)          # z. B. Rechtsklick auf einen Ordner
        elif arg.lower().endswith(pj.ENDUNG):
            f.oeffne_projektdatei(arg)
    return app.exec()
