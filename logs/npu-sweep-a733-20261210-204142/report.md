# NPU sweep: a733 (Radxa Cubie A7Z)

- Date: 20261210-204142
- Kernel: `7.1.0`
- NPU: GC rev  (profile: 8 NN / 0 TP cores, Mesa patches 0001, 0002, 0003, 0004, 0005, 0006, 0007, 0008, 0009, 0010, 0011, 0012, 0013, 0014)
- Teflon: `{"host_path": "/tmp/claude-1000/-home-tcmichals-projects-cubie-cubie-a5e/c5215480-e18b-4950-9e15-b282af574f86/scratchpad/libteflon-overlap.so", "md5": "ea95442840ace45bad1781563a437b0b", "mesa_npu": "shipped-a7a-0010-7-g708a805-dirty"}`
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
| npu_temp | yes | `npu-thermal 50964` |
| dmesg_clean_at_start | no (info) | `['[ 6730.954937] etnaviv-gpu 3600000.npu: recover hung GPU!', '[ 6732.899321] etnaviv-gpu 3600000.npu: recover hung GPU!` |

## Models

Cosine and max diff: worst invoke (warmup included) of the first run; 1st invoke: the first invoke after load. Same each invoke: every invoke of every run byte-identical. Models with "compared on" take accuracy from the tensors feeding that op.

| Model | Expect | Verdict | Runs | Cosine | 1st invoke | Max diff | Same each invoke | Latency (ms) | NPU IRQs | Ops on CPU | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| yolov8n_int8 | partial | FAIL | 1 | 0.501833 | 0.501833 | 255 | yes | 1951.027 | 140 | ADD×1, CONCAT×2, CONV×63, LOG×58, MAXPOOL×3, MUL×59, PAD×7, QUANT×3, RESIZE×2, SOFTMAX×1, STRIDED_SLICE×20, SUB×1, TRANSPOSE×1 | first invoke cosine 0.501833 < 0.98; kernel: [ 6802.402896] etnaviv-gpu 3600000.npu: recover hung GPU! |

## Kernel errors

- model yolov8n_int8: `[ 6802.402896] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6804.371320] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6806.323321] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6808.274893] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6810.227303] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6812.178936] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6814.131639] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6816.083326] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6818.034940] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6819.986930] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6821.938916] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6823.890911] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6825.842876] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6827.795326] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6829.747322] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6831.698895] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6833.650912] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6835.602935] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6837.554899] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6839.506936] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6841.458934] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6843.412735] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6845.363321] etnaviv-gpu 3600000.npu: recover hung GPU!`
