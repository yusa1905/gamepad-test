"""Tests für akku.py mit Fake-sysfs (ohne Hardware, ohne Qt)."""
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import akku  # noqa: E402


def schreibe(pfad, inhalt):
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    with open(pfad, "w") as f:
        f.write(inhalt)


class FakeSysfs:
    def __init__(self, wurzel):
        self.wurzel = wurzel
        self.ps = os.path.join(wurzel, "class", "power_supply")
        os.makedirs(self.ps)

    def akku(self, name, hid, dateien, inputs=None):
        """hid z.B. '0005:054C:0CE6.0001' oder None; inputs: {ordner: (name, uniq, [js])}"""
        basis = os.path.join(self.wurzel, "devices", "pci", name + "-dev")
        if hid:
            basis = os.path.join(basis, hid)
        ps = os.path.join(basis, "power_supply", name)
        for k, v in dateien.items():
            schreibe(os.path.join(ps, k), v)
        if hid and inputs:
            for ordner, (n, u, js) in inputs.items():
                schreibe(os.path.join(basis, "input", ordner, "name"), n)
                schreibe(os.path.join(basis, "input", ordner, "uniq"), u)
                for j in js:
                    os.makedirs(os.path.join(basis, "input", ordner, "js%d" % j))
        os.symlink(ps, os.path.join(self.ps, name))


def _symlinks_moeglich():
    """Windows erlaubt Symlinks nur mit Entwicklermodus/Adminrechten."""
    with tempfile.TemporaryDirectory() as t:
        try:
            os.symlink(t, os.path.join(t, "x"))
            return True
        except (OSError, NotImplementedError):
            return False


@unittest.skipUnless(_symlinks_moeglich(), "sysfs-Nachbau braucht Symlinks (nur Linux-Pfad)")
class TestSysfs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fs = FakeSysfs(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_dualsense_bluetooth(self):
        self.fs.akku("ps-controller-battery-aa:bb:cc:dd:ee:ff", "0005:054C:0CE6.0001",
                     {"type": "Battery", "scope": "Device", "capacity": "80", "status": "Discharging"},
                     {"input5": ("Sony Interactive Entertainment DualSense Wireless Controller", "aa:bb:cc:dd:ee:ff", [2]),
                      "input6": ("Sony Interactive Entertainment DualSense Wireless Controller Motion Sensors", "", [])})
        r = akku.lese_akkus(self.fs.ps, mit_upower=False)
        self.assertEqual(len(r), 1)
        a = r[0]
        self.assertEqual(a["prozent"], 80)
        self.assertEqual((a["vid"], a["pid"], a["bus"]), ("054c", "0ce6", "bluetooth"))
        self.assertEqual(a["mac"], "aa:bb:cc:dd:ee:ff")
        self.assertEqual(a["js"], [2])
        self.assertEqual(a["name"], "Sony Interactive Entertainment DualSense Wireless Controller")
        self.assertFalse(a["geschaetzt"])

    def test_nur_capacity_level(self):
        self.fs.akku("nintendo-pad", "0003:057E:2009.0002",
                     {"type": "Battery", "scope": "Device", "capacity_level": "High", "status": "Discharging"},
                     {"input1": ("Nintendo Switch Pro Controller", "", [0])})
        r = akku.lese_akkus(self.fs.ps, mit_upower=False)
        self.assertEqual(r[0]["prozent"], 80)
        self.assertTrue(r[0]["geschaetzt"])
        self.assertEqual(r[0]["bus"], "usb")

    def test_laptop_akku_ignoriert(self):
        self.fs.akku("BAT0", None, {"type": "Battery", "scope": "System", "capacity": "50", "status": "Full"})
        self.assertEqual(akku.lese_akkus(self.fs.ps, mit_upower=False), [])

    def test_maus_ignoriert(self):
        self.fs.akku("hidpp_battery_0", "0003:046D:C52B.0003",
                     {"type": "Battery", "scope": "Device", "capacity": "60", "status": "Discharging"},
                     {"input2": ("Logitech Maus", "", [])})
        self.assertEqual(akku.lese_akkus(self.fs.ps, mit_upower=False), [])

    def test_ohne_hid_ordner(self):
        self.fs.akku("gip0.0", None, {"type": "Battery", "scope": "Device", "capacity": "40", "status": "Discharging"})
        r = akku.lese_akkus(self.fs.ps, mit_upower=False)
        self.assertEqual(len(r), 1)
        self.assertIsNone(r[0]["vid"])
        self.assertEqual(r[0]["prozent"], 40)

    def test_kaputter_eintrag(self):
        self.fs.akku("xpadneo-kaputt", None, {"type": "Battery"})
        os.symlink("/nicht/vorhanden", os.path.join(self.fs.ps, "toter-link"))
        r = akku.lese_akkus(self.fs.ps, mit_upower=False)
        self.assertEqual(len(r), 1)
        self.assertIsNone(r[0]["prozent"])
        self.assertEqual(r[0]["status"], "Unknown")

    def test_wurzel_fehlt(self):
        self.assertEqual(akku.lese_akkus("/nicht/da", mit_upower=False), [])


UPOWER = """Device: /org/freedesktop/UPower/devices/gaming_input_ps_controller_battery_aa_bb_cc_dd_ee_ff
  native-path:          ps-controller-battery-aa:bb:cc:dd:ee:ff
  model:                DualSense
  serial:               aa:bb:cc:dd:ee:ff
  percentage:          80%
  state:               discharging
  icon-name:           'battery-good-symbolic'
  gaming-input

Device: /org/freedesktop/UPower/devices/battery_bluez
  native-path:          /org/bluez/hci0/dev_11_22_33_44_55_66
  model:                8BitDo Pro 2
  serial:               11:22:33:44:55:66
  percentage:          55%
  state:               charging

Device: /org/freedesktop/UPower/devices/battery_BAT0
  native-path:          BAT0
  percentage:          90%
"""


class TestUpower(unittest.TestCase):
    def test_duplikat_und_bluez(self):
        sysfs = [{"schluessel": "ps-controller-battery-aa:bb:cc:dd:ee:ff", "mac": "aa:bb:cc:dd:ee:ff"}]
        with mock.patch("akku.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=UPOWER)):
            r = akku.lese_upower(sysfs)
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["name"], "8BitDo Pro 2")
        self.assertEqual(r[0]["prozent"], 55)
        self.assertEqual(r[0]["status"], "Charging")
        self.assertEqual(r[0]["bus"], "bluetooth")
        self.assertEqual(r[0]["quelle"], "upower")

    def test_upower_fehlt(self):
        with mock.patch("akku.subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual(akku.lese_upower([]), [])


class TestMock(unittest.TestCase):
    def test_mock(self):
        for t in (0, 10, 150, 1000):
            r = akku.mock_akkus(t)
            self.assertEqual(len(r), 2)
            for a in r:
                self.assertTrue(0 <= a["prozent"] <= 100)
                self.assertEqual(a["quelle"], "mock")


if __name__ == "__main__":
    unittest.main()
