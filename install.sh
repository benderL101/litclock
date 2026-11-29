#!/bin/bash
# One-time setup on the Raspberry Pi. Run from inside the litclock folder:
#   bash install.sh
set -e
cd "$(dirname "$0")"
TIMEZONE="${TIMEZONE:-Australia/Sydney}"     # Canberra uses the same zone

echo "== Enabling SPI (needed by the display)"
sudo raspi-config nonint do_spi 0

echo "== Installing packages"
sudo apt-get update
sudo apt-get install -y python3-pil python3-spidev python3-gpiozero python3-lgpio git

echo "== Setting the time zone to $TIMEZONE"
sudo timedatectl set-timezone "$TIMEZONE"

echo "== Downloading and building the quotes"
python3 tools/build_quotes.py

echo "== Installing the clock as a service that starts on boot"
sed -e "s|__USER__|$USER|" -e "s|__DIR__|$PWD|" litclock.service | sudo tee /etc/systemd/system/litclock.service > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable litclock

echo
echo "Setup finished. Reboot once so SPI is active:  sudo reboot"
echo "After the reboot the clock starts by itself. To test the screen first: python3 tools/test_display.py"
