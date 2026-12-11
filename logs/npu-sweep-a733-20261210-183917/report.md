# NPU sweep: a733 (Radxa Cubie A7Z)

- Date: 20261210-183917
- Kernel: `7.1.0`
- NPU: GC9000 rev 9202 (profile: 8 NN / 0 TP cores, Mesa patches 0001, 0002, 0003, 0004, 0005, 0006, 0007, 0008, 0009, 0010, 0011, 0012, 0013, 0014)
- Teflon: `{"host_path": "../bld.a7a/target/usr/lib/libteflon.so", "md5": "16b5e46f3cbb1ec22bf25b3bb0b25d6d", "mesa_npu": "shipped-a7a-0010-6-gb1bb4bc"}`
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
| npu_irq_line | yes | `14:         93          0          0          0          0          0          0          0    GICv3  97 Level     36000` |
| npu_temp | yes | `npu-thermal 47368` |
| dmesg_clean_at_start | no (info) | `['[  276.590997] etnaviv-gpu 3600000.npu: recover hung GPU!']` |

## Models

Cosine and max diff: worst invoke (warmup included) of the first run; 1st invoke: the first invoke after load. Same each invoke: every invoke of every run byte-identical. Models with "compared on" take accuracy from the tensors feeding that op.

| Model | Expect | Verdict | Runs | Cosine | 1st invoke | Max diff | Same each invoke | Latency (ms) | NPU IRQs | Ops on CPU | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| mobilenet_v1_quant | npu | FAIL | 1 | 0.999165 | 0.999165 | 162 | **NO** | 6.541 | 40 | AVGPOOL×1, SOFTMAX×1 | outputs differ between invokes (2 different, first change at invoke 1); kernel: [  294.962816] etnaviv-gpu 3600000.npu: recover hung GPU! |
| mobilenet_v2_quant | npu | FAIL | 1 | 0.983525 | 0.983525 | 88 | **NO** | 6.563 | 40 | AVGPOOL×1 | outputs differ between invokes (2 different, first change at invoke 1); first invoke cosine 0.983525 < 0.999; kernel: [  298.530538] etnaviv-gpu 3600000.npu: recover hung GPU! |
| ssd_mobilenet_v1_quant | partial | FAIL | 1 | 0.975467 | 0.975467 | 232 | **NO** | 14.488 | 186 | CONCAT×2, CONV×6, LOG×1, unknown×1 | compared on inputs of TFLite_Detection_PostProcess; outputs differ between invokes (2 different, first change at invoke 1); inputs of TFLite_Detection_PostProcess: outputs differ between invokes (2 different, first change at invoke 1); inputs of TFLite_Detection_PostProcess: first invoke cosine 0.975467 < 0.999; kernel: [  321.098551] etnaviv-gpu 3600000.npu: recover hung GPU! |
| inception_v1_quant | npu | SKIP | 0 | - | - | - | - | - | - | - | missing /home/tcmichals/projects/cubie/downloads/tflite-models/inception_v1_224_quant.tflite |
| yolov8n_int8 | partial | SKIP | 0 | - | - | - | - | - | - | - | missing /home/tcmichals/projects/cubie/downloads/tflite-models/yolov8n_int8.tflite |

## Model switching (one process)

- mobilenet_v1_quant <-> mobilenet_v2_quant: **FAIL** 7/7 loads ok=7, unstable=['mobilenet_v1_1.0_224_quant', 'mobilenet_v2_1.0_224_quant'], kernel errors=7
- conv2d_3x3_s1 <-> mobilenet_v1_quant: **SKIP** model not available

## Kernel errors

- model mobilenet_v1_quant: `[  294.962816] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model mobilenet_v2_quant: `[  298.530538] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model ssd_mobilenet_v1_quant: `[  321.098551] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model ssd_mobilenet_v1_quant (inputs of TFLite_Detection_PostProcess): `[  324.795941] etnaviv-gpu 3600000.npu: recover hung GPU!`
- switch mobilenet_v1_quant/mobilenet_v2_quant: `[  328.467306] etnaviv-gpu 3600000.npu: recover hung GPU!`
- switch mobilenet_v1_quant/mobilenet_v2_quant: `[  330.402565] etnaviv-gpu 3600000.npu: recover hung GPU!`
- switch mobilenet_v1_quant/mobilenet_v2_quant: `[  332.370811] etnaviv-gpu 3600000.npu: recover hung GPU!`
- switch mobilenet_v1_quant/mobilenet_v2_quant: `[  334.300023] etnaviv-gpu 3600000.npu: recover hung GPU!`
- switch mobilenet_v1_quant/mobilenet_v2_quant: `[  336.284595] etnaviv-gpu 3600000.npu: recover hung GPU!`
- switch mobilenet_v1_quant/mobilenet_v2_quant: `[  338.218992] etnaviv-gpu 3600000.npu: recover hung GPU!`
- switch mobilenet_v1_quant/mobilenet_v2_quant: `[  340.202549] etnaviv-gpu 3600000.npu: recover hung GPU!`

## Incomplete (not a full pass)

- model inception_v1_quant: not run (missing /home/tcmichals/projects/cubie/downloads/tflite-models/inception_v1_224_quant.tflite)
- model yolov8n_int8: not run (missing /home/tcmichals/projects/cubie/downloads/tflite-models/yolov8n_int8.tflite)
- switch conv2d_3x3_s1/mobilenet_v1_quant: not run (model not available)

## Baseline regressions

- model mobilenet_v1_quant: was PASS, now FAIL (outputs differ between invokes (2 different, first change at invoke 1); kernel: [  294.962816] etnaviv-gpu 3600000.npu: recover hung GPU!)
- model mobilenet_v2_quant: was PASS, now FAIL (outputs differ between invokes (2 different, first change at invoke 1); first invoke cosine 0.983525 < 0.999; kernel: [  298.530538] etnaviv-gpu 3600000.npu: recover hung GPU!)
- model ssd_mobilenet_v1_quant: was PASS, now FAIL (outputs differ between invokes (2 different, first change at invoke 1); inputs of TFLite_Detection_PostProcess: outputs differ between invokes (2 different, first change at invoke 1); inputs of TFLite_Detection_PostProcess: first invoke cosine 0.975467 < 0.999; kernel: [  321.098551] etnaviv-gpu 3600000.npu: recover hung GPU!)
