# PLAN v2 – GamepadTest als Desktop-Programm + Akku-Anzeige

Stand: 2026-12-01 · Autor: Advisor (Opus) · Umsetzung: Worker (Sonnet)
Vorgänger-Plan (reine Web-App): `PLAN_v1_web.md` (bleibt gültig für alles, was hier nicht geändert wird).

Ziel:
1. GamepadTest wird ein **eigenes Programm** (eigenes Fenster, eigenes Icon, Starter im Anwendungsmenü und auf `~/Schreibtisch`), kein Browser-Tab mehr.
2. **Akkustand in %** (mit Balken, Ladestatus, Fallback „Kabel / nicht verfügbar“) für den gewählten Controller.
3. `index.html` bleibt die **einzige UI** und funktioniert weiterhin auch im normalen Browser (dort nur ohne Akku).

Alle UI-Texte und Kommentare auf **Deutsch**. Nichts mit `sudo`, nichts installieren (alles Nötige ist schon da, siehe 1).

---

## 1. Ergebnis der Umgebungsanalyse (real geprüft)

| Prüfung | Ergebnis |
|---|---|
| Python | `/usr/bin/python3` = 3.14.10 |
| PySide6 | 6.11.2 als **Systempaket** (`python3-pyside6`), inkl. `QtWebEngineWidgets`, `QtWebChannel`, `QtDBus` |
| python-evdev | 1.9.3 Systempaket (wird **nicht benötigt**, nur optional) |
| PyQt6 / pygame / Node / Electron / Rust | **nicht vorhanden** → nicht verwenden |
| Eigene Apps des Nutzers | d6Explorer, d6Downloader usw. = Python + Qt (PySide6), Starter in `~/.local/bin/`, `.desktop` in `~/.local/share/applications/`, Kopie auf `~/Schreibtisch` → gleiche Technik nehmen |
| **Gamepad-API in QtWebEngine** | **funktioniert** (Test mit Offscreen-Fenster): `navigator.getGamepads()` vorhanden, `gamepadconnected` feuert, ID `Sony Interactive Entertainment DualSense Wireless Controller (STANDARD GAMEPAD Vendor: 054c Product: 0ce6)`, `mapping:"standard"`, `vibrationActuator` vorhanden. UA = Chrome 140. → **Kein nativer Gamepad-Leser nötig.** |
| Geräterechte | `/dev/input/js*`, `/dev/input/event*` (Controller) und `/dev/hidraw*` haben ACL `user:<benutzer>:rw` (uaccess) → Chromium kann lesen |
| Akku im System | `/sys/class/power_supply/ps-controller-battery-aa:bb:cc:dd:ee:01` mit `capacity=100`, `status=Full`, `scope=Device`, `type=Battery`. `realpath` → `…/usb1/1-2/1-2:1.3/0003:054C:0CE6.000A/power_supply/<name>` → VID/PID aus dem HID-Ordnernamen ablesbar. |
| upower | vorhanden, zeigt denselben Controller als `gaming-input`, `model: … DualSense Wireless Controller`, `serial: aa:bb:…`, `percentage: 100%` |
| Kernel-Treiber geladen | `hid_playstation`, `xpad` |
| Sitzung | Wayland (KDE Plasma), NVIDIA 620.70 (RTX 4070) |
| Bestehender Starter | `~/Schreibtisch/Gamepad-Test.desktop` mit `Exec=xdg-open …/index.html` → wird ersetzt |

**Entscheidung:** **PySide6 + QtWebEngine-Wrapper** (`gamepadtest.py`), lädt die vorhandene `index.html` per `file://`. Gamepad-Eingaben weiter über die Browser-Gamepad-API (funktioniert im Programm). Akku liest Python aus **sysfs** (`/sys/class/power_supply`), ergänzend **upower** (für Bluetooth-Geräte, deren Akku nur über BlueZ kommt). Übergabe an die Seite per **Push**: Python ruft alle 3 s `page.runJavaScript("window.gtAkkuUpdate(<json>)")` auf. Kein QWebChannel nötig (Einweg-Datenfluss, kein Extra-JS-Laden).

