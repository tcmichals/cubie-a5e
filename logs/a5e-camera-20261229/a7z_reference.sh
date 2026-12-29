smp(){ for i in $(seq 60); do devmem $1 32; done | sort | uniq -c | sort -rn | head -8 | awk '{printf "%s x%s  ",$2,$1}'; }
run(){ # media video isp name csi-dev phy port
M=/dev/media$1; V=/dev/video$2
media-ctl -d $M -l "\"sun6i-csi-bridge\":1->\"$3\":0[0]"
S=$(media-ctl -d $M -p | sed -n 's/^- entity .*: \(imx214 [^ ]*\) .*/\1/p')
for e in "\"$S\":0" '"sun6i-mipi-csi2":0' '"sun6i-mipi-csi2":1' '"sun6i-csi-bridge":0' '"sun6i-csi-bridge":1'; do media-ctl -d $M -V "$e[fmt:SRGGB10_1X10/1920x1080]" || echo "fmt fail $e"; done
v4l2-ctl -d $V --set-fmt-video=width=1920,height=1080,pixelformat=RG10
echo "#### $4 sensor=$S irq before: $(grep "$5" /proc/interrupts | tr -s ' ')"
v4l2-ctl -d $V --stream-mmap=4 --stream-count=400 --stream-to=/dev/null >/tmp/l 2>&1 & P=$!; sleep 2
if [ "$(cat /sys/bus/platform/devices/$5/power/runtime_status)" = active ] && kill -0 $P; then
echo "top $(devmem 0x05810000 32) cal $(smp 0x05810004)"
echo "phy regs $(for o in 0 8 12 24 32 36 40 44; do printf '%x=%s ' $o $(devmem $(($6+o)) 32); done)"
echo "state $(smp $(($6+0xf0)))"
echo "freq  $(smp $(($6+0x34)))"
echo "port pd $(devmem $(($7+0x118)) 32) ph $(smp $(($7+0x11c)))"
else echo NOT ACTIVE; fi
wait $P; tail -c 300 /tmp/l; echo; echo "irq after: $(grep "$5" /proc/interrupts | tr -s ' ')"
media-ctl -d $M -l "\"sun6i-csi-bridge\":1->\"$3\":0[1]"
}
run 1 1 sun60i-isp-ch1 "receiver 0" 5831000.csi 0x05810100 0x05811000
run 0 0 sun60i-isp     "receiver 1" 5800800.csi 0x05810200 0x05811400
