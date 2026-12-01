#!/usr/bin/env bash
# Installiert GamepadTest als Programm (ohne sudo): Starter, Icon, Menüeintrag, Schreibtisch-Symbol.
set -euo pipefail

PROJEKT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN="$HOME/.local/bin"
APPS="$HOME/.local/share/applications"
ICONS="$HOME/.local/share/icons/hicolor/scalable/apps"
DESKTOP_DIR="$HOME/Schreibtisch"

if ! /usr/bin/python3 -c "import PySide6.QtWebEngineWidgets" 2>/dev/null; then
  echo "FEHLER: PySide6 mit WebEngine fehlt (Paket python3-pyside6). Bitte installieren, dann erneut starten." >&2
  exit 1
fi

chmod +x "$PROJEKT/gamepadtest.py"

mkdir -p "$BIN" "$APPS" "$ICONS"
cat > "$BIN/gamepadtest" <<EOS
#!/usr/bin/env bash
exec /usr/bin/python3 $PROJEKT/gamepadtest.py "\$@"
EOS
chmod +x "$BIN/gamepadtest"

cp "$PROJEKT/gamepadtest.svg" "$ICONS/gamepadtest.svg"
sed "s#@BIN@#$BIN#g" "$PROJEKT/gamepadtest.desktop" > "$APPS/gamepadtest.desktop"

if [ -d "$DESKTOP_DIR" ]; then
  ALT="$DESKTOP_DIR/Gamepad-Test.desktop"
  if [ -f "$ALT" ] && grep -q "xdg-open" "$ALT"; then
    mv "$ALT" "$PROJEKT/alt_Gamepad-Test.desktop.bak"
  fi
  sed "s#@BIN@#$BIN#g" "$PROJEKT/gamepadtest.desktop" > "$ALT"
  chmod +x "$ALT"
  gio set "$ALT" metadata::trusted true 2>/dev/null || true
fi

update-desktop-database "$APPS" 2>/dev/null || true
gtk-update-icon-cache "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
kbuildsycoca6 2>/dev/null || true

echo "Fertig. Gamepad-Test findest du im Startmenü (Suche: Gamepad) und auf dem Schreibtisch."
echo "Rechtsklick auf den Starter: Akku-Testmodus bzw. Kalibrier-Testmodus (ohne Controller)."
