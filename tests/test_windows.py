"""Tests für die Windows-Teile (Akku über HID/XInput/Bluetooth, Kalibrierung über hidapi).

Laufen auf jedem Betriebssystem: hidapi, XInput und PowerShell werden durch Fakes ersetzt,
es wird nie ein echtes Gerät geöffnet.
"""
import ctypes
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import akku  # noqa: E402
import kalibrierung as k  # noqa: E402

PFAD_DS = b"\\\\?\\HID#VID_054C&PID_0CE6&MI_03#7&1&0&0000#{4d1e55b2-f16f-11cf-88cb-001111000030}"


def ds_usb_report(status):
    r = bytearray(64)
    r[0] = 0x01
    r[53] = status
    return list(r)


def descriptor(ids_groessen):
    """Minimaler HID-Deskriptor mit Feature-Reports {id: nutzlast_bytes}."""
    d = bytearray([0x05, 0x01, 0x09, 0x05, 0xA1, 0x01])
    for rid, n in ids_groessen.items():
        d += bytes([0x85, rid, 0x75, 0x08, 0x96]) + n.to_bytes(2, "little") + bytes([0xB1, 0x02])
    d += bytes([0xC0])
    return list(d)


class FakeHid:
    """Ersetzt das Modul "hid" (hidapi). Feature-Reports gehen an einen MockDualSense."""

    def __init__(self, geraete, reports=None, ds_mock=None, mac_usb="aa:bb:cc:dd:ee:01"):
        self.geraete = geraete
        self.reports = reports or {}
        self.ds_mock = ds_mock
        self.mac_usb = mac_usb
        self.gesendet = []
        fake = self

        class Device:
            def __init__(self):
                self.pfad = None
                self.n = 0

            def open_path(self, pfad):
                if not any(g["path"] == pfad for g in fake.geraete):
                    raise OSError("open failed")
                self.pfad = pfad

            def close(self):
                self.pfad = None

            def read(self, laenge, timeout_ms=0):
                liste = fake.reports.get(self.pfad, [])
                if self.n >= len(liste):
                    return []
                self.n += 1
                return liste[self.n - 1][:laenge]

            def get_report_descriptor(self, laenge=4096):
                return descriptor({0x09: 19, 0x20: 63, 0x80: 63, 0x81: 63, 0x82: 63, 0x83: 63})

            def get_feature_report(self, rid, laenge):
                if rid == k.REPORT_PAIRING:
                    mac = bytes(int(x, 16) for x in fake.mac_usb.split(":"))
                    antwort = bytes([rid]) + bytes(reversed(mac)) + bytes(13)
                else:
                    antwort = fake.ds_mock.hole(rid)
                return list(antwort.ljust(64, b"\x00"))  # Windows füllt auf die größte Feature-Länge auf

            def send_feature_report(self, puffer):
                puffer = bytes(puffer)
                fake.gesendet.append(puffer)
                rid, daten = puffer[0], puffer[1:]
                for laenge in sorted({len(n) for _, n in k.BEFEHLE.values()} | {2 + 2 * k.ANZAHL_FINETUNE}):
                    if k.erkenne_befehl(rid, daten[:laenge]) and not any(daten[laenge:]):
                        fake.ds_mock.sende(rid, daten[:laenge])
                        return len(puffer)
                raise AssertionError("Transport hat einen nicht erlaubten Befehl gesendet: " + puffer.hex())

        self.device = Device

    def enumerate(self):
        return list(self.geraete)


def ds_eintrag(pfad=PFAD_DS, bus_type=1, pid=0x0CE6, serial=""):
    return {"path": pfad, "vendor_id": 0x054C, "product_id": pid, "usage_page": 1, "usage": 5,
            "bus_type": bus_type, "serial_number": serial, "product_string": "DualSense Wireless Controller"}


