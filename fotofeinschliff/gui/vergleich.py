"""Vergleichsansicht: Original und Bearbeitung – nach dem Vorbild gängiger
Fotoprogramme (Lightroom: Vorher/Nachher, Luminar: Vergleichs-Schieber).

Ansichten
  bearbeitung   nur das bearbeitete Foto (Maustaste gedrückt halten = Original)
  nebeneinander Original und Bearbeitung nebeneinander bzw. übereinander,
                je nachdem, was im Fenster größere Bilder ergibt
  umschalten    ein Bild; Klick, B oder \\ wechselt zwischen Original und Bearbeitung
  vorhang       ein Bild, links Original, rechts Bearbeitung; die Trennlinie
                lässt sich mit der Maus verschieben

Jedes Bild trägt immer ein eindeutiges Schild »Original« bzw. »Bearbeitung«.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QRectF, QPointF, Signal, QSize
from PySide6.QtGui import QPainter, QColor, QFont, QPen, QPixmap, QPainterPath, QFontMetrics
from PySide6.QtWidgets import QWidget, QSizePolicy

MODI = {
    "bearbeitung": "Bearbeitung",
    "nebeneinander": "Nebeneinander",
    "umschalten": "Umschalten",
    "vorhang": "Vorhang",
}
HINTERGRUND = QColor("#202020")
FARBE_ORIGINAL = QColor(70, 70, 70, 220)          # neutrales Grau
FARBE_BEARBEITUNG = QColor(30, 110, 200, 225)     # Akzentblau
LUECKE = 10                                        # Abstand zwischen zwei Bildern
UEBERSCHRIFT = 30                                  # Höhe der Bildüberschrift
HINWEIS = 24                                       # Streifen für den Bedienhinweis


class VergleichsAnsicht(QWidget):
    modus_geaendert = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setMinimumSize(400, 300)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)
        self._modus = "bearbeitung"
        self._original: QPixmap | None = None
        self._bearbeitung: QPixmap | None = None
        self._bearbeitung_fertig = False
        self._text = ""
        self._zeige_original = False      # Umschalt-Ansicht
        self._halten = False              # Maustaste gedrückt = Original
        self._vorhang = 0.5               # Position der Trennlinie (0…1)
        self._ziehen = False

    # ------------------------------------------------------------ Schnittstelle
    def sizeHint(self):
        return QSize(800, 600)

    @property
    def modus(self) -> str:
        return self._modus

    def setze_modus(self, modus: str):
        if modus not in MODI:
            return
        if modus != self._modus:
            self._modus = modus
            self._zeige_original = False
            self.modus_geaendert.emit(modus)
        self._cursor()
        self.update()

    def umschalten(self):
        """B bzw. \\: in die Umschalt-Ansicht wechseln bzw. dort Original ⇄ Bearbeitung."""
        if self._modus != "umschalten":
            self.setze_modus("umschalten")
            self._zeige_original = True
        else:
            self._zeige_original = not self._zeige_original
        self.update()

    def zeigt_original(self) -> bool:
        return (self._modus == "umschalten" and self._zeige_original) or \
            (self._halten and self._modus in ("bearbeitung", "umschalten"))

    def setze_bilder(self, original: QPixmap, bearbeitung: QPixmap, fertig=True):
        self._original, self._bearbeitung = original, bearbeitung
        self._bearbeitung_fertig = fertig
        self._text = ""
        self.update()

    def zeige_text(self, text: str):
        """Meldung statt Bild (Laden, Datei fehlt …)."""
        self._original = self._bearbeitung = None
        self._text = text
        self.update()

    def text(self) -> str:
        return self._text

    # ------------------------------------------------------------ Geometrie
    def _einpassen(self, pm: QPixmap, rahmen: QRectF) -> QRectF:
        if pm is None or pm.isNull() or rahmen.width() < 2 or rahmen.height() < 2:
            return QRectF()
        s = min(rahmen.width() / pm.width(), rahmen.height() / pm.height())
        w, h = pm.width() * s, pm.height() * s
        return QRectF(rahmen.x() + (rahmen.width() - w) / 2,
                      rahmen.y() + (rahmen.height() - h) / 2, w, h)

    def _nebeneinander_rahmen(self):
        """Links/rechts oder oben/unten – was die größeren Bilder ergibt."""
        r = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        pm = self._original
        links = QRectF(r.x(), r.y() + UEBERSCHRIFT, (r.width() - LUECKE) / 2,
                       r.height() - UEBERSCHRIFT)
        rechts = QRectF(links.right() + LUECKE, links.y(), links.width(), links.height())
        h2 = (r.height() - LUECKE) / 2 - UEBERSCHRIFT
        oben = QRectF(r.x(), r.y() + UEBERSCHRIFT, r.width(), h2)
        unten = QRectF(r.x(), oben.bottom() + LUECKE + UEBERSCHRIFT, r.width(), h2)
        if pm is not None and not pm.isNull():
            a = self._einpassen(pm, links)
            b = self._einpassen(pm, oben)
            if b.width() * b.height() > a.width() * a.height() * 1.15:
                return oben, unten, "oben/unten"
        return links, rechts, "links/rechts"

    def _bildrechteck(self) -> QRectF:
        # unten bleibt ein Streifen für den Bedienhinweis frei
        return self._einpassen(self._original,
                               QRectF(self.rect()).adjusted(8, 8, -8, -8 - HINWEIS))

    # ------------------------------------------------------------ Zeichnen
    def _schild(self, p: QPainter, text: str, farbe: QColor, punkt: QPointF,
                ausrichtung="links", gross=False):
        f = QFont(self.font())
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * (1.25 if gross else 1.0))
        p.setFont(f)
        fm = QFontMetrics(f)
        w, h = fm.horizontalAdvance(text) + 20, fm.height() + 8
        x = punkt.x() if ausrichtung == "links" else (
            punkt.x() - w if ausrichtung == "rechts" else punkt.x() - w / 2)
        rr = QRectF(x, punkt.y(), w, h)
        pfad = QPainterPath()
        pfad.addRoundedRect(rr, h / 2, h / 2)
        p.fillPath(pfad, farbe)
        p.setPen(QColor("white"))
        p.drawText(rr, Qt.AlignCenter, text)

    def _hinweis(self, p: QPainter, text: str):
        f = QFont(self.font())
        f.setPointSizeF(f.pointSizeF() * 0.95)
        p.setFont(f)
        p.setPen(QColor("#a8a8a8"))
        r = QRectF(self.rect())
        p.drawText(QRectF(0, r.bottom() - HINWEIS - 6, r.width(), HINWEIS),
                   Qt.AlignHCenter | Qt.AlignVCenter, text)

    def _name_bearbeitung(self):
        return "Bearbeitung" if self._bearbeitung_fertig else "Bearbeitung (wird berechnet …)"

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), HINTERGRUND)
        if self._original is None or self._original.isNull():
            p.setPen(QColor("#bbbbbb"))
            p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, self._text)
            return
        orig, bearb = self._original, self._bearbeitung or self._original

        if self._modus == "nebeneinander":
            r1, r2, _ = self._nebeneinander_rahmen()
            for rahmen, pm, name, farbe in ((r1, orig, "Original", FARBE_ORIGINAL),
                                            (r2, bearb, self._name_bearbeitung(),
                                             FARBE_BEARBEITUNG)):
                ziel = self._einpassen(pm, rahmen)
                p.drawPixmap(ziel, pm, QRectF(pm.rect()))
                # Überschrift über dem Bild, mittig
                self._schild(p, name, farbe,
                             QPointF(ziel.center().x(), ziel.top() - UEBERSCHRIFT + 2),
                             "mitte")
            return

        ziel = self._bildrechteck()
        if self._modus == "vorhang":
            x = ziel.left() + ziel.width() * self._vorhang
            p.save()
            p.setClipRect(QRectF(ziel.left(), ziel.top(), x - ziel.left(), ziel.height()))
            p.drawPixmap(ziel, orig, QRectF(orig.rect()))
            p.setClipRect(QRectF(x, ziel.top(), ziel.right() - x, ziel.height()))
            p.drawPixmap(ziel, bearb, QRectF(bearb.rect()))
            p.restore()
            # Trennlinie mit Griff
            p.setPen(QPen(QColor("white"), 2))
            p.drawLine(QPointF(x, ziel.top()), QPointF(x, ziel.bottom()))
            mitte = QPointF(x, ziel.center().y())
            p.setBrush(QColor(255, 255, 255, 235))
            p.setPen(QPen(QColor(0, 0, 0, 90), 1))
            p.drawEllipse(mitte, 16, 16)
            p.setPen(QPen(QColor("#333"), 2))
            for d in (-1, 1):   # kleine Pfeile ◀ ▶
                spitze = QPointF(mitte.x() + d * 10, mitte.y())
                p.drawLine(spitze, QPointF(mitte.x() + d * 4, mitte.y() - 5))
                p.drawLine(spitze, QPointF(mitte.x() + d * 4, mitte.y() + 5))
            # Schilder in den oberen Ecken ihres Bereichs
            oben = ziel.top() + 10
            self._schild(p, "◀ Original", FARBE_ORIGINAL, QPointF(ziel.left() + 10, oben))
            self._schild(p, self._name_bearbeitung() + " ▶", FARBE_BEARBEITUNG,
                         QPointF(ziel.right() - 10, oben), "rechts")
            self._hinweis(p, "Trennlinie mit der Maus ziehen oder ins Bild klicken")
            return

        original = self.zeigt_original()
        pm = orig if original else bearb
        p.drawPixmap(ziel, pm, QRectF(pm.rect()))
        if original:
            self._schild(p, "Original", FARBE_ORIGINAL,
                         QPointF(ziel.center().x(), ziel.top() + 10), "mitte", gross=True)
        else:
            self._schild(p, self._name_bearbeitung(), FARBE_BEARBEITUNG,
                         QPointF(ziel.center().x(), ziel.top() + 10), "mitte", gross=True)
        if self._modus == "umschalten":
            self._hinweis(p, "Klicken oder Taste B bzw. \\ zum Umschalten")
        else:
            self._hinweis(p, "Maustaste gedrückt halten, um das Original zu sehen")

    # ------------------------------------------------------------ Maus
    def _cursor(self):
        if self._modus == "vorhang":
            self.setCursor(Qt.SplitHCursor)
        elif self._modus in ("umschalten", "bearbeitung"):
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.unsetCursor()

    def _vorhang_setzen(self, x):
        ziel = self._bildrechteck()
        if ziel.width() > 0:
            self._vorhang = min(1.0, max(0.0, (x - ziel.left()) / ziel.width()))
            self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton or self._original is None:
            return super().mousePressEvent(e)
        if self._modus == "vorhang":
            self._ziehen = True
            self._vorhang_setzen(e.position().x())
        elif self._modus == "umschalten":
            self._zeige_original = not self._zeige_original
            self.update()
        elif self._modus == "bearbeitung":
            self._halten = True
            self.update()

    def mouseMoveEvent(self, e):
        if self._ziehen:
            self._vorhang_setzen(e.position().x())

    def mouseReleaseEvent(self, e):
        self._ziehen = False
        if self._halten:
            self._halten = False
            self.update()

    def keyPressEvent(self, e):
        if self._modus == "vorhang" and e.key() in (Qt.Key_Left, Qt.Key_Right) and \
                e.modifiers() & Qt.AltModifier:
            self._vorhang = min(1.0, max(0.0, self._vorhang +
                                         (0.05 if e.key() == Qt.Key_Right else -0.05)))
            self.update()
            return
        super().keyPressEvent(e)
