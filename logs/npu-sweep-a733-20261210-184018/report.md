# NPU sweep: a733 (Radxa Cubie A7Z)

- Date: 20261210-184018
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
| npu_irq_line | yes | `14:        694          0          0          0          0          0          0          0    GICv3  97 Level     36000` |
| npu_temp | yes | `npu-thermal 48236` |
| dmesg_clean_at_start | no (info) | `['[  332.370811] etnaviv-gpu 3600000.npu: recover hung GPU!', '[  334.300023] etnaviv-gpu 3600000.npu: recover hung GPU!` |

## Models

Cosine and max diff: worst invoke (warmup included) of the first run; 1st invoke: the first invoke after load. Same each invoke: every invoke of every run byte-identical. Models with "compared on" take accuracy from the tensors feeding that op.

| Model | Expect | Verdict | Runs | Cosine | 1st invoke | Max diff | Same each invoke | Latency (ms) | NPU IRQs | Ops on CPU | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| mobilenet_v1_quant | npu | FAIL | 1 | 0.999165 | 0.999165 | 162 | **NO** | 6.526 | 40 | AVGPOOL×1, SOFTMAX×1 | outputs differ between invokes (2 different, first change at invoke 1); kernel: [  361.971308] etnaviv-gpu 3600000.npu: recover hung GPU! |
| mobilenet_v2_quant | npu | FAIL | 1 | 0.983525 | 0.983525 | 88 | **NO** | 6.585 | 40 | AVGPOOL×1 | outputs differ between invokes (2 different, first change at invoke 1); first invoke cosine 0.983525 < 0.999; kernel: [  366.010538] etnaviv-gpu 3600000.npu: recover hung GPU! |
| ssd_mobilenet_v1_quant | partial | FAIL | 1 | 0.975467 | 0.975467 | 232 | **NO** | 14.118 | 172 | CONCAT×2, CONV×6, LOG×1, unknown×1 | compared on inputs of TFLite_Detection_PostProcess; outputs differ between invokes (2 different, first change at invoke 1); inputs of TFLite_Detection_PostProcess: outputs differ between invokes (2 different, first change at invoke 1); inputs of TFLite_Detection_PostProcess: first invoke cosine 0.975467 < 0.999; kernel: [  370.058550] etnaviv-gpu 3600000.npu: recover hung GPU! |
| inception_v1_quant | npu | SKIP | 0 | - | - | - | - | - | - | - | missing /home/tcmichals/projects/cubie/downloads/tflite-models/inception_v1_224_quant.tflite |
| yolov8n_int8 | partial | SKIP | 0 | - | - | - | - | - | - | - | missing /home/tcmichals/projects/cubie/downloads/tflite-models/yolov8n_int8.tflite |

## Kernel errors

- model mobilenet_v1_quant: `[  361.971308] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model mobilenet_v2_quant: `[  366.010538] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model ssd_mobilenet_v1_quant: `[  370.058550] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model ssd_mobilenet_v1_quant (inputs of TFLite_Detection_PostProcess): `[  373.802564] etnaviv-gpu 3600000.npu: recover hung GPU!`

## Incomplete (not a full pass)

- model inception_v1_quant: not run (missing /home/tcmichals/projects/cubie/downloads/tflite-models/inception_v1_224_quant.tflite)
- model yolov8n_int8: not run (missing /home/tcmichals/projects/cubie/downloads/tflite-models/yolov8n_int8.tflite)

## Baseline regressions

- model mobilenet_v1_quant: was PASS, now FAIL (outputs differ between invokes (2 different, first change at invoke 1); kernel: [  361.971308] etnaviv-gpu 3600000.npu: recover hung GPU!)
- model mobilenet_v2_quant: was PASS, now FAIL (outputs differ between invokes (2 different, first change at invoke 1); first invoke cosine 0.983525 < 0.999; kernel: [  366.010538] etnaviv-gpu 3600000.npu: recover hung GPU!)
- model ssd_mobilenet_v1_quant: was PASS, now FAIL (outputs differ between invokes (2 different, first change at invoke 1); inputs of TFLite_Detection_PostProcess: outputs differ between invokes (2 different, first change at invoke 1); inputs of TFLite_Detection_PostProcess: first invoke cosine 0.975467 < 0.999; kernel: [  370.058550] etnaviv-gpu 3600000.npu: recover hung GPU!)