class TestAkkuReports(unittest.TestCase):
    def test_dualsense_usb_und_bt(self):
        self.assertEqual(akku.akku_aus_report(0x054C, 0x0CE6, ds_usb_report(0x07)), (75, False, "Discharging"))
        self.assertEqual(akku.akku_aus_report(0x054C, 0x0CE6, ds_usb_report(0x14)), (45, False, "Charging"))
        self.assertEqual(akku.akku_aus_report(0x054C, 0x0CE6, ds_usb_report(0x20)), (100, False, "Full"))
        bt = bytearray(78)
        bt[0], bt[54] = 0x31, 0x0A
        self.assertEqual(akku.akku_aus_report(0x054C, 0x0CE6, bt), (100, False, "Discharging"))
        self.assertIsNone(akku.akku_aus_report(0x054C, 0x0CE6, bytes([0x01]) + bytes(9)))  # BT-Kurzformat

    def test_ds4(self):
        usb = bytearray(64)
        usb[0], usb[30] = 0x01, 0x10 | 0x05
        self.assertEqual(akku.akku_aus_report(0x054C, 0x09CC, usb), (55, False, "Charging"))
        bt = bytearray(78)
        bt[0], bt[32] = 0x11, 0x08
        self.assertEqual(akku.akku_aus_report(0x054C, 0x09CC, bt), (85, False, "Discharging"))

    def test_switch_grob(self):
        r = bytes([0x30, 0, (3 << 5) | 0x10]) + bytes(46)
        self.assertEqual(akku.akku_aus_report(0x057E, 0x2009, r), (50, True, "Charging"))

    def test_unbekannt(self):
        self.assertIsNone(akku.akku_aus_report(0x045E, 0x0B13, bytes(20)))


class TestAkkuHid(unittest.TestCase):
    def test_usb_dualsense(self):
        fake = FakeHid([ds_eintrag(), dict(ds_eintrag(), usage=0)], reports={PFAD_DS: [[0x05, 1, 2], ds_usb_report(0x05)]})
        liste = akku.lese_hid_windows(fake)
        self.assertEqual(len(liste), 1)
        a = liste[0]
        self.assertEqual((a["vid"], a["pid"], a["bus"], a["prozent"], a["status"]), ("054c", "0ce6", "usb", 55, "Discharging"))
        self.assertIsNone(a["mac"])

    def test_bluetooth_mac_ohne_report(self):
        e = ds_eintrag(bus_type=2, serial="A0AB51123456")
        liste = akku.lese_hid_windows(FakeHid([e]))
        self.assertEqual(liste[0]["mac"], "a0:ab:51:12:34:56")
        self.assertIsNone(liste[0]["prozent"])

    def test_fremde_geraete_ignoriert(self):
        maus = {"path": b"m", "vendor_id": 0x046D, "product_id": 1, "usage_page": 1, "usage": 2}
        self.assertEqual(akku.lese_hid_windows(FakeHid([maus])), [])


class FakeXInput:
    def __init__(self, slots):
        self.slots = slots  # {index: (typ, stufe)}

    def XInputGetState(self, i, _ref):
        return 0 if i in self.slots else 1167

    def XInputGetBatteryInformation(self, i, _typ, ref):
        ziel = ref._obj  # ctypes.byref(...) -> Struktur dahinter
        ziel.typ, ziel.stufe = self.slots[i]
        return 0


class TestXInput(unittest.TestCase):
    def test_stufen_und_kabel(self):
        xbox = {"path": b"\\\\?\\HID#VID_045E&PID_0B13&IG_00#x", "vendor_id": 0x045E, "product_id": 0x0B13,
                "usage_page": 1, "usage": 5, "product_string": "Xbox Wireless Controller"}
        liste = akku.lese_xinput(FakeXInput({0: (2, 1), 1: (1, 3)}), FakeHid([xbox]))
        self.assertEqual(len(liste), 1)  # Slot 1 ist per Kabel ohne Akku
        a = liste[0]
        self.assertEqual((a["prozent"], a["geschaetzt"], a["quelle"], a["xinput"]), (20, True, "xinput", 0))
        self.assertEqual((a["vid"], a["pid"], a["name"]), ("045e", "0b13", "Xbox Wireless Controller"))


class TestWindowsBluetooth(unittest.TestCase):
    def lauf(self, daten):
        return lambda *a, **kw: SimpleNamespace(returncode=0, stdout=json.dumps(daten))

    def test_gamepad_und_dubletten(self):
        daten = [{"n": "Xbox Wireless Controller", "id": "BTHLE\\DEV_A0AB51123456\\7&1", "p": 64},
                 {"n": "Kopfhörer", "id": "BTHENUM\\X_112233445566", "p": 90},
                 {"n": "DualSense Wireless Controller", "id": "BTHENUM\\{1124}_VID&0002054c_PID&0ce6\\8&1_AABBCCDDEEFF", "p": 40}]
        liste = akku.lese_windows_bt([{"mac": "aa:bb:cc:dd:ee:ff"}], lauf=self.lauf(daten))
        self.assertEqual([(a["name"], a["prozent"], a["mac"]) for a in liste],
                         [("Xbox Wireless Controller", 64, "a0:ab:51:12:34:56")])

    def test_fehler(self):
        def kaputt(*a, **kw):
            raise OSError("kein powershell")
        self.assertEqual(akku.lese_windows_bt(lauf=kaputt), [])


