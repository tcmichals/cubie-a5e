irq(){ awk '/5800800.csi|5811000.csi/{s=0;for(i=2;i<=5;i++)s+=$i;printf "%s=%d ",$NF,s}' /proc/interrupts; }
start(){ rm -f /tmp/f.raw; v4l2-ctl -d /dev/video0 --stream-mmap=4 --stream-count=60 --stream-to=/tmp/f.raw >/tmp/l 2>&1 & P=$!; sleep 1
 [ "$(cat /sys/bus/platform/devices/5800800.csi/power/runtime_status)" = active ] || { echo NOT STREAMING; cat /tmp/l; exit 1; }; }
rep(){ sleep 3; echo "$1 | irq $(irq)| bytes $(stat -c %s /tmp/f.raw) | f0 $(devmem 0x058101f0 32) f4 $(devmem 0x058101f4 32) f8 $(devmem 0x058101f8 32) fc $(devmem 0x058101fc 32) | tres $(devmem 0x05810004 32) 384 $(devmem 0x02000384 32) csi $(devmem 0x02001c04 32)"; }
stop(){ kill $P 2>/dev/null; wait $P 2>/dev/null; sleep 1; }
phy(){ v=$(devmem 0x05810100 32); devmem 0x05810100 32 $((v & ~1)); usleep 5000; devmem 0x05810100 32 $v; }
start; rep "baseline       "; stop
O=$(devmem 0x02000384 32); devmem 0x02000384 32 $((O|0x400)); start; rep "2a self-adapt  "; phy; rep "2a +phy restart"; stop; devmem 0x02000384 32 $O
start; T=$(devmem 0x05810004 32); devmem 0x05810004 32 $(((T & ~0x1f0000)|0xa0000)); rep "2b trescal=a   "; phy; rep "2b +phy restart"
devmem 0x05810004 32 $T; stop
C=$(devmem 0x02001c04 32)
devmem 0x02001c04 32 0x82000000; start; rep "2c 480 MHz     "; phy; rep "2c +phy restart"; stop
V=$(devmem 0x02001068 32); echo "video3 pll was $V"
devmem 0x02001068 32 $((V|0x80000000)); usleep 5000; devmem 0x02001068 32 $((V|0xC0000000)); usleep 5000; devmem 0x02001068 32 $((V|0xE8000000)); usleep 5000; echo "video3 pll now $(devmem 0x02001068 32) (bit28=lock)"
devmem 0x02001c04 32 0x83000001; start; rep "2c 594 MHz     "; phy; rep "2c +phy restart"; stop
devmem 0x02001c04 32 $C; devmem 0x02001068 32 $V
start; rep "baseline again "; stop; dmesg | tail -3
