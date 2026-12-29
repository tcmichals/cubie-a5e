T=0x05810000; C=0x05810004
v4l2-ctl -d /dev/video0 --stream-mmap=4 --stream-count=100000 --stream-to=/dev/null >/tmp/l 2>&1 & P=$!; sleep 1
[ "$(cat /sys/bus/platform/devices/5800800.csi/power/runtime_status)" = active ] || { echo NOT STREAMING; cat /tmp/l; exit 1; }
T0=$(devmem $T 32); C0=$(devmem $C 32)
r(){ usleep 20000; echo "$1 top $(devmem $T 32) cal $(devmem $C 32) state $(devmem 0x058101f0 32) freq $(devmem 0x05810134 32)"; }
r "as driver        "
devmem $C 32 0xa6; r "soft only, set=a "
devmem $C 32 0x156; r "soft only, set=15"
devmem $C 32 0xa1; devmem $C 32 0xa5; usleep 100000; r "auto only        "
devmem $T 32 0; r "top all off      "
devmem $C 32 0xa5; r "off, default cal "
devmem $T 32 0x50C; r "vref+ldo, reset  "; devmem $T 32 0x50D; r "+pwdnz           "; devmem $T 32 0x50F; r "+rstn (UM vrefs) "
devmem $C 32 0xa1; devmem $C 32 0xa5; usleep 100000; r "auto recal       "
devmem 0x05810100 32 0x04041130; usleep 5000; devmem 0x05810100 32 0x04041131; r "phy restart      "
devmem $T 32 $T0; devmem $C 32 $((C0 & 0x1f7)); kill $P; sleep 1
echo "PMIC:"; i2cdetect -l 2>/dev/null; for r in 0x90 0x91 0x9b 0x9c 0x9d 0x9e; do echo "$r $(i2cget -f -y $(ls -d /sys/bus/i2c/devices/*-0034 | sed 's/.*\/\([0-9]*\)-0034/\1/' | head -1) 0x34 $r)"; done
for d in /sys/class/regulator/regulator.*; do echo "$(cat $d/name) $(cat $d/state 2>/dev/null) $(cat $d/microvolts 2>/dev/null)"; done
