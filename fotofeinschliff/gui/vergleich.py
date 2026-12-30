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


GRIFF = 9          # halbe Größe der Anfasser in Pixeln
FANG = 12          # Fangbereich für Kanten und Ecken


class VergleichsAnsicht(QWidget):
    modus_geaendert = Signal(str)
    zuschnitt_geaendert = Signal(list)    # [x, y, b, h] relativ, beim Loslassen
    doppelklick = Signal()                # Doppelklick ins Bild → Vollbild

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setMinimumSize(400, 300)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)
        self._modus = "umschalten"
        self._original: QPixmap | None = None
        self._bearbeitung: QPixmap | None = None
        self._bearbeitung_fertig = False
        self._text = ""
        self._zeige_original = False      # Umschalt-Ansicht
        self._halten = False              # Maustaste gedrückt = Original
        self._vorhang = 0.5               # Position der Trennlinie (0…1)
        self._ziehen = False
        # Zuschneide-Werkzeug
        self._zs_aktiv = False
        self._zs_bild: QPixmap | None = None
        self._zs = [0.0, 0.0, 1.0, 1.0]   # Rahmen in Bildpixeln: x, y, b, h
        self._zs_ratio = None             # Breite/Höhe in Pixeln oder None (frei)
        self._zs_info = ""
        self._zs_greifen = None           # (Art, Startpunkt, Startrahmen)

    # ------------------------------------------------------------ Schnittstelle
    def sizeHint(self):
        return QSize(800, 600)

    @property
    def modus(self) -> str:
        return self._modus

    def setze_modus(self, modus: str):
        if modus == "bearbeitung":      # frühere Ansicht »Nur Bearbeitung«
            modus = "umschalten"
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

    # ------------------------------------------------------------ Zuschneiden
    @property
    def zuschnitt_aktiv(self) -> bool:
        return self._zs_aktiv

    def zuschnitt_starten(self, bild: QPixmap, rahmen, ratio, info=""):
        """rahmen relativ [x, y, b, h]; ratio = Breite/Höhe in Pixeln oder None."""
        self._zs_aktiv = True
        self._zs_bild = bild
        self._zs_ratio = ratio
        self._zs_info = info
        w, h = bild.width(), bild.height()
        self._zs = [rahmen[0] * w, rahmen[1] * h, rahmen[2] * w, rahmen[3] * h]
        self.setCursor(Qt.ArrowCursor)
        self.setFocus()
        self.update()

    def zuschnitt_bild(self, bild: QPixmap):
        """Neues (z. B. gedrehtes) Bild, Rahmen bleibt relativ erhalten."""
        if self._zs_bild is not None and not self._zs_bild.isNull():
            rel = self.zuschnitt_rahmen()
            self._zs_bild = bild
            w, h = bild.width(), bild.height()
            self._zs = [rel[0] * w, rel[1] * h, rel[2] * w, rel[3] * h]
        else:
            self._zs_bild = bild
        self.update()

    def zuschnitt_setzen(self, rahmen, ratio, info=None):
        if self._zs_bild is None:
            return
        w, h = self._zs_bild.width(), self._zs_bild.height()
        self._zs = [rahmen[0] * w, rahmen[1] * h, rahmen[2] * w, rahmen[3] * h]
        self._zs_ratio = ratio
        if info is not None:
            self._zs_info = info
        self.update()

    def zuschnitt_info(self, info: str):
        self._zs_info = info
        self.update()

    def zuschnitt_rahmen(self) -> list:
        w, h = self._zs_bild.width(), self._zs_bild.height()
        x, y, b, hh = self._zs
        return [x / w, y / h, b / w, hh / h]

    def zuschnitt_beenden(self):
        self._zs_aktiv = False
        self._zs_greifen = None
        self._cursor()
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
        if self._zs_aktiv and self._zs_bild is not None and not self._zs_bild.isNull():
            self._zeichne_zuschnitt(p)
            return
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

    def _zs_ziel(self) -> QRectF:
        return self._einpassen(self._zs_bild,
                               QRectF(self.rect()).adjusted(24, 44, -24, -24 - HINWEIS))

    def _zs_widget_rect(self) -> QRectF:
        ziel = self._zs_ziel()
        s = ziel.width() / self._zs_bild.width()
        x, y, b, h = self._zs
        return QRectF(ziel.left() + x * s, ziel.top() + y * s, b * s, h * s)

    def _zeichne_zuschnitt(self, p: QPainter):
        ziel = self._zs_ziel()
        p.drawPixmap(ziel, self._zs_bild, QRectF(self._zs_bild.rect()))
        rr = self._zs_widget_rect()
        # außerhalb abdunkeln
        aussen = QPainterPath()
        aussen.addRect(ziel)
        innen = QPainterPath()
        innen.addRect(rr)
        p.fillPath(aussen.subtracted(innen), QColor(0, 0, 0, 165))
        # Drittel-Raster
        p.setPen(QPen(QColor(255, 255, 255, 110), 1))
        for i in (1, 2):
            x = rr.left() + rr.width() * i / 3
            y = rr.top() + rr.height() * i / 3
            p.drawLine(QPointF(x, rr.top()), QPointF(x, rr.bottom()))
            p.drawLine(QPointF(rr.left(), y), QPointF(rr.right(), y))
        p.setPen(QPen(QColor("white"), 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawRect(rr)
        # Anfasser an Ecken und Kanten
        p.setBrush(QColor("white"))
        p.setPen(QPen(QColor(0, 0, 0, 120), 1))
        for pt in self._anfasser(rr).values():
            p.drawRect(QRectF(pt.x() - GRIFF / 2 - 1, pt.y() - GRIFF / 2 - 1, GRIFF + 2, GRIFF + 2))
        self._schild(p, "Zuschneiden" + (f"  ·  {self._zs_info}" if self._zs_info else ""),
                     FARBE_BEARBEITUNG, QPointF(self.width() / 2, 8), "mitte")
        self._hinweis(p, "Rahmen verschieben oder an Ecken/Kanten ziehen  ·  "
                         "Enter oder R = fertig  ·  Esc = abbrechen")

    def _anfasser(self, rr: QRectF) -> dict:
        cx, cy = rr.center().x(), rr.center().y()
        return {"lo": rr.topLeft(), "ro": rr.topRight(), "lu": rr.bottomLeft(),
                "ru": rr.bottomRight(), "l": QPointF(rr.left(), cy),
                "r": QPointF(rr.right(), cy), "o": QPointF(cx, rr.top()),
                "u": QPointF(cx, rr.bottom())}

    def _zs_treffer(self, pos: QPointF):
        rr = self._zs_widget_rect()
        for art, pt in self._anfasser(rr).items():
            if abs(pos.x() - pt.x()) <= FANG and abs(pos.y() - pt.y()) <= FANG:
                return art
        if rr.contains(pos):
            return "verschieben"
        return None

    _CURSOR = {"lo": Qt.SizeFDiagCursor, "ru": Qt.SizeFDiagCursor,
               "ro": Qt.SizeBDiagCursor, "lu": Qt.SizeBDiagCursor,
               "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor,
               "o": Qt.SizeVerCursor, "u": Qt.SizeVerCursor,
               "verschieben": Qt.SizeAllCursor}

    def _zs_bildpunkt(self, pos: QPointF):
        ziel = self._zs_ziel()
        s = ziel.width() / self._zs_bild.width()
        return (pos.x() - ziel.left()) / s, (pos.y() - ziel.top()) / s

    def _zs_ziehen(self, pos: QPointF):
        art, (sx, sy), (x0, y0, b0, h0) = self._zs_greifen
        W, H = self._zs_bild.width(), self._zs_bild.height()
        px, py = self._zs_bildpunkt(pos)
        px, py = min(max(px, 0), W), min(max(py, 0), H)
        r = self._zs_ratio
        mind = max(16.0, min(W, H) * 0.03)
        if art == "verschieben":
            x = min(max(x0 + px - sx, 0), W - b0)
            y = min(max(y0 + py - sy, 0), H - h0)
            self._zs = [x, y, b0, h0]
        elif len(art) == 2:                      # Ecke: Gegenecke bleibt stehen
            ax = x0 + b0 if art[0] == "l" else x0
            ay = y0 + h0 if art[1] == "o" else y0
            b, h = max(abs(px - ax), mind), max(abs(py - ay), mind)
            if r:
                if b / h > r:
                    b = h * r
                else:
                    h = b / r
            richt_x = -1 if art[0] == "l" else 1
            richt_y = -1 if art[1] == "o" else 1
            b = min(b, ax if richt_x < 0 else W - ax)
            h = min(h, ay if richt_y < 0 else H - ay)
            if r:                                # nach dem Begrenzen erneut angleichen
                if b / h > r:
                    b = h * r
                else:
                    h = b / r
            x = ax - b if richt_x < 0 else ax
            y = ay - h if richt_y < 0 else ay
            self._zs = [x, y, b, h]
        else:                                    # Kante
            x, y, b, h = x0, y0, b0, h0
            if art in ("l", "r"):
                if art == "l":
                    b = max(x0 + b0 - px, mind)
                    x = x0 + b0 - b
                else:
                    b = max(px - x0, mind)
                if r:
                    cy = y0 + h0 / 2
                    h = b / r
                    hmax = 2 * min(cy, H - cy)
                    if h > hmax:
                        h = hmax
                        b = h * r
                        if art == "l":
                            x = x0 + b0 - b
                    y = cy - h / 2
            else:
                if art == "o":
                    h = max(y0 + h0 - py, mind)
                    y = y0 + h0 - h
                else:
                    h = max(py - y0, mind)
                if r:
                    cx = x0 + b0 / 2
                    b = h * r
                    bmax = 2 * min(cx, W - cx)
                    if b > bmax:
                        b = bmax
                        h = b / r
                        if art == "o":
                            y = y0 + h0 - h
                    x = cx - b / 2
            self._zs = [max(0, x), max(0, y), min(b, W), min(h, H)]
        self.update()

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
        if self._zs_aktiv:
            if e.button() == Qt.LeftButton:
                art = self._zs_treffer(e.position())
                if art:
                    self._zs_greifen = (art, self._zs_bildpunkt(e.position()), list(self._zs))
            return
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
        if self._zs_aktiv:
            if self._zs_greifen:
                self._zs_ziehen(e.position())
            else:
                art = self._zs_treffer(e.position())
                self.setCursor(self._CURSOR.get(art, Qt.ArrowCursor))
            return
        if self._ziehen:
            self._vorhang_setzen(e.position().x())

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton and not self._zs_aktiv and self._original is not None:
            if self._modus == "umschalten":      # der erste Klick hat schon umgeschaltet
                self._zeige_original = not self._zeige_original
                self.update()
            self.doppelklick.emit()
            return
        super().mouseDoubleClickEvent(e)

    def mouseReleaseEvent(self, e):
        if self._zs_aktiv:
            if self._zs_greifen:
                self._zs_greifen = None
                self.zuschnitt_geaendert.emit(self.zuschnitt_rahmen())
            return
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
