"""Eingebaute Hilfe: Hilfefenster mit Themen und Suche, Kurzanleitung, Tooltips."""
from __future__ import annotations

import os
import re

from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QVBoxLayout, QListWidget,
                               QListWidgetItem, QTextBrowser, QLineEdit, QLabel,
                               QMessageBox, QPushButton)

from ..core.werkzeuge import ressource

HILFE_ORDNER = ressource("hilfe")

THEMEN = [
    ("start", "Willkommen"),
    ("erste_schritte", "Erste Schritte"),
    ("projekte", "Projekte"),
    ("oberflaeche", "Die Oberfläche"),
    ("varianten", "Varianten & Stile auswählen"),
    ("regler", "Die Regler im Einzelnen"),
    ("zuschnitt", "Zuschnitt & Format"),
    ("raw", "RAW-Dateien entwickeln"),
    ("stapel", "Fotos exportieren"),
    ("lernen", "KI & Selbstlernen"),
    ("sicherheit", "Originale schützen (nicht-destruktiv)"),
    ("tastenkuerzel", "Tastenkürzel"),
    ("probleme", "Fragen & Probleme"),
]

# Kurztexte für Tooltips und "Was ist das?" (Umschalt+F1)
ERKLAERUNGEN = {
    "temperatur": "Macht das Bild wärmer (gelblich, +) oder kühler (bläulich, −). "
                  "Gleicht Farbstiche durch Kunstlicht oder Schatten aus.",
    "toenung": "Korrigiert Grün- (−) bzw. Magentastiche (+), z. B. durch "
               "Leuchtstoffröhren oder Blätterdach.",
    "belichtung": "Gesamthelligkeit in Blendenstufen (EV). +1 verdoppelt das Licht. "
                  "Arbeitet im linearen Lichtraum mit weicher Lichterschulter.",
    "kontrast": "Abstand zwischen hellen und dunklen Bereichen (S-Kurve).",
    "lichter": "Helle Bereiche abdunkeln (−) oder aufhellen (+). Holt Zeichnung in "
               "Himmel und Wolken zurück.",
    "tiefen": "Dunkle Bereiche aufhellen (+) oder abdunkeln (−), ohne die Lichter "
              "zu verändern. Ideal bei Gegenlicht.",
    "weiss": "Setzt den Weißpunkt: + macht die hellsten Stellen strahlender.",
    "schwarz": "Setzt den Schwarzpunkt: − macht tiefes Schwarz satter, + hebt es an "
               "(matter Look).",
    "dynamik": "Intelligente Sättigung: verstärkt vor allem blasse Farben und schont "
               "Hauttöne.",
    "saettigung": "Verstärkt oder verringert alle Farben gleichmäßig.",
    "klarheit": "Mitteltonkontrast: + gibt Struktur und Tiefe, − macht weich (z. B. "
                "für Porträts).",
    "dunst": "Entfernt Dunst und Schleier (+) oder fügt ihn als Stimmung hinzu (−). "
             "Basiert auf dem Dark-Channel-Verfahren.",
    "rauschen": "Mindert Bildrauschen. Farbrauschen wird stärker, Helligkeitsrauschen "
                "behutsam geglättet.",
    "schaerfe": "Schärft feine Details. Eine Maske schützt glatte Flächen vor "
                "verstärktem Rauschen.",
    "hdr": "Holt wie eine HDR-Aufnahme mehr aus Schatten und Lichtern heraus – aus "
           "einem einzigen Foto: dunkle Bereiche werden heller, helle behutsam "
           "dunkler, Details und Farben kräftiger. Wirkt kantenerhaltend, also ohne "
           "Lichthöfe. 20–40 ist dezent, ab 70 entsteht der typische HDR-Look. Ideal "
           "bei Gegenlicht und Landschaften mit hellem Himmel.",
    "vignette": "Dunkelt (−) oder hellt (+) die Bildränder ab und lenkt den Blick.",
    "schwarzweiss": "Wandelt in ein Schwarzweißbild mit klassischer Kanalmischung um.",
    "raw_belichtung": "Belichtungskorrektur direkt in den Sensordaten – verlustärmer "
                      "als der normale Belichtungsregler.",
    "raw": "Diese Optionen wirken vor dem eigentlichen Bearbeiten, direkt bei der "
           "Entwicklung der Sensordaten (16 Bit). Änderungen entwickeln die RAW-Datei "
           "neu und dauern daher einige Sekunden.",
    "raw_wb": "kamera = Weißabgleich wie bei der Aufnahme; auto = von LibRaw "
              "berechnet; tageslicht = feste Tageslicht-Werte des Sensors.",
    "raw_lichter": "Wie ausgefressene Lichter behandelt werden: mischen (natürlich), "
                   "rekonstruieren (holt mehr Zeichnung zurück, kann Farben "
                   "verfälschen), abschneiden (hart).",
    "raw_demosaik": "Verfahren zur Farbberechnung aus dem Sensormuster. AHD ist ein "
                    "guter Standard, DCB oft etwas feiner, LINEAR am schnellsten.",
    "raw_rauschen": "FBDD-Rauschminderung vor dem Demosaicing – hilft bei hohen ISO-"
                    "Werten gegen Farbflecken.",
    "objektiv": "Beseitigt Objektivfehler direkt nach der RAW-Entwicklung. "
                "automatisch: Kamera und Objektiv werden aus den EXIF-Daten gelesen und "
                "in der freien Lensfun-Datenbank (über 1200 Objektive) gesucht; das "
                "Profil korrigiert Verzeichnung passend zu Brennweite und Blende. "
                "manuell: Regler »Verzeichnung«. aus: keine Korrektur.",
    "verzeichnung": "Manuelle Verzeichnungskorrektur. + behebt Tonnenverzeichnung "
                    "(Linien wölben sich nach außen, typisch bei Weitwinkel), − behebt "
                    "Kissenverzeichnung (Linien wölben sich nach innen, typisch bei Tele). "
                    "Wird im Modus »automatisch« nur genutzt, wenn kein Profil gefunden wird.",
    "objektiv_waehlen": "Objektiv von Hand aus der Lensfun-Datenbank wählen, wenn die "
                        "EXIF-Daten fehlen oder falsch sind (z. B. adaptierte oder "
                        "manuelle Objektive). Die Wahl gilt für dieses Foto.",
    "objektiv_extras": "Nur mit gefundenem Profil: gleicht die Randabdunklung bzw. die "
                       "farbigen Säume (Querfehler, TCA) genau für dieses Objektiv aus.",
    "liste": "Alle Fotos des Projekts, auch aus verschiedenen Ordnern. Mit Strg/Umschalt "
             "mehrere auswählen, Entf nimmt sie aus dem Projekt (die Dateien bleiben). "
             "✔ = übernommen, ✎ = bearbeitet, ⚠ = Datei fehlt. Dateien und Ordner "
             "lassen sich hierher ziehen.",
    "varianten": "Mehrere fertige Ergebnis-Vorschläge. Klicken übernimmt die Variante "
                 "in die Regler, die Sie dann noch verfeinern können. Tasten 1–5 "
                 "wählen direkt. Die gewählte Variante ist blau umrandet und fett "
                 "beschriftet, ★ markiert Ihren Lieblingsstil.",
    "vorher": "Zeigt das unbearbeitete Foto (Taste B).",
    "vollbild": "Zeigt das Foto bildschirmfüllend (Taste F oder Doppelklick ins Bild). "
                "Ein Mausklick wechselt zwischen Original und Bearbeitung, ← / → "
                "blättern zum vorherigen / nächsten Foto, Esc beendet das Vollbild.",
    "ansicht_nebeneinander": "Original und Bearbeitung nebeneinander, beide mit "
                             "Überschrift (Taste Y). Bei breiten Fotos in einem schmalen "
                             "Fenster stehen sie übereinander.",
    "ansicht_umschalten": "Ein großes Bild, das zwischen Original und Bearbeitung "
                          "wechselt: ins Bild klicken oder Taste B bzw. \\. Ein Schild "
                          "oben zeigt, was gerade zu sehen ist.",
    "ansicht_vorhang": "Ein Bild, links das Original, rechts die Bearbeitung (Umschalt+Y). "
                       "Die Trennlinie lässt sich mit der Maus verschieben; Alt+←/→ "
                       "verschiebt sie schrittweise.",
    "zuschnitt": "Seitenverhältnis (Ausgabeformat) wählen, Foto zuschneiden und gerade "
                 "richten. Ein gewähltes Format wirkt sofort mit dem größtmöglichen "
                 "mittigen Ausschnitt; mit »Zuschneiden …« (R) legen Sie den Ausschnitt "
                 "selbst fest.",
    "zuschnitt_format": "Seitenverhältnis des Ergebnisses, z. B. 16:9 für Bildschirm und "
                        "Fernseher, 3:2 für Fotoabzüge, 1:1 für soziale Medien. »Original« "
                        "behält das Verhältnis des Fotos, »Frei« erlaubt jeden Ausschnitt.",
    "drehung": "Dreht das Foto um bis zu ±15°, z. B. für einen schiefen Horizont. Das Bild "
               "wird dabei so vergrößert, dass keine leeren Ecken entstehen.",
    "vorschau": "Die Vorschau des aktuellen Fotos. Welche Ansicht sie zeigt, wählen Sie "
                "über die Knöpfe darüber. Jedes Bild trägt ein Schild »Original« "
                "(grau) bzw. »Bearbeitung« (blau). Doppelklick öffnet das Vollbild.",
    "uebernehmen": "Bestätigt das aktuelle Ergebnis, lässt die KI daraus lernen und "
                   "springt zum nächsten Foto (Enter).",
    "automatik": "Setzt das Foto auf die automatische, natürliche Grundkorrektur.",
}