Begründung: keine Installation, gleiche Technik wie seine anderen Apps, UI bleibt 1:1 erhalten, Akku-Logik ist pures Python und ohne Qt/Hardware testbar.

---

## 2. Dateistruktur (Ziel)

```
~/GamepadTest/
├── PLAN.md               (dieser Plan)
├── PLAN_v1_web.md        (alter Plan, Sicherung – nicht ändern)
├── index.html            (UI, wird um Akku-Anzeige erweitert)
├── gamepadtest.py        (NEU: Programmfenster, Qt, ~150–200 Zeilen)
├── akku.py               (NEU: Akku lesen, OHNE Qt-Import, ~200 Zeilen)
├── gamepadtest.svg       (NEU: App-Icon, Matrix-grüner Controller)
├── gamepadtest.desktop   (NEU: Vorlage der Starter-Datei)
├── installieren.sh       (NEU: legt Starter/Icon/Menüeintrag an, ohne sudo)
├── tests/
│   ├── test_akku.py      (NEU: unittest mit Fake-sysfs-Baum)
│   └── fake_sysfs/       (wird vom Test zur Laufzeit in tempdir erzeugt, NICHT einchecken)
└── LIESMICH.md           (NEU: kurze Nutzer-Doku auf Deutsch, Laien-tauglich)
```

Installierte Dateien (durch `installieren.sh`):
- `~/.local/bin/gamepadtest` (Shell-Starter, ausführbar)
- `~/.local/share/applications/gamepadtest.desktop`
- `~/.local/share/icons/hicolor/scalable/apps/gamepadtest.svg`
- `~/Schreibtisch/Gamepad-Test.desktop` (alte Datei vorher nach `~/GamepadTest/alt_Gamepad-Test.desktop.bak` sichern)

---

## 3. `akku.py` – Akku lesen (reines Python, keine Qt-Abhängigkeit)

### 3.1 Öffentliche API
```python
def lese_akkus(sysfs_root="/sys/class/power_supply", mit_upower=True) -> list[dict]
def mock_akkus(t: float) -> list[dict]     # für --akku-mock
```
`sysfs_root` als Parameter → Test kann einen Fake-Ordner übergeben.

### 3.2 Datensatz je Akku (JSON-fähig, Schlüssel exakt so)
```python
{
  "schluessel": "ps-controller-battery-aa:bb:cc:dd:ee:01",  # eindeutig
  "quelle": "sysfs" | "upower" | "mock",
  "name": "Sony Interactive Entertainment DualSense Wireless Controller",  # Eingabegeräte-Name, sonst power_supply-Name
  "prozent": 100,            # int 0..100 oder None
  "geschaetzt": False,       # True wenn aus capacity_level abgeleitet
  "status": "Full",          # Rohwert: Charging|Discharging|Full|Not charging|Unknown
  "vid": "054c", "pid": "0ce6",   # klein, 4-stellig, oder None
  "bus": "usb" | "bluetooth" | None,
  "mac": "aa:bb:cc:dd:ee:01",     # aus input/uniq oder Name, sonst None
  "js": [2],                 # Liste js-Nummern (für Reihenfolge bei gleichen Pads)
  "istGamepad": True
}
```

