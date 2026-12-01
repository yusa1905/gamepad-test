# PLAN v3 – Dauerhafte Stick-Kalibrierung (Hardware) für GamepadTest

Stand: 2026-12-01 · Autor: Advisor (Opus) · Umsetzung: Worker (Sonnet)
Vorgänger: `PLAN_v2_akku.md` (Programmfenster + Akku), `PLAN_v1_web.md` (Web-UI). Beide bleiben gültig für alles, was hier nicht geändert wird. **Nicht ändern.**

Ziel: Im Programm eine Funktion „Sticks kalibrieren“, die die **Kalibrierung im Controller selbst** neu einstellt und – nach Probelauf und ausdrücklicher Bestätigung – **dauerhaft im Controller-Speicher (NVS/Flash)** ablegt. Ausdrücklich **keine** Deadzone-Lösung, kein Software-Ausgleich pro Start.

Alle UI-Texte und Kommentare **Deutsch**, laientauglich. Nichts installieren, kein `sudo`, keine Fremdpakete (nur Standardbibliothek + PySide6).

> **HARTE REGEL FÜR DEN WORKER:** Du darfst **keinen** Befehl an einen echten Controller senden, der etwas verändert (Kalibrierbefehle, Finetune-Schreiben, NVS-Lock/Unlock). Du darfst `/dev/hidraw*` überhaupt **nicht öffnen** (keine Ausnahme, auch nicht `--info`). Erlaubt sind nur passive sysfs-Lesezugriffe (`/sys/class/hidraw/*/device/uevent`, `report_descriptor`). Alles Echte testet nur der Nutzer (Abnahme Teil B). Alle automatischen Tests laufen gegen den Mock.

---

## 0. Kurzfazit: Was ist technisch möglich?

| Controller | VID:PID | Dauerhafte Stick-Kalibrierung? | Entscheidung v3 |
|---|---|---|---|
| **DualSense (PS5)** | 054c:0ce6 | **Ja** (Community-Protokoll, siehe 2). Kalibrierung läuft erst im RAM (= Probelauf), „Speichern“ schreibt in den NVS. Aktuelle Kalibrierdaten (12 Werte) sind **lesbar und zurückschreibbar** → echte Sicherung + Wiederherstellung möglich. | **Unterstützt, nur per USB** |
| DualSense Edge | 054c:0df2 | Ja, aber anderes Speichern (Profile, Fortschritts-Flash, eigene Fehlercodes) | **Gesperrt** („nicht unterstützt“) |
| DualShock 4 v1/v2 | 054c:05c4 / 054c:09cc | Kalibrieren + NVS-Speichern technisch möglich, aber **Kalibrierdaten sind nicht auslesbar** → keine Sicherung/Wiederherstellung → widerspricht Sicherheitsvorgabe | **Gesperrt**, Hinweis „technisch möglich, aber ohne Sicherung – bewusst nicht angeboten“ |
| Xbox (045e:*) | – | Kein öffentlich bekannter, belegter Weg unter Linux | **Nicht unterstützt** |
| 8BitDo (2dc8:*), Manba, sonstige | – | Kein belegtes Protokoll. Manche Modelle haben eine Kalibrierung per Tastenkombination am Gerät oder über Hersteller-Software (meist Windows) – **modellabhängig, nicht von uns geprüft** | **Nicht unterstützt**, Hinweis auf Hersteller-Anleitung |
| DualSense per **Bluetooth** | 0005:…054c:0ce6 | – | **Abgelehnt**: „Bitte per USB-Kabel anschließen“ |

Wichtig für den Nutzer: Sein DualSense hängt **im Moment per Bluetooth** (`hidraw9`, Bus 0005). Für die Kalibrierung muss er per USB-Kabel angesteckt sein (Bus 0003).

---

## 1. Umgebungsanalyse (real geprüft, 2026-12-01)

| Prüfung | Ergebnis |
|---|---|
| hidraw-Geräte | `hidraw1..9`. `hidraw9` = `HID_ID=0005:0000054C:00000CE6` „DualSense Wireless Controller“, `HID_UNIQ=aa:bb:cc:dd:ee:01` (**Bluetooth**). Übrige: ITE, ROCCAT Burst Pro, Logitech G512 X (dürfen **nie** angefasst werden). |
| Rechte | Alle `/dev/hidraw*` mit ACL `user:<benutzer>:rw-` (uaccess, `71-sony-controllers.rules` vorhanden) → kein sudo nötig. |
| Python-HID-Pakete | `hid` 1.0.6 (ctypes-Wrapper, lädt `libhidapi-hidraw.so.0`), `evdev` vorhanden. **Beide werden NICHT benutzt** – direkter Zugriff per `os.open` + `fcntl.ioctl` auf genau ein `/dev/hidrawN` (keine Abhängigkeit, keine Gefahr, dass libusb den Kerneltreiber abhängt). |
| ioctl-Weg getestet (nur lesend, vom Advisor) | `HIDIOCGRAWINFO` auf hidraw9 → `(bustype=5, vendor=0x054c, product=0x0ce6)`. `HIDIOCGFEATURE` Report `0x20` (64 Byte) → Firmware-Build „Jul  4 2025 10:38:40“. **Methode funktioniert.** |
| Report-Deskriptor (BT, aus sysfs geparst) | Feature-Nutzlastgrößen ohne ID-Byte: `0x05:40, 0x09:19, 0x20:63, 0x80:63, 0x81:63, 0x82:9, 0x83:63` (+ weitere). Für USB wird **zur Laufzeit** aus `report_descriptor` geparst (USB-Größen vom Advisor nicht gemessen, da Pad gerade per BT – vermutlich gleich, **unbestätigt**). |
| QWebChannel | `PySide6.QtWebChannel` vorhanden, `:/qtwebchannel/qwebchannel.js` im Qt-Ressourcensystem vorhanden (geprüft). |
| pytest | **nicht** vorhanden → Tests mit `unittest` (wie `tests/test_akku.py`). |
| Steam | lief zum Prüfzeitpunkt nicht. Steam kann aber selbst Feature-Reports an den DualSense schicken → während der Kalibrierung **muss Steam geschlossen sein** (Prüfung per `pgrep -x steam`). |
| Bestehende Brücke | Nur Python→JS per `runJavaScript("window.gtAkkuUpdate(...)")`. JS→Python gibt es noch nicht. |

---

## 2. Protokoll DualSense (Quelle, Befehle, Unsicherheiten)

