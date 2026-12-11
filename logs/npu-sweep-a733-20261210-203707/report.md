# NPU sweep: a733 (Radxa Cubie A7Z)

- Date: 20261210-203707
- Kernel: `7.1.0`
- NPU: GC9000 rev 9202 (profile: 8 NN / 0 TP cores, Mesa patches 0001, 0002, 0003, 0004, 0005, 0006, 0007, 0008, 0009, 0010, 0011, 0012, 0013, 0014)
- Teflon: `{"host_path": "/tmp/claude-1000/-home-tcmichals-projects-cubie-cubie-a5e/c5215480-e18b-4950-9e15-b282af574f86/scratchpad/libteflon-708a805.so", "md5": "bb11832b3765a52022d40ab6d148f15e", "mesa_npu": "shipped-a7a-0010-7-g708a805"}`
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
| npu_irq_line | yes | `14:       1922          0          0          0          0          0          0          0    GICv3  97 Level     36000` |
| npu_temp | yes | `npu-thermal 45198` |
| dmesg_clean_at_start | yes | `[]` |

## Operator map (single-op probes)

Placement: NPU = Teflon claimed every node and the NPU raised IRQs; CLAIMED = claimed, no IRQ (Mesa CPU-staged); PARTIAL = some nodes on the CPU; CPU = Teflon declined it; WRONG = claimed but output differs from the CPU, or differs between invokes or runs. Cosine and max diff are the worst invoke (warmup included) over all runs.