### 3.3 Ablauf sysfs (`lese_sysfs`)
Für jeden Eintrag `E` in `sysfs_root`:
1. `type` lesen; nur `Battery` weiter. `scope` lesen; `System` (Laptop-Akku) **überspringen**. Namen `BAT*`, `AC*`, `ADP*` überspringen.
2. `capacity` (int) lesen; fehlt sie → `capacity_level` mappen: `Critical→5, Low→20, Normal→50, High→80, Full→100, Unknown→None`, dann `geschaetzt=True` (hid-nintendo/8BitDo im Switch-Modus liefert nur Level).
3. `status` lesen (fehlt → `"Unknown"`).
4. `os.path.realpath(E)` → Pfadteile von hinten nach vorn durchsuchen nach Regex `^([0-9A-F]{4}):([0-9A-F]{4}):([0-9A-F]{4})\.[0-9A-F]+$` (HID-Ordner). Treffer → `bus` (`0003`=usb, `0005`=bluetooth, sonst None), `vid`, `pid` (lowercase). Den HID-Ordner merken.
5. Falls HID-Ordner gefunden: `<hid>/input/input*/` durchgehen → `name`, `uniq` lesen; Unterordner `js*` → `js`-Nummern sammeln, `istGamepad=True` wenn mind. ein `js*` existiert. Als `name` den **kürzesten** Input-Namen nehmen (das ist das Haupt-Pad, nicht „… Motion Sensors“/„Touchpad“).
6. Kein HID-Ordner (z.B. `xone`, `xpad`-Wireless): `name` = power_supply-Name, `istGamepad` = Regex `/controller|gamepad|xbox|gip|xpad|8bitdo|nintendo|joy|dualsense|dualshock/i` auf Namen bzw. auf `realpath`.
7. `mac`: `uniq` falls gesetzt, sonst MAC-Regex `([0-9a-f]{2}:){5}[0-9a-f]{2}` im Namen.
8. Alle Dateizugriffe in `try/except OSError` → bei Fehler Feld `None`, nie Absturz.
9. **Nur** Einträge mit `istGamepad=True` zurückgeben (Maus/Tastatur-Akkus wie Logitech/ROCCAT nicht anzeigen).

### 3.4 Ergänzung upower (`lese_upower`)
- `subprocess.run(["upower", "--dump"], capture_output=True, text=True, timeout=3)`; fehlt `upower` oder Fehler → `[]`.
- Ausgabe in Blöcke (Leerzeile) teilen. Nur Blöcke mit Zeile `gaming-input` **oder** `native-path:` beginnend mit `/org/bluez`.
- Felder: `native-path`, `model`, `serial`, `percentage` (`"73%"`→73), `state` (`charging`→`Charging`, `discharging`→`Discharging`, `fully-charged`→`Full`, sonst `Unknown`).
- **Duplikate verwerfen**: wenn `native-path` einem sysfs-Schlüssel entspricht oder `serial` (lowercase) einer sysfs-`mac` entspricht.
- Datensatz: `quelle="upower"`, `vid/pid=None`, `bus="bluetooth"` wenn `/org/bluez`, `name=model`, `istGamepad=True`.

### 3.5 Mock (`mock_akkus(t)`)
Zwei Fake-Akkus, damit Zuordnung + Anzeige testbar ist:
- `054c:0ce6` „DualSense (MOCK)“, `prozent = 100 - int(t/2) % 101` (sinkt), `status="Discharging"`, bus bluetooth.
- `045e:0b13` „Xbox Wireless Controller (MOCK)“, `prozent` 15→100 steigend, `status="Charging"`, bus usb.
- `quelle="mock"`.

### 3.6 CLI zum Testen
`python3 akku.py` → gibt `json.dumps(lese_akkus(), indent=2, ensure_ascii=False)` aus (Diagnose für den Nutzer). `python3 akku.py --mock` → Mock-Ausgabe.

---

## 4. `gamepadtest.py` – Programmfenster

### 4.1 Aufbau
- Shebang `#!/usr/bin/python3` (Systempython mit PySide6 – **kein venv**).
- Vor `QApplication`: `QApplication.setApplicationName("GamepadTest")`, `QGuiApplication.setDesktopFileName("gamepadtest")` (**wichtig für Wayland**: sonst kein Icon in der Taskleiste), `setWindowIcon(QIcon(<Projekt>/gamepadtest.svg))`.
- `QMainWindow`, Titel „Gamepad-Test“, Startgröße 1400×900, Mindestgröße 900×600; Fenstergeometrie per `QSettings("d6", "gamepadtest")` speichern/wiederherstellen.
- **Persistentes Profil** (sonst gehen `localStorage`-Einstellungen bei jedem Start verloren):
  `profil = QWebEngineProfile("gamepadtest", app)` (benanntes Profil = persistent), `profil.setPersistentStoragePath(~/.local/share/gamepadtest)`.
  `seite = GtSeite(profil, view)`; `view.setPage(seite)`.
  Beim Beenden **erst Seite löschen, dann Profil** (sonst Qt-Warnung „Release of profile requested but WebEnginePage still not deleted“): in `closeEvent` `view.setPage(None)`/`seite.deleteLater()` bzw. Seite als Kind der View und Profil als Kind von `app`.
