#!/usr/bin/python3
"""Akkustand von Controllern lesen. Kein Qt.

Linux: sysfs + upower (keine Fremdpakete).
Windows: HID-Eingabe-Reports (PS4/PS5/Switch, Paket "hidapi"), XInput (Xbox & Co.)
         und die Bluetooth-Akku-Eigenschaft von Windows (wie upower).

Aufruf zur Diagnose:
    python3 akku.py          # echte Akkus als JSON
    python3 akku.py --mock   # Fake-Akkus
"""
import json
import os
import re
import subprocess
import sys

SYSFS_STANDARD = "/sys/class/power_supply"

_HID_RE = re.compile(r"^([0-9A-Fa-f]{4}):([0-9A-Fa-f]{4}):([0-9A-Fa-f]{4})\.[0-9A-Fa-f]+$")
_MAC_RE = re.compile(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", re.I)
_GAMEPAD_RE = re.compile(r"controller|gamepad|xbox|gip|xpad|8bitdo|nintendo|joy|dualsense|dualshock", re.I)
_LEVEL = {"Critical": 5, "Low": 20, "Normal": 50, "High": 80, "Full": 100}
_BUS = {"0003": "usb", "0005": "bluetooth"}


def _lies(pfad):
    """Liest eine Textdatei, bei Fehler None."""
    try:
        with open(pfad, "r", encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return None


def _lies_input(hid):
    """Liest Name, uniq und js-Nummern aller input-Ordner eines HID-Ordners."""
    namen, uniq, js = [], None, []
    try:
        eintraege = sorted(os.listdir(os.path.join(hid, "input")))
    except OSError:
        return None, None, []
    for e in eintraege:
        if not e.startswith("input"):
            continue
        basis = os.path.join(hid, "input", e)
        n = _lies(os.path.join(basis, "name"))
        if n:
            namen.append(n)
        u = _lies(os.path.join(basis, "uniq"))
        if u and not uniq:
            uniq = u
        try:
            for k in os.listdir(basis):
                if re.fullmatch(r"js\d+", k):
                    js.append(int(k[2:]))
        except OSError:
            pass
    name = min(namen, key=len) if namen else None
    return name, uniq, sorted(js)


def lese_sysfs(sysfs_root=SYSFS_STANDARD):
    """Liest Controller-Akkus aus sysfs."""
    ergebnis = []
    try:
        eintraege = sorted(os.listdir(sysfs_root))
    except OSError:
        return []
    for e in eintraege:
        try:
            if e.startswith(("BAT", "AC", "ADP")):
                continue
            pfad = os.path.join(sysfs_root, e)
            if _lies(os.path.join(pfad, "type")) != "Battery":
                continue
            if _lies(os.path.join(pfad, "scope")) == "System":
                continue
            prozent, geschaetzt = None, False
            cap = _lies(os.path.join(pfad, "capacity"))
            try:
                prozent = max(0, min(100, int(cap))) if cap is not None else None
            except ValueError:
                prozent = None
            if prozent is None:
                lvl = _lies(os.path.join(pfad, "capacity_level"))
                if lvl in _LEVEL:
                    prozent, geschaetzt = _LEVEL[lvl], True
            status = _lies(os.path.join(pfad, "status")) or "Unknown"
            real = os.path.realpath(pfad)
            hid, vid, pid, bus = None, None, None, None
            teile = real.split(os.sep)
            for i in range(len(teile) - 1, -1, -1):
                m = _HID_RE.match(teile[i])
                if m:
                    bus = _BUS.get(m.group(1).upper())
                    vid, pid = m.group(2).lower(), m.group(3).lower()
                    hid = os.sep.join(teile[: i + 1])
                    break
            name, uniq, js = None, None, []
            if hid:
                name, uniq, js = _lies_input(hid)
                ist_gamepad = bool(js)
            else:
                ist_gamepad = bool(_GAMEPAD_RE.search(e) or _GAMEPAD_RE.search(real))
            if not name:
                name = e
            mac = uniq if uniq else None
            if not mac:
                m = _MAC_RE.search(e)
                mac = m.group(0).lower() if m else None
            if not ist_gamepad:
                continue
            ergebnis.append({
                "schluessel": e, "quelle": "sysfs", "name": name, "prozent": prozent,
                "geschaetzt": geschaetzt, "status": status, "vid": vid, "pid": pid,
                "bus": bus, "mac": mac, "js": js, "istGamepad": True,
            })
        except Exception:  # nie abstürzen
            continue
    return ergebnis


def _upower_status(s):
    return {"charging": "Charging", "discharging": "Discharging", "fully-charged": "Full"}.get(s, "Unknown")


def lese_upower(sysfs_akkus=()):
    """Ergänzt Akkus aus upower (z. B. Bluetooth-Geräte über BlueZ)."""
    try:
        r = subprocess.run(["upower", "--dump"], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return []
    if getattr(r, "returncode", 0) != 0 or not r.stdout:
        return []
    bekannte_schluessel = {a["schluessel"] for a in sysfs_akkus}
    bekannte_macs = {(a.get("mac") or "").lower() for a in sysfs_akkus if a.get("mac")}
    ergebnis = []
    for block in re.split(r"\n\s*\n", r.stdout):
        felder = {}
        for zeile in block.splitlines():
            if ":" in zeile:
                k, v = zeile.split(":", 1)
                felder.setdefault(k.strip(), v.strip())
        native = felder.get("native-path", "")
        if "gaming-input" not in block and not native.startswith("/org/bluez"):
            continue
        serial = felder.get("serial", "").lower()
        if native in bekannte_schluessel or os.path.basename(native) in bekannte_schluessel:
            continue
        if serial and serial in bekannte_macs:
            continue
        prozent = None
        m = re.match(r"(\d+(?:[.,]\d+)?)\s*%", felder.get("percentage", ""))
        if m:
            prozent = max(0, min(100, int(float(m.group(1).replace(",", ".")))))
        mm = _MAC_RE.search(serial) or _MAC_RE.search(native)
        ergebnis.append({
            "schluessel": native or felder.get("model", "upower"), "quelle": "upower",
            "name": felder.get("model") or native, "prozent": prozent, "geschaetzt": False,
            "status": _upower_status(felder.get("state", "")), "vid": None, "pid": None,
            "bus": "bluetooth" if native.startswith("/org/bluez") else None,
            "mac": mm.group(0).lower() if mm else None, "js": [], "istGamepad": True,
        })
    return ergebnis


def lese_akkus(sysfs_root=SYSFS_STANDARD, mit_upower=True):
    """Alle Controller-Akkus (sysfs, dazu optional upower)."""
    liste = lese_sysfs(sysfs_root)
    if mit_upower:
        liste += lese_upower(liste)
    return liste


# ============================================================================
# Windows
# ============================================================================
WINDOWS = sys.platform == "win32"
_WIN_BUS = {1: "usb", 2: "bluetooth"}
_SONY = 0x054C
_PIDS_DUALSENSE = (0x0CE6, 0x0DF2)
_PIDS_DS4 = (0x05C4, 0x09CC, 0x0BA0)
_NINTENDO = 0x057E
_SWITCH_STUFEN = {4: "Full", 3: "Normal", 2: "Low", 1: "Critical", 0: "Critical"}
_XINPUT_STUFEN = {0: "Critical", 1: "Low", 2: "Normal", 3: "Full"}
_NAMEN = {(_SONY, 0x0CE6): "DualSense Wireless Controller", (_SONY, 0x0DF2): "DualSense Edge Wireless Controller",
          (_SONY, 0x05C4): "Wireless Controller", (_SONY, 0x09CC): "Wireless Controller",
          (_NINTENDO, 0x2009): "Pro Controller"}


def _mac_formatieren(text):
    """'a0ab51123456' oder 'A0-AB-51-...' -> 'a0:ab:51:12:34:56', sonst None."""
    roh = re.sub(r"[^0-9a-fA-F]", "", text or "")
    if len(roh) != 12:
        return None
    return ":".join(roh[i:i + 2] for i in range(0, 12, 2)).lower()


def _ds_status(status_byte):
    """DualSense: Statusbyte -> (prozent, status) wie der Linux-Treiber hid-playstation."""
    stufe, laden = status_byte & 0x0F, (status_byte & 0xF0) >> 4
    if laden == 0x0:
        return min(stufe * 10 + 5, 100), "Discharging"
    if laden == 0x1:
        return min(stufe * 10 + 5, 100), "Charging"
    if laden == 0x2:
        return 100, "Full"
    if laden in (0xA, 0xB):
        return 0, "Not charging"
    return None, "Unknown"


def _ds4_status(status_byte):
    """DualShock 4: Statusbyte -> (prozent, status) wie hid-playstation."""
    stufe = status_byte & 0x0F
    if status_byte & 0x10:  # Kabel steckt
        if stufe < 10:
            return stufe * 10 + 5, "Charging"
        if stufe == 10:
            return 100, "Charging"
        if stufe == 11:
            return 100, "Full"
        return 0, "Not charging"
    return min(stufe * 10 + 5, 100), "Discharging"


def akku_aus_report(vid, pid, report):
    """Liest den Akku aus einem HID-Eingabe-Report (erstes Byte = Report-ID).

    Rückgabe (prozent, geschaetzt, status) oder None, wenn der Report keinen Akku enthält.
    """
    r = bytes(report)
    if not r:
        return None
    rid = r[0]
    if vid == _SONY and pid in _PIDS_DUALSENSE:
        if rid == 0x01 and len(r) >= 54:  # USB (das Bluetooth-Kurzformat 0x01 ist nur ~10 Bytes lang)
            p, s = _ds_status(r[53])
            return p, False, s
        if rid == 0x31 and len(r) >= 55:  # Bluetooth, erweiterter Report
            p, s = _ds_status(r[54])
            return p, False, s
        return None
    if vid == _SONY and pid in _PIDS_DS4:
        if rid == 0x01 and len(r) >= 31:  # USB
            p, s = _ds4_status(r[30])
            return p, False, s
        if 0x11 <= rid <= 0x19 and len(r) >= 33:  # Bluetooth, erweiterter Report
            p, s = _ds4_status(r[32])
            return p, False, s
        return None
    if vid == _NINTENDO and rid in (0x21, 0x30, 0x31, 0x32, 0x33) and len(r) >= 3:
        # Switch-Pro-Controller / Switch-Modus (8BitDo): nur grobe Stufen
        stufe, laden = r[2] >> 5, bool(r[2] & 0x10)
        lvl = _SWITCH_STUFEN.get(stufe, "Normal")
        return _LEVEL[lvl], True, ("Charging" if laden else "Discharging")
    return None


def _hid_modul():
    try:
        import hid  # Paket "hidapi"
        return hid
    except ImportError:
        return None


def _lies_report(hid_mod, pfad, vid, pid, versuche=12, timeout_ms=60):
    """Öffnet das Gerät geteilt (nur lesen) und sucht einen Report mit Akkuwert."""
    dev = hid_mod.device()
    try:
        dev.open_path(pfad)
        for _ in range(versuche):
            daten = dev.read(128, timeout_ms)
            if not daten:
                continue
            ergebnis = akku_aus_report(vid, pid, daten)
            if ergebnis is not None:
                return ergebnis
    except (OSError, IOError, ValueError):
        return None
    finally:
        try:
            dev.close()
        except Exception:
            pass
    return None


def lese_hid_windows(hid_mod=None):
    """PS4/PS5/Switch-Controller: Akku direkt aus den HID-Eingabe-Reports."""
    hid_mod = hid_mod or _hid_modul()
    if hid_mod is None:
        return []
    ergebnis, gesehen = [], set()
    try:
        geraete = hid_mod.enumerate()
    except Exception:
        return []
    for d in geraete:
        try:
            vid, pid = d.get("vendor_id"), d.get("product_id")
            if not ((vid == _SONY and pid in _PIDS_DUALSENSE + _PIDS_DS4) or (vid == _NINTENDO and pid == 0x2009)):
                continue
            if d.get("usage_page") != 1 or d.get("usage") not in (4, 5):
                continue
            pfad = d.get("path")
            if pfad in gesehen:
                continue
            gesehen.add(pfad)
            bus = _WIN_BUS.get(d.get("bus_type"))
            if bus is None:
                bus = "bluetooth" if "00001124-0000-1000-8000-00805f9b34fb" in str(pfad).lower() else "usb"
            gelesen = _lies_report(hid_mod, pfad, vid, pid)
            prozent, geschaetzt, status = gelesen if gelesen else (None, False, "Unknown")
            mac = _mac_formatieren(d.get("serial_number")) if bus == "bluetooth" else None
            name = (d.get("product_string") or "").strip() or _NAMEN.get((vid, pid), "Controller")
            ergebnis.append({
                "schluessel": "hid:" + (pfad.decode("utf-8", "replace") if isinstance(pfad, bytes) else str(pfad)),
                "quelle": "hid", "name": name, "prozent": prozent, "geschaetzt": geschaetzt, "status": status,
                "vid": "%04x" % vid, "pid": "%04x" % pid, "bus": bus, "mac": mac, "js": [], "istGamepad": True,
            })
        except Exception:  # nie abstürzen
            continue
    return ergebnis


def _xinput_dll():
    import ctypes
    for name in ("xinput1_4", "xinput1_3"):
        try:
            return ctypes.WinDLL(name)
        except OSError:
            continue
    return None


def lese_xinput(dll=None, hid_mod=None):
    """Xbox- und XInput-Controller (auch 8BitDo/Manba im X-Modus): grobe Akkustufen über XInput."""
    import ctypes

    class _Batterie(ctypes.Structure):
        _fields_ = [("typ", ctypes.c_ubyte), ("stufe", ctypes.c_ubyte)]

    dll = dll or _xinput_dll()
    if dll is None:
        return []
    # XInput liefert keine VID/PID; die HID-Schnittstelle von XInput-Geräten trägt "IG_" im Pfad.
    xi_geraete = []
    hid_mod = hid_mod or _hid_modul()
    if hid_mod is not None:
        try:
            pfade = set()
            for d in hid_mod.enumerate():
                p = d.get("path") or b""
                if b"ig_" in (p if isinstance(p, bytes) else p.encode()).lower() and p not in pfade:
                    pfade.add(p)
                    xi_geraete.append(d)
        except Exception:
            xi_geraete = []
    ergebnis = []
    verbunden = []
    for i in range(4):
        zustand = (ctypes.c_ubyte * 16)()
        if dll.XInputGetState(i, ctypes.byref(zustand)) != 0:
            continue
        b = _Batterie()
        if dll.XInputGetBatteryInformation(i, 0, ctypes.byref(b)) != 0:
            continue
        verbunden.append((i, b.typ, b.stufe))
    eindeutig = None
    if xi_geraete and len({(d.get("vendor_id"), d.get("product_id")) for d in xi_geraete}) == 1:
        eindeutig = xi_geraete[0]
    for i, typ, stufe in verbunden:
        if typ in (0, 1, 0xFF):  # getrennt, Kabel ohne Akku, unbekannt -> wie unter Linux: kein Eintrag
            continue
        lvl = _XINPUT_STUFEN.get(stufe, "Normal")
        name = ((eindeutig or {}).get("product_string") or "").strip() or "Xbox-Controller"
        ergebnis.append({
            "schluessel": "xinput:%d" % i, "quelle": "xinput", "name": name, "prozent": _LEVEL[lvl],
            "geschaetzt": True, "status": "Discharging",
            "vid": "%04x" % eindeutig["vendor_id"] if eindeutig else None,
            "pid": "%04x" % eindeutig["product_id"] if eindeutig else None,
            "bus": None, "mac": None, "js": [], "xinput": i, "istGamepad": True,
        })
    return ergebnis


_BT_SKRIPT = ("$k='{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2';"
              "@(Get-PnpDevice -PresentOnly -Class Bluetooth -EA SilentlyContinue | ForEach-Object {"
              "$p = Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName $k -EA SilentlyContinue;"
              "if ($p -and $p.Data -ne $null) { [pscustomobject]@{n=$_.FriendlyName; id=$_.InstanceId; p=[int]$p.Data} }"
              "}) | ConvertTo-Json -Compress")


def lese_windows_bt(bekannte=(), lauf=subprocess.run):
    """Ergänzt Akkus, die Windows selbst für Bluetooth-Geräte kennt (Gegenstück zu upower)."""
    try:
        r = lauf(["powershell", "-NoProfile", "-NonInteractive", "-Command", _BT_SKRIPT], capture_output=True,
                 text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return []
    if getattr(r, "returncode", 0) != 0 or not (r.stdout or "").strip():
        return []
    try:
        daten = json.loads(r.stdout)
    except ValueError:
        return []
    if isinstance(daten, dict):
        daten = [daten]
    bekannte_macs = {(a.get("mac") or "").lower() for a in bekannte if a.get("mac")}
    ergebnis = []
    for d in daten:
        try:
            name, iid = str(d.get("n") or ""), str(d.get("id") or "")
            if not _GAMEPAD_RE.search(name):
                continue
            m = re.search(r"(?:DEV_|_)([0-9A-Fa-f]{12})(?:\\|_|$)", iid)
            mac = _mac_formatieren(m.group(1)) if m else None
            if mac and mac in bekannte_macs:
                continue
            ergebnis.append({
                "schluessel": iid, "quelle": "windows-bt", "name": name,
                "prozent": max(0, min(100, int(d.get("p")))), "geschaetzt": False, "status": "Unknown",
                "vid": None, "pid": None, "bus": "bluetooth", "mac": mac, "js": [], "istGamepad": True,
            })
        except (TypeError, ValueError):
            continue
    return ergebnis


# ============================================================================
# Einstieg für das Programm (wählt die Quelle je Betriebssystem)
# ============================================================================
def lese_schnell():
    """Schnelle Quellen (alle 3 s)."""
    if WINDOWS:
        return lese_hid_windows() + lese_xinput()
    return lese_akkus(mit_upower=False)


def lese_ergaenzung(bekannte):
    """Langsame Zusatzquelle (seltener): upower bzw. Windows-Bluetooth."""
    if WINDOWS:
        return lese_windows_bt(bekannte)
    return lese_upower(bekannte)


def mock_akkus(t):
    """Zwei Fake-Akkus zum Testen der Anzeige."""
    return [
        {"schluessel": "mock-dualsense", "quelle": "mock", "name": "DualSense (MOCK)",
         "prozent": 100 - int(t / 2) % 101, "geschaetzt": False, "status": "Discharging",
         "vid": "054c", "pid": "0ce6", "bus": "bluetooth", "mac": "aa:bb:cc:dd:ee:01",
         "js": [0], "istGamepad": True},
        {"schluessel": "mock-xbox", "quelle": "mock", "name": "Xbox Wireless Controller (MOCK)",
         "prozent": 15 + int(t / 2) % 86, "geschaetzt": False, "status": "Charging",
         "vid": "045e", "pid": "0b13", "bus": "usb", "mac": "aa:bb:cc:dd:ee:02",
         "js": [1], "istGamepad": True},
    ]


if __name__ == "__main__":
    import time
    if "--mock" in sys.argv:
        daten = mock_akkus(time.monotonic())
    else:
        daten = lese_schnell()
        daten += lese_ergaenzung(daten)
    print(json.dumps(daten, indent=2, ensure_ascii=False))
