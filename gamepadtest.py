#!/usr/bin/python3
"""GamepadTest als Programmfenster (PySide6 + QtWebEngine) mit Akku-Anzeige und Stick-Kalibrierung."""
import json
import os
import sys
import threading
import time
from pathlib import Path

PROJEKT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJEKT))
import akku  # noqa: E402
import kalibrierung  # noqa: E402

ARGS = sys.argv[1:]
MOCK = "--akku-mock" in ARGS
KALIB_MOCK = "--kalib-mock" in ARGS
DEBUG = "--debug" in ARGS
SOFTWARE = "--software" in ARGS
SELBSTTEST = os.environ.get("GT_KALIB_SELBSTTEST") == "1"
if SELBSTTEST and not KALIB_MOCK:
    print("GT_KALIB_SELBSTTEST ist nur mit --kalib-mock erlaubt und wird ignoriert.", file=sys.stderr)
    SELBSTTEST = False

# Umgebungsvariablen müssen vor QApplication gesetzt werden
if DEBUG:
    os.environ.setdefault("QTWEBENGINE_REMOTE_DEBUGGING", "9222")
if SOFTWARE:
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "") + " --disable-gpu").strip()
    os.environ["QT_QUICK_BACKEND"] = "software"

from PySide6.QtCore import QFile, QIODevice, QObject, QSettings, QTimer, QUrl, Signal, Slot  # noqa: E402
from PySide6.QtGui import QGuiApplication, QIcon, QKeySequence, QShortcut  # noqa: E402
from PySide6.QtWebChannel import QWebChannel  # noqa: E402
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineScript  # noqa: E402
from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox  # noqa: E402

INTERVALL_S = 3.0
UPOWER_ALLE = 3


class GtSeite(QWebEnginePage):
    """Seite, die JS-Konsolenmeldungen nur im Debug-Modus ausgibt."""

    def javaScriptConsoleMessage(self, stufe, nachricht, zeile, quelle):
        if DEBUG:
            print(f"[JS {stufe.name}] {nachricht} ({quelle}:{zeile})", file=sys.stderr, flush=True)


class AkkuLeser(QObject):
    """Liest Akkus in einem Hintergrund-Thread und meldet per Signal."""

    ergebnis = Signal(str)

    def __init__(self, mock, parent=None):
        super().__init__(parent)
        self._mock = mock
        self._stopp = threading.Event()
        self._thread = threading.Thread(target=self._lauf, daemon=True)

    def start(self):
        self._thread.start()

    def stopp(self):
        self._stopp.set()

    def _lauf(self):
        runde = 0
        upower_cache = []
        while not self._stopp.is_set():
            try:
                if self._mock:
                    liste = akku.mock_akkus(time.monotonic())
                else:
                    sysfs = akku.lese_schnell()
                    if runde % UPOWER_ALLE == 0:
                        upower_cache = akku.lese_ergaenzung(sysfs)
                    liste = sysfs + upower_cache
                daten = {"zeit": time.time(), "mock": self._mock, "akkus": liste}
            except Exception as e:  # Thread darf nie sterben
                daten = {"zeit": time.time(), "mock": self._mock, "fehler": str(e), "akkus": []}
            self.ergebnis.emit(json.dumps(daten, ensure_ascii=False))
            runde += 1
            self._stopp.wait(INTERVALL_S)


BRUECKEN_BEFEHLE = {"geraete", "vorbereiten", "messung", "mitte_start", "mitte_probe", "mitte_ende", "umfang_start",
                    "umfang_ende", "verwerfen", "abbrechen", "dauerhaft_speichern", "nachpruefen", "sicherungen",
                    "wiederherstellen_probe"}
DATEN_ORDNER = Path(kalibrierung.DATEN_ORDNER)
KALIB_MOCK_ORDNER = DATEN_ORDNER / "kalibrier-backup-test"