- `GtSeite(QWebEnginePage)` überschreibt `javaScriptConsoleMessage` → Ausgabe auf stderr nur wenn `--debug`.
- Laden: `QUrl.fromLocalFile(<Ordner der .py>/index.html)` (Pfad über `Path(__file__).resolve().parent`, nicht fest verdrahtet).
- **Native-Kennung** vor dem Seiten-Skript: `QWebEngineScript` mit `injectionPoint=DocumentCreation`, `worldId=MainWorld`, Quelltext `window.GT_NATIV = {version: 2, mock: <true|false>};` → `seite.scripts().insert(skript)`.
- Settings: `LocalContentCanAccessFileUrls` an (Standard), `PlaybackRequiresUserGesture` egal. Kontextmenü „Neu laden“ ist OK.

### 4.2 Akku-Thread & Push
- `threading.Thread(daemon=True)` oder `QThread`-Worker ruft alle **3 s** `akku.lese_akkus()` (bzw. `mock_akkus(time.monotonic())` bei `--akku-mock`) auf; upower nur jede **3. Runde** (≈ 9 s) mitlesen, sonst letztes upower-Ergebnis wiederverwenden.
- Ergebnis über ein Qt-**Signal** (`Signal(str)`) an den Hauptthread (nie `runJavaScript` aus dem Thread aufrufen!).
- Slot: `json = json.dumps({"zeit": time.time(), "mock": bool, "akkus": liste}, ensure_ascii=False)` → `seite.runJavaScript(f"window.gtAkkuUpdate && window.gtAkkuUpdate({json})")`.
- Zusätzlich sofort nach `loadFinished(True)` einmal pushen (sonst 3 s „warte…“).
- Ausnahmen im Thread abfangen → Push mit `{"fehler": "<Text>", "akkus": []}`.

### 4.3 Tastenkürzel & Optionen
- `F11` Vollbild an/aus, `Strg+R` / `F5` neu laden, `Strg+Q` beenden, `Strg+0/+/-` Zoom (QWebEngineView `setZoomFactor`), Zoom in QSettings speichern.
- CLI: `--akku-mock`, `--debug` (JS-Konsole auf stderr + `QTWEBENGINE_REMOTE_DEBUGGING=9222` setzen **vor** QApplication), `--software` (setzt vor QApplication `QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu"` und `QT_QUICK_BACKEND=software` – Notfall falls NVIDIA/Wayland ein schwarzes Fenster liefert).
- Kein Ein-Instanz-Zwang nötig.

### 4.4 Fokus-Hinweis
Chromium liefert Gamepad-Daten nur bei fokussiertem Fenster – das bestehende `blur`-Hinweisverhalten in `index.html` reicht, Text ggf. von „Tab“ auf „Fenster“ ändern.

---

## 5. Änderungen an `index.html`

Allgemein: Im Browser (ohne `window.GT_NATIV`) darf **nichts kaputtgehen**; Akku-Anzeige zeigt dort „Akku: nur im Programm verfügbar“ (dezent, grau).

### 5.1 HTML
- Header (Zeile ~156): `v1` → `v2`. Direkt nach dem `padSelect`-Label ein Akku-Badge einfügen:
  ```html
  <span id="akkuBadge" class="akku" title="Akkustand des gewählten Controllers">
    <span class="akku-huelle"><span id="akkuFuell" class="akku-fuell"></span></span>
    <span id="akkuText">AKKU –</span>
  </span>
  ```
- Im Telemetrie-Panel unter der Tabelle (nach `#vibHinweis`) neuer Block:
  `> AKKUS_` Titel + `<ul id="akkuListe" class="akkuliste"></ul>` + `<div id="akkuHinweis" class="dunkel"></div>` → listet **alle** erkannten Controller-Akkus (Name, VID:PID, Bus, MAC, %, Status, Quelle), der zugeordnete wird markiert (`.aktiv`).

