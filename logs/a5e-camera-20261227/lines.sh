w(){ i2ctransfer -f -y 1 w3@0x36 $1 $2 $3 || echo "i2c FAILED"; }
B=0x02000500
d(){ echo "$1 | $(for i in $(seq 150); do devmem $((B+0x10)) 32; done|sort|uniq -c|sort -rn|awk '{printf "%s x%s  ",substr($2,9),$1}')"; }
S=$(devmem 0x02000380 32); devmem 0x02000380 32 $((S & ~0x400))
v4l2-ctl -d /dev/video0 --stream-mmap=4 --stream-count=100000 --stream-to=/dev/null >/tmp/l 2>&1 & P=$!
sleep 1
[ -d /proc/$P ] && [ "$(cat /sys/bus/platform/devices/5800800.csi/power/runtime_status)" = active ] || { echo NOT STREAMING; cat /tmp/l; exit 1; }
echo "sensor: stream $(i2ctransfer -f -y 1 w2@0x36 1 0 r1) 4800 $(i2ctransfer -f -y 1 w2@0x36 0x48 0 r1) 300d $(i2ctransfer -f -y 1 w2@0x36 0x30 0x0d r1) 3018 $(i2ctransfer -f -y 1 w2@0x36 0x30 0x18 r1) 4202 $(i2ctransfer -f -y 1 w2@0x36 0x42 0x02 r1) pll $(i2ctransfer -f -y 1 w2@0x36 0x30 0x34 r5)"
echo "bits: 0=D0N 1=D0P 2=D1N 3=D1P 4=CKN 5=CKP; idle LP-11 should be 3F"
devmem $B 32 0xFF000000
d "streaming as driver set it "
w 0x48 0 0x04; d "streaming, clock continuous"
w 0x48 0 0x34; d "streaming, clock gated     "
w 0x42 0x02 0x0f; usleep 50000; d "no frames, gated clock     "
w 0x42 0x02 0x00
w 1 0 0; usleep 100000; d "standby                    "
w 0x48 0 0x25; w 0x30 0x0d 0x01; usleep 100000; d "driver's stop state        "
w 0x48 0 0x34; w 0x30 0x0d 0; w 1 0 1; usleep 100000; d "streaming again            "
devmem $B 32 0xFF222222
kill $P; sleep 1; echo "running [$(pidof v4l2-ctl)]"
