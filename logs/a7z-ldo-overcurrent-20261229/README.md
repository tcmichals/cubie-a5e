# A7Z: AXP8191 LDO over-current shutdown (2026-12-29)
`oc_shutdown_a7z.sh` on 7.1.0, idle, no camera or NPU load: REG 53H bit 2 on for 10 s (0xab -> 0xaf). The board stayed on (`result.txt`),
settings restored. So no LDO is over current at idle. Not tested under load, and not tested on the A7A (not reachable).

- Datasheet: AXP8191 V1.0, REG 53H bit 2 = LDO over-current power off, default 0. REG 52H and 53H bits 0, 1, 3 (DCDC under/over voltage,
  over temperature) are on.
- Allwinner's driver sets bit 2 unless the device tree has `pmu_over_current = <0>` (`axp2101.c`, `axp8191_dts_parse`).
- CLDO3 reads 0x0d = 1.8 V (VDD18-DRAM on the A7A v1.10 and A7Z v2.00 schematics).