### 5.2 CSS (Abschnitt 7 „TELEMETRIE, LOG“ ergänzen)
- `.akku-huelle`: 46×16 px, 1px Rahmen `--gruen`, rechts kleiner Pol (`::after` 3×8 px).
- `.akku-fuell`: Höhe 100 %, Breite per JS in %, Farbe über Klassen: `.akku-ok` (≥ 50 %: `--gruen`), `.akku-mittel` (20–49 %: `--warn`), `.akku-leer` (< 20 %: `--fehler` + Blink-Animation), `.akku-laedt` (Streifen-Animation / Blitz-Zeichen „⚡“ im Text), `.akku-na` (grau, 0 % Breite).
- `prefers-reduced-motion` → keine Blink-/Streifen-Animation.

### 5.3 JS – neuer Abschnitt `/* ===== 8b. AKKU ===== */` (zwischen Telemetrie und Demo)
Zustand: `zustand.akku = { daten: null, letzteZeit: 0, nativ: !!window.GT_NATIV }`.

1. **Empfang:** `window.gtAkkuUpdate = function (d) { zustand.akku.daten = d; zustand.akku.letzteZeit = performance.now(); }` – global (außerhalb der IIFE-Kapselung via `window.` zuweisen). Nur speichern, **nicht** rendern (Rendern im Loop, gedrosselt).
2. **Zuordnung** `findeAkku(gp, pads, akkus)` → `{akku, sicherheit:"sicher"|"geschaetzt"|"keine", grund}`:
   1. `{vid,pid} = parseId(gp.id)` (vorhandene Funktion wiederverwenden).
   2. Kandidaten = Akkus mit gleicher `vid` **und** `pid`.
   3. Genau 1 → `sicher`, Grund „VID:PID“.
   4. Mehrere (z. B. zwei DualSense) → Kandidaten nach kleinster `js`-Nummer sortieren, alle aktuell verbundenen Pads mit gleicher VID:PID nach `index` sortieren, Position des aktiven Pads → gleicher Kandidat. `geschaetzt`, Grund „Reihenfolge (2 gleiche Controller)“.
   5. Keine VID/PID-Treffer → Namensabgleich: normalisierter Gamepad-Name (Teil vor ` (STANDARD GAMEPAD` bzw. nach `vid-pid-`, lowercase) enthält Akku-`name` (lowercase) oder umgekehrt, oder ≥ 2 gemeinsame Wörter mit Länge ≥ 4 (z. B. „dualsense“, „wireless“, „controller“ zählt nicht – Stoppwörter `controller, wireless, gamepad, interactive, entertainment` ignorieren). Ein Treffer → `geschaetzt`, Grund „Name“.
   6. Sonst `keine`.
3. **Anzeige** `renderAkku(gp, jetzt)` – aus `tick` aufrufen, intern auf 1×/s drosseln:
   - Browser (`!zustand.akku.nativ`): Badge-Text „AKKU n/v“, Tooltip „Akku nur im Programm GamepadTest verfügbar (Browser liefern keinen Akkustand)“; Liste: Hinweis gleichen Inhalts. Fertig.
   - Nativ, noch keine Daten: „AKKU …“ (warte).
   - Nativ, Daten älter als 15 s: Hinweis „Akku-Daten veraltet“ (gelb).
   - `d.fehler` → Badge „AKKU Fehler“, Hinweis mit Text.
   - Demo-Modus: Fake-Wert aus `demo` (z. B. `73 %`, „Akku“), Kennzeichnung „(DEMO)“ – unabhängig von nativen Daten.
   - Kein aktives Pad: „AKKU –“.
   - Pad aktiv, `findeAkku` = keine → Badge „AKKU n/v“ + Klasse `.akku-na`, Tooltip/Hinweis: „Kein Akkuwert: Controller per Kabel ohne Akku, Steam-Input/virtueller Controller, oder Treiber meldet keinen Akku (z. B. Xbox über xpad/USB).“
   - Treffer: Text `"{p} %"` (bei `geschaetzt=True` aus capacity_level: `"~{p} %"`), Status-Übersetzung: `Charging→"lädt ⚡"`, `Discharging→"Akku"`, `Full→"voll"`, `Not charging→"Kabel (lädt nicht)"`, `Unknown→""`. Bei `bus==="usb"` und Status ≠ Discharging zusätzlich „Kabel“. Füllbreite `p %`, Farbklasse siehe 5.2. Bei `prozent===null` → „AKKU ?“ + Status.
   - Zuordnung `geschaetzt` → hinter Prozent ein `*` und im Tooltip Grund.
   - **Log-Ereignisse** (über vorhandenes `logSystem`): einmalig wenn Akku dem Pad zugeordnet wurde („Akku erkannt: DualSense 80 % (VID:PID)“), Wechsel Ladestatus, Unterschreiten von 20 % und 10 % (je einmal pro Pad-Sitzung).
   - Akku-Liste (`#akkuListe`): pro Eintrag eine Zeile `Name · 054c:0ce6 · Bluetooth · aa:bb:… · 80 % · Akku · sysfs`; nur neu bauen, wenn sich JSON-String der Liste geändert hat.
