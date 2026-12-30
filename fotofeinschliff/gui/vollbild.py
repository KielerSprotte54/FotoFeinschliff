"""Vollbildansicht: das Foto bildschirmfüllend, Klick wechselt Original ⇄ Bearbeitung.

Bedienung: Mausklick, Leertaste oder B = umschalten, ← / → = vorheriges / nächstes
Foto, Esc = Vollbild verlassen.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QRectF, Signal
from PySide6.QtGui import QPainter, QColor, QFont, QFontMetrics, QPixmap
from PySide6.QtWidgets import QWidget

GRAU = QColor(90, 90, 90, 220)
BLAU = QColor(30, 110, 200, 230)


class Vollbild(QWidget):
    blaettern = Signal(int)       # -1 / +1
    geschlossen = Signal()

    def __init__(self, eltern=None):
        super().__init__(eltern, Qt.Window | Qt.FramelessWindowHint)
        self.setWindowTitle("FotoFeinschliff – Vollbild")
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self._original: QPixmap | None = None
        self._bearbeitung: QPixmap | None = None
        self._zeige_original = False
        self._berechnet = False     # True, sobald die Bildschirm-Auflösung vorliegt
        self._name = ""
        self._text = ""

    # ------------------------------------------------------------ Daten
    def setze_bilder(self, original, bearbeitung, name="", berechnet=True):
        if name != self._name:          # neues Foto: zuerst die Bearbeitung zeigen
            self._zeige_original = False
        self._original, self._bearbeitung = original, bearbeitung
        self._berechnet, self._name, self._text = berechnet, name, ""
        self.update()

    def zeige_text(self, text, name=""):
        self._original = self._bearbeitung = None
        self._text, self._name = text, name
        self.update()

    def zeigt_original(self) -> bool:
        return self._zeige_original

    def umschalten(self):
        self._zeige_original = not self._zeige_original
        self.update()

    def oeffnen(self, bildschirm=None):
        if bildschirm is not None:
            self.setScreen(bildschirm)
            self.setGeometry(bildschirm.geometry())
        self._zeige_original = False
        self.showFullScreen()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    # ------------------------------------------------------------ Bedienung
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.umschalten()
        elif e.button() == Qt.RightButton:
            self.close()

    def wheelEvent(self, e):
        d = e.angleDelta().y()
        if d:
            self.blaettern.emit(-1 if d > 0 else 1)

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Escape:
            self.close()
        elif k in (Qt.Key_Right, Qt.Key_Down, Qt.Key_PageDown):
            self.blaettern.emit(1)
        elif k in (Qt.Key_Left, Qt.Key_Up, Qt.Key_PageUp):
            self.blaettern.emit(-1)
        elif k in (Qt.Key_Space, Qt.Key_B, Qt.Key_Backslash):
            self.umschalten()
        elif k == Qt.Key_F:
            self.close()
        else:
            super().keyPressEvent(e)

    def closeEvent(self, e):
        super().closeEvent(e)
        self.geschlossen.emit()

    # ------------------------------------------------------------ Zeichnen
    def _schild(self, p: QPainter, text, farbe, x, y, gross=True):
        f = QFont(self.font())
        f.setPointSizeF(15 if gross else 10.5)
        f.setBold(gross)
        p.setFont(f)
        fm = QFontMetrics(f)
        b, h = fm.horizontalAdvance(text) + 28, fm.height() + 12
        r = QRectF(x, y, b, h)
        p.setPen(Qt.NoPen)
        p.setBrush(farbe)
        p.drawRoundedRect(r, h / 2, h / 2)
        p.setPen(Qt.white)
        p.drawText(r, Qt.AlignCenter, text)
        return r

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), Qt.black)
        pm = self._original if self._zeige_original else self._bearbeitung
        if pm is None or pm.isNull():
            p.setPen(QColor(200, 200, 200))
            p.drawText(self.rect(), Qt.AlignCenter, self._text or "Lade …")
        else:
            dpr = pm.devicePixelRatio() or 1
            bw, bh = pm.width() / dpr, pm.height() / dpr
            s = min(self.width() / bw, self.height() / bh)
            w, h = bw * s, bh * s
            ziel = QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)
            p.drawPixmap(ziel, pm, QRectF(pm.rect()))
        if pm is not None:
            if self._zeige_original:
                self._schild(p, "Original", GRAU, 24, 20)
            else:
                self._schild(p, "Bearbeitung" if self._berechnet
                             else "Bearbeitung (wird berechnet …)", BLAU, 24, 20)
        hinweis = ("Klick: Original ⇄ Bearbeitung   ·   ← / →: vorheriges / nächstes "
                   "Foto   ·   Esc: Vollbild verlassen")
        if self._name:
            hinweis = f"{self._name}   ·   {hinweis}"
        f = QFont(self.font())
        f.setPointSizeF(10)
        p.setFont(f)
        fm = QFontMetrics(f)
        r = QRectF(0, self.height() - fm.height() - 18, self.width(), fm.height() + 10)
        b = fm.horizontalAdvance(hinweis) + 32
        hg = QRectF((self.width() - b) / 2, r.top(), b, r.height())
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 170))
        p.drawRoundedRect(hg, r.height() / 2, r.height() / 2)
        p.setPen(QColor(200, 200, 200))
        p.drawText(r, Qt.AlignCenter, hinweis)
        p.end()
