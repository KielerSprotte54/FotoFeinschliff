"""Grafische Oberfläche (PySide6 / Qt)."""
from __future__ import annotations

import os
import traceback

import numpy as np
from PySide6.QtCore import (Qt, QObject, QRunnable, QThreadPool, Signal, QTimer,
                            QSize, QSettings)
from PySide6.QtGui import QAction, QImage, QPixmap, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QListWidget, QListWidgetItem,
    QSplitter, QVBoxLayout, QHBoxLayout, QGridLayout, QPushButton, QSlider,
    QScrollArea, QGroupBox, QComboBox, QCheckBox, QFileDialog, QMessageBox,
    QProgressDialog, QWhatsThis, QAbstractItemView, QToolButton, QSizePolicy,
)

from ..core import analyse, anpassungen, verarbeitung
from ..core.anpassungen import Einstellungen, BEREICHE
from ..core.lernen import Lernmodell
from ..core.loader import (lade_bild, lade_vorschaubild, ist_raw, RawOptionen)
from .hilfe import HilfeDialog, ERKLAERUNGEN, zeige_kurzanleitung
from .stapeldialog import StapelDialog, ExportDialog

VORSCHAU_KANTE = 1400
VARIANTE_KANTE = 220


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
            self.signale.fehler.emit(traceback.format_exc())
            return
        self.signale.fertig.emit(erg)


class FotoZustand:
    """Bearbeitungsstand eines Fotos (nur im Speicher + Rezept beim Export)."""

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
        lay.setContentsMargins(0, 0, 0, 0)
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
    ("Effekte", [("vignette", "Vignette")]),
]