4. **Telemetrie-Tabelle**: neue Zeile „Akku“ in `TELE_ZEILEN` mit gleichem Text wie Badge + Quelle (Achtung: vorhandene Index-Logik `i < 11` / `i >= 11` in `renderTelemetrie` prüfen – neue Zeile **ans Ende** hängen und die Grenze ggf. anpassen, damit sie auch ohne Pad aktualisiert wird).
5. **Hilfe-Dialog**: Abschnitt „Akku“ ergänzen: Woher die Werte kommen (Linux-Treiber), PS4/PS5 = zuverlässig (USB & Bluetooth), Xbox nur mit xpadneo (Bluetooth) / xone (Dongle) – mit Standard-`xpad` per USB meist kein Wert, 8BitDo/Manba je nach Modus (Switch-Modus nur grobe Stufen „~“), Steam-Input verdeckt Zuordnung. Hinweis „Diagnose: Terminal → `python3 ~/GamepadTest/akku.py`“.
6. **Test-Hook** erweitern: `window.__gt.findeAkku = findeAkku`.

---

## 6. Icon `gamepadtest.svg`
Einfaches SVG 128×128 viewBox: schwarzer abgerundeter Hintergrund `#050A05`, Controller-Umriss in `#00FF41` (Stroke 6), zwei Sticks, Kreuz, 4 Punkte; kleines Akku-Symbol unten rechts. Keine externen Fonts/Bilder. Datei liegt im Projekt und wird von `installieren.sh` nach `~/.local/share/icons/hicolor/scalable/apps/gamepadtest.svg` kopiert.

---

## 7. Starter & Installation (`installieren.sh`, idempotent, ohne sudo)

`#!/usr/bin/env bash`, `set -euo pipefail`. Schritte:
1. Prüfen: `python3 -c "import PySide6.QtWebEngineWidgets"` → bei Fehler deutliche Meldung „PySide6 mit WebEngine fehlt (Paket python3-pyside6)“ und Abbruch (nicht selbst installieren).
2. `chmod +x gamepadtest.py`.
3. `~/.local/bin/gamepadtest` schreiben:
   ```bash
   #!/usr/bin/env bash
   exec /usr/bin/python3 ~/GamepadTest/gamepadtest.py "$@"
   ```
   `chmod +x`.
4. Icon kopieren (Zielordner mit `mkdir -p`).
5. `.desktop` (Vorlage `gamepadtest.desktop`) nach `~/.local/share/applications/gamepadtest.desktop`:
   ```ini
   [Desktop Entry]
   Type=Application
   Name=Gamepad-Test
   GenericName=Controller-Tester
   Comment=Controller testen: Tasten, Sticks, Trigger, Vibration, Akku
   Exec=~/.local/bin/gamepadtest
   Icon=gamepadtest
   Terminal=false
   Categories=Utility;Game;Qt;
   Keywords=Gamepad;Controller;Joystick;PS5;Xbox;Akku;
   StartupNotify=true
   StartupWMClass=gamepadtest
   Actions=mock;
   [Desktop Action mock]
   Name=Akku-Testmodus (ohne Controller)
   Exec=~/.local/bin/gamepadtest --akku-mock
   ```
