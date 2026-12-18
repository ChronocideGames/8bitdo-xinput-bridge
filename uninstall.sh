#!/bin/sh
# Uninstall the 8BitDo Xinput Bridge.
set -e

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user, not root or sudo." >&2
    exit 1
fi

systemctl --user disable --now 8bitdo-xinput-bridge.service 2>/dev/null || true
rm -f "$HOME/.config/systemd/user/8bitdo-xinput-bridge.service"
systemctl --user daemon-reload

echo "== System parts (needs sudo) =="
sudo rm -f /etc/udev/rules.d/70-8bitdo-xinput-bridge.rules
sudo rm -f /etc/modules-load.d/8bitdo-xinput-bridge.conf
sudo udevadm control --reload

echo
echo "Uninstalled. The controller goes back to presenting itself with its own"
echo "identity (vendor 2dc8) to every application."
