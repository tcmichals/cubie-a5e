# NPU sweep: a733 (Radxa Cubie A7Z)

- Date: 20261210-204128
- Kernel: `7.1.0`
- NPU: GC rev  (profile: 8 NN / 0 TP cores, Mesa patches 0001, 0002, 0003, 0004, 0005, 0006, 0007, 0008, 0009, 0010, 0011, 0012, 0013, 0014)
- Teflon: `{}`
- **Overall: FAIL**

## Preflight

| Check | OK | Value |
| --- | --- | --- |
| kernel_modules_dir | yes | `/lib/modules/7.1.0` |
| etnaviv_probed | **NO** | `GC rev ` |
| npu_revision_matches | **NO** | `expected 9202, got ` |
| render_node_etnaviv | yes | `etnaviv` |
| kconfig_etnaviv | yes | `CONFIG_DRM_ETNAVIV=y` |
| etnaviv_is_module | yes | `False` |
| teflon_libs | yes | `/usr/lib/libteflon.so, /usr/lib/libtensorflow-lite.so` |
| python3 | yes | `Python 3.14.7` |
| npu_irq_line | yes | `14:       4332          0          0          0          0          0          0          0    GICv3  97 Level     36000` |
| npu_temp | yes | `npu-thermal 50902` |
| dmesg_clean_at_start | no (info) | `['[ 6730.954937] etnaviv-gpu 3600000.npu: recover hung GPU!', '[ 6732.899321] etnaviv-gpu 3600000.npu: recover hung GPU!` |