### 2.1 Quelle und Verlässlichkeit
- **Nicht von Sony dokumentiert.** Quelle ist das verbreitete Community-Werkzeug *dualshock-tools* (WebHID, GitHub `dualshock-tools/dualshock-tools.github.io`, Dateien `js/controllers/ds5-controller.js`, `js/modals/calib-center-modal.js`, `calib-range-modal.js`, `calibration-history-modal.js`, `js/core.js`). Der Advisor hat die aktuelle Fassung (Stand heute) gelesen; die Byte-Folgen unten sind von dort **wörtlich** übernommen. **Keinen Code kopieren** – nur die Protokoll-Fakten nachbauen.
- Unter Linux schickt WebHID (Chrome) diese Reports über genau dieselbe hidraw-ioctl-Schnittstelle, die wir verwenden → gleiche Bytes auf dem Draht.

### 2.2 Report-Format bei hidraw
- **Senden** (`HIDIOCSFEATURE(len)`): Puffer = `[report_id] + nutzdaten`, mit Nullen aufgefüllt auf `1 + nutzlast_groesse(report_id)` (Größe aus Deskriptor).
- **Lesen** (`HIDIOCGFEATURE(len)`): Puffer der Länge `1 + groesse`, `buf[0] = report_id`; Rückgabe = Anzahl Bytes; `buf[0]` ist danach wieder die Report-ID. Alle Offsets unten zählen **inklusive** ID-Byte an Position 0 (wie WebHID-DataView in dualshock-tools).
- ioctl-Nummern (Linux `_IOC`, `'H'`=0x48): `HIDIOCGRAWINFO = 0x80084803`, `HIDIOCSFEATURE(n) = 0xC0004806 | (n << 16)`, `HIDIOCGFEATURE(n) = 0xC0004807 | (n << 16)` → für n=64: `0xC0404806` / `0xC0404807` (im Test prüfen).
  ```python
  def _ioc(richtung, nr, laenge): return (richtung << 30) | (laenge << 16) | (0x48 << 8) | nr
  HIDIOCGRAWINFO = _ioc(2, 0x03, 8)          # struct {u32 bustype; s16 vendor; s16 product}
  def HIDIOCSFEATURE(n): return _ioc(3, 0x06, n)
  def HIDIOCGFEATURE(n): return _ioc(3, 0x07, n)
  ```
- Zwischen „Befehl senden (0x80/0x82)“ und „Antwort lesen (0x81/0x83)“ **100 ms warten** (dualshock-tools wartet bei Finetune-Lesen 100 ms; schadet sonst nicht).

### 2.3 Befehls-Whitelist (NUR diese Befehle sind erlaubt)

Sicherheitsklasse: **L** = nur lesen · **A** = Abfrage-Befehl ohne Speicherwirkung · **R** = ändert nur RAM (geht beim Ausschalten verloren) · **N** = schreibt dauerhaft (NVS).

| Name im Code | Klasse | Senden | Antwort lesen | Erwartung / Auswertung |
|---|---|---|---|---|
| `firmware_info` | L | – | GET `0x20` (64 B) | `buf[0]==0x20` und Länge 64; Build-Datum = ASCII `buf[1:12]`, Zeit = `buf[12:20]`; Rohdaten hex in Sicherung |
| `nv_status` | A | SET `0x80` `[3,3]` | GET `0x81` | `u32_be(buf[1:5])`: `0x03030201` = **gesperrt** (RAM-Modus, gut) · `0x03030200` = **entsperrt** (würde dauerhaft schreiben!) · `0x15010100` = **Neustart ausstehend** · sonst unbekannt |
| `mac_lesen` | A | SET `0x80` `[9,2]` | GET `0x81` | 6 Bytes ab `buf[4]`; **Byte-Reihenfolge unbestätigt** → mit `HID_UNIQ` aus sysfs in beiden Reihenfolgen vergleichen; maßgeblich ist `HID_UNIQ` |
| `seriennummer` | A | SET `0x80` `[1,19]` | GET `0x81` | gültig nur wenn `buf[1]==1, buf[2]==19, buf[3]==2`; Text = ASCII `buf[4:21]` (17 Zeichen, `\x00` abschneiden). Ungültig → `None` (kein Abbruch, MAC reicht) |
| `finetune_lesen` | A | SET `0x80` `[12,2]` | GET `0x81` | gültig nur wenn `buf[0]==0x81, buf[1]==12, buf[2]==2, buf[3]==2`; Werte = 12 × `u16_le` ab `buf[4]`. `buf[2]==4` = DualSense Edge → **Abbruch**. Ungültig → „Kein Original-DualSense / nicht unterstützt“ → **Abbruch** |
| `finetune_schreiben(w)` | R | SET `0x80` `[12,1] + 12×u16_le(w)` | – | danach **immer** `finetune_lesen` und mit `w` vergleichen |
| `nv_sperren` | R | SET `0x80` `[3,1]` | GET `0x81` | danach `nv_status` muss „gesperrt“ sein |
| `mitte_start` | R | SET `0x82` `[1,1,1]` | GET `0x83` | `u32_be(buf[0:4]) == 0x83010101` |
| `mitte_probe` | R | SET `0x82` `[3,1,1]` | GET `0x83` | `== 0x83010101` |
| `mitte_ende` | R | SET `0x82` `[2,1,1]` | GET `0x83` | `== 0x83010102` |
| `umfang_start` | R | SET `0x82` `[1,1,2]` | GET `0x83` | `== 0x83010201` |
| `umfang_ende` | R | SET `0x82` `[2,1,2]` | GET `0x83` | `== 0x83010202` |
| `nv_entsperren` | **N** | SET `0x80` `[3,2,101,50,64,12]` | GET `0x81` | nur innerhalb `dauerhaft_speichern()` |
| (Speichern) | **N** | `nv_entsperren` **direkt gefolgt von** `nv_sperren` | – | So „flasht“ dualshock-tools (`flash()` = unlock + lock). Danach `nv_status`: „gesperrt“ oder „Neustart ausstehend“ = Erfolg |

**Verboten (nie implementieren):** `0x80 [1,1]` (Controller-Reset), alle `0xA0`/`0x90`-Befehle (DS4), `0xF0–0xF7` (Firmware-Update!), `0x08`, `0x05`-Schreiben, alles Edge-spezifische. Der Transport wirft `VerbotenerBefehl`, wenn eine Byte-Folge nicht exakt in der Whitelist steht (Vergleich von Report-ID + führenden Befehlsbytes; bei `finetune_schreiben` Präfix `[12,1]` + genau 24 Datenbytes).

### 2.4 Ablauf laut Community-Tool (so übernehmen)
- **Mitte:** `mitte_start` → (Nutzer: Sticks loslassen) `mitte_probe` ×4, zwischen den Proben Sticks bewegen und loslassen, je ~150 ms Pause nach Klick → `mitte_ende`.
- **Umfang:** `umfang_start` → Nutzer dreht beide Sticks am Rand im Kreis → `umfang_ende`.
- Ergebnis liegt danach **im RAM** (Tool meldet „Änderungen noch nicht gespeichert“). **Speichern** = unlock + lock.
- **Wiederherstellen** im Tool = `finetune_schreiben(alte 12 Werte)` (RAM) + anschließend Speichern.

