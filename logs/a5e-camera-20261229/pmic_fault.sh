#!/bin/sh
# A5E, 7.1: is an LDO of the AXP717 over its current limit? Read only.
mount -t debugfs none /sys/kernel/debug 2>/dev/null
R=$(ls -d /sys/kernel/debug/regmap/*-0034 | head -1); [ -n "$R" ] || { echo "FAIL: AXP717 regmap not found"; exit 1; }
r() { sed -n "s/^0*$1: //p" "$R/registers"; }
for t in 1 2 3; do
  echo "try $t: fault08=$(r 08) offsrc21=$(r 21) offen22=$(r 22) irqen42=$(r 42) irq4a=$(r 4a) ldo_en90=$(r 90) ldo_en91=$(r 91) cldo1_9b=$(r 9b)"; sleep 2
done
v=$(r 4a); [ -n "$v" ] || { echo "FAIL: register 4a not readable"; exit 1; }
[ $((0x$v & 0x40)) -ne 0 ] && echo "LDO OVER CURRENT flag is SET" || echo "LDO over current flag is not set"
grep -E 'cldo|aldo|bldo|vcc-pc' /sys/kernel/debug/regulator/regulator_summary
dmesg | grep -iE 'axp|over.?current' | tail
