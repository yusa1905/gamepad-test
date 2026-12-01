# PLAN – GamepadTest (Matrix-Controller-Tester)

Stand: 2026-12-01 · Autor: Advisor (Opus) · Umsetzung: Worker (Sonnet)

Ziel: **eine einzige Datei `~/GamepadTest/index.html`** (HTML + CSS + JS inline), ohne Build, ohne CDN, ohne externe Fonts/Bilder. Öffnen per Doppelklick (file://) oder `python3 -m http.server` auf localhost. Alle UI-Texte und Code-Kommentare auf **Deutsch**.

---

## 1. Dateistruktur

```
~/GamepadTest/
├── PLAN.md        (dieser Plan)
└── index.html     (komplette App)
```

Gliederung innerhalb von `index.html` (in dieser Reihenfolge, jeweils mit Abschnitts-Kommentar `/* ===== 1. KONSTANTEN ===== */` usw.):

1. `<head>`: Meta (charset UTF-8, viewport), `<title>GamepadTest – Matrix</title>`, `<style>` (komplettes CSS)
2. `<body>`: statisches Grundgerüst (Header, Hauptbereich, Seitenpanels, Overlay, Canvas für Regen)
3. `<script>` (kein Modul nötig, `"use strict"` in IIFE) mit den Abschnitten:
   1. Konstanten & Einstellungen (Farben, Log-Limit, Deadzone-Default)
   2. Profil-Datenbank (`PROFILE`)
   3. Erkennung (`erkenneProfil(gamepad)`, VID/PID-Parser)
   4. Normalisierung (`normalisiere(gamepad, profil)` → einheitlicher Zustand)
   5. SVG-Generator (`baueControllerSvg(profil)`)
   6. Renderer (Diagramm, Sticks, Trigger, Matrix-Tabelle, Telemetrie)
   7. Input-Log
   8. Demo-Modus (Simulator)
   9. Matrix-Regen (Canvas)
   10. UI-Verdrahtung (Overlay, Switcher, Toggles, Slider, localStorage)
   11. Haupt-Loop (`requestAnimationFrame`) & Start

---

## 2. Visueller Stil

- CSS-Variablen in `:root`:
  `--gruen:#00FF41; --gruen-dunkel:#008F11; --gruen-schwach:rgba(0,255,65,.15); --bg:#050A05; --panel:#0A140A; --warn:#FFD400; --fehler:#FF3B3B;`
- Schrift: `font-family: "Fira Code","JetBrains Mono","DejaVu Sans Mono",Consolas,monospace;` (nur lokale Fonts).
- Scanlines: `body::after` fixed, `pointer-events:none`, `background: repeating-linear-gradient(to bottom, rgba(0,0,0,.25) 0 1px, transparent 1px 3px)`, z-index über allem, plus leichte Vignette (radial-gradient).
- Glow: Klasse `.aktiv` auf SVG-Elementen → `fill: var(--gruen); filter: drop-shadow(0 0 6px #00FF41) drop-shadow(0 0 12px #00FF41);` Ruhezustand: `fill: transparent; stroke: var(--gruen-dunkel)`.
- Analoge Werte (Trigger, Druck) zusätzlich über `fill-opacity`/Füllbalken visualisieren, nicht nur an/aus.
- Panels mit 1px-Rahmen `--gruen-dunkel`, Titelzeile im Stil `> TELEMETRIE_` mit blinkendem Cursor (CSS-Animation).
- Matrix-Regen: `<canvas id="regen">` fixed hinter allem, Opazität ~0.12–0.18, Zeichen Katakana + Ziffern, ~20 FPS gedrosselt (eigener Zeitstempel-Check im selben rAF, nicht eigener Loop). Toggle in Kopfzeile, Zustand in `localStorage`. `prefers-reduced-motion: reduce` → standardmäßig aus.
- Responsive: ab < 1000 px Panels untereinander (CSS Grid → 1 Spalte).

---

## 3. UI-Layout

```
┌──────────────────────────────────────────────────────────────────────────┐
│ HEADER: "> GAMEPAD_TEST v1"  [Controller: #0 ▾] [Profil: PS5 ▾]          │
│         [Auto-Profil ☑] [Demo ▶] [Matrix-Regen ☑] [? Hilfe]             │
├───────────────────────────────────────────────┬──────────────────────────┤
│ STATUSZEILE (Verbindungsstatus / Hinweis)     │                          │
├───────────────────────────────────────────────┤  TELEMETRIE              │
│                                               │  id, index, mapping,     │
│         SVG-CONTROLLER-DIAGRAMM               │  Buttons/Achsen, Hz/FPS, │
│   (Tasten leuchten, Trigger-Füllung,          │  timestamp, connected    │
│    Stick-Punkte bewegen sich)                 │  [Vibration testen]      │
│                                               ├──────────────────────────┤
├───────────────┬───────────────┬───────────────┤  INPUT-LOG               │
│ STICK LINKS   │ STICK RECHTS  │ TRIGGER L/R   │  (neueste oben, max 200) │
│ Canvas/SVG    │               │ Balken 0-100% │  [Log leeren]            │
│ X/Y, Betrag   │               │ + digital     │                          │
│ Drift-Anzeige │               │ Roh-Wert      │                          │
│ Deadzone-Sl.  │               │               │                          │
├───────────────┴───────────────┴───────────────┴──────────────────────────┤
│ ROH-MATRIX: Buttons B0..Bn (Kachel: Index, Name lt. Profil, Wert 0.00)  │
│             Achsen A0..An (Balken -1..1, Wert, Zuordnung / "unbekannt") │
└──────────────────────────────────────────────────────────────────────────┘
OVERLAY (Start): Profil-Kacheln + "Automatisch erkennen" + "Demo ansehen"
```

- **Start-Overlay**: Vollbild, halbtransparent, Titel in Matrix-Optik, 7 Kacheln (Profile) + Hinweis „Taste am Controller drücken, um ihn zu aktivieren“. Wird ein Controller erkannt während Overlay offen ist → vorgeschlagenes Profil hervorheben (pulsierender Rahmen + Text „Erkannt: …“). Overlay schließt bei Klick auf Kachel, Esc, oder Klick „Auto“. Letzte Wahl in `localStorage` (`gt.profil`, `gt.autoProfil`); beim nächsten Start Overlay trotzdem zeigen, aber letzte Wahl vorselektiert (einfach per Enter bestätigen).
- **Controller-Switcher** (`<select>`): listet alle verbundenen Pads `#index – id (gekürzt)`; leer → „kein Controller“. Bei nur einem Pad automatisch dieses.
- **Profil-Switcher** (`<select>`): alle 7 Profile; manuelle Wahl setzt `autoProfil=false`. Checkbox „Auto-Profil“ wieder aktivieren → erneute Erkennung.
- **Statuszeile**: zeigt Zustände (siehe Abschnitt 9) in Matrix-Schreibmaschinen-Effekt (optional, einfach halten).
- **Hilfe-Dialog** (`<dialog>`): Browser-Hinweise (Abschnitt 10).

---

## 4. Datenmodell der Profile

### 4.1 Logische Steuerelemente (einheitliche Schlüssel)

Alle Profile verwenden dieselben **logischen IDs**; nur Beschriftung, Form und Index-Zuordnung unterscheiden sich:

```
face_s (unten), face_e (rechts), face_w (links), face_n (oben)
lb, rb, lt, rt, select, start, l3, r3,
dpad_up, dpad_down, dpad_left, dpad_right,
home, extra1 (Touchpad-Klick / Share-Taste Series / Capture), extra2 (Mic / Star / weitere)
stick_l (x,y), stick_r (x,y)
```

### 4.2 Profil-Struktur (Snippet)

```js
const PROFILE = {
  ps5: {
    name: "PS5 (DualSense)",
    familie: "playstation",            // steuert SVG-Form-Variante
    erkennung: { vid: ["054c"], pid: ["0ce6","0df2"], namen: [/dualsense/i] },
    labels: { face_s:"✕", face_e:"○", face_w:"□", face_n:"△",
              lb:"L1", rb:"R1", lt:"L2", rt:"R2",
              select:"Create", start:"Options", home:"PS",
              extra1:"Touchpad", extra2:"Mic", l3:"L3", r3:"R3" },
    farben: { face_s:"#7FB2FF", face_e:"#FF6B6B", face_w:"#FF8AD8", face_n:"#40E0C0" }, // nur dezente Akzente in Labels, Grundfarbe bleibt grün
    // Standard-Mapping (gamepad.mapping === "standard")
    standard: STANDARD_MAPPING_PLUS({ extra1: 17, extra2: 18 }),
    // Fallback für mapping === "" (z.B. Firefox/Linux, HID roh)
    roh: {
      buttons: { face_w:0, face_s:1, face_e:2, face_n:3, lb:4, rb:5, lt:6, rt:7,
                 select:8, start:9, l3:10, r3:11, home:12, extra1:13 },
      achsen:  { lx:0, ly:1, rx:2, ry:5, lt:3, rt:4 },
      dpad:    { typ:"achsenpaar", x:6, y:7 }   // oder {typ:"hat", achse:9}
    }
  },
  ...
};
```

`STANDARD_MAPPING` (W3C, gilt für alle Profile wenn `mapping==="standard"`):

| Index | logisch | Index | logisch |
|---|---|---|---|
| B0 | face_s | B9 | start |
| B1 | face_e | B10 | l3 |
| B2 | face_w | B11 | r3 |
| B3 | face_n | B12 | dpad_up |
| B4 | lb | B13 | dpad_down |
| B5 | rb | B14 | dpad_left |
| B6 | lt (analog .value) | B15 | dpad_right |
| B7 | rt (analog .value) | B16 | home |
| B8 | select | B17+ | profilspezifisch (extra1/2) |
| A0/A1 | stick_l x/y | A2/A3 | stick_r x/y |

### 4.3 Die 7 Profile (Labels + Erkennung + Besonderheiten)

| Schlüssel | Name | VID / PID (hex) | Namens-Regex | Labels Face (S/E/W/N) | System | Extra |
|---|---|---|---|---|---|---|
| `ps4` | PS4 (DualShock 4) | 054c / 05c4, 09cc, 0ba0 | `/dualshock\|wireless controller/i` + Sony-VID | ✕ ○ □ △ | Share / Options / PS | B17 Touchpad |
| `ps5` | PS5 (DualSense) | 054c / 0ce6, 0df2 (Edge) | `/dualsense/i` | ✕ ○ □ △ | Create / Options / PS | B17 Touchpad, B18 Mic (falls vorhanden) |
| `xboxsx` | Xbox Series X/S | 045e / 0b12, 0b13, 0b20, 0b21, 02ea, 02dd, 02d1 | `/xbox (series\|one\|wireless)/i` | A B X Y | View / Menu / Xbox | B16/B17 Share-Taste (Series), sonst ignorieren |
| `xbox360` | Xbox 360 | 045e / 028e, 028f, 0719 | `/xbox 360\|x360\|xinput/i` | A B X Y | Back / Start / Guide | – |
| `manba` | Manba One | VID unbekannt/variabel → primär Namens-Regex | `/manba/i` | A B X Y (Standard), Hinweis: Controller-Modus (X-Input/Switch/PS) bestimmt Belegung | Select / Start / Home | B17 Capture / Turbo (als „Zusatz“ anzeigen) |
| `8bitdo` | 8BitDo (Ultimate / Pro 2 / SN30) | 2dc8 / beliebig | `/8bitdo\|8bit ?do/i` | **Nintendo-Layout**: B (unten) A (rechts) Y (links) X (oben) – Hinweis-Text: „Im X-Input-Modus wie Xbox“ | − / + / Home | Star/Heart (B17), Back-Paddles P1/P2 falls Indices > 17 vorhanden |
| `generisch` | Generisch / Auto | – | Fallback | „S/O/W/N“ bzw. Btn-Index | Select / Start / Home | alle Extra-Buttons nur in Matrix |

Hinweis für Worker: Manba-One- und 8BitDo-Geräte melden sich oft als Xbox-360-Pad (045e:028e). Daher **Namens-Regex vor VID/PID prüfen** (Name ist spezifischer), danach VID/PID, danach `mapping==="standard"` → `generisch`. Der Vorschlag ist nur ein Vorschlag; manueller Wechsel jederzeit.

Bekannte Unsicherheit: Die PID-Listen sind nicht vollständig. Fallback nur über VID: 054c mit unbekannter PID → `ps5`; 045e mit unbekannter PID → `xboxsx`; 2dc8 → `8bitdo`. `ps4` nur bei explizit gelisteter PID.

### 4.4 Formen für das SVG je Familie

`familie` ∈ `playstation` | `xbox` | `nintendo` (8BitDo) | `generisch`:
- `playstation`: symmetrische Sticks unten mittig, D-Pad links oben, Touchpad-Rechteck mittig oben, PS-Logo-Kreis darunter.
- `xbox`: linker Stick oben links, D-Pad unten links, rechter Stick unten rechts (asymmetrisch), Xbox-Kreis oben mittig.
- `nintendo`: wie xbox-Asymmetrie (Pro 2) bzw. ohne Sticks (SN30 → Sticks werden trotzdem gezeichnet, aber Hinweis „ggf. nicht vorhanden“).
- `generisch`: playstation-Layout ohne Touchpad, neutrale Labels.

Positionen als Tabelle je Familie: `LAYOUT[familie] = { face_s:{x,y,r}, dpad:{x,y}, stick_l:{x,y}, ... }` in einer viewBox `0 0 800 500`. Ein generischer Gehäuse-Pfad pro Familie (einfacher `path` mit Bézier-Griffen, nur Umriss in `--gruen-dunkel`).

---

## 5. Erkennung & Verwaltung mehrerer Controller

### 5.1 VID/PID-Parser
Zwei Formate abdecken:
- Chrome: `"DualSense Wireless Controller (STANDARD GAMEPAD Vendor: 054c Product: 0ce6)"` → Regex `/Vendor:\s*([0-9a-f]{4}).*Product:\s*([0-9a-f]{4})/i`
- Firefox: `"054c-0ce6-Sony Interactive Entertainment Wireless Controller"` → Regex `/^([0-9a-f]{1,4})-([0-9a-f]{1,4})-/i`, auf 4 Stellen mit führenden Nullen auffüllen.
- Sonst: `vid=null,pid=null`, nur Namens-Regex.

### 5.2 Ablauf
- `window.addEventListener("gamepadconnected", e => …)`: Pad in `zustand.pads` aufnehmen, Log-Eintrag „Controller #i verbunden: id“, wenn kein aktives Pad → dieses aktiv; wenn `autoProfil` → `erkenneProfil` und umschalten; Overlay-Vorschlag aktualisieren; Demo-Modus automatisch beenden (mit Log-Eintrag).
- `gamepaddisconnected`: entfernen, Log, ggf. auf nächstes Pad wechseln oder Status „kein Controller“.
- **Zusätzlich Polling-Erkennung** im Loop: `navigator.getGamepads()` jedes Frame lesen; wenn ein Pad auftaucht, für das kein Event kam (Chrome-Eigenheiten, Seite schon offen beim Einstecken), genauso behandeln. Events nicht als einzige Quelle verlassen.
- **Wichtig**: Gamepad-Objekte in Chrome sind Snapshots → jedes Frame neu per `navigator.getGamepads()[index]` holen, keine Referenz cachen.
- `getGamepads()` kann `null`-Einträge und Lücken enthalten → filtern.

---

## 6. Normalisierung (Kern-Logik)

`normalisiere(gp, profil, einstellungen)` liefert:

```js
{
  tasten: { face_s:{gedrueckt:true, wert:1}, lt:{gedrueckt:false, wert:0.42}, ... },
  sticks: { l:{x, y, xRoh, yRoh, betrag, inDeadzone}, r:{…} },
  trigger:{ l:{wert:0..1, roh, digital:bool, quelle:"button"|"achse"}, r:{…} },
  dpad:   { up, down, left, right },
  zuordnung: { buttons: Map(index→logischId), achsen: Map(index→logischId) } // für Roh-Matrix
}
```

Regeln:
1. **Mapping-Wahl**: `gp.mapping === "standard"` → `STANDARD_MAPPING` + Profil-Extras. Sonst `profil.roh`; wenn Profil kein `roh` hat → `generisch.roh` (identisch zur Standard-Belegung, aber D-Pad-Erkennung heuristisch, siehe 4).
2. **Index-Absicherung**: Jeder Zugriff `gp.buttons[i]` / `gp.axes[i]` mit Existenzprüfung (`undefined` → Taste als „n/v“ markieren, nicht crashen).
3. **Trigger**:
   - Quelle Button (`standard`): `wert = button.value`, `digital = button.pressed`.
   - Quelle Achse: Rohwert in −1..1. Normalisierung `wert = (roh + 1) / 2`.
   - **Ruhewert-Edge-Case**: Viele Treiber melden vor der ersten Bewegung `0` statt `−1` (→ fälschlich 50 %). Lösung: pro Trigger-Achse Flag `kalibriert=false`; solange Rohwert exakt `0` und nie ≠0 gesehen → als 0 % anzeigen; sobald ein Wert < −0.5 gesehen → Modus „−1..1“; sieht man nur Werte ≥ 0 (Achse 0..1) → Modus „0..1“, `wert = roh`. Modus pro Pad+Achse in `kalibrierung` speichern, Reset-Knopf „Kalibrierung zurücksetzen“.
   - Digitaler Klick: `button.pressed` falls vorhanden, sonst `wert > 0.5` (Schwelle konfigurierbar, Default 0.5). Separat Anzeige „Voll durchgedrückt“ bei `wert >= 0.98`.
   - Optional (nice-to-have): Mini-Kurven-Plot (letzte 2 s Verlauf) pro Trigger → zeigt Trigger-Kurve/Linearität.
4. **D-Pad-Varianten** (`dpad.typ`):
   - `"buttons"` (Standard 12–15).
   - `"achsenpaar"`: x/y-Achse, Schwelle ±0.5.
   - `"hat"`: einzelne Achse (häufig Index 9) mit 8 Richtungen + Neutral. Dekodierung: `schritt = Math.round((wert + 1) / (2/7))` → 0=hoch,1=hoch-rechts,2=rechts,3=runter-rechts,4=runter,5=runter-links,6=links,7=hoch-links; `wert > 1.05` (z.B. 1.2857 oder 3.28) oder `< -1.05` → neutral.
   - **Heuristik** im generischen Fallback: wenn keine Buttons 12–15 existieren und eine Achse dauerhaft ≈1.2857 ruht → als Hat einstufen (Hinweis in Telemetrie „D-Pad: Hat-Achse A9 erkannt“).
5. **Sticks & Deadzone**:
   - Y-Achse: Gamepad API liefert oben = −1 → im SVG direkt verwendbar (SVG-y nach unten).
   - **Radiale Deadzone** (nicht achsweise): `betrag = hypot(x,y)`; `betrag < dz` → (0,0); sonst skaliert `(betrag-dz)/(1-dz)` in gleiche Richtung, auf 1 begrenzen. Roh- **und** gefilterte Werte anzeigen.
   - Deadzone-Slider 0.00–0.30 (Default 0.08) je Stick getrennt, in `localStorage`.
   - **Drift-Indikator**: Ruhe-Erkennung = Betrag < 0.35 und Änderung zwischen Frames < 0.01 für ≥ 1 s → gleitender Mittelwert (EMA) des Ruhe-Rohbetrags. Anzeige: „Drift: 0.043“ + Ampel: < 0.05 grün „OK“, 0.05–0.12 gelb „leicht“, > 0.12 rot „stark – Deadzone erhöhen“. Zusätzlich Empfehlung „empfohlene Deadzone ≥ drift + 0.02“. Rohpunkt im Stick-Feld als kleiner Hohlkreis, gefilterter als gefüllter Punkt, Deadzone als gestrichelter Kreis.
   - Optional: Spur (letzte ~60 Positionen, verblassend) → Rundlauf-/Zirkularitätstest; Max-Betrag-Anzeige pro Richtung (Knopf „Kreis-Test zurücksetzen“).
6. **Unbekannte Sondertasten**: Alle Indices, die nicht in der Zuordnung vorkommen, in Roh-Matrix als „Zusatz Bn (unbekannt)“ / „Achse An (unbekannt)“ anzeigen und trotzdem loggen.

---

## 7. Render-Loop

Ein einziger `requestAnimationFrame`-Loop `tick(ts)`:

```
tick(ts):
  frameZeit messen → FPS (EMA)
  pads = getGamepads() gefiltert; Hot-Plug-Abgleich (5.2)
  quelle = demoAktiv ? demo.erzeuge(ts) : pads[aktiverIndex]
  if quelle:
     if quelle.timestamp != letzterTimestamp → updateZähler++ (für Polling-Rate)
     n = normalisiere(quelle, profil, einstellungen)
     diff gegen vorherigen Zustand → Log-Einträge (nur Flanken)
     renderDiagramm(n); renderSticks(n); renderTrigger(n)
     renderMatrix(quelle, n)   // nur geänderte Zellen anfassen
  renderTelemetrie() max. 4×/s (gedrosselt)
  regen.zeichne(ts) wenn aktiv und ≥ 50 ms seit letztem Frame
  requestAnimationFrame(tick)
```

Performance-Regeln:
- **DOM einmalig aufbauen** (bei Profil-/Pad-Wechsel), Element-Referenzen in Maps cachen; im Loop nur `classList.toggle`, `setAttribute`, `textContent` ändern – und nur wenn sich Wert geändert hat (Vergleich mit Cache, Zahlen auf 2 Nachkommastellen gerundet vergleichen).
- **Polling-Rate**: Anzahl unterschiedlicher `gamepad.timestamp`-Werte pro Sekunde = „Eingabe-Updates/s“ (zeigt echte Controller-Rate bis max. Bildwiederholrate). Getrennt davon „Render-FPS“. Hinweis-Text: rAF begrenzt auf Monitor-Hz; Firefox liefert teils `timestamp` 0/konstant → dann „n/v“.
- Hintergrund-Tab: rAF pausiert → kein Problem, beim Zurückkehren Zustand neu lesen; Log-Flankenerkennung darf beim Resume keine Phantom-Events erzeugen (vorherigen Zustand bei `visibilitychange` verwerfen).

---

## 8. Input-Log, Roh-Matrix, Telemetrie, Vibration

- **Log**: Ring-Puffer max. 200 Einträge (Konstante `LOG_MAX`), neueste oben, DOM-Knoten beim Überlauf am Ende entfernen. Format: `21:16:03.412  ▼ ✕ (B0) gedrückt` / `▲ … losgelassen` / `◆ R2 analog 0.00→0.83` (Achsen-Log nur bei Überschreiten von 10%-Stufen o. Deadzone-Verlassen, um Spam zu vermeiden) / Systemmeldungen (verbunden, getrennt, Profil gewechselt, Demo an/aus). Zeit via `performance.now()` + Startzeit oder `new Date()` mit Millisekunden. Knopf „Log leeren“, Checkbox „Achsen loggen“.
- **Roh-Matrix**: Grid aus Kacheln, eine pro `gp.buttons[i]` (Index, logisches Label laut Profil oder „?“, Wert 0.00, `.aktiv` bei pressed; analoge Füllung als Hintergrund-Balken) und eine Zeile pro `gp.axes[i]` (horizontaler Balken mit Mitte bei 0, Wert ±0.000, Label). Neu aufbauen, wenn sich `buttons.length`/`axes.length` ändert.
- **Telemetrie**: `id` (voll, umbrechend), `index`, `mapping` (leer → „(kein Standard – Fallback aktiv)“ in Gelb), `connected`, Anzahl Buttons/Achsen, VID/PID, erkanntes Profil + Erkennungsgrund („Name“, „VID/PID“, „Fallback“), Eingabe-Updates/s, Render-FPS, `timestamp`, Vibration ja/nein, Browser (grob per UA), Secure Context (`window.isSecureContext`).
- **Vibration**: Wenn `gp.vibrationActuator` (Chrome) vorhanden → Buttons „Schwach“, „Stark“, „Beide 1 s“, optional „Trigger-Rumble“ nur falls `effects`/`canPlay` das hergibt (`gp.vibrationActuator.effects?.includes("trigger-rumble")`). Aufruf:
  ```js
  gp.vibrationActuator.playEffect("dual-rumble",
    { startDelay:0, duration:800, weakMagnitude:0.5, strongMagnitude:1.0 })
    .then(r => log("Vibration: " + r)).catch(e => log("Vibration fehlgeschlagen: " + e));
  ```
  Fallback (veraltet) `gp.hapticActuators?.[0]?.pulse(1, 500)` (Firefox, meist nicht aktiv). Sonst Buttons deaktiviert + Text „Vibration vom Browser nicht unterstützt“. Im Demo-Modus deaktiviert.

---

## 9. Zustände ohne Controller & Demo-Modus

- **Kein Controller**: Statuszeile + großer Hinweis über dem Diagramm im Matrix-Stil: `> KEIN SIGNAL. TASTE AM CONTROLLER DRÜCKEN_` (blinkend). Darunter kleiner Text: „Browser geben Controller erst nach einem Tastendruck frei. Fenster muss fokussiert sein.“ Diagramm bleibt sichtbar (gedimmt, Opazität 0.4) mit aktuellem Profil, damit man Layouts trotzdem ansieht. Button „Demo starten“.
- **Nach 10 s ohne Erkennung**: erweiterter Hinweis mit Checkliste (USB/Bluetooth? anderer Browser? Steam-Input schließen? Hilfe-Dialog).
- **Demo-Modus** (`demo.erzeuge(ts)` liefert ein **Fake-Gamepad-Objekt** im gleichen Format wie die echte API: `{id:"DEMO – simulierter Controller", index:-1, mapping:"standard", connected:true, timestamp:ts, buttons:[{pressed,value,touched}×18], axes:[4]}`) → dadurch läuft exakt derselbe Normalisierungs- und Render-Pfad (testet gleichzeitig die Pipeline).
  - Skript-Sequenz (Schleife ~12 s): Face-Tasten nacheinander, Schultern, Trigger als Sinus-Rampe 0→1→0, D-Pad im Kreis, Sticks fahren Kreis/Acht (Lissajous), L3/R3, Select/Start/Home, Extra-Tasten; leichter Rausch-Drift (±0.03) auf linkem Stick, um Drift-Anzeige zu demonstrieren.
  - Demo-Badge „DEMO“ blinkend in Header; Telemetrie zeigt „simuliert“.
  - Demo funktioniert mit jedem gewählten Profil (Profil-Switcher wechselt Beschriftung live).
  - Echter Controller verbunden + Taste gedrückt → Demo endet automatisch (Log-Hinweis).

---

## 10. Browser-Hinweise / Edge Cases (im Hilfe-Dialog und Code-Kommentaren)

| Thema | Verhalten / Maßnahme |
|---|---|
| Aktivierung | Pads erscheinen erst nach erster Eingabe (Fingerprinting-Schutz). Immer Hinweis „Taste drücken“. |
| Fokus | Fenster/Tab muss im Vordergrund sein; Chrome liefert im Hintergrund keine Daten. Bei `blur` Statushinweis „Fenster nicht fokussiert – Eingaben evtl. pausiert“. |
| Secure Context | Chrome & Firefox (neuere Versionen) erlauben die Gamepad API nur in sicherem Kontext. `file://` und `http://localhost` zählen als sicher → HTTPS nicht nötig. Nur bei Aufruf über LAN-IP per http funktioniert es nicht → wenn `!window.isSecureContext` oder `!("getGamepads" in navigator)` → rote Meldung mit Erklärung. |
| Chrome vs. Firefox | Chrome: meist `mapping:"standard"`, Trigger als Buttons 6/7 mit `.value`, DS4/DS5 Touchpad B17. Firefox/Linux: häufig `mapping:""`, Trigger als Achsen, D-Pad als Achsen 6/7 oder Hat → Fallback-Pfad (`roh`) und Kalibrierung. IDs in unterschiedlichen Formaten → beide Parser. |
| Steam / Treiber | Steam-Input kann Controller als virtuelles Xbox-360-Pad ausgeben → Erkennung zeigt Xbox 360; Hinweis im Hilfe-Dialog, manueller Wechsel. |
| Unterschiedliche Indices | Profil-Mapping nur als Vorschlag; Roh-Matrix zeigt immer die Wahrheit. Unbekannte Indices werden nie verworfen. |
| Trigger-Kurven | Ruhewert 0 vs −1, Achsen 0..1 vs −1..1, nicht ganz 1.0 bei Vollanschlag → Kalibrierung + 0.98-Schwelle + Verlaufsplot. |
| Drift | Radiale Deadzone, EMA-Drift, Empfehlung. |
| Fehlende Erkennung | Polling zusätzlich zu Events; `null`-Einträge; Pad-Index kann sich nach Reconnect ändern → per `id` wieder dem Pad zuordnen und Profil-Wahl beibehalten (Map `id → profil` in localStorage). |
| Mehrere gleiche Pads | Unterscheidung über `index`; Switcher zeigt `#index`. |
| Bildschirm-Sleep | Optional `navigator.wakeLock` nicht nötig – weglassen. |
| Hohe Werte NaN | Achsenwerte mit `Number.isFinite` prüfen, sonst 0. |

---

## 11. Umsetzungsreihenfolge (für den Worker)

1. **Gerüst**: `index.html` mit Head, CSS-Variablen, Grid-Layout, Scanlines, leeren Panels, Header-Controls, Overlay, Hilfe-`<dialog>`. Prüfen: Seite lädt ohne Konsolenfehler.
2. **Konstanten + `PROFILE`** (alle 7 Profile inkl. `labels`, `erkennung`, `roh`) + `STANDARD_MAPPING`.
3. **Erkennung**: VID/PID-Parser + `erkenneProfil()` (Reihenfolge Name → VID/PID → Fallback, Rückgabe `{profilKey, grund}`).
4. **Haupt-Loop + Hot-Plug** (Events + Polling), Controller-Switcher, Statuszeile „kein Signal“.
5. **Normalisierung** inkl. Trigger-Kalibrierung, D-Pad-Varianten, radialer Deadzone, Drift-EMA.
6. **SVG-Generator** je Familie (Gehäuse, Tasten mit `data-ctrl="face_s"` etc., Labels aus Profil), Renderer mit Glow-Klassen und Trigger-Füllung (`<clipPath>`/Rechteck-Höhe).
7. **Stick-Panels** (SVG: Rahmenkreis, Deadzone-Kreis, Roh-/Gefiltert-Punkt, Spur), **Trigger-Panels** (Balken, %, digital-LED, optional Verlaufsplot).
8. **Roh-Matrix** + **Input-Log** (Flankenerkennung, Ringpuffer).
9. **Telemetrie** + **Vibration**.
10. **Demo-Modus** (Fake-Gamepad durch dieselbe Pipeline).
11. **Matrix-Regen** Canvas + Toggle + reduced-motion + localStorage.
12. **Overlay-Logik** (Kacheln, Vorschlag-Highlight, Tastatur: Pfeile/Enter/Esc) + localStorage-Persistenz.
13. Feinschliff: Kommentare (deutsch), Konstanten oben, keine `console.log`-Reste außer Fehler, responsive Check.

Code-Konventionen: deutsche Bezeichner für App-Logik (`zustand`, `einstellungen`, `erkenneProfil`), API-Namen bleiben englisch. Jede Funktion mit kurzem JSDoc-Kommentar auf Deutsch. Keine externen Ressourcen (auch keine Google-Fonts, keine Icons-CDN; Symbole als Unicode oder SVG).

---

## 12. Testkriterien / Testschritte

Ohne Hardware:
- [ ] `index.html` per Doppelklick (file://) in Chrome **und** Firefox öffnen → keine Konsolenfehler, Overlay sichtbar.
- [ ] Jedes der 7 Profile im Overlay/Switcher wählbar → Diagramm und Beschriftungen wechseln korrekt (✕○□△ vs A B X Y vs Nintendo B A Y X; Share/Options/PS vs View/Menu/Xbox vs Back/Start/Guide vs −/+/Home).
- [ ] Ohne Controller: Meldung „KEIN SIGNAL – Taste am Controller drücken“, Diagramm gedimmt.
- [ ] Demo-Modus: alle Tasten leuchten nacheinander, Trigger füllen 0–100 %, Sticks bewegen sich, Log füllt sich, Matrix aktualisiert, Drift-Anzeige reagiert auf simulierten Drift; Profilwechsel während Demo funktioniert.
- [ ] Log bleibt bei 200 Einträgen begrenzt (Demo 2 min laufen lassen).
- [ ] Matrix-Regen-Toggle an/aus, Einstellung übersteht Reload.
- [ ] Fensterbreite < 1000 px → einspaltiges Layout, nichts überlappt.
- [ ] Über `python3 -m http.server 8000` → `http://localhost:8000` funktioniert ebenfalls; Aufruf über LAN-IP zeigt verständliche Secure-Context-Warnung.

Mit Hardware (soweit vorhanden):
- [ ] Controller anstecken, Taste drücken → automatisch aktiv, Profil korrekt vorgeschlagen, Erkennungsgrund in Telemetrie.
- [ ] Jede physische Taste: richtiges Element im Diagramm leuchtet + korrekter Index in Roh-Matrix + Log-Eintrag mit Zeitstempel.
- [ ] Trigger langsam drücken: Füllstand stufenlos 0–100 %, digitaler Klick ab Schwelle; in Firefox (Achsen-Trigger) Ruhewert zeigt 0 %, nicht 50 %.
- [ ] Sticks: Kreis fahren → Spur rund, Werte ±1; loslassen → Drift-Wert erscheint, Deadzone-Slider verändert gefilterten Punkt sofort.
- [ ] L3/R3 leuchten (auch Stick-Panel-Markierung).
- [ ] D-Pad in Firefox (Hat/Achsen) erkannt, Diagonalen korrekt.
- [ ] Vibration in Chrome: Knöpfe lösen Rumble aus; in Firefox deaktiviert mit Hinweis.
- [ ] Zwei Controller gleichzeitig → Switcher listet beide, Wechsel funktioniert; einen abziehen → Log „getrennt“, automatischer Wechsel.
- [ ] Controller abziehen/neu verbinden → Profil-Wahl bleibt (per id).
- [ ] Tab wechseln und zurück → keine Phantom-Log-Einträge.

Abnahme: Alle Punkte ohne Hardware müssen erfüllt sein; Hardware-Tests dokumentiert der Nutzer selbst (offene Punkte ggf. als Notiz unten in PLAN.md ergänzen).
