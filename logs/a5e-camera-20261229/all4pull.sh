B=0x02000500
v4l2-ctl -d /dev/video0 --stream-mmap=4 --stream-count=100000 --stream-to=/dev/null >/tmp/l 2>&1 & P=$!; sleep 1
[ "$(cat /sys/bus/platform/devices/5800800.csi/power/runtime_status)" = active ] || { echo NOT STREAMING; cat /tmp/l; exit 1; }
O4=$(devmem $((B+4)) 32); O8=$(devmem $((B+8)) 32); U0=$(devmem $((B+0x24)) 32); U1=$(devmem $((B+0x28)) 32)
CC=$(devmem 0x05800004 32); devmem 0x05800004 32 0x000F0F0F
echo "pins was $O4 $O8 pull $U0 $U1"
for n in 1 2 3; do H=$((0x05810100+n*0x100)); for o in 8 12 24 32 36 40 44 52; do devmem $((H+o)) 32 $(devmem $((0x05810100+o)) 32); done; devmem $H 32 0x04041131; done
devmem $((B+4)) 32 0x22222222; devmem $((B+8)) 32 0x22222222
r(){ usleep 50000; echo "$1 rx0 $(devmem 0x058101f0 32) rx1 $(devmem 0x058102f0 32) rx2 $(devmem 0x058103f0 32) rx3 $(devmem 0x058104f0 32) | freq $(devmem 0x05810134 32) $(devmem 0x05810234 32) $(devmem 0x05810334 32) $(devmem 0x05810434 32)"; }
r "no pull  "
devmem $((B+0x24)) 32 0x55555555; devmem $((B+0x28)) 32 0x55555555; r "pull-up  "
devmem $((B+0x24)) 32 0xaaaaaaaa; devmem $((B+0x28)) 32 0xaaaaaaaa; r "pull-down"
devmem $((B+0x24)) 32 0x55555555; devmem $((B+0x28)) 32 0x55555555; r "pull-up  "
devmem $((B+0x24)) 32 $U0; devmem $((B+0x28)) 32 $U1
for n in 1 2 3; do devmem $((0x05810100+n*0x100)) 32 0; done
devmem $((B+4)) 32 $O4; devmem $((B+8)) 32 $O8; devmem 0x05800004 32 $CC
kill $P; sleep 1; echo done
