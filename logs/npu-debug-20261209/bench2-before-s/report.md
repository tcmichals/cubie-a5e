# NPU sweep: a733 (Radxa Cubie A7Z)

- Date: 20261209-230724
- Kernel: `7.1.0`
- NPU: GC9000 rev 9202 (profile: 8 NN / 0 TP cores, Mesa patches 0001, 0002, 0003, 0004)
- Teflon: `{"host_path": "/tmp/claude-1000/-home-tcmichals-projects-cubie-cubie-a5e/c5215480-e18b-4950-9e15-b282af574f86/scratchpad/libteflon-before-s.so", "md5": "215e2f606f06b6e6d168fea59bb24ffc", "mesa_npu": "shipped-a7a-0010-5-g7668515"}`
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
| npu_irq_line | yes | `14:      15482          0          0          0          0          0          0          0    GICv3  97 Level     36000` |
| npu_temp | yes | `npu-thermal 48980` |
| dmesg_clean_at_start | no (info) | `['[17125.610309] etnaviv-gpu 3600000.npu: recover hung GPU!', '[17128.148345] etnaviv-gpu 3600000.npu: recover hung GPU!` |

## Operator map (single-op probes)

Placement: NPU = Teflon claimed every node and the NPU raised IRQs; CLAIMED = claimed, no IRQ (Mesa CPU-staged); PARTIAL = some nodes on the CPU; CPU = Teflon declined it; WRONG = claimed but output differs.

| Probe | TFLite op | Expect | Placement | Verdict | IRQs | Cosine | Max diff | ms | Declined by / detail |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| conv2d_3x3_s1 | CONV_2D | npu | NPU | PASS | 5 | 1.0 | 0.0 | 0.135 |  |
| conv2d_3x3_s2 | CONV_2D | npu | NPU | PASS | 5 | 1.0 | 0.0 | 0.112 |  |
| conv2d_1x1 | CONV_2D | npu | NPU | PASS | 5 | 1.0 | 0.0 | 0.134 |  |
| conv2d_3x3_relu6 | CONV_2D | npu | NPU | PASS | 5 | 1.0 | 0.0 | 0.135 |  |
| conv2d_3x3_valid | CONV_2D | npu | NPU | PASS | 5 | 1.0 | 0.0 | 0.131 |  |
| conv2d_3x3_int8 | CONV_2D | npu | NPU | PASS | 5 | 0.999986 | 1 | 0.255 |  |
| conv2d_3x3_int8_perchannel | CONV_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.032 | mesa: tensor_quantization_supported() rejects per-channel scales (etnaviv_ml.c:640); HW has NN_PER_CHANNEL_QUANT (gap G1) |
| dwconv_3x3_int8_perchannel | DEPTHWISE_CONV_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.009 | mesa: per-channel scales rejected (gap G1) |
| dwconv_3x3_s1 | DEPTHWISE_CONV_2D | npu | NPU | PASS | 5 | 0.999888 | 1 | 0.131 |  |
| dwconv_3x3_s2 | DEPTHWISE_CONV_2D | npu | NPU | PASS | 5 | 1.0 | 0.0 | 0.142 |  |
| fully_connected_64x16 | FULLY_CONNECTED | npu | NPU | PASS | 5 | 1.0 | 0.0 | 0.112 |  |
| add | ADD | npu | NPU | PASS | 5 | 1.0 | 0.0 | 0.108 |  |
| add_relu6 | ADD | npu | NPU | PASS | 5 | 0.999999 | 1 | 0.129 |  |
| add_relu | ADD | npu | NPU | PASS | 5 | 1.0 | 0.0 | 0.133 |  |
| add_alias | ADD | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.008 | mesa: aliased inputs (x + x) declined (patch 0005) |
| residual_conv_add | CONV_2D+ADD | npu | NPU | PASS | 10 | 1.0 | 0.0 | 0.175 |  |
| silu | LOGISTIC+MUL | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.013 | teflon: no MUL case; a733 LOGISTIC needs a TP core (gap G9) |
| sub | SUB | npu | NPU | PASS | 5 | 0.999989 | 1 | 0.117 |  |
| mul | MUL | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.007 | teflon: fill_operation() has no MUL case |
| concat_axis3 | CONCATENATION | claimed | NPU | PASS | 1 | 1.0 | 0.0 | 0.032 |  |
| concat_axis1 | CONCATENATION | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.007 | mesa: only axis 3 / -1 |
| pad_1 | PAD | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.006 | mesa: PAD needs a TP core (tp_core_count == 0) |
| strided_slice_ch | STRIDED_SLICE | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.008 | mesa: etna_ml_operation_supported() has no STRIDED_SLICE case |
| maxpool_2x2_s2 | MAX_POOL_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.007 | mesa: etna_ml_operation_supported() has no POOLING case |
| maxpool_5x5_s1_same | MAX_POOL_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.040 | mesa: no POOLING case (YOLO SPPF) |
| avgpool_2x2_s2 | AVERAGE_POOL_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.010 | mesa: no POOLING case |
| resize_nearest_2x | RESIZE_NEAREST_NEIGHBOR | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.008 | mesa: etna_ml_operation_supported() has no RESIZE case |
| relu | RELU | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.017 | mesa: RELU needs a TP core |
| relu6 | RELU6 | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.015 | teflon: no standalone RELU6 case |
| logistic | LOGISTIC | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.006 | mesa: LOGISTIC needs a TP core |
| tanh | TANH | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.008 | teflon: no TANH case |
| abs_int8 | ABS | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.016 | mesa: ABS needs a TP core |
| leaky_relu | LEAKY_RELU | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.015 | teflon: no LEAKY_RELU case |
| hard_swish | HARD_SWISH | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.006 | teflon: no HARD_SWISH case |
| mean_hw | MEAN | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.010 | teflon: no MEAN case |
| transpose_nhwc_nchw | TRANSPOSE | claimed | CLAIMED | PASS | 0 | 1.0 | 0.0 | 0.029 |  |
| transpose_nchw_nhwc | TRANSPOSE | claimed | CLAIMED | PASS | 0 | 1.0 | 0.0 | 0.028 |  |
| conv_transpose_nchw | CONV_2D+TRANSPOSE | claimed | NPU | PASS | 5 | 1.0 | 0.0 | 0.124 |  |
| conv_transpose_nhwc | CONV_2D+TRANSPOSE | claimed | NPU | PASS | 5 | 1.0 | 0.0 | 0.130 |  |
| reshape | RESHAPE | claimed | NPU | PASS | 1 | 1.0 | 0.0 | 0.019 |  |
| softmax | SOFTMAX | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.004 | teflon: no SOFTMAX case (kept on the CPU on purpose) |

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

