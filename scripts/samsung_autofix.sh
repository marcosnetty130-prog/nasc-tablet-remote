#!/data/data/com.termux/files/usr/bin/bash
# NASC authorized Twist OTG maintenance. No secrets, no public port forwarding.
set -euo pipefail
umask 077
export PATH="${PREFIX:-/data/data/com.termux/files/usr}/bin:$PATH"
TARGET="${NASC_TWIST_IP:-192.168.0.81}"
PORT=5555
[[ "$TARGET" =~ ^192\.168\.[0-9]{1,3}\.[0-9]{1,3}$ || "$TARGET" =~ ^10\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ || "$TARGET" =~ ^172\.(1[6-9]|2[0-9]|3[01])\.[0-9]{1,3}\.[0-9]{1,3}$ ]] || { echo "BLOCKED: private LAN address required"; exit 2; }
IFS=. read -r a b c d <<< "$TARGET"
for n in "$a" "$b" "$c" "$d"; do [[ "$n" =~ ^[0-9]{1,3}$ ]] && ((10#$n<=255)) || exit 2; done
command -v adb >/dev/null || { echo "Install android-tools in Termux"; exit 2; }
command -v curl >/dev/null || { echo "Install curl in Termux"; exit 2; }
if command -v termux-usb >/dev/null; then
  echo "OTG devices (Termux API):"
  termux-usb -l || true
fi
adb start-server >/dev/null
# Never select a different model, offline or unauthorized device.
USB=""
while read -r serial state rest; do
  [[ "$state" == device && "$serial" != *:* && "$serial" != emulator-* ]] || continue
  model="$(adb -s "$serial" shell getprop ro.product.model 2>/dev/null | tr -d '\r')"
  if [[ "$model" == "Twist Tab" || "$model" == "T770E" || "$model" == "Twist_Tab" ]]; then
    [[ -z "$USB" ]] || { echo "Multiple matching USB devices; disconnect extras"; exit 3; }
    USB="$serial"
  fi
done < <(adb devices)
health(){ curl -fsS --connect-timeout 2 --max-time 5 "http://$TARGET:8787/health" >/dev/null; }
if [[ -n "$USB" ]]; then
  echo "Authorized Twist USB detected."
  # USB must already be authorized; no rooting, unlocking or bypass of pairing.
  adb -s "$USB" tcpip "$PORT"
  sleep 3
else
  echo "No authorized Twist USB transport. Trying previously authorized private Wi-Fi."
  echo "OTG listing alone does not establish ADB USB support. Standard Termux adb may need an OTG-capable transport."
fi
adb connect "$TARGET:$PORT" >/dev/null || true
SERIAL="$TARGET:$PORT"
adb -s "$SERIAL" get-state 2>/dev/null | grep -qx device || { echo "ADB unavailable; authorize the device and check OTG/Wi-Fi"; exit 4; }
model="$(adb -s "$SERIAL" shell getprop ro.product.model 2>/dev/null | tr -d '\r')"
[[ "$model" == "Twist Tab" || "$model" == "T770E" || "$model" == "Twist_Tab" ]] || { echo "Unexpected model; no repair executed"; exit 5; }
if health; then echo "HEALTH_OK"; exit 0; fi
echo "Health failed; restarting only the known NASC service."
adb -s "$SERIAL" shell "run-as com.termux /data/data/com.termux/files/usr/bin/bash -c 'export HOME=/data/data/com.termux/files/home PREFIX=/data/data/com.termux/files/usr PATH=/data/data/com.termux/files/usr/bin:/system/bin; cd /data/data/com.termux/files/home/nasc-twist && test -f restart.sh && bash restart.sh'" >/dev/null
for n in $(seq 1 10); do
  if health; then echo "REPAIR_OK"; exit 0; fi
  sleep 2
done
echo "REPAIR_FAILED: service not healthy; inspect locally. Do not forward ADB to the internet."
exit 6
