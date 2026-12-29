w(){ i2ctransfer -f -y 1 w3@0x36 $1 $2 $3 || echo "i2c FAILED"; }
smp(){ for i in $(seq 60); do devmem $1 32; done | sort | uniq -c | sort -rn | head -5 | awk '{printf "%s x%s  ",$2,$1}'; }
s(){ echo "## $1"; echo " freq(134) $(smp 0x05810134)"; echo " state(1f0) $(smp 0x058101f0)"; echo " port pd(118) $(devmem 0x05811118 32) ph(11c) $(devmem 0x0581111c 32) lane-err $(devmem 0x05811014 32) $(devmem 0x05811018 32) $(devmem 0x0581101c 32)"; }
v4l2-ctl -d /dev/video0 --stream-mmap=4 --stream-count=100000 --stream-to=/dev/null >/tmp/l 2>&1 & P=$!; sleep 1
[ "$(cat /sys/bus/platform/devices/5800800.csi/power/runtime_status)" = active ] || { echo NOT STREAMING; cat /tmp/l; exit 1; }
echo "top: $(for o in 0 4; do devmem $((0x05810000+o)) 32; done | tr '\n' ' ')"
echo "phy: $(for o in 0 4 8 12 16 20 24 28 32 36 40 44 48 52; do printf '%x=%s ' $o $(devmem $((0x05810100+o)) 32); done)"
echo "port: $(for o in 0 4 8 256 264 272; do printf '%x=%s ' $o $(devmem $((0x05811000+o)) 32); done)"
echo "csi ccu: $(for o in 0 4 8 12 16; do printf '%x=%s ' $o $(devmem $((0x05800000+o)) 32); done)"
echo "pins: $(devmem 0x02000500 32) sensor 4800=$(i2ctransfer -f -y 1 w2@0x36 0x48 0 r1) 3034..=$(i2ctransfer -f -y 1 w2@0x36 0x30 0x34 r5)"
s "streaming (gated clock)"
w 0x48 0 0x04; usleep 100000; s "continuous clock"
devmem 0x05810120 32 0x13; devmem 0x05810124 32 0x13; usleep 50000; s "continuous clock, termination+HS forced"
devmem 0x05810120 32 0; devmem 0x05810124 32 0
w 1 0 0; usleep 100000; s "sensor standby"
w 1 0 1; w 0x48 0 0x34; usleep 100000; s "streaming again"
kill $P; sleep 1
