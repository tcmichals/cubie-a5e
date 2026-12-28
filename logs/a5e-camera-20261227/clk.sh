mount | grep -q debugfs || mount -t debugfs d /sys/kernel/debug
C=/sys/kernel/debug/clk
S=$(devmem 0x02000380 32); devmem 0x02000380 32 $((S & ~0x400))
v4l2-ctl -d /dev/video0 --stream-mmap=4 --stream-count=100000 --stream-to=/dev/null >/tmp/l 2>&1 & P=$!
sleep 1
[ -d /proc/$P ] && [ "$(cat /sys/bus/platform/devices/5800800.csi/power/runtime_status)" = active ] || { echo NOT STREAMING; cat /tmp/l; exit 1; }
echo "== clocks while streaming"; head -3 $C/clk_summary | cut -c1-120
grep -E "video|csi|isp|mbus|periph0-(300|400|480)" $C/clk_summary | cut -c1-120
echo "== csi parent chain"; for c in csi isp; do echo "$c parent=$(cat $C/$c/clk_parent 2>/dev/null) rate=$(cat $C/$c/clk_rate 2>/dev/null) possible=$(cat $C/$c/clk_possible_parents 2>/dev/null)"; done
echo "== raw CCU regs"; for o in 0x040 0x048 0x050 0x068 0x800 0x804 0xC04 0xC08 0xC0C 0xC10 0xC14 0xC18 0xC1C 0xC20 0xC2C 0xC4C 0xE34; do echo "ccu+$o $(devmem $((0x02001000+o)) 32)"; done
echo "== power domains"; cat /sys/kernel/debug/pm_genpd/pm_genpd_summary 2>/dev/null | grep -iE "domain|vi|VI|58" | head
echo "== csi top"; for o in 0x000 0x004 0x008 0x00c 0x010; do echo "k+$o $(devmem $((0x05800000+o)) 32)"; done
kill $P; sleep 1; echo "running [$(pidof v4l2-ctl)]"
