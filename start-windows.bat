@echo off
rem Gamepad-Test unter Windows starten. Beim ersten Start werden PySide6 und hidapi in .venv installiert.
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Erster Start: richte Python-Umgebung ein ^(PySide6, ca. 200 MB^)...
    py -3 -m venv .venv || python -m venv .venv || goto :fehler
)
".venv\Scripts\python.exe" -c "import PySide6.QtWebEngineWidgets, hid" 2>nul || (
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto :fehler
)
start "" ".venv\Scripts\pythonw.exe" gamepadtest.py %*
exit /b 0

:fehler
echo FEHLER: Python 3 von python.org installieren und erneut starten.
pause
exit /b 1
