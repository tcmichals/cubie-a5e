# NPU sweep: a733 (Radxa Cubie A7Z)

- Date: 20261208-171804
- Kernel: `7.1.0`
- NPU: GC9000 rev 9202 (profile: 8 NN / 0 TP cores, Mesa patches 0001, 0002, 0003, 0004)
- Teflon: `{"host_path": "../mesa-npu-build-a7a/src/gallium/targets/teflon/libteflon.so", "md5": "8e4bbda88a6e3436848fdfbfb932fd96", "mesa_npu": "shipped-a7a-20261208-5-gda32597"}`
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
| npu_irq_line | yes | `14:        618          0          0          0          0          0          0          0    GICv3  97 Level     36000` |
| npu_temp | yes | `npu-thermal 42718` |
| dmesg_clean_at_start | yes | `[]` |

## Models

| Model | Expect | Verdict | Cosine | Max diff | Latency (ms) | NPU IRQs | Ops on CPU | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| mobilenet_v1_quant | npu | FAIL | 0.999958 | 31 | 8.385 | 100 | AVGPOOL×1, SOFTMAX×1 | latency 8.39 ms > 6.0 ms |
| mobilenet_v2_quant | npu | FAIL | 0.999863 | 4 | 10.996 | 100 | AVGPOOL×1 | latency 11.00 ms > 6.5 ms |
| ssd_mobilenet_v1_quant | partial | KNOWN-GAP | 0.240769 | 80.0 | 20.797 | 529 | CONCAT×2, CONV×6, LOG×1, unknown×1 | cosine 0.240769 < 0.99 |
| inception_v1_quant | npu | SKIP | - | - | - | - | - | missing /home/tcmichals/projects/cubie/downloads/tflite-models/inception_v1_224_quant.tflite |
| yolov8n_int8 | partial | SKIP | - | - | - | - | - | missing /home/tcmichals/projects/cubie/downloads/tflite-models/yolov8n_int8.tflite |

## Model switching (one process)

- mobilenet_v1_quant <-> mobilenet_v2_quant: **PASS** 7/7 loads ok=7, unstable=[], kernel errors=0
- conv2d_3x3_s1 <-> mobilenet_v1_quant: **SKIP** model not available

## DRM GEM objects

- before 0, after 0
