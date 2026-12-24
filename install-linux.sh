#!/usr/bin/env bash
# Installs the Claude AutoShutdown shortcuts on Linux (GNOME / KDE / XFCE, XDG standard).
#
#   ./install-linux.sh              app-menu entry + desktop shortcut
#   ./install-linux.sh --autostart  also start at login (the program starts DISARMED)
#   ./install-linux.sh --uninstall  remove all three shortcuts
#
# The program runs from this folder: config.json, autoshutdown.log and STOP live next to
# autoshutdown.py. Nothing is copied anywhere except the .desktop files.
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NAME="claude-autoshutdown.desktop"
MENU_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"

if [[ "${1:-}" == "--uninstall" ]]; then
  rm -f "$MENU_DIR/$NAME" "$DESKTOP_DIR/$NAME" "$AUTOSTART_DIR/$NAME"
  echo "Removed shortcuts ($MENU_DIR, $DESKTOP_DIR, $AUTOSTART_DIR)."
  exit 0
fi

PYTHON="$(command -v python3 || true)"
if [[ -z "$PYTHON" ]]; then
  echo "python3 not found. Ubuntu/Debian: sudo apt install python3 python3-tk" >&2
  exit 1
fi
# The shortcut runs without a terminal: a too old Python would fail there silently.
if ! "$PYTHON" -c "import sys; sys.exit(sys.version_info < (3, 12))"; then
  echo "Python 3.12 or newer is needed; $PYTHON is $("$PYTHON" -V 2>&1)." >&2
  exit 1
fi
if ! "$PYTHON" -c "import tkinter" 2>/dev/null; then
  echo "Tkinter is missing. Ubuntu/Debian: sudo apt install python3-tk" >&2
  exit 1
fi
# Desktop Entry Spec: w Exec= cudzyslow, `, $, \ trzeba escapowac, a % to kod pola.
# Zamiast kruchego escapowania odrzucamy takie sciezki - % zamieniamy na %%.
for value in "$APP_DIR" "$PYTHON"; do
  if [[ "$value" == *[\"\`\$\\]* || "$value" == *$'\n'* ]]; then
    echo "This path has a character a .desktop shortcut cannot hold (\" \` \$ \\ or newline): $value" >&2
    echo "Move the program to a folder without these characters." >&2
    exit 1
  fi
done
EXEC_PYTHON="${PYTHON//%/%%}"
EXEC_APP="${APP_DIR//%/%%}"

if ! command -v busctl >/dev/null; then
  echo "Note: busctl (systemd) not found - the program cannot check that it may shut down." >&2
fi
if ! command -v xrdb >/dev/null; then
  echo "Note: xrdb not found (package x11-xserver-utils) - the window may be tiny on a HiDPI screen." >&2
fi

write_entry() {
  local target="$1"
  mkdir -p "$(dirname "$target")"
  cat >"$target" <<EOF
[Desktop Entry]
Type=Application
Version=1.5
Name=Claude AutoShutdown
Comment=Shut down only after every Claude Code session has finished
Comment[pl]=Wylacza komputer dopiero gdy wszystkie sesje Claude Code skoncza prace
Exec="$EXEC_PYTHON" "$EXEC_APP/autoshutdown.py"
Path=$APP_DIR
Icon=$APP_DIR/assets/icon.png
Terminal=false
Categories=Utility;
StartupNotify=true
StartupWMClass=Claudeautoshutdown
EOF
  chmod +x "$target"
}

[[ -f "$APP_DIR/assets/icon.png" ]] || "$PYTHON" "$APP_DIR/make_icon.py" >/dev/null

write_entry "$MENU_DIR/$NAME"
write_entry "$DESKTOP_DIR/$NAME"
# GNOME uruchamia skrot z pulpitu dopiero, gdy jest oznaczony jako zaufany.
gio set "$DESKTOP_DIR/$NAME" metadata::trusted true 2>/dev/null || true
command -v update-desktop-database >/dev/null && update-desktop-database "$MENU_DIR" 2>/dev/null || true
echo "Shortcut: $MENU_DIR/$NAME"
echo "Shortcut: $DESKTOP_DIR/$NAME"

if [[ "${1:-}" == "--autostart" ]]; then
  write_entry "$AUTOSTART_DIR/$NAME"
  echo "Autostart: $AUTOSTART_DIR/$NAME"
fi