### 2.5 Unsicherheiten (ehrlich, im Code als Kommentar `# UNSICHER:` markieren)
- **U1** Protokoll ist inoffiziell. Neue Firmware könnte andere Antworten liefern → **jede** unerwartete Antwort = sofortiger Abbruch.
- **U2** Bedeutung/Reihenfolge der 12 Finetune-Werte laut Tool: `LL, LT, RL, RT, LR, LB, RR, RB, LX, LY, RX, RY` (Bereichsgrenzen je Richtung + Mittelpunkte). Nur zur **Anzeige** nutzen; Sicherung/Wiederherstellung arbeitet mit den Rohwerten 1:1.
- **U3** Ob `finetune_schreiben(alt)` den Vorher-Zustand **vollständig** herstellt, ist nicht bewiesen (das Tool nutzt es genau so für „Restore“). Deshalb zusätzlich: Probelauf liegt nur im RAM → Ausschalten des Controllers verwirft ihn sicher.
- **U4** Ob reines Abstecken den RAM-Stand verwirft, ist unklar (Pad hat Akku, bleibt evtl. an). Anleitung im UI daher: „PS-Taste 10 Sekunden gedrückt halten (Controller aus), dann wieder einschalten.“
- **U5** Feature-Größen per USB unbestätigt → Laufzeit-Parser; fehlt einer der Reports `0x20/0x80/0x81/0x82/0x83` → Abbruch.
- **U6** MAC-Byte-Reihenfolge aus `0x80 [9,2]`.
- **U7** Plausibilitäts-Schwellwerte (Abschnitt 4.6) sind Startwerte/Heuristik.
- **U8** Nach dem Speichern kann der Status „Neustart ausstehend“ sein → Nutzer schaltet Controller aus/an, dann „Nachprüfen“.

---

## 3. Sicherheitsdesign (Pflicht)

1. **Nur ein Gerät, nur USB, nur DualSense:** genau **ein** hidraw-Gerät mit `HID_ID` Bus `0003`, VID `054C`, PID `0CE6`. Null → Hinweis anschließen; zwei oder mehr → „Bitte nur einen DualSense per USB anschließen“. Nach `os.open` zusätzlich `HIDIOCGRAWINFO` prüfen (bustype 3, vendor 0x054c, product 0x0ce6; `& 0xFFFF` wegen signed). Gerätepfad wird nur aus dieser Suche gebildet, nie aus JS übernommen.
2. **Identität festhalten:** Bei „Vorbereiten“ werden `HID_UNIQ` (MAC), Seriennummer (falls lesbar), Firmware-Build gespeichert. **Vor jedem R/N-Schritt** und besonders vor dem Speichern erneut prüfen (sysfs-Pfad existiert noch, gleicher `HID_UNIQ`, Bus noch USB, Seriennummer gleich). Abweichung → Abbruch.
3. **Original-Prüfung:** `firmware_info` gültig, Build-Jahr ≤ aktuelles Jahr, `finetune_lesen` mit gültigem Kopf (`p2==2`). Sonst Abbruch („Kein Original-DualSense erkannt – zur Sicherheit gesperrt“).
4. **NV-Zustand vor Beginn:** `nv_status` muss „gesperrt“ sein. „Entsperrt“ → `nv_sperren`, erneut prüfen, sonst Abbruch. „Neustart ausstehend“ oder unbekannt → Abbruch mit Anleitung „Controller aus- und einschalten“. Damit landet die Kalibrierung garantiert **nur im RAM** (Probelauf).
5. **Sicherung zuerst:** Vor dem **ersten** R-Befehl wird die Sicherungsdatei geschrieben (atomar: temp + `fsync` + `os.replace`, Rechte 0600, Ordner 0700), **zurückgelesen und verglichen**. Erst dann ist `mitte_start` erlaubt (Zustandsautomat erzwingt das; Test prüft es).
6. **Zustandsautomat** (Abschnitt 4.4): jeder Befehl nur im erlaubten Zustand; JS kann keine Schritte überspringen.
7. **Fehler = Abbruch:** jede Ausnahme / unerwartete Antwort / Zeitüberschreitung → Zustand `FEHLER` → automatisch `ram_zuruecksetzen()` (Sicherungswerte per `finetune_schreiben` + Rücklese-Vergleich). **Im Fehlerpfad wird NIE entsperrt oder gespeichert.** Klappt auch das Zurücksetzen nicht: Meldung „Es wurde nichts dauerhaft gespeichert. Controller ausschalten (PS-Taste 10 s) und wieder einschalten.“
8. **Probelauf vs. Dauerhaft getrennt:** Nach der Kalibrierung ist nur der RAM verändert. „Dauerhaft speichern“ ist ein eigener Schritt mit Warnung, Pflicht-Häkchen, 3-s-Verzögerung und dem Bestätigungstext `"DAUERHAFT SPEICHERN"`, den JS mitschicken muss (Python prüft exakt). Voraussetzung: Plausibilität „bestanden“ (4.6) und aktueller Finetune-Stand == Stand direkt nach der Kalibrierung.
9. **Kein Abziehen beim Speichern:** Speichern läuft in einem Rutsch (unlock → lock, < 1 s). Programm-Schließen während `SPEICHERT` wird blockiert („Bitte warten …“).
10. **Steam muss zu sein** (`pgrep -x steam` liefert nichts), sonst Abbruch vor Beginn mit Hinweis.
11. **Zeitlimit:** Bleibt die Sitzung > 10 min ohne Abschluss in einem RAM-veränderten Zustand → automatisches `ram_zuruecksetzen()`. Umfang-Modus > 5 min offen → Abbruch.
12. **Programm beenden / Dialog schließen** während RAM verändert und nicht gespeichert → `ram_zuruecksetzen()` (synchron im `closeEvent`, max. 3 s).
13. **Protokoll:** jeder gesendete/gelesene Report als Hex mit Zeit in `~/.local/share/gamepadtest/kalibrier-backup/protokoll_<zeit>.log`.
14. **Mock-Modus** (`--kalib-mock`): ersetzt nur den Transport; der restliche Code (Automat, Sicherung, Prüfungen) läuft identisch. Im Mock-Modus wird `/dev/hidraw*` nie geöffnet (Assertion im Transport-Fabrik-Code).
15. **Sperre gegen Parallelität:** nur ein Auftrag gleichzeitig (`threading.Lock`); weitere Aufrufe → Fehler „beschäftigt“.
16. Während des Assistenten in der UI: Vibrations-Knöpfe deaktiviert (Chromium schickt Rumble evtl. ebenfalls über hidraw).

---

## 4. Neues Modul `kalibrierung.py` (ohne Qt-Import, ~500–650 Zeilen)

