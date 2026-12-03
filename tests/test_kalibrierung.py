"""Tests für kalibrierung.py - nur Mock, nie echte Hardware."""
import json
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import kalibrierung as k  # noqa: E402

_ECHTES_OPEN = os.open


def _geschuetztes_open(pfad, *a, **kw):
    if str(pfad).startswith("/dev/hidraw"):
        raise AssertionError("Test hat versucht, %s zu öffnen!" % pfad)
    return _ECHTES_OPEN(pfad, *a, **kw)


def setUpModule():
    global _patch
    _patch = mock.patch("os.open", _geschuetztes_open)
    _patch.start()
    k.setze_mock_modus(True)


def tearDownModule():
    _patch.stop()
    k.setze_mock_modus(False)


def schreibe(pfad, inhalt):
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    with open(pfad, "w") as f:
        f.write(inhalt)


def fake_hidraw(wurzel, nr, hid_id, name, uniq=""):
    schreibe(os.path.join(wurzel, "class", "hidraw", "hidraw%d" % nr, "device", "uevent"),
             "HID_ID=%s\nHID_NAME=%s\nHID_UNIQ=%s\n" % (hid_id, name, uniq))


class Basis(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ordner = os.path.join(self._tmp.name, "backup")

    def neu(self, **mockargs):
        self.mock = k.MockDualSense(**mockargs)
        self.sitzung = k.KalibrierSitzung(self.mock.geraete, lambda g, p: k.erzeuge_transport(g, p, mock=self.mock),
                                          ordner=self.ordner, steam_fn=lambda: False, warte_fn=lambda t: None)
        return self.sitzung

    def bis_probelauf(self):
        s = self.neu() if not hasattr(self, "sitzung") or self.sitzung.zustand != k.LEER else self.sitzung
        self.assertTrue(s.vorbereiten()["ok"])
        self.assertTrue(s.messung("vorher", k.erzeuge_testmessung(0.07, 0.92))["ok"])
        self.assertTrue(s.mitte_start()["ok"])
        for _ in range(4):
            self.assertTrue(s.mitte_probe()["ok"])
        self.assertTrue(s.mitte_ende()["ok"])
        self.assertTrue(s.umfang_start()["ok"])
        self.assertTrue(s.umfang_ende()["ok"])
        return s

    def bis_bewertet(self):
        s = self.bis_probelauf()
        r = s.messung("nachher", k.erzeuge_testmessung(0.01, 1.0))
        self.assertTrue(r["ok"] and r["bestanden"], r)
        return s


class T01Ioctl(unittest.TestCase):
    def test_konstanten(self):
        self.assertEqual(k.HIDIOCGRAWINFO, 0x80084803)
        self.assertEqual(k.HIDIOCGFEATURE(64), 0xC0404807)
        self.assertEqual(k.HIDIOCSFEATURE(64), 0xC0404806)
        self.assertEqual(k.HIDIOCSFEATURE(10), 0xC00A4806)


class T02Deskriptor(unittest.TestCase):
    def test_parser(self):
        d = bytes([0x85, 0x01, 0x75, 0x08, 0x95, 0x40, 0x81, 0x02,      # Input-Report 1
                   0x85, 0x80, 0x75, 0x08, 0x95, 0x3F, 0xB1, 0x02,      # Feature 0x80: 63 Byte
                   0x85, 0x82, 0x95, 0x09, 0xB1, 0x02])                 # Feature 0x82: 9 Byte
        self.assertEqual(k.parse_feature_groessen(d), {0x80: 63, 0x82: 9})

    def test_push_pop_und_long_item(self):
        d = bytes([0x85, 0x80, 0x75, 0x08, 0x95, 0x04, 0xA4,            # Push (id 0x80, 8x4)
                   0x85, 0x82, 0x95, 0x02, 0xB1, 0x02,                  # 0x82: 2 Byte
                   0xB4,                                                # Pop
                   0xFE, 0x02, 0x10, 0xAA, 0xBB,                        # Long Item
                   0xB1, 0x02])                                         # wieder 0x80: 4 Byte
        self.assertEqual(k.parse_feature_groessen(d), {0x82: 2, 0x80: 4})

    def test_fixture_bt(self):
        pfad = "/sys/class/hidraw/hidraw9/device/report_descriptor"
        try:
            with open(pfad, "rb") as f:
                roh = f.read()
        except OSError:
            self.skipTest("kein hidraw9")
        g = k.parse_feature_groessen(roh)
        if 0x20 in g:
            self.assertEqual(g[0x20], 63)


class T03Geraete(unittest.TestCase):
    def test_einstufungen(self):
        with tempfile.TemporaryDirectory() as w:
            fake_hidraw(w, 1, "0003:0000054C:00000CE6", "DualSense", "aa:bb:cc:dd:ee:01")
            fake_hidraw(w, 2, "0005:0000054C:00000CE6", "DualSense BT", "aa:bb:cc:dd:ee:02")
            fake_hidraw(w, 3, "0003:0000054C:00000DF2", "Edge")
            fake_hidraw(w, 4, "0003:0000054C:000009CC", "DS4")
            fake_hidraw(w, 5, "0003:0000045E:00000B12", "Xbox")
            fake_hidraw(w, 6, "0003:00002DC8:00003106", "8BitDo")
            fake_hidraw(w, 7, "0003:0000046D:0000C33A", "Tastatur")
            res = {g["hidraw"]: g["einstufung"] for g in k.finde_geraete(w)}
        self.assertEqual(res, {"hidraw1": "unterstuetzt", "hidraw2": "nur_usb", "hidraw3": "gesperrt_edge",
                               "hidraw4": "gesperrt_ds4", "hidraw5": "nicht_unterstuetzt",
                               "hidraw6": "nicht_unterstuetzt"})

    def test_zwei_usb_ds5(self):
        with tempfile.TemporaryDirectory() as w, tempfile.TemporaryDirectory() as o:
            fake_hidraw(w, 1, "0003:0000054C:00000CE6", "A", "aa:bb:cc:dd:ee:01")
            fake_hidraw(w, 2, "0003:0000054C:00000CE6", "B", "aa:bb:cc:dd:ee:02")
            m = k.MockDualSense()
            s = k.KalibrierSitzung(lambda: k.finde_geraete(w), lambda g, p: m, ordner=o, steam_fn=lambda: False,
                                   warte_fn=lambda t: None)
            r = s.vorbereiten()
            self.assertFalse(r["ok"])
            self.assertEqual(m.verlauf, [])

    def test_bluetooth_und_steam(self):
        with tempfile.TemporaryDirectory() as o:
            m = k.MockDualSense(bus=5)
            s = k.KalibrierSitzung(m.geraete, lambda g, p: m, ordner=o, steam_fn=lambda: False, warte_fn=lambda t: None)
            self.assertFalse(s.vorbereiten()["ok"])
            m2 = k.MockDualSense()
            s2 = k.KalibrierSitzung(m2.geraete, lambda g, p: m2, ordner=o, steam_fn=lambda: True, warte_fn=lambda t: None)
            self.assertFalse(s2.vorbereiten()["ok"])
            self.assertEqual(m2.verlauf, [])


R_BEFEHLE = ("mitte_start", "mitte_probe", "mitte_ende", "umfang_start", "umfang_ende", "finetune_schreiben",
             "nv_sperren", "nv_entsperren")


class T04Ablauf(Basis):
    def test_gluecklicher_ablauf(self):
        s = self.bis_bewertet()
        self.assertEqual(s.zustand, k.BEWERTET)
        r = s.dauerhaft_speichern(k.BESTAETIGUNGSTEXT)
        self.assertTrue(r["ok"], r)
        v = self.mock.verlauf
        self.assertEqual(v.count("nv_entsperren"), 1)
        i = v.index("nv_entsperren")
        self.assertEqual(v[i + 1], "nv_sperren")
        self.assertEqual(self.mock.flash_werte, self.mock.ram_werte)
        self.assertNotEqual(self.mock.flash_werte, k.MockDualSense.START_WERTE)
        r_folge = [x for x in v if x.startswith(("mitte_", "umfang_"))]
        self.assertEqual(r_folge, ["mitte_start"] + ["mitte_probe"] * 4 + ["mitte_ende", "umfang_start", "umfang_ende"])
        self.mock.simuliere_neustart()
        r = s.nachpruefen()
        self.assertTrue(r["ok"] and r["bestaetigt"], r)
        anlaesse = {x["anlass"] for x in k.liste_sicherungen(self.mock.mac, self.ordner)}
        self.assertEqual(anlaesse, {"vor-kalibrierung", "nach-probelauf", "nach-speichern"})

    def test_nachpruefen_neue_sitzung(self):
        s = self.bis_bewertet()
        s.dauerhaft_speichern(k.BESTAETIGUNGSTEXT)
        self.mock.simuliere_neustart()
        s2 = k.KalibrierSitzung(self.mock.geraete, lambda g, p: k.erzeuge_transport(g, p, mock=self.mock),
                                ordner=self.ordner, steam_fn=lambda: False, warte_fn=lambda t: None)
        self.assertTrue(s2.nachpruefen()["bestaetigt"])

    def test_nachpruefen_abweichung(self):
        s = self.bis_bewertet()
        s.dauerhaft_speichern(k.BESTAETIGUNGSTEXT)
        self.mock.flash_werte = list(k.MockDualSense.START_WERTE)
        self.mock.simuliere_neustart()
        r = s.nachpruefen()
        self.assertFalse(r["ok"])
        self.assertFalse(r["bestaetigt"])


class T05SicherungVorRam(Basis):
    def test_sicherung_existiert(self):
        pruefungen = []

        def hook(name):
            if name == "mitte_start":
                dateien = [f for f in os.listdir(self.ordner) if f.endswith("_vor-kalibrierung.json")]
                self.assertEqual(len(dateien), 1)
                d = k.lese_sicherung(os.path.join(self.ordner, dateien[0]))
                self.assertEqual(len(d["finetune"]), 12)
                pruefungen.append(True)
        s = self.neu(vor_befehl=hook)
        self.assertTrue(s.vorbereiten()["ok"])
        self.assertTrue(s.mitte_start()["ok"])
        self.assertEqual(pruefungen, [True])


class T06Fehler(Basis):
    def test_fehler_in_jedem_r_schritt(self):
        for schritt in ("mitte_start", "mitte_probe", "mitte_ende", "umfang_start", "umfang_ende"):
            for modus in ("code", "oserror"):
                with self.subTest(schritt=schritt, modus=modus):
                    s = self.neu(fehler_bei={schritt: modus})
                    self.assertTrue(s.vorbereiten()["ok"])
                    aufrufe = [s.mitte_start] + [s.mitte_probe] * 4 + [s.mitte_ende, s.umfang_start, s.umfang_ende]
                    fehler = None
                    for f in aufrufe:
                        r = f()
                        if not r["ok"]:
                            fehler = r
                            break
                    self.assertIsNotNone(fehler)
                    self.assertEqual(s.zustand, k.LEER)
                    self.assertEqual(self.mock.ram_werte, k.MockDualSense.START_WERTE)
                    self.assertEqual(self.mock.flash_werte, k.MockDualSense.START_WERTE)
                    self.assertNotIn("nv_entsperren", self.mock.verlauf)


class T07Nv(Basis):
    def test_entsperrt(self):
        s = self.neu(nv_start="entsperrt")
        r = s.vorbereiten()
        self.assertTrue(r["ok"], r)
        self.assertIn("nv_sperren", self.mock.verlauf)
        self.assertTrue(self.mock.nv_gesperrt)

    def test_sperren_schlaegt_fehl(self):
        s = self.neu(nv_start="entsperrt", fehler_bei={"nv_sperren": "code"})
        self.assertFalse(s.vorbereiten()["ok"])
        self.assertFalse(any(x.startswith(("mitte_", "umfang_", "finetune_schreiben")) for x in self.mock.verlauf))

    def test_neustart(self):
        s = self.neu(nv_start="neustart")
        self.assertFalse(s.vorbereiten()["ok"])
        self.assertFalse(any(x.startswith(("mitte_", "umfang_", "nv_sperren")) for x in self.mock.verlauf))


class T08Ablehnung(Basis):
    def test_klon_edge_bus(self):
        for args in ({"klon": True}, {"edge": True}, {"bus": 5}):
            with self.subTest(args=args):
                s = self.neu(**args)
                self.assertFalse(s.vorbereiten()["ok"])
                self.assertFalse(any(x.startswith(("mitte_", "umfang_", "finetune_schreiben", "nv_")) for x in self.mock.verlauf))
                self.assertEqual(s.zustand, k.LEER)


class T09Identitaet(Basis):
    def test_mac_wechsel_vor_speichern(self):
        s = self.bis_bewertet()
        self.mock.mac_wechsel_nach = len(self.mock.verlauf)
        r = s.dauerhaft_speichern(k.BESTAETIGUNGSTEXT)
        self.assertFalse(r["ok"])
        self.assertNotIn("nv_entsperren", self.mock.verlauf)
        self.assertEqual(self.mock.flash_werte, k.MockDualSense.START_WERTE)


class T10Bestaetigung(Basis):
    def test_falsche_bestaetigung(self):
        s = self.bis_bewertet()
        for b in (None, "", "dauerhaft speichern", "JA"):
            self.assertFalse(s.dauerhaft_speichern(b)["ok"])
        self.assertNotIn("nv_entsperren", self.mock.verlauf)
        self.assertEqual(s.zustand, k.BEWERTET)

    def test_ohne_nachher_messung(self):
        s = self.bis_probelauf()
        self.assertFalse(s.dauerhaft_speichern(k.BESTAETIGUNGSTEXT)["ok"])
        self.assertNotIn("nv_entsperren", self.mock.verlauf)

    def test_nicht_bestanden(self):
        s = self.bis_probelauf()
        r = s.messung("nachher", k.erzeuge_testmessung(0.1, 1.0))
        self.assertTrue(r["ok"])
        self.assertFalse(r["bestanden"])
        self.assertFalse(s.dauerhaft_speichern(k.BESTAETIGUNGSTEXT)["ok"])
        self.assertNotIn("nv_entsperren", self.mock.verlauf)


class T11Automat(Basis):
    def test_ueberspringen(self):
        s = self.neu()
        self.assertFalse(s.mitte_start()["ok"])  # noch nicht vorbereitet
        self.assertTrue(s.vorbereiten()["ok"])
        n = len(self.mock.verlauf)
        for f in (s.umfang_start, s.umfang_ende, s.mitte_probe, s.mitte_ende, s.verwerfen):
            self.assertFalse(f()["ok"])
        self.assertFalse(s.dauerhaft_speichern(k.BESTAETIGUNGSTEXT)["ok"])
        self.assertEqual(len(self.mock.verlauf), n)
        self.assertTrue(s.mitte_start()["ok"])
        s.mitte_probe(), s.mitte_probe()
        n = len(self.mock.verlauf)
        self.assertFalse(s.mitte_ende()["ok"])
        self.assertEqual(len(self.mock.verlauf), n)
        self.assertEqual(s.zustand, k.MITTE)

    def test_fuenfte_probe(self):
        s = self.neu()
        s.vorbereiten(), s.mitte_start()
        for _ in range(4):
            s.mitte_probe()
        self.assertFalse(s.mitte_probe()["ok"])


class T12Whitelist(unittest.TestCase):
    def test_verboten(self):
        p = k.DualSenseProtokoll._pruefe_erlaubt
        for rid, d in ((0x80, bytes([1, 1])), (0xA0, bytes([1, 2, 3])), (0xF0, bytes([1])),
                       (0x82, bytes([9, 9, 9])), (0x80, bytes([12, 1]) + bytes(23)),
                       (0x80, bytes([12, 1]) + bytes(25)), (0x80, bytes([3, 2, 101, 50, 64, 13]))):
            with self.subTest(rid=rid, daten=d.hex()):
                with self.assertRaises(k.VerbotenerBefehl):
                    p(rid, d)

    def test_erlaubt(self):
        p = k.DualSenseProtokoll._pruefe_erlaubt
        p(0x80, bytes([12, 1]) + bytes(24))
        p(0x82, bytes([1, 1, 1]))

    def test_transport_wird_nie_mit_verbotenem_befehl_gerufen(self):
        m = k.MockDualSense()
        proto = k.DualSenseProtokoll(m, lambda t: None)
        with self.assertRaises(k.VerbotenerBefehl):
            proto._sende(0x80, bytes([1, 1]))
        self.assertEqual(m.verlauf, [])


class T13Plausibilitaet(unittest.TestCase):
    def test_gute_messung(self):
        v = k.bewerte_messung(k.erzeuge_testmessung(0.07, 0.92))
        n = k.bewerte_messung(k.erzeuge_testmessung(0.01, 1.0))
        ft = k.pruefe_finetune([2050] * 6 + [2060] * 6, [2000] * 12)
        self.assertTrue(ft["ok"])
        ok, gr = k.bewerte_gesamt(n, v, ft)
        self.assertTrue(ok, gr)

    def test_versatz_zu_gross(self):
        n = k.bewerte_messung(k.erzeuge_testmessung(0.1, 1.0))
        v = k.bewerte_messung(k.erzeuge_testmessung(0.12, 0.92))
        ok, _ = k.bewerte_gesamt(n, v, {"ok": True, "gruende": []})
        self.assertFalse(ok)

    def test_fehlender_sektor(self):
        m = k.erzeuge_testmessung(0.01, 1.0)
        m["umfang"]["l"][5] = 0.2
        b = k.bewerte_messung(m)
        self.assertFalse(b["l"]["umfang"]["vollstaendig"])
        self.assertTrue(any("nicht vollständig" in h for h in b["hinweise"]))
        ok, _ = k.bewerte_gesamt(b, k.bewerte_messung(k.erzeuge_testmessung(0.07, 0.92)), {"ok": True, "gruende": []})
        self.assertFalse(ok)

    def test_schlechter_als_vorher(self):
        v = k.bewerte_messung(k.erzeuge_testmessung(0.02, 1.0))
        n = k.bewerte_messung(k.erzeuge_testmessung(0.035, 1.0))
        ok, gr = k.bewerte_gesamt(n, v, {"ok": True, "gruende": []})
        self.assertFalse(ok)
        self.assertTrue(any("schlechter" in g for g in gr))

    def test_finetune(self):
        alt = [2000] * 12
        self.assertFalse(k.pruefe_finetune([2000] * 12, alt)["ok"])
        neu = list(range(2000, 2012))
        self.assertTrue(k.pruefe_finetune(neu, alt)["ok"])
        self.assertFalse(k.pruefe_finetune([0] + neu[1:], alt)["ok"])
        self.assertFalse(k.pruefe_finetune(neu[:-1] + [65535], alt)["ok"])
        n60 = list(neu)
        n60[3] = 3200
        self.assertFalse(k.pruefe_finetune(n60, alt)["ok"])
        n25 = list(neu)
        n25[3] = 2500
        r = k.pruefe_finetune(n25, alt)
        self.assertTrue(r["ok"] and r["warnung"])
        self.assertFalse(k.pruefe_finetune(neu[:-1], alt)["ok"])


class T14Sicherungen(Basis):
    def daten(self, mac="aa:bb:cc:dd:ee:01", ft=None):
        return {"mac": mac, "seriennummer": None, "finetune": ft or list(range(2000, 2012))}

    def test_schema_rechte_atomar(self):
        pfad = k.schreibe_sicherung(self.daten(), "vor-kalibrierung", self.ordner)
        self.assertRegex(os.path.basename(pfad), r"^dualsense_aabbccddee01_\d{8}-\d{6}_vor-kalibrierung\.json$")
        if os.name == "posix":  # Windows kennt keine Unix-Rechte
            self.assertEqual(stat.S_IMODE(os.stat(pfad).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(self.ordner).st_mode), 0o700)
        self.assertFalse([f for f in os.listdir(self.ordner) if f.startswith(".tmp")])

    def test_liste_filter(self):
        k.schreibe_sicherung(self.daten(), "vor-kalibrierung", self.ordner)
        k.schreibe_sicherung(self.daten(mac="11:22:33:44:55:66"), "vor-kalibrierung", self.ordner)
        schreibe(os.path.join(self.ordner, "dualsense_kaputt.json"), "{nicht json")
        schreibe(os.path.join(self.ordner, "dualsense_fremd.json"), json.dumps({"format": 7}))
        liste = k.liste_sicherungen("AA:BB:CC:DD:EE:01", self.ordner)
        self.assertEqual(len(liste), 1)

    def test_restore_ablehnungen(self):
        s = self.neu()
        self.assertTrue(s.vorbereiten()["ok"])
        fremd = k.schreibe_sicherung({"mac": "11:22:33:44:55:66", "seriennummer": None, "finetune": [2000] * 11 + [2001]},
                                     "vor-kalibrierung", self.ordner)
        r = s.wiederherstellen_probe(os.path.basename(fremd))
        self.assertFalse(r["ok"])
        for name in ("../x.json", "/etc/passwd", "a/b.json"):
            self.assertFalse(s.wiederherstellen_probe(name)["ok"])
        nach = k.schreibe_sicherung({"mac": self.mock.mac, "seriennummer": None, "finetune": [2000] * 11 + [2001]},
                                    "nach-speichern", self.ordner)
        self.assertFalse(s.wiederherstellen_probe(os.path.basename(nach))["ok"])
        self.assertNotIn("finetune_schreiben", self.mock.verlauf)
        self.assertEqual(s.zustand, k.BEREIT)


class T15Wiederherstellung(Basis):
    def _sicherung(self):
        s = self.neu()
        self.assertTrue(s.vorbereiten()["ok"])
        return s, os.path.basename(s.sicherung_pfad)

    def test_probe_verwerfen(self):
        s = self.neu()
        s.vorbereiten()
        alt_datei = os.path.basename(s.sicherung_pfad)
        s.messung("vorher", k.erzeuge_testmessung(0.07, 0.92))
        # Controller wurde inzwischen kalibriert und gespeichert (andere Sitzung)
        self.mock.flash_werte = [2100] * 6 + [2110] * 6
        self.mock.ram_werte = list(self.mock.flash_werte)
        s.abbrechen()
        s2 = self.neu_mit_gleichem_mock()
        s2.vorbereiten()
        zustand_davor = list(self.mock.ram_werte)
        r = s2.wiederherstellen_probe(alt_datei)
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.mock.ram_werte, k.MockDualSense.START_WERTE)
        self.assertEqual(s2.zustand, k.PROBELAUF_WIEDERHERSTELLUNG)
        self.assertTrue(s2.verwerfen()["ok"])
        self.assertEqual(self.mock.ram_werte, zustand_davor)
        self.assertEqual(s2.zustand, k.BEREIT)

    def neu_mit_gleichem_mock(self):
        self.sitzung = k.KalibrierSitzung(self.mock.geraete, lambda g, p: k.erzeuge_transport(g, p, mock=self.mock),
                                          ordner=self.ordner, steam_fn=lambda: False, warte_fn=lambda t: None)
        return self.sitzung

    def test_speichern_nach_wiederherstellung(self):
        s = self.neu()
        s.vorbereiten()
        alt_datei = os.path.basename(s.sicherung_pfad)
        s.abbrechen()
        # Controller trägt jetzt andere Werte (leicht abweichend)
        neu = [2100] * 6 + [2110] * 6
        self.mock.flash_werte = list(neu)
        self.mock.ram_werte = list(neu)
        s = self.neu_mit_gleichem_mock()
        s.vorbereiten()
        s.messung("vorher", k.erzeuge_testmessung(0.07, 0.92))
        self.assertTrue(s.wiederherstellen_probe(alt_datei)["ok"])
        r = s.messung("nachher", k.erzeuge_testmessung(0.01, 1.0))
        self.assertTrue(r["bestanden"], r)
        self.assertTrue(s.dauerhaft_speichern(k.BESTAETIGUNGSTEXT)["ok"])
        self.assertEqual(self.mock.flash_werte, k.MockDualSense.START_WERTE)
        self.assertTrue(any(x["anlass"] == "vor-wiederherstellung" for x in k.liste_sicherungen(self.mock.mac, self.ordner)))


