# NPU sweep: a733 (Radxa Cubie A7Z)

- Date: 20261208-082013
- Kernel: `7.1.0`
- NPU: GC9000 rev 9202 (profile: 8 NN / 0 TP cores, Mesa patches 0001, 0002, 0003, 0004)
- Teflon: `{"board_path": "/usr/lib/libteflon.so"}`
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
| npu_temp | yes | `npu-thermal 41602` |
| dmesg_clean_at_start | yes | `[]` |

## Operator map (single-op probes)

Placement: NPU = Teflon claimed every node and the NPU raised IRQs; CLAIMED = claimed, no IRQ (Mesa CPU-staged); PARTIAL = some nodes on the CPU; CPU = Teflon declined it; WRONG = claimed but output differs.

| Probe | TFLite op | Expect | Placement | Verdict | IRQs | Cosine | Max diff | ms | Declined by / detail |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| conv2d_3x3_s1 | CONV_2D | npu | NPU | PASS | 5 | 1.0 | 0.0 | 0.206 |  |
| conv2d_3x3_s2 | CONV_2D | npu | NPU | PASS | 5 | 1.0 | 0.0 | 0.122 |  |
| conv2d_1x1 | CONV_2D | npu | NPU | PASS | 5 | 1.0 | 0.0 | 0.209 |  |
| conv2d_3x3_relu6 | CONV_2D | npu | NPU | PASS | 5 | 1.0 | 0.0 | 0.218 |  |
| conv2d_3x3_valid | CONV_2D | npu | NPU | PASS | 5 | 1.0 | 0.0 | 0.105 |  |
| conv2d_3x3_int8 | CONV_2D | npu | NPU | PASS | 5 | 0.999986 | 1 | 0.749 |  |
| conv2d_3x3_int8_perchannel | CONV_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.070 | mesa: tensor_quantization_supported() rejects per-channel scales (etnaviv_ml.c:640); HW has NN_PER_CHANNEL_QUANT (gap G1) |
| dwconv_3x3_int8_perchannel | DEPTHWISE_CONV_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.011 | mesa: per-channel scales rejected (gap G1) |
| dwconv_3x3_s1 | DEPTHWISE_CONV_2D | npu | NPU | PASS | 5 | 0.999888 | 1 | 0.177 |  |
| dwconv_3x3_s2 | DEPTHWISE_CONV_2D | npu | NPU | PASS | 5 | 1.0 | 0.0 | 0.105 |  |
| fully_connected_64x16 | FULLY_CONNECTED | unknown | NPU | MEASURED | 5 | 1.0 | 0.0 | 0.143 |  |
| add | ADD | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.009 | mesa: etna_ml_operation_supported() returns false when NN_TENSOR_ADD_EXT_CMD is set (patch 0002) |
| add_relu6 | ADD | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.008 | mesa: patch 0002 (as add); fused ReLU6 also not copied in the v7/v8 lowering |
| add_relu | ADD | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.009 | mesa: patch 0002 (as add); fused ReLU not copied before mesa-npu adc1b50 |
| add_alias | ADD | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.017 | mesa: patch 0002; aliased inputs declined in mesa-npu adc1b50 |
| residual_conv_add | CONV_2D+ADD | partial | PARTIAL | KNOWN-GAP | 5 | 1.0 | 0.0 | 0.202 | on the CPU: ADD |
| silu | LOGISTIC+MUL | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.011 | teflon: no MUL case; a733 LOGISTIC needs a TP core (gap G9) |
| sub | SUB | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.073 | mesa: patch 0002 (as add) |
| mul | MUL | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.015 | teflon: fill_operation() has no MUL case |
| concat_axis3 | CONCATENATION | claimed | CLAIMED | PASS | 0 | 1.0 | 0.0 | 0.073 |  |
| concat_axis1 | CONCATENATION | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.005 | mesa: only axis 3 / -1 |
| pad_1 | PAD | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.011 | mesa: PAD needs a TP core (tp_core_count == 0) |
| strided_slice_ch | STRIDED_SLICE | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.016 | mesa: etna_ml_operation_supported() has no STRIDED_SLICE case |
| maxpool_2x2_s2 | MAX_POOL_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.007 | mesa: etna_ml_operation_supported() has no POOLING case |
| maxpool_5x5_s1_same | MAX_POOL_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.076 | mesa: no POOLING case (YOLO SPPF) |
| avgpool_2x2_s2 | AVERAGE_POOL_2D | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.019 | mesa: no POOLING case |
| resize_nearest_2x | RESIZE_NEAREST_NEIGHBOR | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.022 | mesa: etna_ml_operation_supported() has no RESIZE case |
| relu | RELU | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.016 | mesa: RELU needs a TP core |
| relu6 | RELU6 | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.035 | teflon: no standalone RELU6 case |
| logistic | LOGISTIC | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.006 | mesa: LOGISTIC needs a TP core |
| tanh | TANH | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.023 | teflon: no TANH case |
| abs_int8 | ABS | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.041 | mesa: ABS needs a TP core |
| leaky_relu | LEAKY_RELU | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.037 | teflon: no LEAKY_RELU case |
| hard_swish | HARD_SWISH | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.011 | teflon: no HARD_SWISH case |
| mean_hw | MEAN | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.007 | teflon: no MEAN case |
| transpose_nhwc_nchw | TRANSPOSE | claimed | WRONG | FAIL | 1 | 0.950561 | 63 | 0.021 | cosine 0.950561, max_diff 63 |
| reshape | RESHAPE | claimed | CLAIMED | PASS | 0 | 1.0 | 0.0 | 0.056 |  |
| softmax | SOFTMAX | cpu | CPU | KNOWN-GAP | 0 | 1.0 | 0.0 | 0.004 | teflon: no SOFTMAX case (kept on the CPU on purpose) |

### Ops still on the CPU (candidates to move to the NPU)

- mesa: ABS needs a TP core: abs_int8
- mesa: LOGISTIC needs a TP core: logistic
- mesa: PAD needs a TP core (tp_core_count == 0): pad_1
- mesa: RELU needs a TP core: relu
- mesa: etna_ml_operation_supported() has no POOLING case: maxpool_2x2_s2
- mesa: etna_ml_operation_supported() has no RESIZE case: resize_nearest_2x
- mesa: etna_ml_operation_supported() has no STRIDED_SLICE case: strided_slice_ch
- mesa: etna_ml_operation_supported() returns false when NN_TENSOR_ADD_EXT_CMD is set (patch 0002): add
- mesa: no POOLING case: avgpool_2x2_s2
- mesa: no POOLING case (YOLO SPPF): maxpool_5x5_s1_same
- mesa: only axis 3 / -1: concat_axis1
- mesa: patch 0002 (as add): sub
- mesa: patch 0002 (as add); fused ReLU not copied before mesa-npu adc1b50: add_relu
- mesa: patch 0002 (as add); fused ReLU6 also not copied in the v7/v8 lowering: add_relu6
- mesa: patch 0002; aliased inputs declined in mesa-npu adc1b50: add_alias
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