### 4.1 Dateistruktur (Ziel)
```
~/GamepadTest/
├── PLAN.md                 (dieser Plan)  · PLAN_v2_akku.md / PLAN_v1_web.md (nicht ändern)
├── kalibrierung.py         (NEU: Gerätesuche, Transport, Protokoll, Automat, Sicherung, Plausibilität, Mock, CLI)
├── gamepadtest.py          (ÄNDERN: QWebChannel-Brücke + Flag --kalib-mock)
├── index.html              (ÄNDERN: Knopf + Assistent-Dialog + Messung + Sicherungs-Liste)
├── LIESMICH.md             (ÄNDERN: Abschnitt „Sticks kalibrieren“)
├── gamepadtest.desktop     (ÄNDERN: zusätzliche Aktion „Kalibrier-Testmodus (ohne Controller)“ mit --kalib-mock)
└── tests/
    ├── test_akku.py        (unverändert)
    └── test_kalibrierung.py (NEU)
```
Daten: `~/.local/share/gamepadtest/kalibrier-backup/` (anlegen mit `mode=0o700`).

### 4.2 Bausteine (Reihenfolge im Modul)
1. **Konstanten:** VID/PID-Tabelle mit Einstufung (`unterstuetzt`, `gesperrt_edge`, `gesperrt_ds4`, `nicht_unterstuetzt`, `nur_usb`), ioctl-Funktionen (2.2), erwartete Antwortcodes (2.3), Schwellwerte (4.6), `SICHERUNGS_ORDNER` (über Parameter überschreibbar für Tests).
2. **`parse_feature_groessen(deskriptor: bytes) -> dict[int,int]`**: kurzer HID-Deskriptor-Parser (Short Items: Präfix-Byte, Größe `[0,1,2,4][b&3]`; Global `Report ID` Tag `0x84`, `Report Size` `0x74`, `Report Count` `0x94`; Main `Feature` `0xB0` → `groesse[id] += size*count`; Long Items `0xFE` überspringen). Ergebnis in **Bytes** (Bits // 8). Push/Pop (`0xA4`/`0xB4`) mit Stack unterstützen.
3. **`finde_geraete(sysfs_root="/sys") -> list[dict]`**: alle `class/hidraw/hidraw*/device/uevent` lesen (`HID_ID`, `HID_NAME`, `HID_UNIQ`), Bus/VID/PID parsen, Einstufung + deutscher Hinweistext. Nur sysfs, **öffnet nichts**. Liefert `{"hidraw":"hidraw9","bus":"bluetooth","vid":"054c","pid":"0ce6","name":…,"mac":…,"einstufung":…,"hinweis":…}`.
4. **`HidrawTransport`**: `__init__(pfad_dev, feature_groessen, protokoll_datei)`; `sende(report_id, daten)`, `hole(report_id) -> bytes`, `info() -> (bus, vid, pid)`, `schliessen()`. `os.open(pfad, os.O_RDWR | os.O_CLOEXEC)`. Kennt **keine** Befehle, nur Bytes; loggt Hex.
5. **`MockDualSense`** (gleiche Schnittstelle wie Transport): interner Zustand `nv_gesperrt`, `ram_werte`, `flash_werte`, `kalib_phase`, `mac`, `seriennr`, `firmware_datum`; beantwortet alle Whitelist-Befehle mit den echten Antwortcodes; Kalibrierung setzt `ram_werte` auf „bessere“ Werte; Entsperren+Sperren kopiert `ram_werte → flash_werte`; `simuliere_neustart()` setzt `ram_werte = flash_werte`. Fehler-Schalter: `fehler_bei` (Befehlsname → falscher Antwortcode bzw. `OSError`), `klon=True` (Build-Jahr 2034 + ungültiger Finetune-Kopf), `edge=True` (p2=4), `nv_start="entsperrt"|"neustart"`, `mac_wechsel_nach` (n Befehle), `bus=5`. Führt `self.verlauf` (Liste aller Befehle) für Tests. Optionaler Hook `vor_befehl(name)` für Test „Sicherung existiert vor erstem R-Befehl“.
6. **`DualSenseProtokoll(transport)`**: eine Methode je Whitelist-Zeile (2.3) inkl. Auswertung; prüft Antworten, wirft `ProtokollFehler(text_de, roh_hex)`. Einzige Stelle, die Bytes zusammenbaut. Eigene Whitelist-Prüfung `_pruefe_erlaubt(report_id, daten)` vor **jedem** `transport.sende` (doppelte Absicherung zusätzlich zur Struktur).
7. **Sicherung:** `schreibe_sicherung(daten, anlass, ordner) -> pfad`, `lese_sicherung(pfad)`, `liste_sicherungen(mac, ordner)` (kaputte/fremde Dateien still überspringen, neueste zuerst).
8. **Plausibilität:** `bewerte_messung(messung) -> dict`, `pruefe_finetune(neu, alt) -> dict` (4.6).
9. **`KalibrierSitzung`**: Zustandsautomat (4.4), hält Transport, Identität, Sicherungspfad, Werte `vorher`, `nach_kalib`, Messungen, Zeitstempel. Öffentliche Methoden = Befehle der Brücke (4.5). Jede Methode gibt ein JSON-fähiges dict zurück (`{"ok":bool, "zustand":…, "meldung":<deutsch>, …}`).
10. **CLI** (`if __name__ == "__main__"`): `--liste` (nur sysfs → JSON; **Worker darf das ausführen**), `--mock-durchlauf` (kompletter Ablauf gegen Mock inkl. Speichern + simuliertem Neustart + Nachprüfen, Sicherungen in Temp-Ordner, druckt Verlauf), `--info` (öffnet echtes Gerät, nur Klasse L/A → **nur der Nutzer**). **Keine** CLI-Option, die R- oder N-Befehle an echte Hardware sendet.

### 4.3 Sicherungsdatei (JSON, UTF-8)
Name: `dualsense_<mac ohne :>_<JJJJMMTT-HHMMSS>_<anlass>.json`, Anlass ∈ `vor-kalibrierung`, `vor-wiederherstellung`, `nach-probelauf`, `nach-speichern`.
```json
{"format":1,"programm":"GamepadTest","zeit":"2026-12-01T21:50:00+01:00","anlass":"vor-kalibrierung",
 "modell":"DualSense","vid":"054c","pid":"0ce6","bus":"usb","mac":"aa:bb:cc:dd:ee:01","seriennummer":"…oder null",
 "firmware":{"datum":"Jul  4 2025","zeit":"10:38:40","roh_hex":"20…"},
 "nv_status_roh":"03030201","finetune":[12 Zahlen],"finetune_roh_hex":"81…","messung":null}
```
Nur `vor-*`-Dateien sind Kandidaten für „Wiederherstellen“. Dateien werden **nie automatisch gelöscht**.

### 4.4 Zustandsautomat `KalibrierSitzung`
```
LEER ──vorbereiten()──► BEREIT (geprüft + Sicherung geschrieben & verifiziert)
BEREIT ──mitte_start()──► MITTE (RAM!) ──mitte_probe()×4──► MITTE ──mitte_ende()──► MITTE_FERTIG
MITTE_FERTIG ──umfang_start()──► UMFANG ──umfang_ende()──► PROBELAUF (finetune gelesen = nach_kalib, Sicherung „nach-probelauf“)
PROBELAUF ──messung(nachher)──► BEWERTET (bestanden ja/nein)
BEWERTET ──dauerhaft_speichern(bestaetigung)──► SPEICHERT ──► GESPEICHERT
{MITTE…BEWERTET} ──verwerfen()──► BEREIT (RAM = Sicherung)
{MITTE…BEWERTET} ──abbrechen()/Fehler/Zeitlimit──► FEHLER → ram_zuruecksetzen() → LEER
BEREIT ──wiederherstellen_probe(datei)──► PROBELAUF_WIEDERHERSTELLUNG ──messung──► BEWERTET (gleicher Speicherweg)
GESPEICHERT ──nachpruefen()──► (vergleicht finetune mit nach_kalib, meldet „dauerhaft bestätigt“ oder Abweichung)
```
- `messung(phase="vorher")` ist in `BEREIT` erlaubt (ändert nichts am Gerät).
- `mitte_probe` genau 4× erforderlich, bevor `mitte_ende` erlaubt ist.
- `nachpruefen()` darf auch in einer **neuen** Sitzung aufgerufen werden (nach Neustart des Controllers): vergleicht mit der neuesten `nach-speichern`-Datei dieser MAC.
- `wiederherstellen_probe`: Datei muss gleiche MAC (und, falls beide vorhanden, gleiche Seriennummer) haben; 12 Werte 0..65535; vorher wird eine neue Sicherung `vor-wiederherstellung` geschrieben.

### 4.5 Befehle der Brücke (JS → Python, JSON)
`{"befehl": "...", ...}` → sofortige Antwort `{"ok":true,"auftrag":<n>}` (oder `{"ok":false,"meldung":…}`), Ergebnis kommt asynchron als Push (5.2).
`geraete` · `vorbereiten` · `messung` (`phase`, `daten`) · `mitte_start` · `mitte_probe` · `mitte_ende` · `umfang_start` · `umfang_ende` · `verwerfen` · `abbrechen` · `dauerhaft_speichern` (`bestaetigung`) · `nachpruefen` · `sicherungen` · `wiederherstellen_probe` (`datei` = nur Dateiname, Python baut Pfad selbst und prüft, dass er im Sicherungsordner liegt).

### 4.6 Plausibilität (Startwerte, Konstanten oben im Modul, `# UNSICHER: Heuristik`)
Messdaten kommen aus JS (Gamepad-API, Rohwerte `xRoh/yRoh` im Bereich −1..1):
```json
{"mitte":{"l":[[x,y],…],"r":[[x,y],…]},   // ~1,5 s Sticks losgelassen, ≥ 60 Proben
 "umfang":{"l":[r0…r35],"r":[r0…r35]}}     // max. Radius je 10°-Sektor
```
Je Stick:
- **Mitte:** Mittelwert-Versatz `hypot(mx,my)`: ≤ 0,04 „gut“, ≤ 0,08 „mäßig“, sonst „schlecht“. Streuung (Std) > 0,03 → „unruhig – Sticks wirklich losgelassen?“ (Messung wiederholen).
- **Umfang:** alle 36 Sektoren ≥ 0,85 (sonst „nicht vollständig gedreht“ → Messung wiederholen); Minimum der 4 Hauptrichtungen (Sektoren um 0°, 90°, 180°, 270°) ≥ 0,95 → „voller Ausschlag“; Kreisfehler = Mittelwert `|r − 1|` nur anzeigen.
- **Bestanden (Freigabe „Dauerhaft speichern“)**, alles muss stimmen: beide Sticks Mitte „gut“, Umfang vollständig und voller Ausschlag, nachher-Versatz ≤ vorher-Versatz + 0,01 (nicht schlechter), `pruefe_finetune` ok.
- **`pruefe_finetune(neu, alt)`:** genau 12 Ganzzahlen 0..65535; nicht alle gleich; keine 0 und keine 65535; relative Abweichung zu `alt` > 50 % bei irgendeinem Wert → **nicht bestanden** („Werte unplausibel“); > 20 % → Warnhinweis (blockiert nicht).
Nicht bestanden → nur „Verwerfen“ oder „Nochmal kalibrieren“.

---

## 5. Brücke in `gamepadtest.py`

### 5.1 JS → Python: QWebChannel
- Neues Flag `--kalib-mock` (wie `--akku-mock` aus `ARGS` herausfiltern).
- Klasse `KalibBruecke(QObject)` mit **einem** Slot:
  ```python
  @Slot(str, result=str)
  def aufruf(self, json_text): ...   # prüft "befehl", startet Auftrag im Thread, gibt sofort JSON zurück
  ```
- Aufträge laufen in **einem** `threading.Thread` pro Auftrag (oder einem Worker-Thread mit Queue), geschützt durch `threading.Lock`; `KalibrierSitzung` lebt in der Brücke. Transport-Fabrik: Mock bei `--kalib-mock`, sonst `HidrawTransport` (Pfad nur aus `finde_geraete`).
- `qwebchannel.js` aus Qt-Ressource lesen und **vor** `gt_nativ` als `QWebEngineScript` (DocumentCreation, MainWorld) einfügen:
  ```python
  f = QFile(":/qtwebchannel/qwebchannel.js"); f.open(QIODevice.ReadOnly); quelle = bytes(f.readAll()).decode()
  ```
- `self.kanal = QWebChannel(self.seite); self.kanal.registerObject("gtKalib", self.bruecke); self.seite.setWebChannel(self.kanal)`.
- `GT_NATIV` auf `{version: 3, mock: …, kalib: true, kalibMock: true|false}` erweitern.

### 5.2 Python → JS: wie beim Akku per Push
- Thread emittiert internes `Signal(str)` → Hauptthread-Slot → `self.seite.runJavaScript("window.gtKalibMeldung && window.gtKalibMeldung(" + json + ")")`. (Bewährtes Muster aus `AkkuLeser`; vermeidet Cross-Thread-Signale über QWebChannel.)
- Push-Format: `{"auftrag":n,"befehl":"…","ok":bool,"zustand":"…","meldung":"deutscher Text", …Nutzdaten}`.

### 5.3 Schließen
`closeEvent`: wenn Zustand `SPEICHERT` → `ev.ignore()` + Hinweis; wenn RAM verändert (MITTE…BEWERTET) → synchron `abbrechen()` (setzt RAM zurück, Timeout 3 s), dann Transport schließen. Danach wie bisher.

---

## 6. UI in `index.html`

Nur anzeigen, wenn `window.GT_NATIV && GT_NATIV.kalib` und `window.qt && qt.webChannelTransport` (im Browser bleibt alles wie bisher, kein Fehler).

### 6.1 Einstieg
- Knopf `id="kalibBtn"` „Sticks kalibrieren“ im Kopf (neben „? Hilfe“).
- Verbindung: `new QWebChannel(qt.webChannelTransport, k => { zustand.kalib.obj = k.objects.gtKalib; })`; Aufruf: `obj.aufruf(JSON.stringify({...}), antwort => …)` (QWebChannel ist asynchron, Rückgabewert kommt im Callback).
- `window.gtKalibMeldung = function (d) {...}` verteilt Pushes an den Assistenten.

### 6.2 Assistent `<dialog id="kalibDialog">` (Matrix-Stil wie restliche UI), Schritte

| # | Titel | Inhalt / Bedienung |
|---|---|---|
| 1 | **Controller prüfen** | Liste aus `geraete`: je Gerät Name + Einstufung in Klartext (grün „unterstützt“, gelb „bitte per USB anschließen“, grau „nicht möglich: …“ inkl. Begründung aus Abschnitt 0). Voraussetzungen als Checkliste: USB-Kabel, Steam geschlossen, Controller auf den Tisch legen, Kabel während des Vorgangs nicht abziehen. Knopf „Weiter“ nur wenn genau 1 unterstützter DualSense per USB **und** aktives Pad in der UI ein DualSense ist. |
| 2 | **Sichern** | `vorbereiten` → zeigt Modell, Firmware-Datum, MAC, Seriennummer, Speicherstatus („gesperrt – Änderungen bleiben vorerst nur temporär“), Pfad der Sicherungsdatei. Text: „Die aktuellen Kalibrierwerte wurden gesichert. Bis jetzt wurde nichts am Controller geändert.“ |
| 3 | **Vorher messen** | a) „Beide Sticks loslassen, nichts berühren“ – 1,5 s Messung mit Fortschrittsbalken. b) „Beide Sticks langsam am Rand im Kreis drehen (2–3 Runden)“ – zwei Ringe mit 36 Segmenten, die sich füllen. Ergebnis „vorher“ anzeigen. |
| 4 | **Mitte kalibrieren** | Warnhinweis: „Ab jetzt wird der Controller vorübergehend verändert (nur bis zum Ausschalten).“ → `mitte_start`. Dann 4 Runden: „Sticks bewegen und wieder loslassen – Controller ruhig liegen lassen – dann ‚Weiter‘“ → `mitte_probe`. Danach `mitte_ende`. Fortschritt „Probe 2 von 4“. |
| 5 | **Umfang kalibrieren** | `umfang_start` → „Drehe beide Sticks langsam ganz außen am Rand im Kreis, mindestens 3 Runden, auch andersherum.“ Ringe füllen sich (Gamepad-API); „Fertig“ erst aktiv, wenn beide Ringe voll **und** ≥ 8 s vergangen → `umfang_ende`. |
| 6 | **Nachher messen + Vorschau** | wie Schritt 3, dann Tabelle **Vorher / Nachher** je Stick (Mittel-Versatz, voller Ausschlag ja/nein, Kreisfehler) + zwei kleine SVG-Kreise mit Vorher-Spur (grau) und Nachher-Spur (grün). Ampel „bestanden / nicht bestanden“ mit Begründung. Großer Hinweis: „**PROBELAUF** – noch nichts dauerhaft gespeichert.“ Optional aufklappbar „Details“: 12 Werte alt/neu. |
| 7 | **Entscheiden** | Knöpfe: „Verwerfen (alten Zustand zurück)“ → `verwerfen` · „Nochmal kalibrieren“ → `verwerfen`, zurück zu 4 · „Dauerhaft speichern …“ (nur bei „bestanden“ aktiv). |
| 8 | **Bestätigen** | Rote Warnbox: „Die neuen Werte werden dauerhaft in den Controller geschrieben. Das ist ein inoffizielles Verfahren (wie bei bekannten Community-Werkzeugen). Sehr selten kann ein Controller dabei Schaden nehmen. Eine Sicherung der alten Werte liegt unter … Kabel jetzt NICHT abziehen.“ Häkchen „Ich habe verstanden und möchte dauerhaft speichern“, Knopf „Jetzt dauerhaft speichern“ erst 3 s nach Häkchen aktiv. Sendet `dauerhaft_speichern` mit `bestaetigung: "DAUERHAFT SPEICHERN"`. |
| 9 | **Fertig / Nachprüfen** | Erfolg: „Gespeichert. Zum Prüfen: Controller ausschalten (PS-Taste 10 s), wieder einschalten (per USB), dann ‚Nachprüfen‘.“ → `nachpruefen` zeigt „Dauerhaft gespeichert – bestätigt“ oder Abweichung. |