| Probe | TFLite op | Expect | Placement | Verdict | IRQs | Cosine | 1st invoke | Max diff | Same each invoke | ms | Declined by / detail |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| conv2d_3x3_s1 | CONV_2D | npu | NPU | PASS | 5 | 1.0 | 1.0 | 0.0 | yes | 0.125 |  |
| conv2d_3x3_s2 | CONV_2D | npu | NPU | PASS | 5 | 1.0 | 1.0 | 0.0 | yes | 0.151 |  |
| conv2d_1x1 | CONV_2D | npu | NPU | PASS | 5 | 1.0 | 1.0 | 0.0 | yes | 0.133 |  |
| conv2d_3x3_relu6 | CONV_2D | npu | NPU | PASS | 5 | 1.0 | 1.0 | 0.0 | yes | 0.144 |  |
| conv2d_3x3_valid | CONV_2D | npu | NPU | PASS | 5 | 1.0 | 1.0 | 0.0 | yes | 0.162 |  |
| conv2d_3x3_int8 | CONV_2D | npu | NPU | PASS | 5 | 0.999986 | 0.999986 | 1 | yes | 0.225 |  |
| conv2d_3x3_int8_perchannel | CONV_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.041 | mesa: tensor_quantization_supported() rejects per-channel scales (etnaviv_ml.c:640); HW has NN_PER_CHANNEL_QUANT (gap G1) |
| dwconv_3x3_int8_perchannel | DEPTHWISE_CONV_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.012 | mesa: per-channel scales rejected (gap G1) |
| dwconv_3x3_s1 | DEPTHWISE_CONV_2D | npu | NPU | PASS | 5 | 0.999888 | 0.999888 | 1 | yes | 0.132 |  |
| dwconv_3x3_s2 | DEPTHWISE_CONV_2D | npu | NPU | PASS | 5 | 1.0 | 1.0 | 0.0 | yes | 0.120 |  |
| fully_connected_64x16 | FULLY_CONNECTED | npu | NPU | PASS | 5 | 1.0 | 1.0 | 0.0 | yes | 0.125 |  |
| add | ADD | npu | NPU | PASS | 5 | 1.0 | 1.0 | 0.0 | yes | 0.107 |  |
| add_relu6 | ADD | npu | NPU | PASS | 5 | 0.999999 | 0.999999 | 1 | yes | 0.123 |  |
| add_relu | ADD | npu | NPU | PASS | 5 | 1.0 | 1.0 | 0.0 | yes | 0.124 |  |
| add_alias | ADD | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.008 | mesa: aliased inputs (x + x) declined (patch 0005) |
| residual_conv_add | CONV_2D+ADD | npu | NPU | PASS | 5 | 1.0 | 1.0 | 0.0 | yes | 0.124 |  |
| silu | LOGISTIC+MUL | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.009 | teflon: no MUL case; a733 LOGISTIC needs a TP core (gap G9) |
| sub | SUB | npu | NPU | PASS | 5 | 0.999989 | 0.999989 | 1 | yes | 0.102 |  |
| mul | MUL | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.008 | teflon: fill_operation() has no MUL case |
| concat_axis3 | CONCATENATION | claimed | CLAIMED | PASS | 1 | 1.0 | 1.0 | 0.0 | yes | 0.028 | 1 stray NPU IRQ(s) over 5 invokes |
| concat_axis1 | CONCATENATION | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.005 | mesa: only axis 3 / -1 |
| pad_1 | PAD | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.007 | mesa: PAD needs a TP core (tp_core_count == 0) |
| strided_slice_ch | STRIDED_SLICE | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.008 | mesa: etna_ml_operation_supported() has no STRIDED_SLICE case |
| maxpool_2x2_s2 | MAX_POOL_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.006 | mesa: etna_ml_operation_supported() has no POOLING case |
| maxpool_5x5_s1_same | MAX_POOL_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.038 | mesa: no POOLING case (YOLO SPPF) |
| avgpool_2x2_s2 | AVERAGE_POOL_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.008 | mesa: no POOLING case |
| resize_nearest_2x | RESIZE_NEAREST_NEIGHBOR | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.005 | mesa: etna_ml_operation_supported() has no RESIZE case |
| relu | RELU | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.017 | mesa: RELU needs a TP core |
| relu6 | RELU6 | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.016 | teflon: no standalone RELU6 case |
| logistic | LOGISTIC | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.006 | mesa: LOGISTIC needs a TP core |
| tanh | TANH | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.006 | teflon: no TANH case |
| abs_int8 | ABS | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.015 | mesa: ABS needs a TP core |
| leaky_relu | LEAKY_RELU | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.016 | teflon: no LEAKY_RELU case |
| hard_swish | HARD_SWISH | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.006 | teflon: no HARD_SWISH case |
| mean_hw | MEAN | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.007 | teflon: no MEAN case |
| transpose_nhwc_nchw | TRANSPOSE | claimed | CLAIMED | PASS | 0 | 1.0 | 1.0 | 0.0 | yes | 0.024 |  |
| transpose_nchw_nhwc | TRANSPOSE | claimed | CLAIMED | PASS | 1 | 1.0 | 1.0 | 0.0 | yes | 0.023 | 1 stray NPU IRQ(s) over 5 invokes |
| conv_transpose_nchw | CONV_2D+TRANSPOSE | claimed | NPU | PASS | 5 | 1.0 | 1.0 | 0.0 | yes | 0.160 |  |
| conv_transpose_nhwc | CONV_2D+TRANSPOSE | claimed | NPU | PASS | 5 | 1.0 | 1.0 | 0.0 | yes | 0.132 |  |
| reshape | RESHAPE | claimed | CLAIMED | PASS | 0 | 1.0 | 1.0 | 0.0 | yes | 0.020 |  |
| softmax | SOFTMAX | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 1.0 | 0.0 | yes | 0.005 | teflon: no SOFTMAX case (kept on the CPU on purpose) |

### Ops still on the CPU (candidates to move to the NPU)