6. Alte `~/Schreibtisch/Gamepad-Test.desktop` (falls vorhanden **und** sie `xdg-open` enthält) nach `~/GamepadTest/alt_Gamepad-Test.desktop.bak` verschieben; neue Datei dorthin kopieren, `chmod +x`, `gio set <datei> metadata::trusted true 2>/dev/null || true`.
7. `update-desktop-database ~/.local/share/applications 2>/dev/null || true`, `gtk-update-icon-cache ~/.local/share/icons/hicolor 2>/dev/null || true`, `kbuildsycoca6 2>/dev/null || true` (KDE-Menü sofort aktualisieren).
8. Abschluss-Meldung auf Deutsch.

Optional `deinstallieren.sh` (entfernt die 4 installierten Dateien) – nice-to-have.

---

## 8. Tests

### 8.1 `tests/test_akku.py` (unittest, ohne Hardware, ohne Qt)
Fake-sysfs im `tempfile.TemporaryDirectory()` aufbauen: echte Ordnerstruktur `devices/…/0005:054C:0CE6.0001/power_supply/ps-controller-battery-aa:bb:cc:dd:ee:ff/{type,scope,capacity,status}` + `…/0005:054C:0CE6.0001/input/input5/{name,uniq,js2/}`, und in `class/power_supply/` einen **Symlink** darauf (so wie im echten System – `realpath` muss funktionieren). Fälle:
1. DualSense BT mit capacity → `prozent=80`, `vid="054c"`, `pid="0ce6"`, `bus="bluetooth"`, `mac`, `js=[2]`, `name` = kürzester Input-Name.
2. Nintendo-artig nur `capacity_level=High` → `prozent=80`, `geschaetzt=True`.
3. Laptop-Akku `BAT0` mit `scope=System` → nicht in Ergebnis.
4. Logitech-Maus-Akku (HID-Ordner ohne `js*`) → nicht in Ergebnis.
5. Eintrag ohne HID-Ordner, Name `xpadneo-…`/`gip0.0` → enthalten, `vid=None`.
6. Kaputter Eintrag (fehlende Dateien) → kein Absturz.
7. `lese_upower` mit gemocktem `subprocess.run` (Beispiel-Ausgabe als String im Test, inkl. Duplikat zur sysfs-MAC) → Duplikat verworfen, BlueZ-Gerät übernommen; `FileNotFoundError` → `[]`.
8. `mock_akkus` liefert 2 Einträge mit gültigen Prozent 0..100.
Ausführen: `python3 -m unittest discover -s ~/GamepadTest/tests -v`.

### 8.2 Zuordnung im JS (ohne Hardware)
Im Programm mit `--debug` oder im Browser in der Konsole: `__gt.findeAkku({id:"DualSense Wireless Controller (STANDARD GAMEPAD Vendor: 054c Product: 0ce6)", index:0}, [...], [mockAkkus])` → `sicher`. Zweiter Fall: zwei gleiche Pads → `geschaetzt` mit richtiger Reihenfolge. Dritter Fall: ID ohne VID/PID, Name passt → `geschaetzt`.

### 8.3 Smoke-Test des Fensters (Worker darf so prüfen)
`QT_QPA_PLATFORM=offscreen timeout 15 /usr/bin/python3 gamepadtest.py --akku-mock --debug` → keine Python-Tracebacks, keine JS-Fehler auf stderr, mind. ein `gtAkkuUpdate`-Push (z. B. in `--debug` loggen: „Akku-Push: 2 Einträge“).

---

## 9. Umsetzungsreihenfolge (Worker)

1. **`akku.py`** schreiben (3.1–3.6) + **`tests/test_akku.py`** → Tests grün. `python3 akku.py` real ausführen (Controller evtl. gerade nicht verbunden → `[]` ist OK).
2. **`gamepadtest.py`** Grundgerüst: Fenster, persistentes Profil, Laden von `index.html`, `GT_NATIV`-Skript, Kürzel, CLI-Flags. Offscreen-Smoke-Test.
3. **Akku-Thread + Push** (4.2) ergänzen, mit `--akku-mock` testen.
4. **`index.html`**: HTML/CSS (5.1/5.2), dann JS-Abschnitt 8b (Empfang, `findeAkku`, `renderAkku`, Log, Liste), Telemetrie-Zeile, Hilfe-Text, Test-Hook, Version v2. Danach Browser-Gegenprobe (Datei im Browser öffnen → „Akku n/v“, sonst alles wie vorher).
5. **Icon** + **`gamepadtest.desktop`**-Vorlage + **`installieren.sh`**; Skript ausführen.
6. **`LIESMICH.md`** (Laien-Sprache: Starten über Menü „Gamepad-Test“ oder Schreibtisch; Akku-Testmodus per Rechtsklick auf Starter; Was tun bei schwarzem Fenster → `gamepadtest --software`; Diagnose `python3 ~/GamepadTest/akku.py`).
7. Nicht ändern: `PLAN_v1_web.md`. Keine Pakete installieren, kein sudo, kein venv.

