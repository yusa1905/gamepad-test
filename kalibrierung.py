#!/usr/bin/python3
"""Dauerhafte Stick-Kalibrierung für den DualSense (PS5) per USB.

Nur Standardbibliothek, kein Qt. Aufbau siehe PLAN.md (v3).

SICHERHEIT: Alle Befehle an den Controller stehen in einer festen Whitelist
(BEFEHLE). Alles andere wird mit VerbotenerBefehl abgelehnt. Die Kalibrierung
läuft zuerst nur im RAM (Probelauf); erst "dauerhaft_speichern" schreibt in den
Controller-Speicher (NVS).

# UNSICHER: Das Protokoll ist inoffiziell (Community-Wissen), nicht von Sony
# dokumentiert. Jede unerwartete Antwort führt zum sofortigen Abbruch.
"""
import datetime
try:
    import fcntl  # nur Linux (hidraw-ioctl)
except ImportError:  # Windows: keine echte Kalibrierung, nur Testmodus
    fcntl = None
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time

# ============================================================================
# 1. Konstanten
# ============================================================================
WINDOWS = sys.platform == "win32"


def daten_ordner():
    """Programmdaten: Linux ~/.local/share/gamepadtest, Windows %LOCALAPPDATA%\\gamepadtest."""
    if WINDOWS:
        basis = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        return os.path.join(basis, "gamepadtest")
    return os.path.join(os.path.expanduser("~"), ".local", "share", "gamepadtest")


DATEN_ORDNER = daten_ordner()
SICHERUNGS_ORDNER = os.path.join(DATEN_ORDNER, "kalibrier-backup")

BUS_USB = 3
BUS_BLUETOOTH = 5
VID_SONY = "054c"
PID_DUALSENSE = "0ce6"
PID_EDGE = "0df2"
PIDS_DS4 = ("05c4", "09cc")

# Hersteller, deren Geräte in der Liste auftauchen (andere HID-Geräte wie Tastaturen werden ignoriert)
BEKANNTE_HERSTELLER = ("054c", "045e", "2dc8", "057e", "28de", "0f0d", "0e6f")

# Zustände
LEER, BEREIT, MITTE, MITTE_FERTIG, UMFANG = "LEER", "BEREIT", "MITTE", "MITTE_FERTIG", "UMFANG"
PROBELAUF, PROBELAUF_WIEDERHERSTELLUNG, BEWERTET = "PROBELAUF", "PROBELAUF_WIEDERHERSTELLUNG", "BEWERTET"
SPEICHERT, GESPEICHERT, FEHLER = "SPEICHERT", "GESPEICHERT", "FEHLER"
RAM_ZUSTAENDE = (MITTE, MITTE_FERTIG, UMFANG, PROBELAUF, PROBELAUF_WIEDERHERSTELLUNG, BEWERTET)

BESTAETIGUNGSTEXT = "DAUERHAFT SPEICHERN"
ANLAESSE = ("vor-kalibrierung", "vor-wiederherstellung", "nach-probelauf", "nach-speichern")

ZEITLIMIT_SITZUNG_S = 600   # RAM verändert, kein Abschluss
ZEITLIMIT_UMFANG_S = 300    # Umfang-Modus offen
WARTE_ANTWORT_S = 0.1       # Pause zwischen Senden und Antwort lesen

# Plausibilität (# UNSICHER: Heuristik, Startwerte)
MITTE_GUT = 0.04
MITTE_MAESSIG = 0.08
MITTE_STREUUNG_MAX = 0.03
MITTE_MIN_PROBEN = 60
SEKTOREN = 36
UMFANG_SEKTOR_MIN = 0.85
UMFANG_HAUPT_MIN = 0.95
FT_WARN_ABW = 0.20
FT_FEHLER_ABW = 0.50
NACHHER_TOLERANZ = 0.01


def _ioc(richtung, nr, laenge):
    return (richtung << 30) | (laenge << 16) | (0x48 << 8) | nr


HIDIOCGRAWINFO = _ioc(2, 0x03, 8)  # struct {u32 bustype; s16 vendor; s16 product}


def HIDIOCSFEATURE(n):
    return _ioc(3, 0x06, n)


def HIDIOCGFEATURE(n):
    return _ioc(3, 0x07, n)


# ============================================================================
# Fehlerklassen
# ============================================================================
class KalibFehler(Exception):
    """Allgemeiner Fehler mit deutschem Text (führt zum Abbruch)."""

    def __init__(self, text_de, roh_hex=""):
        super().__init__(text_de)
        self.text_de = text_de
        self.roh_hex = roh_hex


class ProtokollFehler(KalibFehler):
    """Unerwartete Antwort des Controllers."""

    art = "protokoll"


class VerbotenerBefehl(KalibFehler):
    """Byte-Folge steht nicht in der Whitelist."""


class IdentitaetsFehler(KalibFehler):
    """Der Controller ist nicht mehr derselbe (oder nicht mehr da)."""


class Abgelehnt(Exception):
    """Aufruf ist im aktuellen Zustand/mit diesen Angaben nicht erlaubt (keine Änderung am Gerät)."""

    def __init__(self, text_de):
        super().__init__(text_de)
        self.text_de = text_de


