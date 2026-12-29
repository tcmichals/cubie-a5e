#!/bin/sh
# A5E, 7.1: is CLDO1 (1.8 V: camera receiver, PCIe) the LDO that is over current?
# Switches CLDO1 off (0x91 bit 0), then turns on the over-current shutdown (0x22 bit 3) for 10 s.
# THE BOARD MAY CRASH OR SWITCH OFF. Owner's OK 2026-12-29. No voltage setting is changed.
g() { i2cget -y -f 0 0x34 $1; }
s() { i2cset -y -f 0 0x34 $1 $2; }
o22=$(g 0x22) && o91=$(g 0x91) || { echo "FAIL: cannot read the AXP717"; exit 1; }
[ $((o91 & 1)) -eq 1 ] && [ $((o22 & 8)) -eq 0 ] || { echo "STOPPED: unexpected start 0x22=$o22 0x91=$o91"; exit 1; }
sync
for m in $(awk '$1 ~ /^\/dev\/(mmcblk|root)/ && $4 ~ /^rw/ {print $2}' /proc/mounts); do mount -o remount,ro $m || { echo "STOPPED: $m still writable"; exit 1; }; done
echo "card read-only. before: 0x22=$o22 0x90=$(g 0x90) 0x91=$o91"
s 0x91 $((o91 & 0xfe)) || { echo "FAIL: CLDO1 write"; exit 1; }
sleep 2; n=$(g 0x91); echo "CLDO1 off: 0x91=$n"
if [ $((n & 1)) -ne 0 ]; then echo "STOPPED: CLDO1 is still on, test not valid"; exit 1; fi
echo "TURNING ON the over-current shutdown now"; sleep 1
s 0x22 $((o22 | 8)) || echo "FAIL: 0x22 write"
for i in 1 2 3 4 5 6 7 8 9 10; do echo "running $i s, 0x22=$(g 0x22) 0x91=$(g 0x91)"; sleep 1; done
[ $(($(g 0x22) & 8)) -ne 0 ] && [ $(($(g 0x91) & 1)) -eq 0 ] && echo "SURVIVED: shutdown on, CLDO1 off" || echo "FAIL: settings did not stay, test not valid"
s 0x22 $o22; s 0x91 $o91; echo "restored: 0x22=$(g 0x22) 0x91=$(g 0x91)"
