#!/bin/sh
# A5E, 7.1: turn on the AXP717 "power off on LDO over current" that Radxa's driver uses (0x22 bit 3).
# THE BOARD MAY SWITCH ITSELF OFF. Needs the owner's OK. No voltage is changed. Unplugging the board clears it.
g() { i2cget -y -f 0 0x34 $1; }
old=$(g 0x22) || { echo "FAIL: cannot read the AXP717"; exit 1; }
sync; mount -o remount,ro / || { echo "STOPPED: card is not read-only, nothing changed"; exit 1; }
for m in $(awk '$1 ~ /^\/dev\/mmcblk/ && $4 ~ /^rw/ {print $2}' /proc/mounts); do mount -o remount,ro $m || { echo "STOPPED: $m still writable"; exit 1; }; done
echo "card read-only. before: 0x22=$old 0x90=$(g 0x90) 0x91=$(g 0x91)"; sleep 1
echo "TURNING ON the over-current shutdown now"; sleep 1
i2cset -y -f 0 0x34 0x22 $((old | 0x08)) || { echo "FAIL: write failed"; exit 1; }
for i in 1 2 3 4 5 6 7 8 9 10; do echo "still running, $i s, 0x22=$(g 0x22)"; sleep 1; done
[ $(($(g 0x22) & 0x08)) -ne 0 ] && echo "SURVIVED with the shutdown on" || echo "FAIL: the bit did not stay on, test not valid"
i2cset -y -f 0 0x34 0x22 $old; echo "restored: 0x22=$(g 0x22)"
