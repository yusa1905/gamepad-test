# Entfernt die Verknüpfungen von GamepadTest (Windows). Programmordner, Sicherungen und .venv bleiben.
$Menue = Join-Path ([Environment]::GetFolderPath("Programs")) "Gamepad-Test"
$Desktop = Join-Path ([Environment]::GetFolderPath("Desktop")) "Gamepad-Test.lnk"
if (Test-Path $Menue) { Remove-Item -Recurse -Force $Menue }
if (Test-Path $Desktop) { Remove-Item -Force $Desktop }
Write-Host "Entfernt: Startmenü-Eintrag und Desktop-Symbol."
Write-Host "Sicherungen der Kalibrierung bleiben in $env:LOCALAPPDATA\gamepadtest\kalibrier-backup erhalten."
Write-Host "Die Python-Umgebung liegt im Programmordner (.venv) und kann mit dem Ordner gelöscht werden."
