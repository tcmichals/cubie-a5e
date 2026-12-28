w(){ i2ctransfer -f -y 1 w3@0x36 $1 $2 $3 || echo "i2c FAILED"; }
B=0x02000500
st(){ o="$1 |"; for a in 0x058101f0 0x058102f0 0x058103f0 0x058104f0; do o="$o $(for i in 1 2 3 4 5; do devmem $a 32; done|sort -u|tr '\n' ' ');"; done; echo "$o"; }
pull(){ devmem $((B+0x24)) 32 $1; devmem $((B+0x28)) 32 $2; usleep 20000; }
S=$(devmem 0x02000380 32); devmem 0x02000380 32 $((S & ~0x400)); echo "mode $(devmem 0x02000380 32)"
v4l2-ctl -d /dev/video0 --stream-mmap=4 --stream-count=100000 --stream-to=/dev/null >/tmp/l 2>&1 & P=$!
sleep 1
[ -d /proc/$P ] && [ "$(cat /sys/bus/platform/devices/5800800.csi/power/runtime_status)" = active ] || { echo NOT STREAMING; cat /tmp/l; exit 1; }
G=$(devmem 0x05800004 32); devmem 0x05800004 32 0x000F0F0F; echo "gates $G -> $(devmem 0x05800004 32)"
echo "phy0 regs: $(for r in 0x04 0x08 0x0c 0x10 0x14 0x18 0x1c 0x20 0x24 0x28 0x2c 0x30 0x34 0x00; do echo -n "$r=$(devmem $((0x05810100+r)) 32) "; done)"
X=$(devmem 0x0581012c 32)
devmem 0x0581012c 32 0; usleep 10000; st "phy0 +2c=0              "
devmem 0x0581012c 32 $X; usleep 10000; st "phy0 +2c restored       "
for r in 0x04 0x08 0x0c 0x10 0x14 0x18 0x1c 0x20 0x24 0x28 0x2c 0x30 0x34 0x00; do v=$(devmem $((0x05810100+r)) 32); for p in 2 3 4; do devmem $((0x05810000+p*0x100+r)) 32 $v; done; done
echo "phy1 readback ctl $(devmem 0x05810200 32) 2c $(devmem 0x0581022c 32)"
st "1-3 full copy, pins off "
devmem $((B+4)) 32 0x22222222; devmem $((B+8)) 32 0x22222222; devmem $B 32 0x22222222
w 1 0 0; w 0x30 0x18 0x5c; usleep 50000
for k in 1 2; do
pull 0x55555555 0x5555; st "all pull-up             "
pull 0xaaaaaaaa 0xaaaa; st "all pull-down           "
pull 0x99999999 0x9999; st "N up P down             "
pull 0x66666666 0x6666; st "N down P up             "
done
for p in 2 3 4; do devmem $((0x05810000+p*0x100)) 32 0; done
pull 0 0; devmem $B 32 0xFF222222; devmem $((B+4)) 32 0xFFFFFFFF; devmem $((B+8)) 32 0xFFFFFFFF; devmem 0x05800004 32 $G
kill $P; sleep 1; echo "still running [$(pidof v4l2-ctl)]"
