#!/usr/bin/env bash
# Entfernt die installierten Starter-Dateien (das Projekt bleibt erhalten).
rm -f "$HOME/.local/bin/gamepadtest" "$HOME/.local/share/applications/gamepadtest.desktop" \
      "$HOME/.local/share/icons/hicolor/scalable/apps/gamepadtest.svg" "$HOME/Schreibtisch/Gamepad-Test.desktop"
kbuildsycoca6 2>/dev/null || true
echo "Gamepad-Test wurde entfernt."
