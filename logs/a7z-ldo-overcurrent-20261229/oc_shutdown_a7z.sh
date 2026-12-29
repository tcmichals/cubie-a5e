#!/bin/sh
# A7Z, 7.1: turn on the AXP8191 "power off on LDO over current" (REG 53H bit 2) for 10 s, then restore.
# THE BOARD MAY SWITCH ITSELF OFF. Needs the owner's OK. No voltage is changed. A power cycle clears it.
g() { i2cget -y -f 5 0x36 $1; }
old=$(g 0x53) || { echo "FAIL: cannot read the AXP8191"; exit 1; }
[ $((old & 4)) -eq 0 ] || { echo "STOPPED: already on, 0x53=$old"; exit 1; }
rw() { mount -o remount,rw /; mount -o remount,rw /boot; }
sync
for m in /boot /; do mount -o remount,ro $m || { echo "STOPPED: $m still writable, nothing changed"; rw; exit 1; }; done
echo "card read-only. before: 0x53=$old LDO on/off=$(g 0x20) $(g 0x21) $(g 0x22) $(g 0x23)"
echo "TURNING ON the LDO over-current shutdown now"; sleep 1
i2cset -y -f 5 0x36 0x53 $((old | 4)) || echo "FAIL: write failed"
for i in 1 2 3 4 5 6 7 8 9 10; do echo "running $i s, 0x53=$(g 0x53)"; sleep 1; done
[ $(($(g 0x53) & 4)) -ne 0 ] && echo "SURVIVED with the shutdown on" || echo "FAIL: the bit did not stay on, test not valid"
i2cset -y -f 5 0x36 0x53 $old; rw
echo "restored: 0x53=$(g 0x53)"; grep -E '^/dev/' /proc/mounts | cut -d' ' -f2,4 | cut -c1-20; uptime