- mesa: ABS needs a TP core: abs_int8
- mesa: LOGISTIC needs a TP core: logistic
- mesa: PAD needs a TP core (tp_core_count == 0): pad_1
- mesa: RELU needs a TP core: relu
- mesa: aliased inputs (x + x) declined (patch 0005): add_alias
- mesa: etna_ml_operation_supported() has no POOLING case: maxpool_2x2_s2
- mesa: etna_ml_operation_supported() has no RESIZE case: resize_nearest_2x
- mesa: etna_ml_operation_supported() has no STRIDED_SLICE case: strided_slice_ch
- mesa: no POOLING case: avgpool_2x2_s2
- mesa: no POOLING case (YOLO SPPF): maxpool_5x5_s1_same
- mesa: only axis 3 / -1: concat_axis1
- mesa: per-channel scales rejected (gap G1): dwconv_3x3_int8_perchannel
- mesa: tensor_quantization_supported() rejects per-channel scales (etnaviv_ml.c:640); HW has NN_PER_CHANNEL_QUANT (gap G1): conv2d_3x3_int8_perchannel
- teflon: fill_operation() has no MUL case: mul
- teflon: no HARD_SWISH case: hard_swish
- teflon: no LEAKY_RELU case: leaky_relu
- teflon: no MEAN case: mean_hw
- teflon: no MUL case; a733 LOGISTIC needs a TP core (gap G9): silu
- teflon: no SOFTMAX case (kept on the CPU on purpose): softmax
- teflon: no TANH case: tanh
- teflon: no standalone RELU6 case: relu6

## Models

Cosine and max diff: worst invoke (warmup included) of the first run; 1st invoke: the first invoke after load. Same each invoke: every invoke of every run byte-identical. Models with "compared on" take accuracy from the tensors feeding that op.

| Model | Expect | Verdict | Runs | Cosine | 1st invoke | Max diff | Same each invoke | Latency (ms) | NPU IRQs | Ops on CPU | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| mobilenet_v1_quant | npu | PASS | 2 | 0.999958 | 0.999958 | 31 | yes | 5.574 | 40 | AVGPOOL×1, SOFTMAX×1 |  |
| mobilenet_v2_quant | npu | PASS | 2 | 0.999863 | 0.999863 | 4 | yes | 5.696 | 40 | AVGPOOL×1 |  |
| ssd_mobilenet_v1_quant | partial | PASS | 2 | 0.999997 | 0.999997 | 7 | yes | 12.618 | 120 | CONCAT×2, CONV×6, LOG×1, unknown×1 | compared on inputs of TFLite_Detection_PostProcess;  |
| inception_v1_quant | npu | PASS | 2 | 0.999578 | 0.999578 | 109 | yes | 20.869 | 480 | AVGPOOL×1, MAXPOOL×13, SOFTMAX×1 |  |
| yolov8n_int8 | partial | FAIL | 1 | 0.501833 | 0.501833 | 255 | yes | 1944.602 | 140 | ADD×1, CONCAT×2, CONV×63, LOG×58, MAXPOOL×3, MUL×59, PAD×7, QUANT×3, RESIZE×2, SOFTMAX×1, STRIDED_SLICE×20, SUB×1, TRANSPOSE×1 | 1/2 model runs gave a result; first invoke cosine 0.501833 < 0.98; kernel: [ 6679.244533] etnaviv-gpu 3600000.npu: recover hung GPU! |

## Model switching (one process)

- mobilenet_v1_quant <-> mobilenet_v2_quant: **PASS** 7/7 loads ok=7, unstable=[], kernel errors=0
- conv2d_3x3_s1 <-> mobilenet_v1_quant: **PASS** 7/7 loads ok=7, unstable=[], kernel errors=0

## DRM GEM objects

- before 3, after 3

## Kernel errors

- model yolov8n_int8: `[ 6679.244533] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6695.907314] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6697.875324] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6699.819302] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6701.762923] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6703.707039] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6705.650910] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6707.595323] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6709.539649] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6711.490894] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6713.435640] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6715.387324] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6717.330934] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6719.276532] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6721.226932] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6723.171650] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6725.122902] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6727.067330] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6729.011333] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6730.954937] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6732.899321] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6734.843299] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6736.786954] etnaviv-gpu 3600000.npu: recover hung GPU!`
- model yolov8n_int8: `[ 6738.731305] etnaviv-gpu 3600000.npu: recover hung GPU!`

## Baseline regressions

- none