class KalibBruecke(QObject):
    """Brücke JS -> Python für die Stick-Kalibrierung. Aufträge laufen im Hintergrund-Thread."""

    meldung = Signal(str)

    def __init__(self, mock, parent=None):
        super().__init__(parent)
        self._mock = mock
        self._nr = 0
        self._nr_sperre = threading.Lock()
        self._stopp = threading.Event()
        if mock:
            kalibrierung.setze_mock_modus(True)
            self.mock_geraet = kalibrierung.MockDualSense()
            m = self.mock_geraet
            self.sitzung = kalibrierung.KalibrierSitzung(
                m.geraete, lambda g, p: kalibrierung.erzeuge_transport(g, p, mock=m),
                ordner=str(KALIB_MOCK_ORDNER), steam_fn=lambda: False, warte_fn=lambda t: None)
        else:
            self.mock_geraet = None
            self.sitzung = kalibrierung.KalibrierSitzung(
                kalibrierung.finde_geraete, lambda g, p: kalibrierung.erzeuge_transport(g, p))
        self._waechter = threading.Thread(target=self._wache, daemon=True)
        self._waechter.start()

    def _push(self, daten):
        self.meldung.emit(json.dumps(daten, ensure_ascii=False))

    def _wache(self):
        """Zeitlimits der Sitzung überwachen."""
        while not self._stopp.wait(5.0):
            try:
                r = self.sitzung.pruefe_zeitlimit()
            except Exception:
                r = None
            if r:
                r.update({"auftrag": 0, "befehl": "zeitlimit"})
                self._push(r)

    @Slot(str, result=str)
    def aufruf(self, json_text):
        try:
            d = json.loads(json_text)
            befehl = d["befehl"]
        except (ValueError, KeyError, TypeError):
            return json.dumps({"ok": False, "meldung": "Ungültiger Aufruf."})
        if befehl not in BRUECKEN_BEFEHLE:
            return json.dumps({"ok": False, "meldung": "Unbekannter Befehl."})
        with self._nr_sperre:
            self._nr += 1
            nr = self._nr
        threading.Thread(target=self._auftrag, args=(nr, befehl, d), daemon=True).start()
        return json.dumps({"ok": True, "auftrag": nr})

    def _auftrag(self, nr, befehl, d):
        s = self.sitzung
        try:
            if befehl == "messung":
                r = s.messung(str(d.get("phase", "")), d.get("daten"))
            elif befehl == "dauerhaft_speichern":
                r = s.dauerhaft_speichern(d.get("bestaetigung"))
            elif befehl == "wiederherstellen_probe":
                r = s.wiederherstellen_probe(d.get("datei"))
            elif befehl == "nachpruefen":
                if self.mock_geraet is not None:
                    self.mock_geraet.simuliere_neustart()  # Testmodus: Controller "aus- und einschalten"
                r = s.nachpruefen()
            elif befehl == "abbrechen":
                r = s.abbrechen()
            else:
                r = getattr(s, befehl)()
        except Exception as e:  # Thread darf nie sterben
            r = {"ok": False, "zustand": s.zustand, "meldung": "Interner Fehler: %s" % e}
        r = dict(r)
        r.update({"auftrag": nr, "befehl": befehl})
        self._push(r)

    def beim_schliessen(self):
        """False, wenn gerade dauerhaft gespeichert wird (Schließen blockieren)."""
        self._stopp.set()
        return self.sitzung.schliessen()


