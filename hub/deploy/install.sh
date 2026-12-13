#!/usr/bin/env bash
# Run on the Pi 5 (Raspberry Pi OS Bookworm) as root from hub/.
set -euo pipefail
apt-get install -y python3-venv modemmanager libqmi-utils
id victormodem >/dev/null 2>&1 || useradd -r -s /usr/sbin/nologin -G dialout victormodem
python3 -m venv /opt/victormodem/venv
/opt/victormodem/venv/bin/pip install .
install -d -m 750 -o victormodem /etc/victormodem
if [ ! -f /etc/victormodem/config.toml ]; then
  install -m 600 -o victormodem deploy/config.toml.example /etc/victormodem/config.toml
  # Replace the example token with a random one; the hub refuses to start with the example value.
  TOKEN=$(python3 -c 'import secrets; print(secrets.token_hex(24))')
  sed -i "s|^token = .*|token = \"$TOKEN\"|" /etc/victormodem/config.toml
  echo "Generated a random hub token in /etc/victormodem/config.toml. Enter it in the VictorModem app."
fi
install -m 644 deploy/victormodem-hub.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now victormodem-hub
echo "Check /etc/victormodem/config.toml (APN, ports), then: systemctl restart victormodem-hub"
