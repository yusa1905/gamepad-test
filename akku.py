#!/usr/bin/python3
"""Akkustand von Controllern lesen (sysfs + upower). Kein Qt, keine Fremdpakete.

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
    daten = mock_akkus(time.monotonic()) if "--mock" in sys.argv else lese_akkus()
    print(json.dumps(daten, indent=2, ensure_ascii=False))
