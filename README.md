# Gamepad-Test

Matrix-Gamepad-Tester für Linux mit Akku-Anzeige und DualSense-Stick-Kalibrierung. Ein Programmfenster (Python, PySide6 + QtWebEngine) zum Testen von Controllern: Tasten, Sticks, Trigger, Vibration und Akkustand, im grünen Matrix-Stil.

> **Vom Autor mit einem PlayStation-5-Controller (DualSense) getestet – funktioniert super.**
>
> Ehrlich gesagt: Alles andere (PS4, Xbox, 8BitDo, Manba, Akku-Anzeige anderer Controller, Kalibrierung anderer Modelle) wurde **nicht** am echten Gerät getestet, sondern nur mit Testwerten und Mock-Modi geprüft.

## Screenshots

Alle Bilder zeigen den Demo- bzw. Testmodus mit Dummy-Daten (kein echter Controller).

| | |
|---|---|
| ![Start-Overlay](docs/screenshots/start-overlay.png) | ![PS5-Profil im Demo-Modus](docs/screenshots/hauptansicht-ps5.png) |
| Start-Overlay mit Profil-Auswahl | Hauptansicht, Profil PS5 (Demo) |
| ![Xbox-Profil im Demo-Modus](docs/screenshots/hauptansicht-xbox.png) | ![Akku-Anzeige](docs/screenshots/akku-anzeige.png) |
| Hauptansicht, Profil Xbox Series (Demo) | Akku-Anzeige (`--akku-mock`) |

Kalibrier-Assistent im Testmodus (`--kalib-mock`):

| | |
|---|---|
| ![Prüfen](docs/screenshots/kalibrierung-1-pruefen.png) | ![Mitte messen](docs/screenshots/kalibrierung-2-mitte-messen.png) |
| ![Rand messen](docs/screenshots/kalibrierung-3-rand-messen.png) | ![Mitte kalibrieren](docs/screenshots/kalibrierung-4-mitte-kalibrieren.png) |

## Funktionen

- **7 Controller-Profile:** PS4 (DualShock 4), PS5 (DualSense), Xbox Series X/S, Xbox 360, Manba One, 8BitDo, Generisch
- Automatische Erkennung des Controllers (oder Profil manuell wählen)
- Live-Diagramm des Controllers mit allen Tasten
- Sticks, Trigger, Drift-Anzeige und Deadzone
- Roh-Matrix aller Buttons und Achsen
- Input-Log und Telemetrie (id, Mapping, Eingabe-Updates pro Sekunde, FPS ...)
- Vibrationstest
- Demo-Modus ohne Controller
- Matrix-Regen (abschaltbar)
- **Akku in Prozent** über sysfs/upower, mit controllerspezifischen Grenzen
  - PS4/PS5: per USB und Bluetooth
  - Xbox: nur mit Zusatztreiber xpadneo (Bluetooth) oder xone (Funk-Stick), per USB meist kein Wert
  - 8BitDo/Manba: je nach Modus, im Switch-Modus nur grobe Stufen (mit "~")
  - Zwei gleiche Controller: Zuordnung nur geschätzt (mit "*")
- **Stick-Kalibrierung, dauerhaft im Controller** – nur **DualSense per USB**, mit Sicherung, Wiederherstellung und Probelauf (siehe unten)

## Installation und Start

Voraussetzungen: Linux, Python 3 und PySide6 mit WebEngine (Fedora/Nobara: Paket `python3-pyside6`; sonst z. B. `pip install PySide6`).

```bash
git clone https://github.com/d6njel/gamepad-test.git
cd gamepad-test
./installieren.sh      # ohne Administratorrechte: Starter, Icon, Menüeintrag
```

Danach "Gamepad-Test" im Startmenü suchen. Ohne Installation direkt starten:

```bash
python3 gamepadtest.py
```

Entfernen: `./deinstallieren.sh`. Beim ersten Mal eine Taste am Controller drücken, sonst zeigt der Browser-Unterbau nichts an. Das Fenster muss im Vordergrund sein, sonst gibt es keine Controllerdaten.

Tastenkürzel: F11 Vollbild · Strg+R / F5 neu laden · Strg+Q beenden · Strg+Plus/Minus/0 Zoom

### Optionen

| Option | Wirkung |
|---|---|
| `--akku-mock` | Simulierte Akkus (ohne echten Controller) |
| `--kalib-mock` | Kalibrier-Assistent im Testmodus, kein Zugriff auf echte Geräte |
| `--software` | Software-Rendering (hilft bei schwarzem Fenster) |
| `--debug` | Debug-Ausgaben und Remote-Debugging-Port 9222 |

Der installierte Starter hat im Rechtsklick-Menü Einträge für Akku- und Kalibrier-Testmodus. Akku-Diagnose im Terminal: `python3 akku.py` (Testwerte: `--mock`).

## Stick-Kalibrierung (nur DualSense, per USB)

Der Knopf "Sticks kalibrieren" stellt Mitte und Rand der Sticks im Controller selbst neu ein.

> **Warnung:** Das Verfahren ist **inoffiziell** (nicht von Sony dokumentiert) und geschieht **auf eigene Gefahr**. Sehr selten kann ein Controller dabei Schaden nehmen. Vor dem Schreiben wird eine Sicherung der alten Werte angelegt.

- Nur original DualSense per **USB-Kabel**; Bluetooth wird abgelehnt. Steam vorher schließen, Controller auf den Tisch legen, Kabel nicht abziehen.
- Zuerst ein **Probelauf**: Die neuen Werte gelten nur vorübergehend (bis zum Ausschalten), Vorher/Nachher wird angezeigt.
- Erst nach ausdrücklicher Bestätigung ("Dauerhaft speichern") wird in den Controller geschrieben.
- Sicherungen und Protokolle liegen in `~/.local/share/gamepadtest/kalibrier-backup/`; über "Sicherungen / Wiederherstellen" lässt sich ein alter Stand zurückspielen.
- Notfall: Controller ausschalten (PS-Taste 10 Sekunden halten) und wieder einschalten, das verwirft jeden Probelauf.
- Nicht möglich: Xbox, 8BitDo, Manba, PS4, DualSense Edge.
- Die Kalibrierung behebt Versatz, aber keinen mechanischen Verschleiß.
- Nur Anzeige auf der Kommandozeile: `python3 kalibrierung.py --liste`

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Die Tests laufen mit Fake-Dateisystemen und greifen nicht auf echte Geräte (`/dev/hidraw*`) zu.

## Projektstruktur

```
gamepadtest.py        Programmfenster (PySide6 + QtWebEngine), Brücke zu Akku/Kalibrierung
index.html            Oberfläche (HTML/CSS/JS in einer Datei, Gamepad-API)
akku.py               Akkustand über sysfs/upower
kalibrierung.py       DualSense-Stick-Kalibrierung (HID) inkl. Sicherung/Wiederherstellung
installieren.sh       Installation ohne Administratorrechte
deinstallieren.sh     Entfernen
gamepadtest.desktop   Starter-Vorlage
tests/                unittest-Tests
docs/screenshots/     Bilder für diese README
docs/planung/         Planungsdokumente der Entwicklung
```

## Grenzen

- Außer dem DualSense sind Controller, Akku-Anzeige und Kalibrierung nicht am echten Gerät getestet.
- Steam kann Controller als virtuelles Pad ausgeben; dann ist die Akku-Zuordnung ungenau oder fehlt, das Profil sollte manuell gewählt werden.
- Controllerdaten gibt es nur, solange das Fenster im Vordergrund ist.
- Kalibrierung nur für DualSense per USB.

## Lizenz

Noch keine Lizenz festgelegt.