| Model | Expect | Verdict | Cosine | Max diff | Latency (ms) | NPU IRQs | Ops on CPU | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| mobilenet_v1_quant | npu | FAIL | 0.999958 | 31 | 6.303 | 40 | AVGPOOL×1, SOFTMAX×1 | latency 6.30 ms > 6.0 ms |
| mobilenet_v2_quant | npu | PASS | 0.999863 | 4 | 6.405 | 40 | AVGPOOL×1 |  |
| ssd_mobilenet_v1_quant | partial | FAIL | 0.240769 | 80.0 | 13.541 | 166 | CONCAT×2, CONV×6, LOG×1, unknown×1 | cosine 0.240769 < 0.99 |
| inception_v1_quant | npu | SKIP | - | - | - | - | - | missing /home/tcmichals/projects/cubie/downloads/tflite-models/inception_v1_224_quant.tflite |
| yolov8n_int8 | partial | SKIP | - | - | - | - | - | missing /home/tcmichals/projects/cubie/downloads/tflite-models/yolov8n_int8.tflite |

## Model switching (one process)

- mobilenet_v1_quant <-> mobilenet_v2_quant: **FAIL** 7/7 loads ok=7, unstable=['mobilenet_v2_1.0_224_quant'], kernel errors=0
- conv2d_3x3_s1 <-> mobilenet_v1_quant: **PASS** 7/7 loads ok=7, unstable=[], kernel errors=0

## DRM GEM objects

- before 3, after 3

## Incomplete (not a full pass)

- model inception_v1_quant: not run (missing /home/tcmichals/projects/cubie/downloads/tflite-models/inception_v1_224_quant.tflite)
- model yolov8n_int8: not run (missing /home/tcmichals/projects/cubie/downloads/tflite-models/yolov8n_int8.tflite)

## Baseline regressions

- op transpose_nchw_nhwc: NPU -> CLAIMED