def _text_ohne_html(html: str) -> str:
    return re.sub(r"<[^>]+>", " ", html).lower()


class HilfeDialog(QDialog):
    def __init__(self, eltern=None):
        super().__init__(eltern)
        self.setWindowTitle("FotoFeinschliff – Hilfe")
        self.resize(1000, 700)
        self.setWindowFlag(Qt.WindowMinMaxButtonsHint, True)
        lay = QHBoxLayout(self)
        links = QVBoxLayout()
        self.suche = QLineEdit()
        self.suche.setPlaceholderText("Hilfe durchsuchen …")
        self.suche.textChanged.connect(self._filtern)
        self.themen = QListWidget()
        self.inhalte = {}
        for key, titel in THEMEN:
            pfad = os.path.join(HILFE_ORDNER, key + ".html")
            try:
                with open(pfad, encoding="utf-8") as f:
                    self.inhalte[key] = f.read()
            except OSError:
                self.inhalte[key] = f"<h1>{titel}</h1><p>Hilfedatei fehlt: {pfad}</p>"
            it = QListWidgetItem(titel)
            it.setData(Qt.UserRole, key)
            self.themen.addItem(it)
        self.themen.currentItemChanged.connect(self._thema)
        links.addWidget(self.suche)
        links.addWidget(self.themen)
        self.treffer = QLabel("")
        links.addWidget(self.treffer)
        lay.addLayout(links, 1)
        self.browser = QTextBrowser()
        self.browser.setOpenLinks(False)
        self.browser.anchorClicked.connect(self._link)
        self.browser.setSearchPaths([HILFE_ORDNER])
        lay.addWidget(self.browser, 3)

    def zeige(self, key="start"):
        for i in range(self.themen.count()):
            if self.themen.item(i).data(Qt.UserRole) == key:
                self.themen.setCurrentRow(i)
        self.show()
        self.raise_()
        self.activateWindow()

    def _thema(self, it, _=None):
        if it:
            self.browser.setHtml(self.inhalte[it.data(Qt.UserRole)])
            if self.suche.text().strip():
                self.browser.find(self.suche.text().strip())

    def _link(self, url: QUrl):
        s = url.toString()
        if s.startswith("http"):
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(url)
            return
        key = s.split("#")[0].replace(".html", "")
        self.zeige(key)

    def _filtern(self, text):
        t = text.strip().lower()
        n = 0
        for i in range(self.themen.count()):
            it = self.themen.item(i)
            sichtbar = not t or t in _text_ohne_html(self.inhalte[it.data(Qt.UserRole)])
            it.setHidden(not sichtbar)
            n += sichtbar
        self.treffer.setText(f"{n} Themen gefunden" if t else "")