class Fenster(QMainWindow):
    def __init__(self, app):
        super().__init__()
        self.setWindowTitle("Gamepad-Test")
        self.setMinimumSize(900, 600)
        self.einst = QSettings("d6", "gamepadtest")
        self.resize(1400, 900)
        geo = self.einst.value("geometrie")
        if geo:
            self.restoreGeometry(geo)

        daten_pfad = DATEN_ORDNER
        daten_pfad.mkdir(parents=True, exist_ok=True)
        self.profil = QWebEngineProfile("gamepadtest", app)
        self.profil.setPersistentStoragePath(str(daten_pfad))

        self.view = QWebEngineView(self)
        self.seite = GtSeite(self.profil, self.view)
        self.view.setPage(self.seite)
        self.setCentralWidget(self.view)

        skript = QWebEngineScript()
        skript.setName("gt_nativ")
        skript.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        skript.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        sicherung = str(KALIB_MOCK_ORDNER) if KALIB_MOCK else kalibrierung.SICHERUNGS_ORDNER
        if not kalibrierung.WINDOWS:
            sicherung = sicherung.replace(str(Path.home()), "~", 1)
        skript.setSourceCode("window.GT_NATIV = {version: 3, mock: %s, kalib: true, kalibMock: %s, plattform: %s, "
                             "sicherungsOrdner: %s};"
                             % ("true" if MOCK else "false", "true" if KALIB_MOCK else "false",
                                json.dumps("windows" if kalibrierung.WINDOWS else "linux"), json.dumps(sicherung)))

        # qwebchannel.js aus dem Qt-Ressourcensystem vor gt_nativ einfügen
        qwc = QFile(":/qtwebchannel/qwebchannel.js")
        if qwc.open(QIODevice.OpenModeFlag.ReadOnly):
            quelle = bytes(qwc.readAll()).decode("utf-8")
            qwc.close()
            ks = QWebEngineScript()
            ks.setName("qwebchannel")
            ks.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            ks.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            ks.setSourceCode(quelle)
            self.seite.scripts().insert(ks)
        self.seite.scripts().insert(skript)

        self.bruecke = KalibBruecke(KALIB_MOCK, self)
        self.bruecke.meldung.connect(self.pushe_kalib)
        self.kanal = QWebChannel(self.seite)
        self.kanal.registerObject("gtKalib", self.bruecke)
        self.seite.setWebChannel(self.kanal)

        zoom = self.einst.value("zoom", 1.0)
        try:
            self.view.setZoomFactor(float(zoom))
        except (TypeError, ValueError):
            pass

        for taste, fn in (("F11", self.vollbild), ("Ctrl+R", self.view.reload), ("F5", self.view.reload),
                          ("Ctrl+Q", self.close), ("Ctrl+0", lambda: self.zoom(None)),
                          ("Ctrl++", lambda: self.zoom(0.1)), ("Ctrl+=", lambda: self.zoom(0.1)),
                          ("Ctrl+-", lambda: self.zoom(-0.1))):
            QShortcut(QKeySequence(taste), self, activated=fn)

        self.seite.loadFinished.connect(self._geladen)
        self._letzter_push = None
        self.leser = AkkuLeser(MOCK, self)
        self.leser.ergebnis.connect(self.pushe)
        self.view.load(QUrl.fromLocalFile(str(PROJEKT / "index.html")))
        self.leser.start()

    def vollbild(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def zoom(self, delta):
        z = 1.0 if delta is None else max(0.25, min(5.0, self.view.zoomFactor() + delta))
        self.view.setZoomFactor(z)
        self.einst.setValue("zoom", z)

    def _geladen(self, ok):
        if ok and self._letzter_push:
            self.pushe(self._letzter_push)
        if DEBUG:
            print(f"Seite geladen: {ok}", file=sys.stderr, flush=True)
        if ok and SELBSTTEST:
            QTimer.singleShot(1500, self._selbsttest)

    def _selbsttest(self):
        """Nur Debug + --kalib-mock: stößt geraete -> vorbereiten -> Mitte/Umfang-Ablauf per JS-Brücke an."""
        js = ("(function w(n){var o=window.__gtKalibObj;"
              "if(!o){if(n<40)setTimeout(function(){w(n+1)},250);else console.log('SELBSTTEST: keine Brücke');return;}"
              "var folge=['geraete','vorbereiten','mitte_start','mitte_probe','mitte_probe','mitte_probe','mitte_probe',"
              "'mitte_ende','umfang_start','umfang_ende','verwerfen','abbrechen'];"
              "(function weiter(i){if(i>=folge.length){console.log('SELBSTTEST fertig');return;}"
              "o.aufruf(JSON.stringify({befehl:folge[i]}),function(a){console.log('SELBSTTEST '+folge[i]+' -> '+a);"
              "setTimeout(function(){weiter(i+1)},400);});})(0);})(0);")
        self.seite.runJavaScript(js)

    def pushe_kalib(self, text):
        """Hauptthread: Kalibrier-Meldung an die Seite."""
        self.seite.runJavaScript(f"window.gtKalibMeldung && window.gtKalibMeldung({text})")
        if DEBUG:
            print(f"Kalib-Push: {text[:300]}", file=sys.stderr, flush=True)

    def pushe(self, text):
        """Läuft im Hauptthread (Signal): Daten an die Seite übergeben."""
        self._letzter_push = text
        self.seite.runJavaScript(f"window.gtAkkuUpdate && window.gtAkkuUpdate({text})")
        if DEBUG:
            try:
                n = len(json.loads(text).get("akkus", []))
            except ValueError:
                n = -1
            print(f"Akku-Push: {n} Einträge", file=sys.stderr, flush=True)

    def closeEvent(self, ev):
        if not self.bruecke.beim_schliessen():
            ev.ignore()
            QMessageBox.information(self, "Bitte warten", "Der Controller speichert gerade. "
                                    "Bitte kurz warten und dann erneut schließen.")
            return
        self.leser.stopp()
        self.einst.setValue("geometrie", self.saveGeometry())
        self.einst.setValue("zoom", self.view.zoomFactor())
        # erst Seite, dann Profil freigeben
        self.view.setPage(None)
        self.seite.deleteLater()
        super().closeEvent(ev)


def main():
    if sys.platform == "win32":
        try:  # eigenes Taskleisten-Symbol statt dem von Python
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("d6.gamepadtest")
        except Exception:
            pass
    QApplication.setApplicationName("GamepadTest")
    QGuiApplication.setDesktopFileName("gamepadtest")
    app = QApplication([sys.argv[0]] + [a for a in ARGS if a not in ("--akku-mock", "--kalib-mock", "--debug", "--software")])
    app.setWindowIcon(QIcon(str(PROJEKT / "gamepadtest.svg")))
    fenster = Fenster(app)
    fenster.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
