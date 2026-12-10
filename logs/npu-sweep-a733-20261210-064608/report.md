# NPU sweep: a733 (Radxa Cubie A7Z)

- Date: 20261210-064608
- Kernel: `7.1.0`
- NPU: GC9000 rev 9202 (profile: 8 NN / 0 TP cores, Mesa patches 0001, 0002, 0003, 0004, 0005, 0006, 0007, 0008, 0009, 0010, 0011, 0012, 0013, 0014)
- Teflon: `{"host_path": "/tmp/claude-1000/-home-tcmichals-projects-cubie-cubie-a5e/c5215480-e18b-4950-9e15-b282af574f86/scratchpad/libteflon-overlap.so", "md5": "ea95442840ace45bad1781563a437b0b", "mesa_npu": "shipped-a7a-0010-6-gb1bb4bc"}`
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
| npu_irq_line | yes | `14:          0          0          0          0          0          0          0          0    GICv3  97 Level     36000` |
| npu_temp | yes | `npu-thermal 43586` |
| dmesg_clean_at_start | yes | `[]` |

## Models

Cosine and max diff: worst invoke (warmup included) of the first run; 1st invoke: the first invoke after load. Same each invoke: every invoke of every run byte-identical. Models with "compared on" take accuracy from the tensors feeding that op.

| Model | Expect | Verdict | Runs | Cosine | 1st invoke | Max diff | Same each invoke | Latency (ms) | NPU IRQs | Ops on CPU | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| mobilenet_v1_quant | npu | FAIL | 3 | 0.999958 | 0.999958 | 31 | yes | 6.269 | 60 | AVGPOOL×1, SOFTMAX×1 | latency 6.27 ms > 6.0 ms; latency 6.29 ms > 6.0 ms; latency 6.30 ms > 6.0 ms |
| mobilenet_v2_quant | npu | PASS | 3 | 0.999863 | 0.999863 | 4 | yes | 6.431 | 60 | AVGPOOL×1 |  |
| ssd_mobilenet_v1_quant | partial | PASS | 3 | 0.999997 | 0.999997 | 7 | yes | 13.817 | 286 | CONCAT×2, CONV×6, LOG×1, unknown×1 | compared on inputs of TFLite_Detection_PostProcess;  |
| inception_v1_quant | npu | SKIP | 0 | - | - | - | - | - | - | - | missing /home/tcmichals/projects/cubie/downloads/tflite-models/inception_v1_224_quant.tflite |
| yolov8n_int8 | partial | SKIP | 0 | - | - | - | - | - | - | - | missing /home/tcmichals/projects/cubie/downloads/tflite-models/yolov8n_int8.tflite |

## Model switching (one process)

- mobilenet_v1_quant <-> mobilenet_v2_quant: **PASS** 7/7 loads ok=7, unstable=[], kernel errors=0
- conv2d_3x3_s1 <-> mobilenet_v1_quant: **SKIP** model not available

## Incomplete (not a full pass)

- model inception_v1_quant: not run (missing /home/tcmichals/projects/cubie/downloads/tflite-models/inception_v1_224_quant.tflite)
- model yolov8n_int8: not run (missing /home/tcmichals/projects/cubie/downloads/tflite-models/yolov8n_int8.tflite)
- switch conv2d_3x3_s1/mobilenet_v1_quant: not run (model not available)
