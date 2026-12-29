#!/usr/bin/env bash
# Opt-in: lets HomeLab OS restart/power off Fedora and change firewalld rules.
# Run as your normal user; sudo asks for your password.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
if [[ "$(id -u)" == 0 ]]; then echo "Run as your regular Fedora user, not root." >&2; exit 1; fi
ACCOUNT="$(id -un)"
if [[ ! "$ACCOUNT" =~ ^[a-z_][a-z0-9_-]*$ ]]; then echo "Invalid account for sudoers." >&2; exit 1; fi
DEST=/usr/local/libexec/homelabos/system-helper
TEMP="$(mktemp)"
trap 'rm -f "$TEMP"' EXIT
# Arguments are open here because the helper itself validates every one.
printf '%s ALL=(root) NOPASSWD: %s\n' "$ACCOUNT" "$DEST" >"$TEMP"
sudo visudo -cf "$TEMP"
sudo install -d -o root -g root -m 0755 /usr/local/libexec/homelabos
sudo install -o root -g root -m 0755 helpers/system-helper "$DEST"
sudo install -o root -g root -m 0440 "$TEMP" /etc/sudoers.d/homelabos-system
sudo visudo -cf /etc/sudoers.d/homelabos-system
sudo -n "$DEST" ping
# The firewall's way back runs from systemd, so prove that it can start the helper.
if ! sudo systemd-run --quiet --wait --collect /usr/bin/python3 -I "$DEST" ping; then
  sudo rm -f /etc/sudoers.d/homelabos-system "$DEST"
  echo "systemd cannot run the helper (SELinux?). Nothing was left installed." >&2
  exit 1
fi
echo "Done. Power and firewall controls also need two-step verification (Configuración)."
echo "To undo: sudo rm /etc/sudoers.d/homelabos-system $DEST"