class TestKalibWindows(unittest.TestCase):
    def setUp(self):
        k.setze_mock_modus(False)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.mock = k.MockDualSense()
        self.fake = FakeHid([ds_eintrag()], ds_mock=self.mock)

    def sitzung(self):
        return k.KalibrierSitzung(lambda: k.finde_geraete_windows(self.fake),
                                  lambda g, p: self._transport(g, p),
                                  ordner=os.path.join(self._tmp.name, "b"), steam_fn=lambda: False,
                                  warte_fn=lambda t: None)

    def _transport(self, g, p):
        t = k._erzeuge_win_transport(g, p, hid_mod=self.fake)
        self.transporte.append(t)
        return t

    def test_geraeteliste(self):
        bt = ds_eintrag(pfad=b"bt", bus_type=2, serial="aabbccddee02")
        liste = k.finde_geraete_windows(FakeHid([ds_eintrag(), bt], ds_mock=self.mock))
        self.assertEqual([(g["bus"], g["mac"], g["einstufung"]) for g in liste],
                         [("usb", "aa:bb:cc:dd:ee:01", "unterstuetzt"), ("bluetooth", "aa:bb:cc:dd:ee:02", "nur_usb")])
        self.assertTrue(liste[0]["hidraw"].startswith("win-"))

    def test_kompletter_ablauf(self):
        self.transporte = []
        s = self.sitzung()
        schritte = [("vorbereiten", ()), ("messung", ("vorher", k.erzeuge_testmessung(0.07, 0.92))),
                    ("mitte_start", ())] + [("mitte_probe", ())] * 4 + [
                    ("mitte_ende", ()), ("umfang_start", ()), ("umfang_ende", ()),
                    ("messung", ("nachher", k.erzeuge_testmessung(0.01, 1.0))),
                    ("dauerhaft_speichern", (k.BESTAETIGUNGSTEXT,))]
        for name, args in schritte:
            r = getattr(s, name)(*args)
            self.assertTrue(r["ok"], "%s: %s" % (name, r.get("meldung")))
        self.assertEqual(self.mock.flash_werte[8:12], k.MockDualSense.MITTE_NEU)
        self.assertEqual(self.mock.flash_werte[0:8], k.MockDualSense.UMFANG_NEU)
        # Jeder gesendete Puffer hat genau die Länge aus dem Deskriptor (1 + 63)
        self.assertTrue(self.fake.gesendet and all(len(p) == 64 for p in self.fake.gesendet))

    def test_bluetooth_abgelehnt(self):
        self.fake.geraete = [ds_eintrag(bus_type=2, serial="aabbccddee01")]
        r = self.sitzung().vorbereiten()
        self.assertFalse(r["ok"])
        self.assertIn("USB", r["meldung"])
        self.assertEqual(self.mock.verlauf, [])

    def test_unbekanntes_geraet(self):
        with self.assertRaises(k.KalibFehler):
            k._erzeuge_win_transport({"hidraw": "win-000000000000"}, None, hid_mod=self.fake)

    def test_info_nach_abziehen(self):
        g = k.finde_geraete_windows(self.fake)[0]
        t = k._erzeuge_win_transport(g, None, hid_mod=self.fake)
        self.assertEqual(t.info(), (k.BUS_USB, 0x054C, 0x0CE6))
        self.fake.geraete = []
        self.assertEqual(t.info(), (0, 0, 0))
        t.schliessen()

    def test_fehlende_reports(self):
        class Kaputt(FakeHid):
            pass
        fake = Kaputt([ds_eintrag()], ds_mock=self.mock)
        fake.device.get_report_descriptor = lambda self, n=4096: descriptor({0x20: 63})
        g = k.finde_geraete_windows(fake)[0]
        with self.assertRaises(k.KalibFehler):
            k._erzeuge_win_transport(g, None, hid_mod=fake)


class TestDatenOrdner(unittest.TestCase):
    def test_ordner(self):
        if k.WINDOWS:
            self.assertIn("gamepadtest", k.SICHERUNGS_ORDNER)
            self.assertNotIn(".local", k.SICHERUNGS_ORDNER)
        else:
            self.assertIn(os.path.join(".local", "share", "gamepadtest"), k.SICHERUNGS_ORDNER)


if __name__ == "__main__":
    unittest.main()
