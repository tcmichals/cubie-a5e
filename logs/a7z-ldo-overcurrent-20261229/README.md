# A7Z: AXP8191 LDO over-current shutdown (2026-12-29)
`oc_shutdown_a7z.sh` on 7.1.0, idle, no camera or NPU load: REG 53H bit 2 on for 10 s (0xab -> 0xaf). The board stayed on (`result.txt`),
settings restored. So no LDO is over current at idle. Not tested under load, and not tested on the A7A (not reachable).

- Datasheet: AXP8191 V1.0, REG 53H bit 2 = LDO over-current power off, default 0. REG 52H and 53H bits 0, 1, 3 (DCDC under/over voltage,
  over temperature) are on.
- Allwinner's driver sets bit 2 unless the device tree has `pmu_over_current = <0>` (`axp2101.c`, `axp8191_dts_parse`).
- CLDO3 reads 0x0d = 1.8 V (VDD18-DRAM on the A7A v1.10 and A7Z v2.00 schematics).

## New kernel booted on the A7Z, trip enabled by the driver
Kernel `149ad005203c` (7.1.0, vermagic equal to the board's modules), previous Image and DTB kept in `/root/pre-ocp-20261229/` on the board.
- After boot REG 53H = 0xaf without any manual write: the driver sets the bit. LDO on/off registers and CLDO3 voltage unchanged.
  Wi-Fi, 7 video devices and the NPU came up (`boot-serial.txt`).
- `load_test.sh`: both IMX214 cameras, ISP, H.264 encoder, NPU (SSD-MobileNetV1) and 8 busy cores for 60 s: PASS, the board stayed on
  (`load-result.txt`). Highest temperature 57 °C and still rising at the end. Checked: interrupts of each block and the network
  stream; the pictures were not looked at. An earlier run without CPU load also stayed on.
- Not tested: Wi-Fi plus SD card writes at full rate, the E902 and flight sensors, long runs, a real overload.
- `refcount_warn_saturate` in `sunxi_pmx_free` at 0.096 s (pin controller probe is deferred and frees its GPIO hogs). Not in the power
  chip code. Not known if the previous kernel had it too.