class T16Abbruch(Basis):
    def test_abbrechen_in_umfang(self):
        s = self.neu()
        s.vorbereiten()
        s.mitte_start()
        for _ in range(4):
            s.mitte_probe()
        s.mitte_ende()
        s.umfang_start()
        self.assertNotEqual(self.mock.ram_werte, k.MockDualSense.START_WERTE)
        r = s.abbrechen()
        self.assertTrue(r["ok"])
        self.assertEqual(self.mock.ram_werte, k.MockDualSense.START_WERTE)
        self.assertEqual(s.zustand, k.LEER)

    def test_zeitlimit(self):
        uhr = [1000.0]
        m = k.MockDualSense()
        s = k.KalibrierSitzung(m.geraete, lambda g, p: k.erzeuge_transport(g, p, mock=m), ordner=self.ordner,
                               zeit_fn=lambda: uhr[0], steam_fn=lambda: False, warte_fn=lambda t: None)
        s.vorbereiten()
        s.mitte_start()
        self.assertIsNone(s.pruefe_zeitlimit())
        uhr[0] += 601
        r = s.pruefe_zeitlimit()
        self.assertIsNotNone(r)
        self.assertEqual(m.ram_werte, k.MockDualSense.START_WERTE)
        self.assertEqual(s.zustand, k.LEER)

    def test_umfang_zeitlimit(self):
        uhr = [0.0]
        m = k.MockDualSense()
        s = k.KalibrierSitzung(m.geraete, lambda g, p: k.erzeuge_transport(g, p, mock=m), ordner=self.ordner,
                               zeit_fn=lambda: uhr[0], steam_fn=lambda: False, warte_fn=lambda t: None)
        s.vorbereiten(), s.mitte_start()
        for _ in range(4):
            s.mitte_probe()
        s.mitte_ende(), s.umfang_start()
        uhr[0] += 301
        self.assertIsNotNone(s.pruefe_zeitlimit())
        self.assertEqual(s.zustand, k.LEER)


