w(){ i2ctransfer -f -y 1 w3@0x36 $1 $2 $3 || echo "i2c FAILED $1 $2"; }
B=0x02000500
irq(){ awk '/5800800.csi|5811000.csi/{print $NF"="$2+$3+$4+$5}' /proc/interrupts | tr '\n' ' '; }
d(){ echo "$1 | PK data: $(for i in $(seq ${2:-6}); do devmem $((B+0x10)) 32; done|sort|uniq -c|tr '\n' ' ')"; }
s(){ echo "$1 | phy0 st: $(for i in $(seq 12); do devmem 0x058101f0 32; done|sort|uniq -c|tr '\n' ' ') freq $(devmem 0x05810134 32) irq $(irq)"; }
pull(){ devmem $((B+0x24)) 32 $1; devmem $((B+0x28)) 32 $2; usleep 20000; }
for p in $(pidof v4l2-ctl); do kill $p; done; sleep 1; echo "left over: [$(pidof v4l2-ctl)] csi $(cat /sys/bus/platform/devices/5800800.csi/power/runtime_status)"
S=$(devmem 0x02000380 32); devmem 0x02000380 32 $((S & ~0x400)); echo "mode $S -> $(devmem 0x02000380 32), chip detects $(devmem 0x02000388 32)"
v4l2-ctl -d /dev/video0 --set-fmt-video=width=1920,height=1080,pixelformat=GB10
v4l2-ctl -d /dev/video0 --stream-mmap=4 --stream-count=100000 --stream-to=/dev/null >/tmp/l 2>&1 & P=$!
sleep 1
[ -d /proc/$P ] && [ "$(cat /sys/bus/platform/devices/5800800.csi/power/runtime_status)" = active ] || { echo NOT STREAMING; cat /tmp/l; exit 1; }
echo "sensor stream=$(i2ctransfer -f -y 1 w2@0x36 0x01 0x00 r1)"
s "streaming, correct port mode"
devmem $((B+4)) 32 0; devmem $((B+8)) 32 0
devmem $B 32 0; d "GPIO in, streaming, no pull" 60
w 1 0 0; w 0x30 0x18 0x5c; usleep 50000
pull 0x55555555 0x5555; d "sensor off, pull-up  "
pull 0xaaaaaaaa 0xaaaa; d "sensor off, pull-down"
devmem $B 32 0xFF222222
for k in 1 2; do
pull 0x555 0; s "receiver, pull-up  "
pull 0xaaa 0; s "receiver, pull-down"
pull 0x999 0; s "receiver, N up P dn"
pull 0x666 0; s "receiver, N dn P up"
done
pull 0 0; devmem $((B+4)) 32 0xFFFFFFFF; devmem $((B+8)) 32 0xFFFFFFFF
w 0x30 0x18 0x44; w 1 0 1; usleep 100000; s "streaming again"
kill $P; sleep 1; echo "still running: [$(pidof v4l2-ctl)]"
