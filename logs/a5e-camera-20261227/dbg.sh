w(){ i2ctransfer -f -y 1 w3@0x36 $1 $2 $3 || echo "i2c FAILED"; }
B=0x02000500; H=0x05810100
s(){ o="$1"; for r in 0xf0 0xf4 0xf8 0xfc; do o="$o | $(for i in $(seq 25); do devmem $((H+r)) 32; done|sort|uniq -c|sort -rn|head -4|awk '{printf "%s x%s ",$2,$1}')"; done; echo "$o"; }
pull(){ devmem $((B+0x24)) 32 $1; usleep 20000; }
S=$(devmem 0x02000380 32); devmem 0x02000380 32 $((S & ~0x400))
v4l2-ctl -d /dev/video0 --stream-mmap=4 --stream-count=100000 --stream-to=/dev/null >/tmp/l 2>&1 & P=$!
sleep 1
[ -d /proc/$P ] && [ "$(cat /sys/bus/platform/devices/5800800.csi/power/runtime_status)" = active ] || { echo NOT STREAMING; cat /tmp/l; exit 1; }
echo "condition | f0 | f4 | f8 | fc"
s "streaming       "
w 0x48 0 0x04; s "clock always on "
w 1 0 0; usleep 50000; s "camera idle     "
w 0x30 0x18 0x5c; usleep 50000; s "camera lines off"
pull 0x555; s "pull-up         "
pull 0xaaa; s "pull-down       "
pull 0x555; s "pull-up again   "
pull 0xaaa; s "pull-down again "
pull 0
devmem $B 32 0xFFFFFFFF; usleep 20000; s "pins disconnected"
devmem $B 32 0xFF222222; w 0x30 0x18 0x44; w 1 0 1; usleep 100000; s "streaming again "
v=$(devmem $H 32); devmem $H 32 0; usleep 5000; s "receiver off    "; devmem $H 32 $v
devmem 0x0581012c 32 0; usleep 5000; s "slow receivers off"; devmem 0x0581012c 32 0x1300
devmem 0x05810120 32 0x13; devmem 0x05810124 32 0x13; devmem 0x05810128 32 0x00280F03; usleep 5000; s "fast path forced"
devmem 0x05810120 32 0; devmem 0x05810124 32 0; devmem 0x05810128 32 0x00280F00
kill $P; sleep 1; echo "running [$(pidof v4l2-ctl)]"