# ============================================================================
# 2. HID-Deskriptor-Parser
# ============================================================================
def parse_feature_groessen(deskriptor):
    """Liest aus einem HID-Report-Deskriptor die Feature-Report-Größen (Nutzlast in Bytes, ohne ID-Byte)."""
    groessen = {}
    glob = {"id": 0, "size": 0, "count": 0}
    stapel = []
    i = 0
    n = len(deskriptor)
    while i < n:
        b = deskriptor[i]
        if b == 0xFE:  # Long Item überspringen
            laenge = deskriptor[i + 1] if i + 1 < n else 0
            i += 3 + laenge
            continue
        gr = (0, 1, 2, 4)[b & 3]
        wert = int.from_bytes(deskriptor[i + 1:i + 1 + gr], "little") if gr else 0
        tag = b & 0xFC
        if tag == 0x84:
            glob["id"] = wert
        elif tag == 0x74:
            glob["size"] = wert
        elif tag == 0x94:
            glob["count"] = wert
        elif tag == 0xA4:  # Push
            stapel.append(dict(glob))
        elif tag == 0xB4:  # Pop
            if stapel:
                glob = stapel.pop()
        elif tag == 0xB0:  # Main: Feature
            groessen[glob["id"]] = groessen.get(glob["id"], 0) + glob["size"] * glob["count"]
        i += 1 + gr
    return {k: v // 8 for k, v in groessen.items()}


# ============================================================================
# 3. Gerätesuche (nur sysfs, öffnet nichts)
# ============================================================================
def bewerte_geraet(bus_nr, vid, pid):
    """Gibt (einstufung, hinweis) für ein Gerät zurück."""
    vid, pid = vid.lower(), pid.lower()
    if vid == VID_SONY and pid == PID_DUALSENSE:
        if bus_nr == BUS_USB:
            return "unterstuetzt", "DualSense per USB: Kalibrierung möglich."
        return "nur_usb", "Bitte per USB-Kabel anschließen (per Bluetooth wird aus Sicherheitsgründen nicht kalibriert)."
    if vid == VID_SONY and pid == PID_EDGE:
        return "gesperrt_edge", ("DualSense Edge: nicht unterstützt (anderes Speicherverfahren mit Profilen, "
                                 "zu riskant für dieses Programm).")
    if vid == VID_SONY and pid in PIDS_DS4:
        return "gesperrt_ds4", ("PS4-Controller: technisch möglich, aber die alten Werte lassen sich nicht auslesen. "
                                "Ohne Sicherung wird bewusst nichts angeboten.")
    if vid == "045e":
        return "nicht_unterstuetzt", "Xbox-Controller: es gibt keinen belegten Weg zur Kalibrierung."
    if vid == "2dc8":
        return "nicht_unterstuetzt", ("8BitDo: kein belegtes Protokoll. Manche Modelle lassen sich per Tastenkombination "
                                      "oder Hersteller-Software kalibrieren (siehe Anleitung des Herstellers).")
    return "nicht_unterstuetzt", ("Dieser Controller wird nicht unterstützt. Falls vorhanden, bitte die Anleitung "
                                  "des Herstellers nutzen.")


def finde_geraete(sysfs_root="/sys"):
    """Listet bekannte Controller über sysfs auf. Öffnet KEINE Gerätedatei.
    Unter Windows: siehe finde_geraete_windows()."""
    if WINDOWS and sysfs_root == "/sys":
        return finde_geraete_windows()
    basis = os.path.join(sysfs_root, "class", "hidraw")
    try:
        namen = sorted(os.listdir(basis), key=lambda s: int(re.sub(r"\D", "", s) or 0))
    except OSError:
        return []
    ergebnis = []
    for name in namen:
        if not re.fullmatch(r"hidraw\d+", name):
            continue
        try:
            with open(os.path.join(basis, name, "device", "uevent"), encoding="utf-8", errors="replace") as f:
                zeilen = f.read().splitlines()
        except OSError:
            continue
        werte = {}
        for z in zeilen:
            if "=" in z:
                k, v = z.split("=", 1)
                werte[k] = v
        m = re.fullmatch(r"([0-9A-Fa-f]{4}):([0-9A-Fa-f]{8}):([0-9A-Fa-f]{8})", werte.get("HID_ID", ""))
        if not m:
            continue
        bus_nr = int(m.group(1), 16)
        vid = m.group(2)[-4:].lower()
        pid = m.group(3)[-4:].lower()
        if vid not in BEKANNTE_HERSTELLER:
            continue
        einstufung, hinweis = bewerte_geraet(bus_nr, vid, pid)
        bus = {BUS_USB: "usb", BUS_BLUETOOTH: "bluetooth"}.get(bus_nr, "andere")
        ergebnis.append({"hidraw": name, "bus": bus, "bus_nr": bus_nr, "vid": vid, "pid": pid,
                         "name": werte.get("HID_NAME", ""), "mac": werte.get("HID_UNIQ", "").lower(),
                         "einstufung": einstufung, "hinweis": hinweis})
    return ergebnis


# ---------------------------------------------------------------------------
# Windows: Gerätesuche über hidapi
# ---------------------------------------------------------------------------
WIN_BUS = {1: BUS_USB, 2: BUS_BLUETOOTH}
REPORT_PAIRING = 0x09  # nur lesen; so holt auch der Linux-Treiber hid-playstation die MAC


def _hid_modul():
    try:
        import hid  # Paket "hidapi"
        return hid
    except ImportError:
        return None


def _pfad_text(pfad):
    return pfad.decode("utf-8", "replace") if isinstance(pfad, bytes) else str(pfad)


def win_geraete_id(pfad):
    """Kurze, stabile Kennung für einen Windows-HID-Pfad (ersetzt den hidraw-Namen)."""
    import hashlib
    return "win-" + hashlib.sha1(_pfad_text(pfad).lower().encode("utf-8")).hexdigest()[:12]


def _win_bus(d):
    bus = WIN_BUS.get(d.get("bus_type"))
    if bus is None:
        p = _pfad_text(d.get("path")).lower()
        bus = BUS_BLUETOOTH if ("00001124-0000-1000-8000-00805f9b34fb" in p or "bth" in p) else BUS_USB
    return bus


def _win_enumerate(hid_mod):
    """Gamepad-Schnittstellen bekannter Hersteller, je Pfad einmal."""
    ergebnis, gesehen = [], set()
    for d in hid_mod.enumerate():
        vid = "%04x" % (d.get("vendor_id") or 0)
        if vid not in BEKANNTE_HERSTELLER:
            continue
        if d.get("usage_page") != 1 or d.get("usage") not in (4, 5, 8):
            continue
        pfad = d.get("path")
        if pfad in gesehen:
            continue
        gesehen.add(pfad)
        ergebnis.append(d)
    return ergebnis


def _win_mac_usb(hid_mod, pfad):
    """MAC eines DualSense per USB aus dem Pairing-Report 0x09 (nur lesen), Format wie Linux (HID_UNIQ)."""
    dev = hid_mod.device()
    try:
        dev.open_path(pfad)
        buf = bytes(dev.get_feature_report(REPORT_PAIRING, 64))
    except (OSError, IOError, ValueError):
        return ""
    finally:
        try:
            dev.close()
        except Exception:
            pass
    if len(buf) < 7 or buf[0] != REPORT_PAIRING:
        return ""
    return ":".join("%02x" % b for b in reversed(buf[1:7]))


def finde_geraete_windows(hid_mod=None):
    """Windows-Gegenstück zu finde_geraete(). Öffnet nur einen DualSense per USB, und auch den nur
    lesend (Pairing-Report 0x09), um die MAC zu bestimmen."""
    hid_mod = hid_mod or _hid_modul()
    if hid_mod is None:
        return []
    ergebnis = []
    try:
        liste = _win_enumerate(hid_mod)
    except Exception:
        return []
    for d in liste:
        vid = "%04x" % d.get("vendor_id")
        pid = "%04x" % d.get("product_id")
        bus_nr = _win_bus(d)
        einstufung, hinweis = bewerte_geraet(bus_nr, vid, pid)
        bus = {BUS_USB: "usb", BUS_BLUETOOTH: "bluetooth"}.get(bus_nr, "andere")
        if bus_nr == BUS_USB and vid == VID_SONY and pid == PID_DUALSENSE:
            mac = _win_mac_usb(hid_mod, d.get("path"))
        else:
            roh = re.sub(r"[^0-9a-fA-F]", "", d.get("serial_number") or "")
            mac = ":".join(roh[i:i + 2] for i in range(0, 12, 2)).lower() if len(roh) == 12 else ""
        ergebnis.append({"hidraw": win_geraete_id(d.get("path")), "bus": bus, "bus_nr": bus_nr, "vid": vid, "pid": pid,
                         "name": (d.get("product_string") or "").strip(), "mac": mac,
                         "einstufung": einstufung, "hinweis": hinweis})
    return ergebnis


# ============================================================================
# Protokolldatei
# ============================================================================
class Protokolldatei:
    """Schreibt Hex-Verlauf mit Zeit (Rechte 0600)."""

    def __init__(self, pfad):
        self.pfad = pfad
        os.makedirs(os.path.dirname(pfad), mode=0o700, exist_ok=True)
        fd = os.open(pfad, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_CLOEXEC", 0), 0o600)
        os.close(fd)

    def schreibe(self, zeile):
        try:
            with open(self.pfad, "a", encoding="utf-8") as f:
                f.write("%s %s\n" % (datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3], zeile))
        except OSError:
            pass  # Protokoll darf nie den Ablauf stören


# ============================================================================
# 4. Transport (kennt nur Bytes, keine Befehle)
# ============================================================================
_MOCK_MODUS = False


def setze_mock_modus(an):
    """Im Mock-Modus darf nie ein echtes Gerät geöffnet werden."""
    global _MOCK_MODUS
    _MOCK_MODUS = bool(an)


class HidrawTransport:
    """Direkter Zugriff auf genau ein /dev/hidrawN per ioctl (Feature-Reports)."""

    def __init__(self, pfad_dev, feature_groessen, protokoll=None):
        assert not _MOCK_MODUS, "Im Mock-Modus darf kein echtes Gerät geöffnet werden"
        if not re.fullmatch(r"/dev/hidraw\d+", pfad_dev):
            raise KalibFehler("Ungültiger Gerätepfad.")
        self.pfad = pfad_dev
        self.groessen = dict(feature_groessen)
        self.protokoll = protokoll
        if fcntl is None:
            raise KalibFehler("hidraw gibt es nur unter Linux.")
        self.fd = os.open(pfad_dev, os.O_RDWR | getattr(os, "O_CLOEXEC", 0))

    def _log(self, text):
        if self.protokoll:
            self.protokoll.schreibe(text)

    def _laenge(self, report_id):
        if report_id not in self.groessen:
            raise ProtokollFehler("Der Controller kennt den Report 0x%02x nicht." % report_id)
        return 1 + self.groessen[report_id]

    def sende(self, report_id, daten):
        n = self._laenge(report_id)
        daten = bytes(daten)
        if 1 + len(daten) > n:
            raise ProtokollFehler("Befehl zu lang für Report 0x%02x." % report_id)
        puffer = bytearray(n)
        puffer[0] = report_id
        puffer[1:1 + len(daten)] = daten
        self._log("SEND " + bytes(puffer).hex())
        fcntl.ioctl(self.fd, HIDIOCSFEATURE(n), bytes(puffer))

    def hole(self, report_id):
        n = self._laenge(report_id)
        puffer = bytearray(n)
        puffer[0] = report_id
        res = fcntl.ioctl(self.fd, HIDIOCGFEATURE(n), puffer, True)
        if not isinstance(res, int) or res < 1:
            raise ProtokollFehler("Leere Antwort vom Controller.")
        roh = bytes(puffer[:res])
        self._log("GET  " + roh.hex())
        return roh

    def info(self):
        puffer = bytearray(8)
        fcntl.ioctl(self.fd, HIDIOCGRAWINFO, puffer, True)
        bus, vid, pid = struct.unpack("<Ihh", bytes(puffer))
        return bus, vid & 0xFFFF, pid & 0xFFFF

    def schliessen(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            finally:
                self.fd = None


class WinHidTransport:
    """Windows: genau ein HID-Gerät über hidapi (Feature-Reports). Gleiche Schnittstelle wie HidrawTransport."""

    def __init__(self, pfad, feature_groessen, protokoll=None, hid_mod=None):
        assert not _MOCK_MODUS, "Im Mock-Modus darf kein echtes Gerät geöffnet werden"
        self.hid = hid_mod or _hid_modul()
        if self.hid is None:
            raise KalibFehler("Das Python-Paket 'hidapi' fehlt (pip install hidapi).")
        self.pfad = pfad
        self.groessen = dict(feature_groessen)
        self.protokoll = protokoll
        self.dev = self.hid.device()
        try:
            self.dev.open_path(pfad)
        except (OSError, IOError) as e:
            self.dev = None
            raise KalibFehler("Der Controller lässt sich nicht öffnen: %s" % e)

    def _log(self, text):
        if self.protokoll:
            self.protokoll.schreibe(text)

    def _laenge(self, report_id):
        if report_id not in self.groessen:
            raise ProtokollFehler("Der Controller kennt den Report 0x%02x nicht." % report_id)
        return 1 + self.groessen[report_id]

    def sende(self, report_id, daten):
        n = self._laenge(report_id)
        daten = bytes(daten)
        if 1 + len(daten) > n:
            raise ProtokollFehler("Befehl zu lang für Report 0x%02x." % report_id)
        puffer = bytearray(n)
        puffer[0] = report_id
        puffer[1:1 + len(daten)] = daten
        self._log("SEND " + bytes(puffer).hex())
        try:
            res = self.dev.send_feature_report(bytes(puffer))
        except (OSError, IOError, ValueError) as e:
            raise ProtokollFehler("Senden an den Controller fehlgeschlagen: %s" % e)
        if res is None or res < 0:
            raise ProtokollFehler("Senden an den Controller fehlgeschlagen.")

    def hole(self, report_id):
        n = self._laenge(report_id)
        try:
            # Windows verlangt mindestens die größte Feature-Länge des Geräts; auf die echte Länge kürzen
            roh = bytes(self.dev.get_feature_report(report_id, max(n, 512)))
        except (OSError, IOError, ValueError) as e:
            raise ProtokollFehler("Lesen vom Controller fehlgeschlagen: %s" % e)
        if len(roh) < 1:
            raise ProtokollFehler("Leere Antwort vom Controller.")
        roh = roh[:n]
        self._log("GET  " + roh.hex())
        return roh

    def info(self):
        """(bus, vid, pid) des geöffneten Pfads, frisch aus der Geräteliste; (0, 0, 0), wenn er weg ist."""
        try:
            for d in self.hid.enumerate():
                if d.get("path") == self.pfad:
                    return _win_bus(d), d.get("vendor_id") & 0xFFFF, d.get("product_id") & 0xFFFF
        except Exception:
            pass
        return 0, 0, 0

    def schliessen(self):
        if self.dev is not None:
            try:
                self.dev.close()
            finally:
                self.dev = None


def _erzeuge_win_transport(geraet, protokoll, hid_mod=None):
    """Windows: Pfad nur aus einer frischen Gerätesuche (über die Kennung), Größen aus dem Deskriptor."""
    hid_mod = hid_mod or _hid_modul()
    if hid_mod is None:
        raise KalibFehler("Das Python-Paket 'hidapi' fehlt (pip install hidapi).")
    kennung = geraet.get("hidraw", "")
    treffer = [d for d in _win_enumerate(hid_mod) if win_geraete_id(d.get("path")) == kennung]
    if len(treffer) != 1:
        raise KalibFehler("Ungültiges Gerät.")
    pfad = treffer[0].get("path")
    dev = hid_mod.device()
    try:
        dev.open_path(pfad)
        groessen = parse_feature_groessen(bytes(dev.get_report_descriptor(4096)))
    except (OSError, IOError, ValueError) as e:
        raise KalibFehler("Der Report-Deskriptor des Controllers ist nicht lesbar: %s" % e)
    finally:
        try:
            dev.close()
        except Exception:
            pass
    fehlend = [hex(r) for r in (0x20, 0x80, 0x81, 0x82, 0x83) if r not in groessen]
    if fehlend:
        raise KalibFehler("Der Controller liefert nicht die erwarteten Berichte (%s). Zur Sicherheit abgebrochen."
                          % ", ".join(fehlend))
    return WinHidTransport(pfad, groessen, protokoll, hid_mod)


def erzeuge_transport(geraet, protokoll=None, mock=None, sysfs_root="/sys"):
    """Transport-Fabrik. Mock: gibt den Mock zurück und öffnet NIE ein echtes Gerät.
    Echt: Gerätepfad nur aus der sysfs-Suche (hidraw-Name), Größen aus dem Deskriptor."""
    if mock is not None:
        assert _MOCK_MODUS, "Mock nur im Mock-Modus"
        mock.protokoll = protokoll
        return mock
    assert not _MOCK_MODUS
    if WINDOWS and sysfs_root == "/sys":
        return _erzeuge_win_transport(geraet, protokoll)
    name = geraet.get("hidraw", "")
    if not re.fullmatch(r"hidraw\d+", name):
        raise KalibFehler("Ungültiges Gerät.")
    pfad_desc = os.path.join(sysfs_root, "class", "hidraw", name, "device", "report_descriptor")
    try:
        with open(pfad_desc, "rb") as f:
            groessen = parse_feature_groessen(f.read())
    except OSError as e:
        raise KalibFehler("Der Report-Deskriptor des Controllers ist nicht lesbar: %s" % e)
    # UNSICHER (U5): Feature-Größen per USB sind unbestätigt, deshalb Laufzeit-Parser.
    fehlend = [hex(r) for r in (0x20, 0x80, 0x81, 0x82, 0x83) if r not in groessen]
    if fehlend:
        raise KalibFehler("Der Controller liefert nicht die erwarteten Berichte (%s). Zur Sicherheit abgebrochen."
                          % ", ".join(fehlend))
    return HidrawTransport("/dev/" + name, groessen, protokoll)


# ============================================================================
# 5. Whitelist + Protokoll
# ============================================================================
# name -> (report_id, nutzdaten)   (Sicherheitsklassen siehe PLAN.md 2.3)
BEFEHLE = {
    "nv_status": (0x80, bytes([3, 3])),                    # A
    "mac_lesen": (0x80, bytes([9, 2])),                    # A
    "seriennummer": (0x80, bytes([1, 19])),                # A
    "finetune_lesen": (0x80, bytes([12, 2])),              # A
    "nv_sperren": (0x80, bytes([3, 1])),                   # R
    "nv_entsperren": (0x80, bytes([3, 2, 101, 50, 64, 12])),  # N (nur im Speicherschritt)
    "mitte_start": (0x82, bytes([1, 1, 1])),               # R
    "mitte_probe": (0x82, bytes([3, 1, 1])),               # R
    "mitte_ende": (0x82, bytes([2, 1, 1])),                # R
    "umfang_start": (0x82, bytes([1, 1, 2])),              # R
    "umfang_ende": (0x82, bytes([2, 1, 2])),               # R
}
FINETUNE_SCHREIBEN_PRAEFIX = bytes([12, 1])  # R, danach genau 24 Datenbytes
ANZAHL_FINETUNE = 12

# Antwortcodes (Report 0x83, big-endian erste 4 Bytes)
ANTWORT_83 = {"mitte_start": 0x83010101, "mitte_probe": 0x83010101, "mitte_ende": 0x83010102,
              "umfang_start": 0x83010201, "umfang_ende": 0x83010202}

NV_GESPERRT = 0x03030201
NV_ENTSPERRT = 0x03030200
NV_NEUSTART = 0x15010100

# Verboten (nie implementieren): Controller-Reset im Befehlsreport 0x80, alle DS4-Befehle,
# Firmware-Update-Reports (0xF0 bis 0xF7), 0x08, Schreiben von Report 0x05, alles Edge-Spezifische.


def erkenne_befehl(report_id, daten):
    """Gibt den Whitelist-Namen zurück oder None (exakter Vergleich der Byte-Folge)."""
    daten = bytes(daten)
    for name, (rid, nutz) in BEFEHLE.items():
        if rid == report_id and daten == nutz:
            return name
    if (report_id == 0x80 and len(daten) == 2 + 2 * ANZAHL_FINETUNE
            and daten[:2] == FINETUNE_SCHREIBEN_PRAEFIX):
        return "finetune_schreiben"
    return None


def _u32_be(b):
    return int.from_bytes(bytes(b[:4]), "big")


class DualSenseProtokoll:
    """Einzige Stelle, die Bytes zusammenbaut. Prüft jede Antwort."""

    def __init__(self, transport, warte_fn=time.sleep):
        self.t = transport
        self.warte = warte_fn

    @staticmethod
    def _pruefe_erlaubt(report_id, daten):
        if erkenne_befehl(report_id, daten) is None:
            raise VerbotenerBefehl("Interner Schutz: Ein nicht erlaubter Befehl wurde blockiert (Report 0x%02x)."
                                   % report_id, bytes(daten).hex())

    def _sende(self, report_id, daten):
        daten = bytes(daten)
        self._pruefe_erlaubt(report_id, daten)
        self.t.sende(report_id, daten)

    def _antwort(self, report_id):
        self.warte(WARTE_ANTWORT_S)
        buf = bytes(self.t.hole(report_id))
        if len(buf) < 1 or buf[0] != report_id:
            raise ProtokollFehler("Unerwartete Antwort vom Controller.", buf.hex())
        return buf

    # --- Klasse L/A: nur lesen / Abfragen ---
    def firmware_info(self):
        buf = bytes(self.t.hole(0x20))
        if len(buf) != 64 or buf[0] != 0x20:
            raise ProtokollFehler("Die Firmware-Angabe des Controllers ist unerwartet.", buf.hex())
        datum = buf[1:12].decode("ascii", "replace").strip("\x00 ")
        zeit = buf[12:20].decode("ascii", "replace").strip("\x00 ")
        m = re.search(r"(\d{4})\s*$", datum)
        jahr = int(m.group(1)) if m else None
        return {"datum": datum, "zeit": zeit, "jahr": jahr, "roh_hex": buf.hex()}

    def nv_status(self):
        self._sende(0x80, BEFEHLE["nv_status"][1])
        buf = self._antwort(0x81)
        if len(buf) < 5:
            raise ProtokollFehler("Speicherstatus unlesbar.", buf.hex())
        wert = _u32_be(buf[1:5])
        zustand = {NV_GESPERRT: "gesperrt", NV_ENTSPERRT: "entsperrt", NV_NEUSTART: "neustart"}.get(wert, "unbekannt")
        return {"zustand": zustand, "roh": "%08x" % wert}

    def mac_lesen(self):
        """# UNSICHER (U6): Byte-Reihenfolge unbestätigt, deshalb beide Varianten zurückgeben."""
        self._sende(0x80, BEFEHLE["mac_lesen"][1])
        buf = self._antwort(0x81)
        if len(buf) < 10:
            raise ProtokollFehler("MAC-Adresse unlesbar.", buf.hex())
        b = buf[4:10]
        normal = ":".join("%02x" % x for x in b)
        umgekehrt = ":".join("%02x" % x for x in reversed(b))
        return {"kandidaten": [normal, umgekehrt], "roh_hex": buf.hex()}

    def seriennummer(self):
        self._sende(0x80, BEFEHLE["seriennummer"][1])
        buf = self._antwort(0x81)
        if len(buf) < 21 or not (buf[1] == 1 and buf[2] == 19 and buf[3] == 2):
            return None
        text = buf[4:21].split(b"\x00")[0].decode("ascii", "replace").strip()
        return text or None

    def finetune_lesen(self):
        self._sende(0x80, BEFEHLE["finetune_lesen"][1])
        self.warte(WARTE_ANTWORT_S)
        buf = bytes(self.t.hole(0x81))
        if len(buf) >= 4 and buf[0] == 0x81 and buf[1] == 12 and buf[2] == 4:
            e = ProtokollFehler("Das ist ein DualSense Edge. Dafür gibt es hier bewusst keine Kalibrierung.", buf.hex())
            e.art = "edge"
            raise e
        if (len(buf) < 4 + 2 * ANZAHL_FINETUNE or buf[0] != 0x81 or buf[1] != 12
                or buf[2] != 2 or buf[3] != 2):
            e = ProtokollFehler("Kein Original-DualSense erkannt oder Controller nicht unterstützt - zur Sicherheit gesperrt.",
                                buf.hex())
            e.art = "unbekannt"
            raise e
        werte = list(struct.unpack_from("<12H", buf, 4))
        return {"werte": werte, "roh_hex": buf.hex()}

    # --- Klasse R: ändert nur den RAM ---
    def finetune_schreiben(self, werte):
        werte = list(werte)
        if len(werte) != ANZAHL_FINETUNE or any((not isinstance(w, int)) or not 0 <= w <= 0xFFFF for w in werte):
            raise ProtokollFehler("Ungültige Kalibrierwerte (erwartet: 12 Zahlen von 0 bis 65535).")
        self._sende(0x80, FINETUNE_SCHREIBEN_PRAEFIX + struct.pack("<12H", *werte))

    def nv_sperren(self):
        self._sende(0x80, BEFEHLE["nv_sperren"][1])
        self._antwort(0x81)

    def _r_befehl(self, name):
        rid, nutz = BEFEHLE[name]
        self._sende(rid, nutz)
        buf = self._antwort(0x83)
        if len(buf) < 4 or _u32_be(buf) != ANTWORT_83[name]:
            raise ProtokollFehler("Der Controller hat den Schritt '%s' nicht wie erwartet bestätigt." % name, buf.hex())

    def mitte_start(self):
        self._r_befehl("mitte_start")

    def mitte_probe(self):
        self._r_befehl("mitte_probe")

    def mitte_ende(self):
        self._r_befehl("mitte_ende")

    def umfang_start(self):
        self._r_befehl("umfang_start")

    def umfang_ende(self):
        self._r_befehl("umfang_ende")

    # --- Klasse N: schreibt dauerhaft ---
    def dauerhaft_speichern(self):
        """nv_entsperren DIREKT gefolgt von nv_sperren (wie die Community-Werkzeuge)."""
        self._sende(0x80, BEFEHLE["nv_entsperren"][1])
        try:
            self._antwort(0x81)
        finally:
            # Sperren wird in jedem Fall versucht, auch wenn das Lesen der Antwort scheiterte
            try:
                self._sende(0x80, BEFEHLE["nv_sperren"][1])
            except Exception:
                try:
                    self._sende(0x80, BEFEHLE["nv_sperren"][1])
                except Exception:
                    pass
        self._antwort(0x81)


# ============================================================================
# 6. Mock-Controller (gleiche Schnittstelle wie der Transport)
# ============================================================================
class MockDualSense:
    """Simulierter DualSense für Tests und den Testmodus ohne Hardware."""

    START_WERTE = [2000, 2010, 2020, 2030, 2040, 2050, 2060, 2070, 2080, 2090, 2100, 2110]
    MITTE_NEU = [2050, 2050, 2050, 2050]
    UMFANG_NEU = [2010, 2020, 2030, 2040, 2050, 2060, 2070, 2080]

    def __init__(self, fehler_bei=None, klon=False, edge=False, nv_start="gesperrt", mac_wechsel_nach=None,
                 bus=BUS_USB, mac="aa:bb:cc:dd:ee:01", seriennr="MOCK-SN-0000001", neustart_nach_speichern=False,
                 vor_befehl=None):
        self.fehler_bei = dict(fehler_bei or {})
        self.klon, self.edge = klon, edge
        self.mac_wechsel_nach = mac_wechsel_nach
        self.bus = bus
        self.mac = mac
        self.seriennr = seriennr
        self.firmware_datum = "Jul  4 2034" if klon else "Jul  4 2025"
        self.firmware_zeit = "10:38:40"
        self.flash_werte = list(self.START_WERTE)
        self.ram_werte = list(self.START_WERTE)
        self.nv_gesperrt = nv_start == "gesperrt"
        self.nv_neustart = nv_start == "neustart"
        self.neustart_nach_speichern = neustart_nach_speichern
        self._wurde_entsperrt = False
        self.kalib_phase = None
        self.vor_befehl = vor_befehl
        self.verlauf = []
        self.protokoll = None
        self._antworten = {}

    # --- Hilfen ---
    def _log(self, text):
        if self.protokoll:
            self.protokoll.schreibe(text)

    def _aktuelle_mac(self):
        if self.mac_wechsel_nach is not None and len(self.verlauf) > self.mac_wechsel_nach:
            return "aa:bb:cc:dd:ee:ff"
        return self.mac

    def geraete(self):
        bus_nr = self.bus
        einstufung, hinweis = bewerte_geraet(bus_nr, VID_SONY, PID_DUALSENSE)
        return [{"hidraw": "hidraw9", "bus": "usb" if bus_nr == BUS_USB else "bluetooth", "bus_nr": bus_nr,
                 "vid": VID_SONY, "pid": PID_DUALSENSE, "name": "DualSense Wireless Controller (Test)",
                 "mac": self._aktuelle_mac(), "einstufung": einstufung, "hinweis": hinweis}]

    def info(self):
        return self.bus, 0x054C, 0x0CE6

    def schliessen(self):
        pass

    def simuliere_neustart(self):
        self.ram_werte = list(self.flash_werte)
        self.nv_gesperrt = True
        self.nv_neustart = False
        self._wurde_entsperrt = False
        self.kalib_phase = None

    def _falscher_code(self, rid):
        puffer = bytearray(64)
        puffer[0] = rid
        return bytes(puffer)

    # --- Transport-Schnittstelle ---
    def sende(self, report_id, daten):
        daten = bytes(daten)
        name = erkenne_befehl(report_id, daten)
        if name is None:
            raise AssertionError("Mock: Befehl nicht in der Whitelist: %02x %s" % (report_id, daten.hex()))
        self._log("SEND %02x%s" % (report_id, daten.hex()))
        if self.vor_befehl:
            self.vor_befehl(name)
        self.verlauf.append(name)
        modus = self.fehler_bei.get(name)
        if modus == "oserror":
            raise OSError(5, "Eingabe/Ausgabe-Fehler (Mock)")
        if modus == "code":
            self._antworten[report_id + 1] = self._falscher_code(report_id + 1)
            return
        self._wende_an(name, daten)

    def _antwort_83(self, code):
        return code.to_bytes(4, "big") + bytes(60)

    def _wende_an(self, name, daten):
        a = self._antworten
        if name == "nv_status":
            wert = NV_NEUSTART if self.nv_neustart else (NV_GESPERRT if self.nv_gesperrt else NV_ENTSPERRT)
            a[0x81] = bytes([0x81]) + wert.to_bytes(4, "big") + bytes(59)
        elif name == "mac_lesen":
            b = bytes(int(x, 16) for x in self._aktuelle_mac().split(":"))
            a[0x81] = bytes([0x81, 9, 2, 0]) + b + bytes(54)
        elif name == "seriennummer":
            text = self.seriennr.encode("ascii")[:17].ljust(17, b"\x00")
            a[0x81] = bytes([0x81, 1, 19, 2]) + text + bytes(43)
        elif name == "finetune_lesen":
            kopf = bytes([0x81, 12, 4 if self.edge else 2, 0 if self.klon else 2])
            a[0x81] = kopf + struct.pack("<12H", *self.ram_werte) + bytes(64 - 4 - 24)
        elif name == "finetune_schreiben":
            self.ram_werte = list(struct.unpack("<12H", daten[2:]))
            self.kalib_phase = None
            a[0x81] = bytes([0x81]) + bytes(63)
        elif name == "nv_sperren":
            if not self.nv_neustart:
                self.nv_gesperrt = True
            if self._wurde_entsperrt:
                self.flash_werte = list(self.ram_werte)
                self._wurde_entsperrt = False
                if self.neustart_nach_speichern:
                    self.nv_neustart = True
            a[0x81] = bytes([0x81, 3, 1]) + bytes(61)
        elif name == "nv_entsperren":
            self.nv_gesperrt = False
            self._wurde_entsperrt = True
            a[0x81] = bytes([0x81, 3, 2]) + bytes(61)
        elif name in ANTWORT_83:
            if name == "mitte_start":
                self.kalib_phase = "mitte"
            elif name == "mitte_ende":
                self.ram_werte[8:12] = list(self.MITTE_NEU)
                self.kalib_phase = None
            elif name == "umfang_start":
                self.kalib_phase = "umfang"
            elif name == "umfang_ende":
                self.ram_werte[0:8] = list(self.UMFANG_NEU)
                self.kalib_phase = None
            a[0x83] = self._antwort_83(ANTWORT_83[name])

    def hole(self, report_id):
        if report_id == 0x20:
            self._log("GET 20")
            self.verlauf.append("firmware_info")
            if self.fehler_bei.get("firmware_info") == "oserror":
                raise OSError(5, "Eingabe/Ausgabe-Fehler (Mock)")
            if self.fehler_bei.get("firmware_info") == "code":
                return self._falscher_code(0x20)
            puffer = bytearray(64)
            puffer[0] = 0x20
            puffer[1:12] = self.firmware_datum.encode("ascii")[:11].ljust(11)
            puffer[12:20] = self.firmware_zeit.encode("ascii")[:8].ljust(8)
            return bytes(puffer)
        antwort = self._antworten.get(report_id)
        if antwort is None:
            raise OSError(5, "Keine Antwort vorbereitet (Mock)")
        self._log("GET %s" % antwort.hex())
        return antwort


# ============================================================================
# 7. Sicherungen
# ============================================================================
def _jetzt():
    return datetime.datetime.now().astimezone()


def schreibe_sicherung(daten, anlass, ordner=None, jetzt=None):
    """Schreibt atomar eine Sicherungsdatei (temp + fsync + replace). Gibt den Pfad zurück."""
    ordner = ordner or SICHERUNGS_ORDNER
    if anlass not in ANLAESSE:
        raise ValueError("Unbekannter Anlass")
    jetzt = jetzt or _jetzt()
    os.makedirs(ordner, mode=0o700, exist_ok=True)
    os.chmod(ordner, 0o700)
    inhalt = {"format": 1, "programm": "GamepadTest", "zeit": jetzt.isoformat(timespec="seconds"), "anlass": anlass}
    inhalt.update(daten)
    inhalt["anlass"] = anlass
    mac = re.sub(r"[^0-9a-f]", "", str(inhalt.get("mac", "")).lower())
    basis = "dualsense_%s_%s_%s" % (mac, jetzt.strftime("%Y%m%d-%H%M%S"), anlass)
    ziel = os.path.join(ordner, basis + ".json")
    zaehler = 2
    while os.path.exists(ziel):
        ziel = os.path.join(ordner, "%s-%d.json" % (basis, zaehler))
        zaehler += 1
    fd, tmp = tempfile.mkstemp(prefix=".tmp_", dir=ordner)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(inhalt, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, ziel)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return ziel


def lese_sicherung(pfad):
    """Liest und prüft eine Sicherungsdatei (ValueError bei Defekt)."""
    try:
        with open(pfad, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError("Sicherung unlesbar: %s" % e)
    if not isinstance(d, dict) or d.get("format") != 1 or d.get("anlass") not in ANLAESSE:
        raise ValueError("Keine gültige Sicherung")
    w = d.get("finetune")
    if (not isinstance(w, list) or len(w) != ANZAHL_FINETUNE
            or any((not isinstance(x, int)) or isinstance(x, bool) or not 0 <= x <= 0xFFFF for x in w)):
        raise ValueError("Kalibrierwerte in der Sicherung ungültig")
    if not isinstance(d.get("mac"), str) or not d["mac"]:
        raise ValueError("MAC fehlt")
    return d


def liste_sicherungen(mac, ordner=None):
    """Sicherungen dieser MAC, neueste zuerst. Kaputte/fremde Dateien werden still übersprungen."""
    ordner = ordner or SICHERUNGS_ORDNER
    ergebnis = []
    try:
        namen = os.listdir(ordner)
    except OSError:
        return []
    for n in namen:
        if not n.startswith("dualsense_") or not n.endswith(".json"):
            continue
        pfad = os.path.join(ordner, n)
        try:
            d = lese_sicherung(pfad)
        except ValueError:
            continue
        if d["mac"].lower() != str(mac).lower():
            continue
        ergebnis.append({"datei": n, "pfad": pfad, "zeit": d.get("zeit", ""), "anlass": d["anlass"],
                         "werte": d["finetune"], "seriennummer": d.get("seriennummer")})
    ergebnis.sort(key=lambda e: (e["zeit"], e["datei"]), reverse=True)
    return ergebnis


# ============================================================================
# 8. Plausibilität
# ============================================================================
def _mittel(xs):
    return sum(xs) / len(xs)


def _bewerte_stick(mitte, umfang):
    if not isinstance(mitte, list) or len(mitte) < MITTE_MIN_PROBEN:
        raise ValueError("Zu wenige Mess-Proben für die Mitte (mindestens %d)." % MITTE_MIN_PROBEN)
    if not isinstance(umfang, list) or len(umfang) != SEKTOREN:
        raise ValueError("Der Umfang braucht genau %d Sektoren." % SEKTOREN)
    xs = [float(p[0]) for p in mitte]
    ys = [float(p[1]) for p in mitte]
    mx, my = _mittel(xs), _mittel(ys)
    versatz = math.hypot(mx, my)
    streuung = math.sqrt(_mittel([(x - mx) ** 2 for x in xs]) + _mittel([(y - my) ** 2 for y in ys]))
    if versatz <= MITTE_GUT:
        urteil = "gut"
    elif versatz <= MITTE_MAESSIG:
        urteil = "maessig"
    else:
        urteil = "schlecht"
    r = [float(v) for v in umfang]
    # Hauptrichtungen 0, 90, 180, 270 Grad: je die zwei angrenzenden 10-Grad-Sektoren
    haupt = [max(r[35], r[0]), max(r[8], r[9]), max(r[17], r[18]), max(r[26], r[27])]
    return {
        "mitte": {"versatz": versatz, "streuung": streuung, "urteil": urteil,
                  "unruhig": streuung > MITTE_STREUUNG_MAX},
        "umfang": {"vollstaendig": min(r) >= UMFANG_SEKTOR_MIN, "minimum": min(r),
                   "haupt_minimum": min(haupt), "voller_ausschlag": min(haupt) >= UMFANG_HAUPT_MIN,
                   "kreisfehler": _mittel([abs(v - 1.0) for v in r])},
    }


def bewerte_messung(messung):
    """Bewertet eine Messung {"mitte":{"l":..,"r":..},"umfang":{"l":..,"r":..}} (ValueError bei Formfehlern)."""
    try:
        res = {s: _bewerte_stick(messung["mitte"][s], messung["umfang"][s]) for s in ("l", "r")}
    except (KeyError, TypeError, IndexError) as e:
        raise ValueError("Die Messdaten sind unvollständig (%s)." % e)
    hinweise = []
    for s, name in (("l", "Linker Stick"), ("r", "Rechter Stick")):
        if res[s]["mitte"]["unruhig"]:
            hinweise.append("%s: unruhig - Sticks wirklich losgelassen? Messung wiederholen." % name)
        if not res[s]["umfang"]["vollstaendig"]:
            hinweise.append("%s: nicht vollständig gedreht - Messung wiederholen." % name)
    res["hinweise"] = hinweise
    return res


def pruefe_finetune(neu, alt):
    """Plausibilitätsprüfung der 12 Kalibrierwerte."""
    gruende, warnungen = [], []
    if (not isinstance(neu, (list, tuple)) or len(neu) != ANZAHL_FINETUNE
            or any((not isinstance(x, int)) or isinstance(x, bool) or not 0 <= x <= 0xFFFF for x in neu)):
        return {"ok": False, "warnung": False, "gruende": ["Werte unplausibel: erwartet 12 Zahlen von 0 bis 65535."],
                "warnungen": [], "max_abweichung": None}
    if len(set(neu)) == 1:
        gruende.append("Werte unplausibel: alle Werte sind gleich.")
    if any(x in (0, 0xFFFF) for x in neu):
        gruende.append("Werte unplausibel: ein Wert steht am Anschlag (0 oder 65535).")
    maxabw = None
    if alt is not None and len(alt) == ANZAHL_FINETUNE:
        maxabw = max(abs(n - a) / max(a, 1) for n, a in zip(neu, alt))
        if maxabw > FT_FEHLER_ABW:
            gruende.append("Werte unplausibel: Abweichung zu den alten Werten über %d %%." % int(FT_FEHLER_ABW * 100))
        elif maxabw > FT_WARN_ABW:
            warnungen.append("Hinweis: Die Werte weichen mehr als %d %% von den alten ab." % int(FT_WARN_ABW * 100))
    return {"ok": not gruende, "warnung": bool(warnungen), "gruende": gruende, "warnungen": warnungen,
            "max_abweichung": maxabw}


def bewerte_gesamt(nachher, vorher, ft_pruefung):
    """Gibt (bestanden, gruende) zurück."""
    gruende = []
    if vorher is None:
        gruende.append("Die Vorher-Messung fehlt.")
    for s, name in (("l", "Linker Stick"), ("r", "Rechter Stick")):
        m = nachher[s]["mitte"]
        u = nachher[s]["umfang"]
        if m["unruhig"]:
            gruende.append("%s: Messung unruhig." % name)
        if m["urteil"] != "gut":
            gruende.append("%s: Mitte noch nicht gut (Versatz %.3f)." % (name, m["versatz"]))
        if not u["vollstaendig"]:
            gruende.append("%s: Rand nicht vollständig gedreht." % name)
        elif not u["voller_ausschlag"]:
            gruende.append("%s: kein voller Ausschlag." % name)
        if vorher is not None and m["versatz"] > vorher[s]["mitte"]["versatz"] + NACHHER_TOLERANZ:
            gruende.append("%s: nachher schlechter als vorher." % name)
    if not ft_pruefung["ok"]:
        gruende.extend(ft_pruefung["gruende"])
    return (not gruende), gruende


def erzeuge_testmessung(versatz, umfang, proben=80):
    """Synthetische Messdaten (für Mock und Tests)."""
    pseudo = [((i * 7919) % 11 - 5) / 5.0 * 0.004 for i in range(proben)]
    mitte = [[versatz + pseudo[i], pseudo[(i * 3) % proben]] for i in range(proben)]
    return {"mitte": {"l": mitte, "r": [list(p) for p in mitte]},
            "umfang": {"l": [umfang] * SEKTOREN, "r": [umfang] * SEKTOREN}}


# ============================================================================
# 9. Sitzung (Zustandsautomat)
# ============================================================================
def steam_laeuft():
    try:
        if sys.platform == "win32":
            r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq steam.exe", "/NH"], capture_output=True,
                               text=True, timeout=3, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return "steam.exe" in r.stdout.lower()
        return subprocess.run(["pgrep", "-x", "steam"], capture_output=True, timeout=3).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class KalibrierSitzung:
    """Zustandsautomat; jede öffentliche Methode liefert ein JSON-fähiges dict."""

    def __init__(self, geraete_fn, transport_fabrik, ordner=None, zeit_fn=time.monotonic, steam_fn=steam_laeuft,
                 warte_fn=time.sleep, jetzt_fn=_jetzt):
        self.geraete_fn = geraete_fn
        self.fabrik = transport_fabrik
        self.ordner = ordner or SICHERUNGS_ORDNER
        self.zeit_fn = zeit_fn
        self.steam_fn = steam_fn
        self.warte_fn = warte_fn
        self.jetzt_fn = jetzt_fn
        self._sperre = threading.Lock()
        self.zustand = LEER
        self._zuruecksetzen_intern()

    # --- interne Hilfen ---
    def _zuruecksetzen_intern(self):
        self.transport = None
        self.proto = None
        self.geraet = None
        self.mac = None
        self.seriennr = None
        self.firmware = None
        self.nv_roh = None
        self.vorher = None          # 12 Werte vor jeder Änderung (Rücksetz-Ziel)
        self.vorher_roh_hex = None
        self.nach_kalib = None
        self.sicherung_pfad = None
        self.proben = 0
        self.messung_vorher = None
        self.messung_nachher = None
        self.bestanden = False
        self.gruende = []
        self.ram_veraendert = False
        self.t_ram_start = None
        self.t_umfang_start = None
        self.protokolldatei = None

    @property
    def ram_ist_veraendert(self):
        return self.ram_veraendert

    def _ant(self, ok, meldung, **extra):
        d = {"ok": ok, "zustand": self.zustand, "meldung": meldung}
        d.update(extra)
        return d

    def _ok(self, meldung, **extra):
        return self._ant(True, meldung, **extra)

    def _log(self, text):
        if self.protokolldatei:
            self.protokolldatei.schreibe(text)

    def _schliesse_transport(self):
        t = self.transport
        self.transport = None
        self.proto = None
        if t is not None:
            try:
                t.schliessen()
            except Exception:
                pass

    def _ausfuehren(self, name, erlaubt, fn):
        if not self._sperre.acquire(blocking=False):
            return self._ant(False, "Der Controller ist gerade beschäftigt. Bitte einen Moment warten.", beschaeftigt=True)
        try:
            if self.zustand not in erlaubt:
                return self._ant(False, "Dieser Schritt ist jetzt nicht erlaubt (Zustand: %s)." % self.zustand,
                                 abgelehnt=True)
            try:
                return fn()
            except Abgelehnt as e:
                return self._ant(False, e.text_de, abgelehnt=True)
            except KalibFehler as e:
                return self._fehlerpfad(e)
            except (OSError, struct.error) as e:
                return self._fehlerpfad(KalibFehler("Die Verbindung zum Controller ist gestört (%s)." % e))
            except Exception as e:  # nichts darf unkontrolliert durchschlagen
                return self._fehlerpfad(KalibFehler("Unerwarteter Fehler: %s" % e))
        finally:
            self._sperre.release()

    def _ram_zuruecksetzen(self):
        """Spielt die gesicherten Werte per finetune_schreiben zurück (nur RAM, nie Speichern). True bei Erfolg."""
        if self.proto is None or self.vorher is None:
            return False
        try:
            self.proto.finetune_schreiben(self.vorher)
            gelesen = self.proto.finetune_lesen()["werte"]
        except Exception as e:
            self._log("FEHLER beim Zurücksetzen: %s" % e)
            return False
        if gelesen != list(self.vorher):
            self._log("FEHLER: Rücklese-Vergleich nach Zurücksetzen stimmt nicht")
            return False
        self.ram_veraendert = False
        self.t_ram_start = None
        return True

    def _fehlerpfad(self, e):
        """Fehler = Abbruch. Im Fehlerpfad wird NIE entsperrt oder gespeichert."""
        self._log("FEHLER: %s %s" % (e.text_de, e.roh_hex))
        war_speichern = self.zustand == SPEICHERT
        self.zustand = FEHLER
        if war_speichern:
            # Nur sicherheitshalber wieder sperren; keine Werte schreiben.
            try:
                if self.proto:
                    self.proto.nv_sperren()
            except Exception:
                pass
            nachsatz = ("Ob die Werte dauerhaft übernommen wurden, ist unklar. Controller ausschalten "
                        "(PS-Taste 10 Sekunden halten), wieder einschalten und prüfen.")
        elif isinstance(e, IdentitaetsFehler):
            nachsatz = ("Zur Sicherheit wurde nichts mehr an den Controller gesendet und nichts dauerhaft gespeichert. "
                        "Falls vorher schon kalibriert wurde: Controller ausschalten (PS-Taste 10 Sekunden) und wieder einschalten.")
        elif self.ram_veraendert:
            if self._ram_zuruecksetzen():
                nachsatz = "Der Controller wurde auf den alten Zustand zurückgesetzt. Es wurde nichts dauerhaft gespeichert."
            else:
                nachsatz = ("Es wurde nichts dauerhaft gespeichert. Controller ausschalten (PS-Taste 10 Sekunden halten) "
                            "und wieder einschalten.")
        else:
            nachsatz = "Es wurde nichts am Controller verändert."
        self._schliesse_transport()
        self.zustand = LEER
        self.ram_veraendert = False
        text = "%s %s" % (e.text_de, nachsatz)
        return self._ant(False, text, fehler=True, roh_hex=e.roh_hex)

    def _identitaet(self):
        """Vor jedem R/N-Schritt: ist es noch derselbe Controller?"""
        liste = self.geraete_fn()
        passend = [g for g in liste if g.get("hidraw") == self.geraet["hidraw"] and g.get("bus") == "usb"
                   and g.get("vid") == VID_SONY and g.get("pid") == PID_DUALSENSE
                   and g.get("mac", "").lower() == self.mac]
        if len(passend) != 1:
            raise IdentitaetsFehler("Der Controller wurde abgesteckt oder gewechselt.")
        bus, vid, pid = self.transport.info()
        if (bus, vid, pid) != (BUS_USB, 0x054C, 0x0CE6):
            raise IdentitaetsFehler("Der Controller meldet sich anders als zu Beginn.")
        if self.mac not in self.proto.mac_lesen()["kandidaten"]:
            raise IdentitaetsFehler("Die Adresse des Controllers hat sich geändert.")
        if self.proto.seriennummer() != self.seriennr:
            raise IdentitaetsFehler("Die Seriennummer des Controllers hat sich geändert.")

    def _oeffne(self, nur_lesen=False):
        """Gerät suchen, öffnen, als Original-DualSense prüfen. Setzt Identität."""
        if self.steam_fn():
            raise KalibFehler("Steam läuft. Bitte Steam komplett schließen und es erneut versuchen.")
        liste = self.geraete_fn()
        usb = [g for g in liste if g.get("vid") == VID_SONY and g.get("pid") == PID_DUALSENSE and g.get("bus") == "usb"]
        if len(usb) > 1:
            raise KalibFehler("Bitte nur einen DualSense per USB anschließen.")
        if not usb:
            bt = [g for g in liste if g.get("vid") == VID_SONY and g.get("pid") == PID_DUALSENSE]
            if bt:
                raise KalibFehler("Bitte den DualSense per USB-Kabel anschließen (Bluetooth wird nicht unterstützt).")
            sonst = [g for g in liste if g.get("einstufung") in ("gesperrt_edge", "gesperrt_ds4", "nicht_unterstuetzt")]
            if sonst:
                raise KalibFehler(sonst[0]["hinweis"])
            raise KalibFehler("Kein DualSense per USB gefunden. Bitte per USB-Kabel anschließen.")
        geraet = usb[0]
        self.geraet = geraet
        self.mac = geraet.get("mac", "").lower()
        if not self.mac:
            raise KalibFehler("Die Controller-Adresse ist nicht lesbar.")
        if self.protokolldatei is None:
            zeit = self.jetzt_fn().strftime("%Y%m%d-%H%M%S")
            self.protokolldatei = Protokolldatei(os.path.join(self.ordner, "protokoll_%s.log" % zeit))
        self.transport = self.fabrik(geraet, self.protokolldatei)
        bus, vid, pid = self.transport.info()
        if (bus, vid, pid) != (BUS_USB, 0x054C, 0x0CE6):
            raise KalibFehler("Das geöffnete Gerät ist kein DualSense per USB. Zur Sicherheit abgebrochen.")
        self.proto = DualSenseProtokoll(self.transport, self.warte_fn)
        fw = self.proto.firmware_info()
        if fw["jahr"] is None or fw["jahr"] > self.jetzt_fn().year:
            raise KalibFehler("Kein Original-DualSense erkannt - zur Sicherheit gesperrt.", fw["roh_hex"])
        self.firmware = fw
        try:
            ft = self.proto.finetune_lesen()
        except ProtokollFehler as e:
            if getattr(e, "art", "") == "edge":
                raise KalibFehler(e.text_de, e.roh_hex)
            raise KalibFehler("Kein Original-DualSense erkannt - zur Sicherheit gesperrt.", e.roh_hex)
        # UNSICHER (U6): Byte-Reihenfolge der MAC unbestätigt; maßgeblich ist HID_UNIQ aus sysfs.
        if self.mac not in self.proto.mac_lesen()["kandidaten"]:
            raise KalibFehler("Die Adresse im Controller passt nicht zur Systemangabe. Zur Sicherheit abgebrochen.")
        self.seriennr = self.proto.seriennummer()
        return ft

    def _sicherungsdaten(self, werte, roh_hex, nv_roh, messung=None):
        return {"modell": "DualSense", "vid": VID_SONY, "pid": PID_DUALSENSE, "bus": "usb", "mac": self.mac,
                "seriennummer": self.seriennr,
                "firmware": {"datum": self.firmware["datum"], "zeit": self.firmware["zeit"],
                             "roh_hex": self.firmware["roh_hex"]},
                "nv_status_roh": nv_roh, "finetune": list(werte), "finetune_roh_hex": roh_hex, "messung": messung}

    def _nv_text(self, zustand):
        return {"gesperrt": "gesperrt - Änderungen bleiben vorerst nur temporär",
                "entsperrt": "entsperrt", "neustart": "Neustart ausstehend"}.get(zustand, "unbekannt")

    # --- öffentliche Befehle ---
    def geraete(self):
        """Nur sysfs/Liste, kein Zugriff auf den Controller."""
        return self._ok("Geräteliste", geraete=self.geraete_fn())

    def vorbereiten(self):
        def lauf():
            ft = self._oeffne()
            nv = self.proto.nv_status()
            self.vorher = ft["werte"]
            self.vorher_roh_hex = ft["roh_hex"]
            self.nv_roh = nv["roh"]
            # Sicherung zuerst (vor dem ersten R-Befehl), dann zurücklesen und vergleichen
            pfad = schreibe_sicherung(self._sicherungsdaten(self.vorher, ft["roh_hex"], nv["roh"]),
                                      "vor-kalibrierung", self.ordner, self.jetzt_fn())
            kontrolle = lese_sicherung(pfad)
            if kontrolle["finetune"] != self.vorher or kontrolle["mac"] != self.mac:
                raise KalibFehler("Die Sicherungsdatei konnte nicht sauber geschrieben werden.")
            self.sicherung_pfad = pfad
            if nv["zustand"] == "entsperrt":
                self.proto.nv_sperren()
                nv = self.proto.nv_status()
                if nv["zustand"] != "gesperrt":
                    raise KalibFehler("Der Controller-Speicher lässt sich nicht sperren. Bitte Controller aus- und wieder einschalten.")
            elif nv["zustand"] != "gesperrt":
                raise KalibFehler("Der Controller-Speicher ist in einem unklaren Zustand (%s). Bitte Controller ausschalten "
                                  "(PS-Taste 10 Sekunden), wieder einschalten und erneut versuchen." % self._nv_text(nv["zustand"]))
            self.zustand = BEREIT
            return self._ok("Die aktuellen Kalibrierwerte wurden gesichert. Bis jetzt wurde nichts am Controller geändert.",
                            modell="DualSense", firmware=self.firmware["datum"] + " " + self.firmware["zeit"],
                            mac=self.mac, seriennummer=self.seriennr, speicher=self._nv_text(nv["zustand"]),
                            sicherung=pfad, finetune=self.vorher)
        return self._ausfuehren("vorbereiten", (LEER,), lauf)

    def messung(self, phase, daten):
        if phase == "vorher":
            erlaubt = (BEREIT,)
        elif phase == "nachher":
            erlaubt = (PROBELAUF, PROBELAUF_WIEDERHERSTELLUNG, BEWERTET)
        else:
            return self._ant(False, "Unbekannte Mess-Phase.", abgelehnt=True)

        def lauf():
            try:
                bew = bewerte_messung(daten)
            except ValueError as e:
                raise Abgelehnt(str(e))
            if phase == "vorher":
                self.messung_vorher = bew
                return self._ok("Vorher-Messung gespeichert.", bewertung=bew)
            ft = self.proto.finetune_lesen()["werte"]
            if ft != self.nach_kalib:
                raise KalibFehler("Die Kalibrierwerte im Controller haben sich unerwartet verändert.")
            pruef = pruefe_finetune(self.nach_kalib, self.vorher)
            self.messung_nachher = bew
            self.bestanden, self.gruende = bewerte_gesamt(bew, self.messung_vorher, pruef)
            self.zustand = BEWERTET
            meldung = ("Bestanden. PROBELAUF - noch nichts dauerhaft gespeichert." if self.bestanden
                       else "Nicht bestanden: " + " ".join(self.gruende))
            return self._ok(meldung, bewertung=bew, vorher_bewertung=self.messung_vorher, bestanden=self.bestanden,
                            gruende=self.gruende, finetune={"alt": self.vorher, "neu": self.nach_kalib, "pruefung": pruef})
        return self._ausfuehren("messung", erlaubt, lauf)

    def _starte_ram(self):
        """Vor jedem ersten RAM-Befehl: Identität prüfen."""
        self._identitaet()
        self.ram_veraendert = True
        if self.t_ram_start is None:
            self.t_ram_start = self.zeit_fn()

    def mitte_start(self):
        def lauf():
            self._starte_ram()
            self.proto.mitte_start()
            self.zustand = MITTE
            self.proben = 0
            return self._ok("Mitte-Kalibrierung gestartet. Ab jetzt ist der Controller vorübergehend verändert.", proben=0)
        return self._ausfuehren("mitte_start", (BEREIT,), lauf)

    def mitte_probe(self):
        def lauf():
            if self.proben >= 4:
                raise Abgelehnt("Es wurden bereits 4 Proben gemacht. Bitte weiter mit 'Mitte abschließen'.")
            self._identitaet()
            self.proto.mitte_probe()
            self.proben += 1
            return self._ok("Probe %d von 4 aufgenommen." % self.proben, proben=self.proben)
        return self._ausfuehren("mitte_probe", (MITTE,), lauf)

    def mitte_ende(self):
        def lauf():
            if self.proben != 4:
                raise Abgelehnt("Es sind genau 4 Proben nötig (bisher %d)." % self.proben)
            self._identitaet()
            self.proto.mitte_ende()
            self.zustand = MITTE_FERTIG
            return self._ok("Mitte kalibriert (vorläufig).")
        return self._ausfuehren("mitte_ende", (MITTE,), lauf)

    def umfang_start(self):
        def lauf():
            self._identitaet()
            self.proto.umfang_start()
            self.zustand = UMFANG
            self.t_umfang_start = self.zeit_fn()
            return self._ok("Umfang-Kalibrierung gestartet. Bitte beide Sticks am Rand im Kreis drehen.")
        return self._ausfuehren("umfang_start", (MITTE_FERTIG,), lauf)

    def umfang_ende(self):
        def lauf():
            if self.zeit_fn() - self.t_umfang_start > ZEITLIMIT_UMFANG_S:
                raise KalibFehler("Der Umfang-Modus war zu lange offen.")
            self._identitaet()
            self.proto.umfang_ende()
            ft = self.proto.finetune_lesen()
            self.nach_kalib = ft["werte"]
            nv = self.proto.nv_status()
            self.schreibe_nach_probelauf(ft, nv)
            self.zustand = PROBELAUF
            return self._ok("PROBELAUF - Die neuen Werte gelten nur vorübergehend. Noch nichts dauerhaft gespeichert.",
                            finetune={"alt": self.vorher, "neu": self.nach_kalib})
        return self._ausfuehren("umfang_ende", (UMFANG,), lauf)

    def schreibe_nach_probelauf(self, ft, nv):
        if nv["zustand"] != "gesperrt":
            raise KalibFehler("Der Controller-Speicher ist nicht mehr gesperrt. Zur Sicherheit abgebrochen.")
        schreibe_sicherung(self._sicherungsdaten(ft["werte"], ft["roh_hex"], nv["roh"]),
                           "nach-probelauf", self.ordner, self.jetzt_fn())

    def _verwerfen_intern(self):
        if not self._ram_zuruecksetzen():
            raise KalibFehler("Das Zurückspielen der alten Werte ist nicht sicher gelungen.")
        self.zustand = BEREIT
        self.proben = 0
        self.nach_kalib = None
        self.messung_nachher = None
        self.bestanden = False
        self.gruende = []
        self.t_umfang_start = None

    def verwerfen(self):
        def lauf():
            self._identitaet()
            self._verwerfen_intern()
            return self._ok("Verworfen. Der alte Zustand ist zurückgespielt.")
        return self._ausfuehren("verwerfen", RAM_ZUSTAENDE, lauf)

    def abbrechen(self, timeout=3.0):
        """Bricht ab und setzt RAM zurück (wartet bis timeout auf einen laufenden Auftrag)."""
        if not self._sperre.acquire(timeout=timeout):
            return self._ant(False, "Der Controller ist gerade beschäftigt.", beschaeftigt=True)
        try:
            if self.zustand == SPEICHERT:
                return self._ant(False, "Es wird gerade gespeichert. Bitte warten.", beschaeftigt=True)
            ok = True
            if self.ram_veraendert:
                ok = self._ram_zuruecksetzen()
            self._schliesse_transport()
            self.zustand = LEER
            self.ram_veraendert = False
            if ok:
                return self._ok("Abgebrochen. Der alte Zustand wurde zurückgespielt.")
            return self._ant(False, "Abgebrochen. Es wurde nichts dauerhaft gespeichert. Controller ausschalten "
                                    "(PS-Taste 10 Sekunden halten) und wieder einschalten.")
        finally:
            self._sperre.release()

    def pruefe_zeitlimit(self):
        """Bricht ab, wenn zu lange im RAM-veränderten Zustand. Gibt die Antwort oder None zurück."""
        jetzt = self.zeit_fn()
        if self.zustand == UMFANG and self.t_umfang_start is not None and jetzt - self.t_umfang_start > ZEITLIMIT_UMFANG_S:
            r = self.abbrechen()
            r["meldung"] = "Zeitlimit (Umfang-Modus zu lange offen). " + r["meldung"]
            return r
        if self.zustand in RAM_ZUSTAENDE and self.t_ram_start is not None and jetzt - self.t_ram_start > ZEITLIMIT_SITZUNG_S:
            r = self.abbrechen()
            r["meldung"] = "Zeitlimit (mehr als 10 Minuten ohne Abschluss). " + r["meldung"]
            return r
        return None

    def dauerhaft_speichern(self, bestaetigung):
        def lauf():
            if bestaetigung != BESTAETIGUNGSTEXT:
                raise Abgelehnt("Die Bestätigung fehlt oder ist falsch. Es wurde nichts gespeichert.")
            if not self.bestanden:
                raise Abgelehnt("Die Kalibrierung wurde nicht als 'bestanden' bewertet. Speichern ist gesperrt.")
            self._identitaet()
            nv = self.proto.nv_status()
            if nv["zustand"] != "gesperrt":
                raise KalibFehler("Der Controller-Speicher ist nicht im erwarteten Zustand.")
            if self.proto.finetune_lesen()["werte"] != self.nach_kalib:
                raise KalibFehler("Die Kalibrierwerte im Controller stimmen nicht mehr mit dem Probelauf überein.")
            self.zustand = SPEICHERT
            self._log("SPEICHERN beginnt")
            self.proto.dauerhaft_speichern()
            danach = self.proto.nv_status()
            if danach["zustand"] not in ("gesperrt", "neustart"):
                raise KalibFehler("Nach dem Speichern ist der Controller-Speicher in einem unklaren Zustand.")
            self.zustand = GESPEICHERT
            self.ram_veraendert = False
            schreibe_sicherung(self._sicherungsdaten(self.nach_kalib, "", danach["roh"]), "nach-speichern",
                               self.ordner, self.jetzt_fn())
            hinweis = (" Der Controller meldet 'Neustart ausstehend'." if danach["zustand"] == "neustart" else "")
            return self._ok("Gespeichert. Zum Prüfen: Controller ausschalten (PS-Taste 10 Sekunden), wieder einschalten "
                            "(per USB), dann 'Nachprüfen'." + hinweis, speicher=self._nv_text(danach["zustand"]))
        return self._ausfuehren("dauerhaft_speichern", (BEWERTET,), lauf)

    def nachpruefen(self):
        def lauf():
            if self.zustand == LEER:
                ft = self._oeffne(nur_lesen=True)
                aktuell = ft["werte"]
            else:
                aktuell = self.proto.finetune_lesen()["werte"]
            liste = [s for s in liste_sicherungen(self.mac, self.ordner) if s["anlass"] == "nach-speichern"]
            if not liste:
                raise KalibFehler("Es gibt keine Aufzeichnung einer früheren Speicherung für diesen Controller.")
            erwartet = liste[0]["werte"]
            self._schliesse_transport()
            self.zustand = LEER
            self.ram_veraendert = False
            if aktuell == erwartet:
                return self._ok("Dauerhaft gespeichert - bestätigt.", bestaetigt=True, werte=aktuell)
            return self._ant(False, "Abweichung: Die Werte im Controller sind nicht die gespeicherten. Eventuell wurde "
                                    "nicht dauerhaft gespeichert.", bestaetigt=False, werte=aktuell, erwartet=erwartet)
        return self._ausfuehren("nachpruefen", (LEER, GESPEICHERT), lauf)

    def sicherungen(self):
        def lauf():
            liste = liste_sicherungen(self.mac, self.ordner)
            return self._ok("%d Sicherungen" % len(liste),
                            sicherungen=[{"datei": s["datei"], "zeit": s["zeit"], "anlass": s["anlass"],
                                          "wiederherstellbar": s["anlass"].startswith("vor-")} for s in liste])
        return self._ausfuehren("sicherungen", (BEREIT,), lauf)

    def wiederherstellen_probe(self, datei):
        def lauf():
            if not isinstance(datei, str) or datei != os.path.basename(datei) or not datei.endswith(".json") \
                    or datei.startswith("."):
                raise Abgelehnt("Ungültiger Dateiname.")
            pfad = os.path.join(self.ordner, datei)
            if os.path.dirname(os.path.realpath(pfad)) != os.path.realpath(self.ordner):
                raise Abgelehnt("Die Datei liegt nicht im Sicherungsordner.")
            try:
                d = lese_sicherung(pfad)
            except ValueError as e:
                raise Abgelehnt("Die Sicherung ist nicht lesbar: %s" % e)
            if not d["anlass"].startswith("vor-"):
                raise Abgelehnt("Nur Sicherungen 'vor-...' können zurückgespielt werden.")
            if d["mac"].lower() != self.mac:
                raise Abgelehnt("Die Sicherung gehört zu einem anderen Controller.")
            if d.get("seriennummer") and self.seriennr and d["seriennummer"] != self.seriennr:
                raise Abgelehnt("Die Seriennummer der Sicherung passt nicht zu diesem Controller.")
            werte = d["finetune"]
            self._identitaet()
            aktuell = self.proto.finetune_lesen()
            nv = self.proto.nv_status()
            if nv["zustand"] != "gesperrt":
                raise KalibFehler("Der Controller-Speicher ist nicht gesperrt. Zur Sicherheit abgebrochen.")
            # Sicherung des jetzigen Stands, danach erst schreiben
            self.vorher = aktuell["werte"]
            self.vorher_roh_hex = aktuell["roh_hex"]
            schreibe_sicherung(self._sicherungsdaten(aktuell["werte"], aktuell["roh_hex"], nv["roh"]),
                               "vor-wiederherstellung", self.ordner, self.jetzt_fn())
            self.ram_veraendert = True
            self.t_ram_start = self.zeit_fn()
            self.proto.finetune_schreiben(werte)
            if self.proto.finetune_lesen()["werte"] != werte:
                raise KalibFehler("Die zurückgespielten Werte wurden vom Controller nicht übernommen.")
            self.nach_kalib = list(werte)
            self.zustand = PROBELAUF_WIEDERHERSTELLUNG
            return self._ok("PROBELAUF - Die Sicherung gilt nur vorübergehend. Noch nichts dauerhaft gespeichert.",
                            finetune={"alt": self.vorher, "neu": self.nach_kalib})
        return self._ausfuehren("wiederherstellen_probe", (BEREIT,), lauf)

    def schliessen(self):
        """Programmende: RAM zurücksetzen und Gerät freigeben. False, falls gerade gespeichert wird."""
        if self.zustand == SPEICHERT:
            return False
        self.abbrechen()
        return True


# ============================================================================
# 10. Kommandozeile
# ============================================================================
def _mock_durchlauf():
    """Kompletter Ablauf gegen den Mock (Temp-Ordner)."""
    setze_mock_modus(True)
    mock = MockDualSense()
    with tempfile.TemporaryDirectory() as tmp:
        s = KalibrierSitzung(mock.geraete, lambda g, p: erzeuge_transport(g, p, mock=mock), ordner=tmp,
                             steam_fn=lambda: False, warte_fn=lambda t: None)

        def schritt(name, antwort):
            print("%-24s ok=%-5s %s" % (name, antwort["ok"], antwort["meldung"]))
            if not antwort["ok"]:
                sys.exit("Durchlauf fehlgeschlagen bei " + name)
            return antwort

        schritt("vorbereiten", s.vorbereiten())
        schritt("messung vorher", s.messung("vorher", erzeuge_testmessung(0.07, 0.92)))
        schritt("mitte_start", s.mitte_start())
        for _ in range(4):
            schritt("mitte_probe", s.mitte_probe())
        schritt("mitte_ende", s.mitte_ende())
        schritt("umfang_start", s.umfang_start())
        schritt("umfang_ende", s.umfang_ende())
        schritt("messung nachher", s.messung("nachher", erzeuge_testmessung(0.01, 1.0)))
        schritt("dauerhaft_speichern", s.dauerhaft_speichern(BESTAETIGUNGSTEXT))
        mock.simuliere_neustart()
        schritt("nachpruefen", s.nachpruefen())
        print("Verlauf:", " > ".join(mock.verlauf))
        print("Dateien:", ", ".join(sorted(f for f in os.listdir(tmp))))


def _info():
    """Nur der Nutzer: öffnet das echte Gerät und liest nur (Klasse L/A)."""
    liste = [g for g in finde_geraete() if g["einstufung"] == "unterstuetzt"]
    if len(liste) != 1:
        sys.exit("Kein (oder mehrere) DualSense per USB gefunden. Bitte genau einen per USB anschließen.")
    g = liste[0]
    t = erzeuge_transport(g)
    try:
        p = DualSenseProtokoll(t)
        fw = p.firmware_info()
        print("Firmware:", fw["datum"], fw["zeit"])
        print("MAC (sysfs):", g["mac"], " MAC (Gerät):", p.mac_lesen()["kandidaten"])
        print("Seriennummer:", p.seriennummer())
        print("Speicherstatus:", p.nv_status())
        print("Kalibrierwerte:", p.finetune_lesen()["werte"])
    finally:
        t.schliessen()


def main(argv):
    if "--liste" in argv:
        print(json.dumps(finde_geraete(), ensure_ascii=False, indent=2))
    elif "--mock-durchlauf" in argv:
        _mock_durchlauf()
    elif "--info" in argv:
        _info()
    else:
        print("Aufruf: kalibrierung.py --liste | --mock-durchlauf | --info (--info nur mit echtem Controller)")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