Zusätzlich Reiter/Knopf **„Sicherungen / Wiederherstellen“** im Dialog: Liste aus `sicherungen` (nur dieser Controller; Datum, Anlass). „Probeweise zurückspielen“ → `wiederherstellen_probe` → weiter bei Schritt 6 (Nachher messen) → gleicher Speicherweg (7–9).

Fehleranzeige: jede `ok:false`-Meldung als rote Box mit Klartext + „Was jetzt?“-Hinweis aus Python (z. B. „Es wurde nichts dauerhaft gespeichert …“). Dialog-Schließen/ESC in RAM-verändertem Zustand → Rückfrage „Abbrechen? Der alte Zustand wird zurückgespielt.“ → `abbrechen`.

### 6.3 Messung in JS
- Datenquelle: `zustand.aktuellesN.sticks.l/r.xRoh/yRoh` (Rohwerte, ohne Deadzone; aus `normalisiere`). Sammeln im bestehenden `tick` (keine zweite rAF-Schleife): Funktion `kalibMessTick(n, ts)` aufrufen, wenn Assistent offen.
- Mitte: Punkte sammeln, solange Phase aktiv (1,5 s). Umfang: `r = hypot(x,y)`, Sektor `floor(((atan2(y,x)+2π) % 2π) / (π/18))`, Maximum je Sektor.
- Im Mock-Modus (`GT_NATIV.kalibMock`) und ohne echtes Pad: synthetische Werte (vorher: Versatz 0,07 + Rauschen, Umfang 0,92; nachher: Versatz 0,01, Umfang 1,0), damit der ganze Ablauf ohne Hardware durchklickbar ist.
- Hinweis im Dialog: „Fenster muss im Vordergrund bleiben, sonst kommen keine Stick-Daten.“
- Während Dialog offen: `vibSchwach/vibStark/vibBeide/vibTrigger` deaktivieren.
- Test-Hook erweitern: `window.__gt.kalib = { sektorIndex, … }` (reine Hilfsfunktionen).

