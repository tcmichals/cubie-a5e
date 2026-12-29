#!/bin/sh
# A5E, 7.1: does the OV5647 answer? Retries the driver 5 times and reports the 3.3 V camera rail (AXP717 BLDO3, 0x90 bit 6).
D=/sys/bus/i2c/drivers/ov5647; ok=0
[ -e $D/1-0036 ] && echo "already bound" 
for i in 1 2 3 4 5; do
  [ -e $D/1-0036 ] && echo 1-0036 > $D/unbind; usleep 200000
  (for k in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do i2cget -y -f 0 0x34 0x90; done) > /tmp/r90 &
  echo 1-0036 > $D/bind 2>/dev/null; wait
  [ -e $D/1-0036 ] && { ok=$((ok+1)); s=ok; } || s=FAIL
  echo "try $i: $s, rail register values seen: $(sort -u /tmp/r90 | tr '\n' ' ')"
done
echo "sensor started $ok of 5"; dmesg | grep ov5647 | tail -6; grep -E 'bldo3|mipi-cam' -A3 /sys/kernel/debug/regulator/regulator_summary | cut -c1-90
