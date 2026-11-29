#!/bin/bash
# Set up the literature clock on the Raspberry Pi. Run from inside the litclock
# folder, as your normal user (it asks for sudo when it needs it):
#   bash install.sh
# Running it again is safe, and applies changes to the system files.
set -e
cd "$(dirname "$0")"
TIMEZONE="${TIMEZONE:-Australia/Sydney}"     # Canberra uses the same zone
USER_NAME="$(id -un)"
HELPER=/usr/local/sbin/litclock-helper
UNITS=/etc/systemd/system

if [ "$USER_NAME" = "root" ]; then
    echo "Run this as your normal user, without sudo:  bash install.sh" >&2
    exit 1
fi
case "$PWD$USER_NAME" in
    *'|'*|*'&'*|*'\'*|*' '*)
        echo "Put the litclock folder somewhere without spaces or special characters in its path." >&2
        exit 1 ;;
esac

echo "== Enabling SPI (needed by the display)"
sudo raspi-config nonint do_spi 0

echo "== Installing packages"
sudo apt-get update
# dnsmasq-base lets the Wi-Fi setup hotspot give phones an address
sudo apt-get install -y python3-pil python3-spidev python3-gpiozero python3-lgpio git dnsmasq-base

echo "== Installing extra typefaces"
for package in fonts-dejavu-core fonts-dejavu-extra fonts-liberation fonts-linuxlibertine \
        fonts-texgyre fonts-vollkorn fonts-comic-neue fonts-atkinson-hyperlegible; do
    sudo apt-get install -y "$package" || echo "   (skipped $package: not available on this version of Raspberry Pi OS)"
done

echo "== Setting the time zone to $TIMEZONE"
sudo timedatectl set-timezone "$TIMEZONE"

echo "== Downloading and building the quotes"
python3 tools/build_quotes.py

echo "== Letting the clock shut down the Pi and change Wi-Fi"
# a root-owned copy, so that updates from GitHub cannot change what runs as root
sudo install -o root -g root -m 0755 tools/litclock-helper "$HELPER"
rule="$(mktemp)"
echo "$USER_NAME ALL=(root) NOPASSWD: $HELPER" > "$rule"
sudo visudo -cf "$rule" > /dev/null
sudo install -o root -g root -m 0440 "$rule" /etc/sudoers.d/litclock
rm -f "$rule"
sudo usermod -aG gpio,spi "$USER_NAME"

echo "== Installing the clock and the updater as services"
for unit in litclock.service litclock-update.service litclock-update.timer litclock-update.path; do
    sed -e "s|__USER__|$USER_NAME|g" -e "s|__DIR__|$PWD|g" "$unit" | sudo tee "$UNITS/$unit" > /dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable litclock litclock-update.timer litclock-update.path

mkdir -p state
rm -f state/update.json        # clears any "run install.sh again" notice

echo
# this folder's own repository: not one that happens to be further up
if [ -e .git ]; then
    echo "Automatic updates: on, from $(git remote get-url origin)"
else
    echo "Automatic updates: NOT AVAILABLE. This folder was copied, not cloned."
    echo "To get them, clone it with  git clone  as the README shows, then run install.sh there."
fi
python3 -m litclock --pin
echo "Settings page after the reboot:  http://$(hostname).local:8080"
echo
echo "Setup finished. Reboot once so SPI is active:  sudo reboot"
echo "To test the screen first (after the reboot):"
echo "    sudo systemctl stop litclock && python3 tools/test_display.py; sudo systemctl start litclock"
