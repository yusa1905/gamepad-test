# Installiert GamepadTest unter Windows (ohne Administratorrechte): Python-Umgebung, Startmenü, Desktop-Symbol.
# Aufruf: Rechtsklick > "Mit PowerShell ausführen"  oder  powershell -ExecutionPolicy Bypass -File installieren.ps1
$ErrorActionPreference = "Stop"
$Projekt = $PSScriptRoot
$Venv = Join-Path $Projekt ".venv"
$Py = Join-Path $Venv "Scripts\python.exe"
$Pyw = Join-Path $Venv "Scripts\pythonw.exe"

if (-not (Test-Path $Pyw)) {
    Write-Host "Richte Python-Umgebung ein (PySide6, ca. 200 MB) ..."
    if (Get-Command py -ErrorAction SilentlyContinue) { & py -3 -m venv $Venv }
    elseif (Get-Command python -ErrorAction SilentlyContinue) { & python -m venv $Venv }
    else { Write-Error "Python 3 fehlt. Bitte von python.org installieren und erneut starten." }
}
& $Py -m pip install --disable-pip-version-check -q -r (Join-Path $Projekt "requirements.txt")
if ($LASTEXITCODE -ne 0) { Write-Error "Installation von PySide6/hidapi fehlgeschlagen." }

# Icon (.ico) aus dem SVG erzeugen
$Ico = Join-Path $Projekt "gamepadtest.ico"
$IcoSkript = @'
import sys
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtCore import Qt
app = QGuiApplication([])
r = QSvgRenderer(sys.argv[1])
img = QImage(256, 256, QImage.Format.Format_ARGB32)
img.fill(Qt.GlobalColor.transparent)
p = QPainter(img); r.render(p); p.end()
sys.exit(0 if img.save(sys.argv[2], "ICO") else 1)
'@
$IcoSkript | & $Py - (Join-Path $Projekt "gamepadtest.svg") $Ico
if ($LASTEXITCODE -ne 0) { $Ico = $null }

$Shell = New-Object -ComObject WScript.Shell
function Neue-Verknuepfung($Pfad, $Argumente, $Beschreibung) {
    $l = $Shell.CreateShortcut($Pfad)
    $l.TargetPath = $Pyw
    $l.Arguments = ("`"" + (Join-Path $Projekt "gamepadtest.py") + "`" " + $Argumente).Trim()
    $l.WorkingDirectory = $Projekt
    $l.Description = $Beschreibung
    if ($Ico) { $l.IconLocation = $Ico }
    $l.Save()
}

$Menue = Join-Path ([Environment]::GetFolderPath("Programs")) "Gamepad-Test"
New-Item -ItemType Directory -Force $Menue | Out-Null
Neue-Verknuepfung (Join-Path $Menue "Gamepad-Test.lnk") "" "Gamepad-Tester mit Akku-Anzeige und Stick-Kalibrierung"
Neue-Verknuepfung (Join-Path $Menue "Gamepad-Test (Akku-Testmodus).lnk") "--akku-mock" "Simulierte Akkus ohne Controller"
Neue-Verknuepfung (Join-Path $Menue "Gamepad-Test (Kalibrier-Testmodus).lnk") "--kalib-mock" "Kalibrier-Assistent ohne echtes Gerät"
Neue-Verknuepfung (Join-Path ([Environment]::GetFolderPath("Desktop")) "Gamepad-Test.lnk") "" "Gamepad-Test"

Write-Host "Fertig. Gamepad-Test findest du im Startmenü (Suche: Gamepad) und auf dem Desktop."
Write-Host "Im Startmenü-Ordner 'Gamepad-Test' liegen auch Akku- und Kalibrier-Testmodus (ohne Controller)."
