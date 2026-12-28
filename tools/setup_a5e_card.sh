#!/usr/bin/env bash
# Put Wi-Fi and this PC's SSH key on a freshly written Cubie A5E card.
# Changes only a removable card that holds an A5E system.
# usage: sudo cubie-a5e/tools/setup_a5e_card.sh     (test: --test DIR)
set -euo pipefail
H="$(getent passwd "${SUDO_USER:-$(id -un)}" | cut -d: -f6)"; KEY=""
for k in id_ed25519 id_ecdsa id_rsa; do [ -n "$KEY" ] || [ ! -f "$H/.ssh/$k.pub" ] || KEY="$H/.ssh/$k.pub"; done
[ -n "$KEY" ] || { echo "No SSH key on this PC. Run ssh-keygen (without sudo) first."; exit 1; }
if [ "${1:-}" = --test ]; then R="$2"; else
	[ "$(id -u)" = 0 ] || { echo "Run it with sudo."; exit 1; }
	P="$(lsblk -rno PATH,RM,FSTYPE,LABEL | awk '$2==1 && $3=="ext4" && $4=="rootfs"{print $1}')"
	[ "$(printf '%s' "$P" | grep -c .)" = 1 ] || { echo "A5E card not found, or more than one. Nothing changed."; exit 1; }
	if findmnt -n "$P" >/dev/null; then umount "$P"; fi
	R="$(mktemp -d)"; mount "$P" "$R"; trap 'sync; umount "$R"; rmdir "$R"' EXIT
fi
grep -qE '^cubie-a5e-(preview|flight)$' "$R/etc/hostname" || { echo "Not an A5E system. Nothing changed."; exit 1; }
read -rp "Wi-Fi network name: " SSID
read -rsp "Wi-Fi password: " PW; echo
NET="$(printf '%s' "$PW" | python3 -I -c '
import sys,hashlib
s=sys.argv[1].encode(); p=sys.stdin.buffer.read()
if not 8<=len(p)<=63 or not 1<=len(s)<=32: sys.exit("Wrong length of the name or password. Nothing changed.")
k=hashlib.pbkdf2_hmac("sha1",p,s,4096,32).hex()
print("network={\n\tssid=%s\n\tpsk=%s\n}" % (s.hex(),k))' "$SSID")"
umask 077
printf 'ctrl_interface=DIR=/var/run/wpa_supplicant\nupdate_config=1\ncountry=US\n%s\n' "$NET" > "$R/etc/wpa_supplicant.conf"
mkdir -p "$R/root/.ssh"; cat "$KEY" > "$R/root/.ssh/authorized_keys"
chmod 700 "$R/root/.ssh"; chmod 600 "$R/root/.ssh/authorized_keys" "$R/etc/wpa_supplicant.conf"
[ "${1:-}" = --test ] || chown -R 0:0 "$R/root/.ssh" "$R/etc/wpa_supplicant.conf"
echo "Done. The card is ready for the A5E."