### 6.4 Hilfe-Text
Im bestehenden Hilfe-Dialog kurzen Absatz „Sticks kalibrieren“ ergänzen (nur DualSense per USB; Probelauf; Sicherung; Xbox/8BitDo/Manba nicht möglich).

---

## 7. Tests (ohne Hardware) – `tests/test_kalibrierung.py` (unittest)

Globaler Schutz im Test-Modul: `os.open` per `mock.patch` so umleiten, dass jeder Pfad mit `/dev/hidraw` eine `AssertionError` wirft (Beweis: kein echtes Gerät wird angefasst). Sicherungsordner immer `tempfile.TemporaryDirectory()`.

1. **ioctl-Konstanten:** `HIDIOCGRAWINFO == 0x80084803`, `HIDIOCGFEATURE(64) == 0xC0404807`, `HIDIOCSFEATURE(64) == 0xC0404806`, `HIDIOCSFEATURE(10) == 0xC00A4806`.
2. **Deskriptor-Parser:** synthetischer Deskriptor (im Test als Bytes gebaut) mit IDs 0x80 (8 bit × 63), 0x82 (8 × 9), Input-Report dazwischen → `{0x80:63, 0x82:9}`; Push/Pop; Long Item. Optional zusätzlich Fixture aus `/sys/class/hidraw/hidraw9/device/report_descriptor` (passiv kopiert nach `tests/daten/ds5_bt_deskriptor.bin`, nur wenn vorhanden; erwartete Werte siehe Abschnitt 1).
3. **Gerätesuche** mit Fake-sysfs (wie `test_akku.py`): DS5 USB → unterstützt; DS5 BT → `nur_usb`; 054c:0df2 → `gesperrt_edge`; 054c:09cc → `gesperrt_ds4`; 045e:0b12 und 2dc8:3106 → `nicht_unterstuetzt`; Tastatur/Maus → nicht in Liste oder `nicht_unterstuetzt`; zwei DS5 USB → `vorbereiten` meldet Fehler.
4. **Glücklicher Ablauf (Mock):** vorbereiten → messung vorher → mitte_start → 4× probe → mitte_ende → umfang_start → umfang_ende → messung nachher (gute Werte) → dauerhaft_speichern → `mock.simuliere_neustart()` → nachpruefen ok. Prüfen: exakte Befehlsfolge in `mock.verlauf`; `nv_entsperren` kommt **genau einmal** und **nur** direkt vor `nv_sperren` im Speicherschritt; `flash_werte` == neue Werte; Sicherungsdateien `vor-kalibrierung`, `nach-probelauf`, `nach-speichern` existieren.
5. **Sicherung vor erstem RAM-Befehl:** Hook `vor_befehl("mitte_start")` prüft, dass `vor-kalibrierung`-Datei existiert und gültiges JSON mit 12 Werten ist.
6. **Fehler in jedem R-Schritt** (Parametrisierung per Schleife über `mitte_start, mitte_probe, mitte_ende, umfang_start, umfang_ende`, falscher Code bzw. `OSError`): Zustand → FEHLER/LEER, `ram_werte` == Sicherung, `nv_entsperren` nie im Verlauf, `flash_werte` unverändert.
7. **NV-Startzustände:** „entsperrt“ → `nv_sperren` wird gesendet, danach normal; Sperren schlägt fehl → Abbruch vor jedem R-Befehl; „neustart“ → Abbruch.
8. **Klon / Edge / falscher Bus:** `klon=True`, `edge=True`, `bus=5` → `vorbereiten` lehnt ab, keine R-Befehle im Verlauf.
9. **Identitätswechsel:** `mac_wechsel_nach` vor dem Speichern → `dauerhaft_speichern` lehnt ab, kein `nv_entsperren`.
10. **Bestätigung:** `dauerhaft_speichern` ohne / mit falschem Bestätigungstext → abgelehnt; in Zustand PROBELAUF (ohne Nachher-Messung) → abgelehnt; Bewertung „nicht bestanden“ → abgelehnt.
11. **Zustandsautomat:** Schritte überspringen (z. B. `umfang_start` aus BEREIT, `mitte_ende` nach 2 Proben) → abgelehnt, Gerät unverändert.
12. **Whitelist:** `DualSenseProtokoll._pruefe_erlaubt` mit `0x80 [1,1]`, `0xA0 …`, `0xF0 …`, `0x82 [9,9,9]`, Finetune mit 23 Bytes → `VerbotenerBefehl`.
13. **Plausibilität:** gute Messung → bestanden; Versatz 0,1 → nicht bestanden; fehlender Sektor → „nicht vollständig“; nachher schlechter als vorher → nicht bestanden; Finetune alle gleich / mit 0 / 60 % Abweichung → nicht bestanden; 25 % → Warnung.
14. **Sicherungsdateien:** Dateiname-Schema, Rechte 0600, Ordner 0700, atomar (keine `.tmp`-Reste), `liste_sicherungen` filtert nach MAC, ignoriert kaputte Datei; `wiederherstellen_probe` mit fremder MAC oder Pfad außerhalb (`../x.json`) → abgelehnt.
15. **Wiederherstellung (Mock):** Probe → RAM == Sicherungswerte; verwerfen → RAM == Zustand davor; speichern → flash == Sicherungswerte.
16. **Zeitlimit / Abbrechen:** `abbrechen()` in UMFANG → RAM zurückgesetzt. (Zeitlimit mit injizierbarer Uhr `zeit_fn` testen, kein echtes Warten.)

