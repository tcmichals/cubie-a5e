#!/bin/sh
# A7Z: 60 s with all 8 cores busy while both cameras, encoder and NPU stream. Reads the trip bit and temperature.
P=; for i in 1 2 3 4 5 6 7 8; do (while :; do :; done) & P="$P $!"; done
trap 'kill $P 2>/dev/null' EXIT
irq() { awk -v k="$1" '$0 ~ k {for(i=2;i<=9;i++)s+=$i} END{print s+0}' /proc/interrupts; }
n0=$(irq npu); c0=$(irq 'csi'); e0=$(irq cedrus); i=0
while [ $i -lt 12 ]; do i=$((i+1)); sleep 5; echo "$((i*5))s trip=$(i2cget -y -f 5 0x36 0x53) load=$(cut -d' ' -f1 /proc/loadavg) maxtemp=$(cat /sys/class/thermal/thermal_zone*/temp | sort -n | tail -1)"; done
n=$(irq npu); c=$(irq csi); e=$(irq cedrus); echo "irqs in 60 s: npu=$((n-n0)) csi=$((c-c0)) encoder=$((e-e0))"
[ $((n-n0)) -gt 0 ] && [ $((c-c0)) -gt 0 ] && [ $((e-e0)) -gt 0 ] && [ $(($(i2cget -y -f 5 0x36 0x53) & 4)) -ne 0 ] && echo "PASS: stayed on with the trip enabled" || echo "FAIL: something was not running, or the trip was off"
