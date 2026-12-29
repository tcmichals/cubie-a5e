#!/bin/sh
# A5E, 7.1: AXP717 records LDO over current (0x4a bit 6) only while its interrupt enable (0x42 bit 6) is on.
# Turns that one bit on for a second, reads the flag, restores it. No voltage or power-off register is written.
g() { i2cget -y -f 0 0x34 $1; }
old=$(g 0x42) || { echo "FAIL: cannot read the AXP717"; exit 1; }
trap 'i2cset -y -f 0 0x34 0x42 $old' EXIT
echo "before: en42=$old flag4a=$(g 0x4a) off22=$(g 0x22) cfg27=$(g 0x27)"
i2cset -y -f 0 0x34 0x42 $((old | 0x40)) || exit 1
echo "enabled: en42=$(g 0x42)"
for i in 1 2 3 4 5; do v=$(g 0x4a); echo "flag4a=$v"; usleep 200000; done
if [ $((v & 0x40)) -ne 0 ]; then echo "LDO OVER CURRENT: flag SET"; i2cset -y -f 0 0x34 0x4a 0x40; echo "cleared once, now $(g 0x4a)"; else echo "LDO over current: flag not set while enabled"; fi
i2cset -y -f 0 0x34 0x42 $old; trap - EXIT; echo "restored: en42=$(g 0x42)"
