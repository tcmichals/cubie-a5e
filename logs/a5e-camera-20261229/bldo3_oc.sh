#!/bin/sh
# A5E, 7.1: is there an LDO over current while BLDO3 (camera connector, 3.3 V) is on? The ov5647 driver switches
# BLDO3 on during each bind attempt. Only the interrupt enable bit (0x42 bit 6) is changed, and restored.
g() { i2cget -y -f 0 0x34 $1; }
D=/sys/bus/i2c/drivers/ov5647; old=$(g 0x42) || exit 1
trap 'i2cset -y -f 0 0x34 0x42 $old' EXIT
i2cset -y -f 0 0x34 0x42 $((old | 0x40)); echo "enabled: en42=$(g 0x42) flag4a=$(g 0x4a) ldo90=$(g 0x90)"
seen=0
for i in 1 2 3 4 5; do
  (n=0; while [ $n -lt 30 ]; do g 0x90; n=$((n+1)); done) > /tmp/r90 &
  echo 1-0036 > $D/bind 2>/dev/null; wait
  grep -q 0x7e /tmp/r90 && seen=$((seen+1)); echo "try $i: rail on seen: $(grep -c 0x7e /tmp/r90) reads, flag4a=$(g 0x4a)"
done
f=$(g 0x4a); [ $seen -gt 0 ] || echo "FAIL: BLDO3 never seen on"
[ $((f & 0x40)) -ne 0 ] && { echo "OVER CURRENT with BLDO3 on"; i2cset -y -f 0 0x34 0x4a 0x40; } || echo "no over current with BLDO3 on"
i2cset -y -f 0 0x34 0x42 $old; trap - EXIT; echo "restored: en42=$(g 0x42)"
