# NPU sweep: a733 (Radxa Cubie A7Z)

- Date: 20261208-172558
- Kernel: `7.1.0`
- NPU: GC9000 rev 9202 (profile: 8 NN / 0 TP cores, Mesa patches 0001, 0002, 0003, 0004)
- Teflon: `{"host_path": "../mesa-npu-build-a7a/src/gallium/targets/teflon/libteflon.so", "md5": "8b0a265da9f895a3f99609594f744a16", "mesa_npu": "shipped-a7a-20261208-5-gda32597-dirty"}`
- **Overall: FAIL**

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
| npu_irq_line | yes | `14:       7259          0          0          0          0          0          0          0    GICv3  97 Level     36000` |
| npu_temp | yes | `npu-thermal 48670` |
| dmesg_clean_at_start | no (info) | `['[38942.214490] etnaviv-gpu 3600000.npu: timed out waiting for idle: idle=0x7ffbfff7']` |

## Models

| Model | Expect | Verdict | Cosine | Max diff | Latency (ms) | NPU IRQs | Ops on CPU | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| mobilenet_v1_quant | npu | PASS | 0.999958 | 31 | 5.118 | 200 | AVGPOOL×1, SOFTMAX×1 |  |
| mobilenet_v2_quant | npu | PASS | 0.999863 | 4 | 5.944 | 200 | AVGPOOL×1 |  |
| ssd_mobilenet_v1_quant | partial | FAIL | 0.240769 | 80.0 | 12.473 | 899 | CONCAT×2, CONV×6, LOG×1, unknown×1 | cosine 0.240769 < 0.99 |