Ausführen: `python3 -m unittest discover -s ~/GamepadTest/tests -v` (inkl. `test_akku.py`, muss weiter grün sein).

### 7.1 Smoke-Test Fenster (Worker darf)
`QT_QPA_PLATFORM=offscreen timeout 20 /usr/bin/python3 gamepadtest.py --kalib-mock --akku-mock --debug` → keine Tracebacks/JS-Fehler. Für einen automatischen Durchlauf im Debug-Modus darf der Worker einen temporären Test-Hook nutzen (z. B. Umgebungsvariable `GT_KALIB_SELBSTTEST=1`, die nach Laden per `runJavaScript` den Mock-Ablauf `geraete → vorbereiten` anstößt und die Pushes auf stderr loggt). **Nur mit `--kalib-mock`**; ohne Mock-Flag muss der Selbsttest verweigert werden.

---

## 8. Umsetzungsreihenfolge (Worker)

1. `kalibrierung.py`: Konstanten, ioctl, Deskriptor-Parser, `finde_geraete`, CLI `--liste` → Tests 1–3 grün. `python3 kalibrierung.py --liste` real ausführen (nur sysfs; erwartet: DualSense als `nur_usb`, solange per BT).
2. `MockDualSense` + `DualSenseProtokoll` + Whitelist → Test 12.
3. Sicherung + Plausibilität → Tests 13–14.
4. `KalibrierSitzung` (Automat, Abbruch/Zurücksetzen, Speichern, Nachprüfen, Wiederherstellen) → Tests 4–11, 15–16. `python3 kalibrierung.py --mock-durchlauf` ausführen.
5. `HidrawTransport` schreiben (**nicht ausführen**; nur durch Tests mit gemocktem `os.open`/`fcntl.ioctl` abdecken: korrekte Pufferlänge, ID-Byte, Auffüllen mit Nullen, Fehlerweitergabe).
6. `gamepadtest.py`: Flag, Brücke, qwebchannel-Injektion, Push, closeEvent → Smoke-Test 7.1.
7. `index.html`: Knopf, Dialog, Schritte, Messung im `tick`, Mock-Messdaten, Sicherungs-Reiter, Hilfe-Text, Version auf v3. Im Programm mit `--kalib-mock` komplett durchklicken (Offscreen + Debug-Log genügt). Gegenprobe: `index.html` im normalen Browser → kein Kalibrier-Knopf, keine Fehler.
8. `gamepadtest.desktop`: Aktion „Kalibrier-Testmodus (ohne Controller)“ (`Exec=… --kalib-mock`); `installieren.sh` erneut ausführen (idempotent).
9. `LIESMICH.md`: Abschnitt „Sticks kalibrieren“ (Laiensprache: nur DualSense per USB, Steam schließen, Probelauf, Sicherungen unter `~/.local/share/gamepadtest/kalibrier-backup/`, Notfall: Controller 10 s PS-Taste → aus, wieder an; andere Controller nicht möglich).
10. Nicht tun: echte Hardware öffnen; `--info` ausführen; Pakete installieren; `PLAN_v1_web.md`/`PLAN_v2_akku.md` ändern; Code aus dualshock-tools kopieren.

