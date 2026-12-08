# NPU sweep: a733 (Radxa Cubie A7Z)

- Date: 20261208-084102
- Kernel: `7.1.0`
- NPU: GC9000 rev 9202 (profile: 8 NN / 0 TP cores, Mesa patches 0001, 0002, 0003, 0004)
- Teflon: `{"host_path": "../mesa-npu-build-a7a/src/gallium/targets/teflon/libteflon.so", "md5": "8e4bbda88a6e3436848fdfbfb932fd96", "mesa_npu": "shipped-a7a-20261208-4-gb454482-dirty"}`
- **Overall: PASS**

## Preflight

| Check | OK | Value |
| --- | --- | --- |
| kernel_modules_dir | yes | `/lib/modules/7.1.0` |
| etnaviv_probed | yes | `GC9000 rev 9202` |
| npu_revision_matches | yes | `expected 9202, got 9202` |
| render_node_etnaviv | yes | `etnaviv` |
| kconfig_etnaviv | yes | `CONFIG_DRM_ETNAVIV=y` |
| etnaviv_is_module | yes | `False` |
| teflon_libs | yes | `/usr/lib/libteflon.so, /usr/lib/libtensorflow-lite.so` |
| python3 | yes | `Python 3.14.7` |
| npu_irq_line | yes | `14:        195          0          0          0          0          0          0          0    GICv3  97 Level     36000` |
| npu_temp | yes | `npu-thermal 42656` |
| dmesg_clean_at_start | yes | `[]` |

## Operator map (single-op probes)

Placement: NPU = Teflon claimed every node and the NPU raised IRQs; CLAIMED = claimed, no IRQ (Mesa CPU-staged); PARTIAL = some nodes on the CPU; CPU = Teflon declined it; WRONG = claimed but output differs.

| Probe | TFLite op | Expect | Placement | Verdict | IRQs | Cosine | Max diff | ms | Declined by / detail |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| transpose_nhwc_nchw | TRANSPOSE | claimed | NPU | PASS | 1 | 1.0 | 0.0 | 0.024 |  |
| transpose_nchw_nhwc | TRANSPOSE | unknown | CLAIMED | MEASURED | 0 | 1.0 | 0.0 | 0.061 |  |
| conv_transpose_nchw | CONV_2D+TRANSPOSE | unknown | NPU | MEASURED | 20 | 1.0 | 0.0 | 0.133 |  |
| conv_transpose_nhwc | CONV_2D+TRANSPOSE | unknown | NPU | MEASURED | 20 | 1.0 | 0.0 | 0.094 |  |