# --------------------------------------------------------------- Hauptfenster
class Hauptfenster(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{verarbeitung.PROGRAMM} {verarbeitung.VERSION}")
        self.resize(1500, 920)
        self.qs = QSettings("FotoFeinschliff", "FotoFeinschliff")
        self.pool = QThreadPool.globalInstance()
        self.lern = Lernmodell()
        self.fotos: dict[str, FotoZustand] = {}
        self.aktuell: FotoZustand | None = None
        self.ordner = ""
        self.ausgabe = self.qs.value("ausgabe", "")
        self.zwischenablage: Einstellungen | None = None
        self._render_nr = 0
        self._laden_nr = 0
        self._aufgaben = []          # Referenzen halten
        ja = lambda k, d: str(self.qs.value(k, d)).lower() == "true"
        self.export_opt = verarbeitung.Exportoptionen(
            format=self.qs.value("format", "jpg"),
            qualitaet=int(self.qs.value("qualitaet", 92)),
            max_kante=int(self.qs.value("max_kante", 0)),
            endung=self.qs.value("endung", "_bearbeitet"),
            originalkopie=ja("originalkopie", "true"),
            metadaten=ja("metadaten", "true"),
            rezept=ja("rezept", "true"))

        self._baue_oberflaeche()
        self._baue_menues()
        self.render_timer = QTimer(self, singleShot=True, interval=120)
        self.render_timer.timeout.connect(self._rendern)
        self._status()
        if self.qs.value("kurzanleitung_gezeigt", "false") != "true":
            QTimer.singleShot(400, self._erststart)

    # ------------------------------------------------------------ Aufbau
    def _baue_oberflaeche(self):
        split = QSplitter(Qt.Horizontal)
        # links: Fotoliste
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
        split.addWidget(self.liste)

        # Mitte: Vorschau + Varianten
        mitte = QWidget()
        ml = QVBoxLayout(mitte)
        leiste = QHBoxLayout()
        self.btn_vorher = QPushButton("Vorher/Nachher (B)")
        self.btn_vorher.setCheckable(True)
        self.btn_vorher.toggled.connect(lambda _: self._zeige_vorschau())
        self.btn_vorher.setToolTip(ERKLAERUNGEN["vorher"])
        self.btn_vergleich = QPushButton("Nebeneinander (V)")
        self.btn_vergleich.setCheckable(True)
        self.btn_vergleich.toggled.connect(lambda _: self._zeige_vorschau())
        self.info = QLabel("")
        leiste.addWidget(self.btn_vorher)
        leiste.addWidget(self.btn_vergleich)
        leiste.addStretch()
        leiste.addWidget(self.info)
        ml.addLayout(leiste)
        self.vorschau = QLabel("Öffnen Sie einen Ordner mit Fotos\n"
                               "(Datei → Ordner öffnen …, Strg+O)")
        self.vorschau.setAlignment(Qt.AlignCenter)
        self.vorschau.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.vorschau.setMinimumSize(400, 300)
        self.vorschau.setStyleSheet("background:#202020;color:#bbb;")
        ml.addWidget(self.vorschau, 1)
        lbl = QLabel("<b>Varianten</b> – klicken zum Auswählen, Enter zum "
                     "Übernehmen. Die Prozentzahl zeigt, wie wahrscheinlich Sie "
                     "diesen Stil laut Lernprofil wählen.")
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
        b_null = QPushButton("Alles auf 0")
        b_null.clicked.connect(self.zuruecksetzen)
        b_exp = QPushButton("Exportieren … (Strg+E)")
        b_exp.clicked.connect(self.exportieren)
        knoepfe.addWidget(self.btn_ueb, 0, 0, 1, 2)
        knoepfe.addWidget(b_auto, 1, 0)
        knoepfe.addWidget(b_null, 1, 1)
        knoepfe.addWidget(b_exp, 2, 0, 1, 2)
        rl.addLayout(knoepfe)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inhalt = QWidget()
        il = QVBoxLayout(inhalt)
        self.regler: dict[str, Regler] = {}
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
        il.addWidget(self._baue_raw_gruppe())
        il.addStretch()
        scroll.setWidget(inhalt)
        rl.addWidget(scroll, 1)
        rechts.setMinimumWidth(300)
        split.addWidget(rechts)
        split.setSizes([230, 900, 330])
        self.setCentralWidget(split)

    def _baue_raw_gruppe(self):
        self.raw_box = QGroupBox("RAW-Entwicklung (nur bei RAW-Dateien)")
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
        self.raw_box.setEnabled(False)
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
        self.vorschau.setText("RAW wird neu entwickelt …")
        self._lade_vorschau(z)

    def _aktion(self, menue, text, fn, kurz=None, tipp=None):
        a = QAction(text, self)
        if kurz:
            a.setShortcut(QKeySequence(kurz))
        if tipp:
            a.setStatusTip(tipp)
        a.triggered.connect(fn)
        menue.addAction(a)
        return a

    def _baue_menues(self):
        mb = self.menuBar()
        m = mb.addMenu("&Datei")
        self._aktion(m, "Ordner öffnen …", self.ordner_oeffnen, "Ctrl+O")
        self._aktion(m, "Ausgabeordner festlegen …", self.ausgabe_waehlen)
        self._aktion(m, "Rezept laden (.fotofein.json) …", self.rezept_laden)
        m.addSeparator()
        self._aktion(m, "Aktuelles Foto exportieren …", self.exportieren, "Ctrl+E")
        self._aktion(m, "Ausgabeordner im Dateimanager öffnen",
                     self.ausgabe_anzeigen)
        m.addSeparator()
        self._aktion(m, "Beenden", self.close, "Ctrl+Q")

        m = mb.addMenu("&Bearbeiten")
        self._aktion(m, "Automatik anwenden", self.automatik, "A")
        self._aktion(m, "Alle Regler auf 0", self.zuruecksetzen)
        self._aktion(m, "Einstellungen kopieren", self.kopieren, "Ctrl+Shift+C")
        self._aktion(m, "Einstellungen einfügen", self.einfuegen, "Ctrl+Shift+V")
        self._aktion(m, "Einstellungen auf ausgewählte Fotos übertragen",
                     self.auf_auswahl)
        m.addSeparator()
        self._aktion(m, "Übernehmen & lernen", self.uebernehmen, "Return")
        self._aktion(m, "Nächstes Foto", lambda: self._blaettern(1), "Right")
        self._aktion(m, "Vorheriges Foto", lambda: self._blaettern(-1), "Left")
        self._aktion(m, "Vorher/Nachher", self.btn_vorher.toggle, "B")
        self._aktion(m, "Nebeneinander", self.btn_vergleich.toggle, "V")
        for i in range(1, 7):
            self._aktion(m, f"Variante {i} wählen",
                         lambda _=False, i=i: self._variante_nr(i - 1), str(i))

        m = mb.addMenu("&Stapel")
        self._aktion(m, "Stapelverarbeitung …", self.stapel_dialog, "Ctrl+B",
                     "Viele Fotos auf einmal bearbeiten")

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
        self._aktion(m, "Kurzanleitung", lambda: zeige_kurzanleitung(self))
        self._aktion(m, "Tastenkürzel", lambda: self.hilfe("tastenkuerzel"))
        self._aktion(m, "Fragen & Probleme", lambda: self.hilfe("probleme"))
        m.addSeparator()
        self._aktion(m, "Über FotoFeinschliff", self.ueber)

    # ------------------------------------------------------------ Status
    def _status(self, text=None):
        st = self.lern.statistik()
        lern = (f"Lernprofil: {st['beispiele']} Beispiele"
                + ("" if st["modell_bereit"] else
                   f" (persönliche Vorschläge ab {self.lern.MIN_BEISPIELE})"))
        if not self.lern.aktiv:
            lern += " – Lernen AUS"
        aus = f"Ausgabe: {self.ausgabe or '(noch nicht festgelegt)'}"
        self.statusBar().showMessage(text or f"{lern}   |   {aus}")

    def _starte(self, fn, *args, fertig=None, fehler=None):
        a = Aufgabe(fn, *args)
        if fertig:
            a.signale.fertig.connect(fertig)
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

    # ------------------------------------------------------------ Ordner
    def ordner_oeffnen(self, ordner=None):
        ordner = ordner or QFileDialog.getExistingDirectory(
            self, "Ordner mit Fotos wählen", self.qs.value("ordner", ""))
        if not ordner:
            return
        self.qs.setValue("ordner", ordner)
        self.ordner = ordner
        if not self.ausgabe or os.path.abspath(self.ausgabe) == os.path.abspath(ordner):
            self.ausgabe = os.path.join(ordner, "FotoFeinschliff_Ausgabe")
        dateien = verarbeitung.dateien_im_ordner(ordner)
        self.liste.clear()
        self.fotos = {p: FotoZustand(p) for p in dateien}
        platzhalter = QPixmap(150, 110)
        platzhalter.fill(Qt.darkGray)
        for p in dateien:
            it = QListWidgetItem(QIcon(platzhalter), os.path.basename(p))
            it.setData(Qt.UserRole, p)
            it.setToolTip(p)
            self.liste.addItem(it)
            self._starte(lade_vorschaubild, p, 220,
                         fertig=lambda img, it=it: it.setIcon(QIcon(zu_pixmap(img))),
                         fehler=lambda _: None)
        self._status(f"{len(dateien)} Fotos gefunden in {ordner}")
        if dateien:
            self.liste.setCurrentRow(0)

    def ausgabe_waehlen(self):
        d = QFileDialog.getExistingDirectory(self, "Ausgabeordner wählen",
                                             self.ausgabe or self.ordner)
        if not d:
            return
        if self.ordner and os.path.abspath(d) == os.path.abspath(self.ordner):
            QMessageBox.warning(self, "Ausgabeordner",
                                "Der Ausgabeordner darf nicht der Ordner der "
                                "Originale sein.")
            return
        self.ausgabe = d
        self.qs.setValue("ausgabe", d)
        self._status()

    def ausgabe_anzeigen(self):
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        if self.ausgabe:
            os.makedirs(self.ausgabe, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.ausgabe))

    # ------------------------------------------------------------ Foto laden
    def _foto_gewaehlt(self, item, _alt=None):
        if not item:
            return
        z = self.fotos[item.data(Qt.UserRole)]
        self.aktuell = z
        self.raw_box.setEnabled(ist_raw(z.pfad))
        self._raw_in_gui(z.raw_opt)
        self.info.setText(os.path.basename(z.pfad) + (" (RAW)" if ist_raw(z.pfad) else ""))
        if z.vorschau is not None:
            self._zeige_zustand(z)
            return
        self.vorschau.setText("Lade und analysiere …")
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
            z.objektiv_text = info.objektiv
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
        sz = analyse.szene(z.merkmale)
        g = len(z.merkmale.get("_gesichter_liste", []))
        self.info.setText(f"{os.path.basename(z.pfad)}"
                          f"{' (RAW)' if ist_raw(z.pfad) else ''}  ·  Szene: {sz}"
                          f"{f'  ·  {g} Gesicht(er)' if g else ''}  ·  Stil: {z.stil}"
                          f"{'  ·  ✔ übernommen' if z.uebernommen else ''}")
        self._varianten_fuellen(z)
        self._rendern()

    def _varianten_fuellen(self, z):
        self.varianten.clear()
        klein = z.vorschau
        h, w = klein.shape[:2]
        s = VARIANTE_KANTE / max(h, w)
        import cv2
        klein = cv2.resize(klein, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
        for v in z.vorschlaege:
            proz = f"  {v.wahrscheinlichkeit * 100:.0f} %" \
                if v.wahrscheinlichkeit and not v.stil.startswith("Für Sie") else ""
            it = QListWidgetItem(v.stil + proz)
            it.setData(Qt.UserRole, v)
            self.varianten.addItem(it)
            self._starte(anpassungen.anwenden, klein, v.einstellungen,
                         fertig=lambda img, it=it: it.setIcon(QIcon(zu_pixmap(img))))

    # ------------------------------------------------------------ Regler <-> GUI
    def _einstellungen_in_gui(self, e: Einstellungen):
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
        self.vorschau.setText("RAW wird neu entwickelt …")
        self._lade_vorschau(z)

    def _regler_geaendert(self, *_):
        if self.aktuell and self.aktuell.vorschau is not None:
            self.aktuell.einstellungen = self._gui_zu_einstellungen()
            self.aktuell.uebernommen = False
            self.aktuell.bearbeitet = True
            self.render_timer.start()

    # ------------------------------------------------------------ Rendern
    def _rendern(self):
        z = self.aktuell
        if not z or z.vorschau is None:
            return
        self._render_nr += 1
        nr = self._render_nr
        e = z.einstellungen.kopie()

        def fertig(img):
            if nr == self._render_nr and z is self.aktuell:
                z._gerendert = img
                self._zeige_vorschau()
        self._starte(anpassungen.anwenden, z.vorschau, e, fertig=fertig)

    def _zeige_vorschau(self):
        z = self.aktuell
        if not z or z.vorschau is None:
            return
        nach = getattr(z, "_gerendert", None)
        if nach is None:
            nach = z.vorschau
        if self.btn_vergleich.isChecked():
            bild = np.hstack([z.vorschau, np.zeros((nach.shape[0], 6, 3), np.float32),
                              nach])
        elif self.btn_vorher.isChecked():
            bild = z.vorschau
        else:
            bild = nach
        pm = zu_pixmap(bild)
        self.vorschau.setPixmap(pm.scaled(self.vorschau.size(), Qt.KeepAspectRatio,
                                          Qt.SmoothTransformation))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._zeige_vorschau()

    # ------------------------------------------------------------ Aktionen
    def _variante_gewaehlt(self, item):
        z = self.aktuell
        if not z:
            return
        v: verarbeitung.Vorschlag = item.data(Qt.UserRole)
        z.einstellungen = v.einstellungen.kopie()
        z.vorschlag_basis = v.einstellungen.kopie()
        z.stil = v.stil
        z.uebernommen = False
        z.bearbeitet = True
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
            z.einstellungen = nat.einstellungen.kopie()
            z.vorschlag_basis = nat.einstellungen.kopie()
            z.stil = "Natürlich"
            self._zeige_zustand(z)

    def zuruecksetzen(self):
        z = self.aktuell
        if z and z.vorschau is not None:
            z.einstellungen = Einstellungen()
            self._einstellungen_in_gui(z.einstellungen)
            self._rendern()

    def uebernehmen(self):
        """Bestätigt das Ergebnis, lernt daraus und springt zum nächsten Foto."""
        z = self.aktuell
        if not z or z.merkmale is None:
            return
        self.lern.merken(z.merkmale, z.vorschlag_basis or z.einstellungen,
                         z.einstellungen, verarbeitung.stilname(z.stil))
        z.uebernommen = True
        it = self.liste.currentItem()
        if it and not it.text().startswith("✔ "):
            it.setText("✔ " + it.text())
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

    def kopieren(self):
        if self.aktuell and self.aktuell.einstellungen:
            self.zwischenablage = self.aktuell.einstellungen.kopie()
            self._status("Einstellungen kopiert.")

    def einfuegen(self):
        if self.aktuell and self.zwischenablage and self.aktuell.vorschau is not None:
            self.aktuell.einstellungen = self.zwischenablage.kopie()
            self.aktuell.stil = "Eingefügt"
            self.aktuell.bearbeitet = True
            self._zeige_zustand(self.aktuell)

    def auf_auswahl(self):
        if not self.aktuell or not self.aktuell.einstellungen:
            return
        n = 0
        for it in self.liste.selectedItems():
            z = self.fotos[it.data(Qt.UserRole)]
            if z is self.aktuell:
                continue
            z.einstellungen = self.aktuell.einstellungen.kopie()
            z.stil = "Übertragen"
            z.bearbeitet = True
            n += 1
        self._status(f"Einstellungen auf {n} weitere Fotos übertragen.")

    def _ausgabe_sicherstellen(self) -> bool:
        if not self.ausgabe:
            self.ausgabe_waehlen()
        return bool(self.ausgabe)

    def exportieren(self):
        z = self.aktuell
        if not z or z.einstellungen is None or not self._ausgabe_sicherstellen():
            return
        dlg = ExportDialog(self, self.export_opt, einzel=True)
        if not dlg.exec():
            return
        self.export_opt = dlg.optionen()
        self._export_opt_speichern()
        fort = QProgressDialog("Exportiere in voller Auflösung …", None, 0, 0, self)
        fort.setWindowModality(Qt.WindowModal)
        fort.show()

        def fertig(ziel):
            fort.close()
            self._status(f"Gespeichert: {ziel}")

        def fehler(t):
            fort.close()
            self._fehler(t)
        self._starte(verarbeitung.exportiere, z.pfad, self.ausgabe,
                     z.einstellungen.kopie(), self.export_opt, z.raw_opt,
                     z.stil, fertig=fertig, fehler=fehler)

    def _export_opt_speichern(self):
        o = self.export_opt
        for k in ("format", "qualitaet", "max_kante", "endung"):
            self.qs.setValue(k, getattr(o, k))
        for k in ("originalkopie", "metadaten", "rezept"):
            self.qs.setValue(k, "true" if getattr(o, k) else "false")

    def stapel_dialog(self):
        if not self.fotos:
            QMessageBox.information(self, "Stapel", "Bitte zuerst einen Ordner öffnen.")
            return
        if not self._ausgabe_sicherstellen():
            return
        ausgewaehlt = [it.data(Qt.UserRole) for it in self.liste.selectedItems()]
        dlg = StapelDialog(self, list(self.fotos), ausgewaehlt, self.ausgabe,
                           self.export_opt, self.lern, self.aktuell)
        dlg.exec()
        self._status()

    def rezept_laden(self):
        if not self.aktuell or self.aktuell.vorschau is None:
            return
        p, _ = QFileDialog.getOpenFileName(self, "Rezept laden", self.ausgabe,
                                           "Rezepte (*.fotofein.json)")
        if p:
            e, raw, _ = verarbeitung.rezept_laden(p)
            z = self.aktuell
            z.einstellungen = e
            z.stil = "Rezept"
            z.bearbeitet = True
            if ist_raw(z.pfad):
                z.raw_opt = raw
                self._raw_in_gui(raw)
                self.vorschau.setText("RAW wird neu entwickelt …")
                self._lade_vorschau(z)   # behält die geladenen Einstellungen
            else:
                self._zeige_zustand(z)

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

    def ueber(self):
        QMessageBox.about(self, "Über FotoFeinschliff", f"""
            <h3>{verarbeitung.PROGRAMM} {verarbeitung.VERSION}</h3>
            <p>Stapelfähige, selbstlernende Fotoverbesserung für JPG und RAW.
            Arbeitet ausschließlich mit Kopien – Ihre Originale bleiben unberührt.</p>
            <p>Verwendete freie Bausteine: Qt/PySide6 (LGPL), LibRaw/rawpy (LGPL/MIT),
            OpenCV (Apache 2.0), NumPy (BSD), Pillow (HPND), Lensfun (LGPL), ExifRead (BSD), ExifTool (Artistic/GPL),
            YuNet-Gesichtserkennung aus dem OpenCV Model Zoo (MIT).</p>""")


def main(argv=None):
    import sys
    app = QApplication(argv or sys.argv)
    app.setApplicationName("FotoFeinschliff")
    app.setStyle("Fusion")
    from ..core.werkzeuge import ressource
    symbol = ressource("symbol.png")
    if os.path.exists(symbol):
        app.setWindowIcon(QIcon(symbol))
    f = Hauptfenster()
    f.show()
    args = (argv or sys.argv)[1:]
    if args and os.path.isdir(args[0]):
        f.ordner_oeffnen(args[0])
    return app.exec()