@unittest.skipIf(k.fcntl is None, "hidraw/ioctl gibt es nur unter Linux (Windows: test_windows.py)")
class T17HidrawTransport(unittest.TestCase):
    """Transport nur mit gemocktem os.open / fcntl.ioctl - es wird nie ein echtes Gerät geöffnet."""

    def setUp(self):
        k.setze_mock_modus(False)
        self.addCleanup(k.setze_mock_modus, True)

    def test_sende_hole(self):
        gesendet = []

        def fake_ioctl(fd, nr, arg, mutieren=False):
            if nr == k.HIDIOCSFEATURE(10):
                gesendet.append(bytes(arg))
                return len(arg)
            if nr == k.HIDIOCGFEATURE(10):
                arg[1] = 0x77
                return 10
            raise AssertionError(hex(nr))
        with mock.patch("os.open", return_value=99) as op, mock.patch("os.close"), \
                mock.patch("fcntl.ioctl", side_effect=fake_ioctl):
            t = k.HidrawTransport("/dev/hidraw9", {0x80: 9})
            op.assert_called_once()
            t.sende(0x80, bytes([3, 3]))
            self.assertEqual(gesendet, [bytes([0x80, 3, 3]) + bytes(7)])
            antwort = t.hole(0x80)
            self.assertEqual(antwort[0], 0x80)
            self.assertEqual(antwort[1], 0x77)
            self.assertEqual(len(antwort), 10)
            with self.assertRaises(k.ProtokollFehler):
                t.sende(0x55, b"")
            with self.assertRaises(k.ProtokollFehler):
                t.sende(0x80, bytes(10))
            t.schliessen()

    def test_fehlerweitergabe_und_pfad(self):
        with mock.patch("os.open", return_value=5), mock.patch("os.close"), \
                mock.patch("fcntl.ioctl", side_effect=OSError(5, "x")):
            t = k.HidrawTransport("/dev/hidraw9", {0x80: 9})
            with self.assertRaises(OSError):
                t.sende(0x80, b"\x03")
            with self.assertRaises(OSError):
                t.hole(0x80)
        with self.assertRaises(k.KalibFehler):
            k.HidrawTransport("/etc/passwd", {})

    def test_mock_modus_sperrt(self):
        k.setze_mock_modus(True)
        with self.assertRaises(AssertionError):
            k.HidrawTransport("/dev/hidraw9", {0x80: 9})

    def test_info(self):
        import struct

        def fake_ioctl(fd, nr, arg, mutieren=False):
            arg[:] = struct.pack("<Ihh", 3, 0x054C, 0x0CE6)
            return 0
        with mock.patch("os.open", return_value=5), mock.patch("fcntl.ioctl", side_effect=fake_ioctl):
            t = k.HidrawTransport("/dev/hidraw9", {0x80: 9})
            self.assertEqual(t.info(), (3, 0x054C, 0x0CE6))


class T18Schutz(unittest.TestCase):
    def test_hidraw_open_blockiert(self):
        with self.assertRaises(AssertionError):
            os.open("/dev/hidraw0", os.O_RDONLY)


if __name__ == "__main__":
    unittest.main()
