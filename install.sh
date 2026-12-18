#!/bin/sh
# Install the 8BitDo Xinput Bridge for the current user.
#
# Run as your normal user (not with sudo); it asks for your password for the
# system-wide parts (udev rule, uinput module).
#
# The service runs the daemon straight from this repository folder, so don't
# move the folder after installing (or run this script again if you do).
set -e

REPO=$(cd "$(dirname "$0")" && pwd)
UNIT_DIR="$HOME/.config/systemd/user"

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user, not root or sudo." >&2
    exit 1
fi

if ! python3 -c 'import evdev' 2>/dev/null; then
    echo "python3-evdev is missing. Install it with:" >&2
    echo "    sudo apt install python3-evdev" >&2
    exit 1
fi

echo "== System parts (needs sudo) =="
sudo install -m 644 "$REPO/udev/70-8bitdo-xinput-bridge.rules" /etc/udev/rules.d/
echo uinput | sudo tee /etc/modules-load.d/8bitdo-xinput-bridge.conf >/dev/null
sudo modprobe uinput
sudo udevadm control --reload
# Apply the new permissions to /dev/uinput now. The controller's own devices
# get them next time it's plugged in.
sudo udevadm trigger --action=change --subsystem-match=misc --sysname-match=uinput

echo "== User service =="
mkdir -p "$UNIT_DIR"
sed "s|@REPO@|$REPO|g" "$REPO/systemd/8bitdo-xinput-bridge.service" \
    > "$UNIT_DIR/8bitdo-xinput-bridge.service"
systemctl --user daemon-reload
# Deliberately not enabled or started here: grabbing the controller hides it
# from everything else, so it should only run while you're actually playing
# something that needs it. See README.md.

echo "== Tray icon =="
AUTOSTART="$HOME/.config/autostart/8bitdo-xinput-bridge-tray.desktop"
if python3 -c 'import PyQt6.QtWidgets' 2>/dev/null; then
    mkdir -p "$(dirname "$AUTOSTART")"
    sed "s|@REPO@|$REPO|g" "$REPO/desktop/8bitdo-xinput-bridge-tray.desktop" > "$AUTOSTART"
    sed "s|@REPO@|$REPO|g" "$REPO/systemd/8bitdo-xinput-bridge-tray.service" \
        > "$UNIT_DIR/8bitdo-xinput-bridge-tray.service"
    systemctl --user daemon-reload
    echo "A tray icon (green square, black X when the bridge is running) starts at"
    echo "login. Click it, or use its menu, to start/stop the bridge."
    if ! systemctl --user show-environment | grep -q '^DISPLAY='; then
        echo "Note: your user services can't see the desktop (no DISPLAY), so the tray"
        echo "can't be started as a service here. It still starts at login."
    fi
    # Start it now (replacing an older copy, so updates take effect).
    if pkill -f "$REPO/tray/tray.py" 2>/dev/null; then
        sleep 1      # let it exit and release its lock
    fi
    if [ -n "$DISPLAY$WAYLAND_DISPLAY" ]; then
        setsid -f /usr/bin/python3 "$REPO/tray/tray.py" >/dev/null 2>&1
    fi
else
    echo "Skipped: PyQt6 isn't installed. The bridge works without it; start/stop it"
    echo "with systemctl (below) instead of a tray icon."
    echo "To add the tray icon:  sudo apt install python3-pyqt6"
    echo "then run ./install.sh again."
fi

echo
echo "Installed, but not running. Start it only while playing a game that"
echo "needs it, then stop it afterwards:"
echo "    systemctl --user start 8bitdo-xinput-bridge"
echo "    systemctl --user stop 8bitdo-xinput-bridge"
echo "Check it with:  systemctl --user status 8bitdo-xinput-bridge"
echo "Logs:           journalctl --user -u 8bitdo-xinput-bridge -f"
echo
echo "(If you'd rather the bridge always run: systemctl --user enable 8bitdo-xinput-bridge)"
