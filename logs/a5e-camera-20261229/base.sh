irq(){ grep -iE "csi|isp" /proc/interrupts; }
media-ctl -d /dev/media0 -l '"sun6i-csi-bridge":1->"sun60i-isp":0[0]'
v4l2-ctl -d /dev/video0 --set-fmt-video=width=1920,height=1080,pixelformat=GB10 --get-fmt-video | head -8
echo "irq before:"; irq
v4l2-ctl -d /dev/video0 --stream-mmap=4 --stream-count=300 --stream-to=/tmp/f.raw >/tmp/l 2>&1 & P=$!
sleep 3
echo "csi $(cat /sys/bus/platform/devices/5800800.csi/power/runtime_status)"
if [ "$(cat /sys/bus/platform/devices/5800800.csi/power/runtime_status)" = active ]; then
for r in 0x05810100 0x05810104 0x058101f0 0x058101f4 0x058101f8 0x058101fc 0x05810004; do echo "$r $(devmem $r 32)"; done
echo "sensor stream $(i2ctransfer -f -y 1 w2@0x36 1 0 r1)"
fi
echo "380=$(devmem 0x02000380 32) 384=$(devmem 0x02000384 32) ccu_csi=$(devmem 0x02001c04 32)"
sleep 10; echo "irq after:"; irq
kill $P 2>/dev/null; sleep 1; cat /tmp/l | tail -5; ls -l /tmp/f.raw; dmesg | tail -5