KURZANLEITUNG = """
<h3>Willkommen bei FotoFeinschliff!</h3>
<ol>
<li><b>Neues Projekt</b> (Strg+N): Namen vergeben und Fotos aus beliebigen Ordnern
hinzufügen. Ihre Originale werden nie verändert.</li>
<li>Für jedes Foto erscheinen unten <b>Varianten</b> (Natürlich, Lebendig,
Dramatisch, Weich &amp; warm, Schwarzweiß). Klicken Sie die schönste an.</li>
<li>Bei Bedarf rechts verfeinern: bei RAW-Fotos zuerst die RAW-Entwicklung, dann
Zuschnitt &amp; Format, dann die Regler. <b>F</b> zeigt das Foto im Vollbild.</li>
<li><b>Enter</b> = Übernehmen &amp; lernen. Das Programm merkt sich Ihre Vorlieben
und sortiert ab 5 Fotos die Varianten nach Ihrem Geschmack (★ = Lieblingsstil).</li>
<li>Mit <b>Export → Fotos exportieren</b> (Strg+E) speichern Sie die Ergebnisse als JPEG.</li>
</ol>
<p>Mehrere Projekte können gleichzeitig offen sein (Registerkarten). Beim Schließen wird
der Bearbeitungsstand automatisch gespeichert. <b>F1</b> öffnet jederzeit die Hilfe,
<b>Umschalt+F1</b> erklärt jedes Bedienelement per Klick.</p>
"""


def zeige_kurzanleitung(eltern):
    QMessageBox.information(eltern, "Kurzanleitung", KURZANLEITUNG)