Konventionen: deutsche Bezeichner/Kommentare/Docstrings; `# UNSICHER:`-Kommentare an allen Stellen aus 2.5; Python nur Standardbibliothek + PySide6.

---

## 9. Abnahmeliste

### Teil A – ohne Hardware (Worker)
- [ ] `python3 -m unittest discover -s ~/GamepadTest/tests -v` → alle Tests grün (Akku + Kalibrierung), Test-Schutz gegen `/dev/hidraw` aktiv.
- [ ] `python3 kalibrierung.py --liste` → JSON; DualSense erscheint (per BT als „bitte per USB“), Tastatur/Maus als nicht unterstützt oder gar nicht.
- [ ] `python3 kalibrierung.py --mock-durchlauf` → kompletter Ablauf inkl. „dauerhaft bestätigt“, Verlauf zeigt `nv_entsperren` genau einmal direkt vor `nv_sperren`.
- [ ] Offscreen-Smoke-Test 7.1 ohne Tracebacks/JS-Fehler.
- [ ] `grep -n "0xa0\|0xA0\|\[1, *1\]" kalibrierung.py` findet keinen sendbaren Reset-/DS4-Befehl (nur in Verbotsliste/Kommentar).
- [ ] Browser-Gegenprobe: `index.html` ohne Programm → kein Kalibrier-Knopf, alles wie v2.
- [ ] Desktop-Aktion „Kalibrier-Testmodus“ vorhanden; Mock-Ablauf im Fenster durchklickbar (Schritte 1–9 + Wiederherstellen).

### Teil B – mit Hardware (NUR der Nutzer, in dieser Reihenfolge)
1. [ ] Steam schließen. DualSense **per USB-Kabel** anstecken. `python3 ~/GamepadTest/kalibrierung.py --liste` → DualSense „unterstützt“, Bus USB.
2. [ ] `python3 ~/GamepadTest/kalibrierung.py --info` (nur lesen) → Firmware-Datum, MAC, Seriennummer, Speicherstatus „gesperrt“, 12 Kalibrierwerte. Bei Fehlern hier **aufhören** und Ausgabe melden.
3. [ ] Programm starten → „Sticks kalibrieren“ → Schritt 1–2: Sicherungsdatei liegt in `~/.local/share/gamepadtest/kalibrier-backup/`.
4. [ ] Schritte 3–6 durchführen (Probelauf). Vorschau zeigt plausible Vorher/Nachher-Werte; Sticks im Hauptfenster verhalten sich besser.
5. [ ] **Erst „Verwerfen“ testen:** Werte gehen auf Vorher zurück (Nachher-Messung wiederholen → ähnlich wie Vorher).
6. [ ] **Probelauf-Test ohne Speichern:** erneut kalibrieren, NICHT speichern, Programm schließen, Controller ausschalten (PS-Taste 10 s) und wieder an → alter Zustand (zeigt, dass Probelauf wirklich nur temporär ist).
7. [ ] Erneut kalibrieren → „Dauerhaft speichern“ mit Bestätigung → Meldung „gespeichert“.
8. [ ] Controller ausschalten, wieder einschalten (USB) → „Nachprüfen“ → „dauerhaft bestätigt“. Sticks auch an PS5/anderem PC oder nach Neustart gut.
9. [ ] Wiederherstellen testen: „Sicherungen“ → Datei `vor-kalibrierung` → probeweise zurückspielen → Werte wie ursprünglich → wieder verwerfen (oder bewusst speichern).
10. [ ] Fehlerfall: während Schritt 5 (Umfang) Dialog per ESC abbrechen → Meldung „alter Zustand zurückgespielt“.
11. [ ] DualSense per Bluetooth → Assistent verweigert mit „Bitte per USB-Kabel“. Anderer Controller (Xbox/8BitDo) → „nicht möglich“ mit Begründung.
12. [ ] Protokolldatei `protokoll_<zeit>.log` vorhanden, enthält Hex-Verlauf.

---

## 10. Bekannte Grenzen (in LIESMICH/Hilfe)
- Nur original DualSense (PS5) per USB. DualSense Edge, PS4, Xbox, 8BitDo, Manba: keine Kalibrierung in diesem Programm (Gründe Abschnitt 0).
- Verfahren ist inoffiziell (wie bei bekannten Community-Werkzeugen), nicht von Sony freigegeben; neue Firmware kann es verhindern → Programm bricht dann sicher ab.
- Kalibrierung behebt Versatz/Umfang, **keinen** mechanischen Verschleiß (starkes Stick-Drift durch abgenutzte Potentiometer kommt wieder).
- Steam muss während der Kalibrierung geschlossen sein; Fenster muss im Vordergrund sein (Stick-Daten).
