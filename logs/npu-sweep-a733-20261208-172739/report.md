# NPU sweep: a733 (Radxa Cubie A7Z)

- Date: 20261208-172739
- Kernel: `7.1.0`
- NPU: GC9000 rev 9202 (profile: 8 NN / 0 TP cores, Mesa patches 0001, 0002, 0003, 0004)
- Teflon: `{"host_path": "../mesa-npu-build-a7a/src/gallium/targets/teflon/libteflon.so", "md5": "8b0a265da9f895a3f99609594f744a16", "mesa_npu": "shipped-a7a-20261208-6-gabfae81"}`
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
| npu_irq_line | yes | `14:       8693          0          0          0          0          0          0          0    GICv3  97 Level     36000` |
| npu_temp | yes | `npu-thermal 45694` |
| dmesg_clean_at_start | no (info) | `['[38942.214490] etnaviv-gpu 3600000.npu: timed out waiting for idle: idle=0x7ffbfff7']` |

## Operator map (single-op probes)

Placement: NPU = Teflon claimed every node and the NPU raised IRQs; CLAIMED = claimed, no IRQ (Mesa CPU-staged); PARTIAL = some nodes on the CPU; CPU = Teflon declined it; WRONG = claimed but output differs.

| Probe | TFLite op | Expect | Placement | Verdict | IRQs | Cosine | Max diff | ms | Declined by / detail |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| conv2d_3x3_s1 | CONV_2D | npu | NPU | PASS | 20 | 1.0 | 0.0 | 0.104 |  |
| conv2d_3x3_s2 | CONV_2D | npu | NPU | PASS | 20 | 1.0 | 0.0 | 0.110 |  |
| conv2d_1x1 | CONV_2D | npu | NPU | PASS | 20 | 1.0 | 0.0 | 0.111 |  |
| conv2d_3x3_relu6 | CONV_2D | npu | NPU | PASS | 20 | 1.0 | 0.0 | 0.099 |  |
| conv2d_3x3_valid | CONV_2D | npu | NPU | PASS | 20 | 1.0 | 0.0 | 0.109 |  |
| conv2d_3x3_int8 | CONV_2D | npu | NPU | PASS | 20 | 0.999986 | 1 | 0.211 |  |
| conv2d_3x3_int8_perchannel | CONV_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.034 | mesa: tensor_quantization_supported() rejects per-channel scales (etnaviv_ml.c:640); HW has NN_PER_CHANNEL_QUANT (gap G1) |
| dwconv_3x3_int8_perchannel | DEPTHWISE_CONV_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.008 | mesa: per-channel scales rejected (gap G1) |
| dwconv_3x3_s1 | DEPTHWISE_CONV_2D | npu | NPU | PASS | 20 | 0.999888 | 1 | 0.106 |  |
| dwconv_3x3_s2 | DEPTHWISE_CONV_2D | npu | NPU | PASS | 20 | 1.0 | 0.0 | 0.106 |  |
| fully_connected_64x16 | FULLY_CONNECTED | npu | NPU | PASS | 20 | 1.0 | 0.0 | 0.101 |  |
| add | ADD | npu | NPU | PASS | 20 | 1.0 | 0.0 | 0.104 |  |
| add_relu6 | ADD | npu | NPU | PASS | 20 | 0.999999 | 1 | 0.105 |  |
| add_relu | ADD | npu | NPU | PASS | 20 | 1.0 | 0.0 | 0.084 |  |
| add_alias | ADD | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.006 | mesa: aliased inputs (x + x) declined (patch 0005) |
| residual_conv_add | CONV_2D+ADD | npu | NPU | PASS | 40 | 1.0 | 0.0 | 0.180 |  |
| silu | LOGISTIC+MUL | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.008 | teflon: no MUL case; a733 LOGISTIC needs a TP core (gap G9) |
| sub | SUB | npu | NPU | PASS | 20 | 0.999989 | 1 | 0.101 |  |
| mul | MUL | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.005 | teflon: fill_operation() has no MUL case |
| concat_axis3 | CONCATENATION | claimed | NPU | PASS | 1 | 1.0 | 0.0 | 0.022 |  |
| concat_axis1 | CONCATENATION | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.002 | mesa: only axis 3 / -1 |
| pad_1 | PAD | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.003 | mesa: PAD needs a TP core (tp_core_count == 0) |
| strided_slice_ch | STRIDED_SLICE | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.005 | mesa: etna_ml_operation_supported() has no STRIDED_SLICE case |
| maxpool_2x2_s2 | MAX_POOL_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.005 | mesa: etna_ml_operation_supported() has no POOLING case |
| maxpool_5x5_s1_same | MAX_POOL_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.038 | mesa: no POOLING case (YOLO SPPF) |
| avgpool_2x2_s2 | AVERAGE_POOL_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.005 | mesa: no POOLING case |
| resize_nearest_2x | RESIZE_NEAREST_NEIGHBOR | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.004 | mesa: etna_ml_operation_supported() has no RESIZE case |
| relu | RELU | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.014 | mesa: RELU needs a TP core |
| relu6 | RELU6 | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.016 | teflon: no standalone RELU6 case |
| logistic | LOGISTIC | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.004 | mesa: LOGISTIC needs a TP core |
| tanh | TANH | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.004 | teflon: no TANH case |
| abs_int8 | ABS | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.013 | mesa: ABS needs a TP core |
| leaky_relu | LEAKY_RELU | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.015 | teflon: no LEAKY_RELU case |
| hard_swish | HARD_SWISH | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.003 | teflon: no HARD_SWISH case |
| mean_hw | MEAN | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.012 | teflon: no MEAN case |
| transpose_nhwc_nchw | TRANSPOSE | claimed | CLAIMED | PASS | 0 | 1.0 | 0.0 | 0.019 |  |
| transpose_nchw_nhwc | TRANSPOSE | claimed | NPU | PASS | 1 | 1.0 | 0.0 | 0.018 |  |
| conv_transpose_nchw | CONV_2D+TRANSPOSE | claimed | NPU | PASS | 20 | 1.0 | 0.0 | 0.113 |  |
| conv_transpose_nhwc | CONV_2D+TRANSPOSE | claimed | NPU | PASS | 20 | 1.0 | 0.0 | 0.105 |  |
| reshape | RESHAPE | claimed | NPU | PASS | 1 | 1.0 | 0.0 | 0.014 |  |
| softmax | SOFTMAX | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.002 | teflon: no SOFTMAX case (kept on the CPU on purpose) |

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

## Baseline regressions

- none