Code-Konventionen: deutsche Bezeichner/Kommentare, Docstrings auf Deutsch, keine festen Pfade außer im Starter/Desktop-Datei (dort absolute Pfade nötig), Python ohne Fremdpakete außer PySide6.

---

## 10. Bekannte Grenzen (in LIESMICH/Hilfe erwähnen)
- Akku gibt es nur, wenn der Linux-Treiber ihn meldet: PS4/PS5 ja; Xbox Series per USB mit `xpad` **nein**, per Bluetooth nur mit `xpadneo`, per Dongle nur mit `xone`; 8BitDo/Manba abhängig vom Modus (X-Input per USB meist nein).
- Steam (Steam-Input) kann Controller als virtuelles Xbox-Pad zeigen → VID:PID passt nicht → Zuordnung über Name oder „n/v“; die Akku-Liste zeigt trotzdem alle echten Akkus.
- Zwei identische Controller → Zuordnung nur geschätzt (`*`).
- Gamepad-Daten nur bei fokussiertem Fenster (Chromium-Verhalten).

---

## 11. Abnahmeliste

Ohne Hardware:
- [ ] `python3 -m unittest discover -s ~/GamepadTest/tests -v` → alle Tests grün.
- [ ] `python3 ~/GamepadTest/akku.py` läuft ohne Fehler (JSON, ggf. `[]`); `--mock` zeigt 2 Einträge.
- [ ] Offscreen-Smoke-Test (8.3) ohne Tracebacks/JS-Fehler.
- [ ] `installieren.sh` läuft fehlerfrei und zweimal hintereinander (idempotent); alte Schreibtisch-Datei gesichert.
- [ ] Menü (KDE-Startmenü-Suche „Gamepad“) zeigt „Gamepad-Test“ mit grünem Icon; Schreibtisch-Symbol startet das Programm **ohne Browser** in eigenem Fenster mit Icon in der Taskleiste (Wayland).
- [ ] Rechtsklick-Aktion „Akku-Testmodus“ startet mit Mock: Akku-Liste zeigt 2 Einträge, Werte ändern sich, Farben wechseln (grün/gelb/rot), „lädt ⚡“ sichtbar.
- [ ] Demo-Modus zeigt Demo-Akku mit „(DEMO)“.
- [ ] Einstellungen (Profil, Matrix-Regen, Deadzone) bleiben nach Programm-Neustart erhalten (persistentes Profil).
- [ ] Fenstergröße/Zoom bleiben nach Neustart erhalten; F11/Strg+R/Strg+Q funktionieren.
- [ ] `index.html` direkt im Browser geöffnet: alles wie v1, Akku zeigt „n/v – nur im Programm“, keine Konsolenfehler.
- [ ] Notfall `gamepadtest --software` startet ebenfalls.

Mit Hardware (Nutzer, DualSense vorhanden):
- [ ] DualSense per USB: Taste drücken → Pad aktiv, Badge zeigt % + „lädt ⚡“/„voll“ + „Kabel“, Zuordnung „VID:PID“ (ohne `*`).
- [ ] DualSense per Bluetooth: % ohne „Kabel“, Status „Akku“; Wert stimmt mit `upower -i …` überein (±1).
- [ ] Kabel ab-/anstecken → Ladestatus wechselt innerhalb ~3 s, Log-Eintrag.
- [ ] Controller ohne Akku-Meldung (z. B. Xbox per USB) → „AKKU n/v“ mit verständlichem Tooltip.
- [ ] Vibration funktioniert im Programm (vibrationActuator war im Test vorhanden).
- [ ] Alle Tasten/Sticks/Trigger wie in v1 (Gamepad-API im Programm).
