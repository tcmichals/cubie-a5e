# Vendor NBG decode: yolov5s_rt_uint8_a733.nb (A733) and mobilenetv2-12_pcq_t527.nb (2026-12-08)

Host-only reverse engineering of the vendor AWNPU model-zoo network binaries
(`~/projects/cubie/vendor-ref-npu/awnpu-model-zoo-radxa/`), to check how the vendor
compiler (ACUITY, VIPLite 2.0.3) maps operations onto the A733 NN engine and how
its 192-byte HW_V83 NN descriptors differ from what Mesa emits. The vendor kernel
driver does not contain the NBG parser (it is in the closed `libNBGlinker.so`), so
the container layout was derived from the files themselves (every offset/size and
count is consistent) plus section names from the library strings. Vendor docs were
not used. Scripts in this folder: `nb_parse.py`, `nb_fields.py`, `nb_lcd.py`,
`onnx_ops.py`; dumps: `dump_*.txt`, `fields_yolov5s_a733.txt`,
`desc_raw_examples_a733.txt`, `onnx_yolov5s_rt.txt`.

## Summary (yolov5s, A733)

| Question | Answer | Confidence |
| :--- | :--- | :--- |
| Ops | 74 = 1 init + **69 NN** + **4 shader (SH)** + 0 TP. 57 of the NN ops are type 6 "ConvolutionReluPoolingLayer2__StreamProcessor_" (NN + Stream Processor), 12 type 2 (plain NN) | high |
| Conv | each ONNX Conv (60) = one NN op | high |
| SiLU | **fused into the conv NN op**, run by the NN Stream Processor (SP): the same 7-instruction SP program for all 57 ops, per-op values in the descriptor | high (fusion), medium (fields) |
| Add (7) | **separate NN op** ("TensorAdd"), no coefficients: kz=1, depthwise=1, second input address in descriptor word 34: an element-wise descriptor extension, not a 1x1 convolution | high (structure), medium (scale fields) |
| MaxPool 5x5 s1 (SPPF) | **shader (SH)** ops | high |
| Resize 2x nearest (2) | **NN op** without SP: 2x2 kernel, output z = 4C, sparse coefficients, post scale 1/255 | high (NN), low (output layout) |
| Concat (13) | **no op**: the memory planner places producers' outputs next to each other (channel-planar), producers write into their slice | high |
| Outputs | the 3 head convs write **FP32 directly** to the network outputs (scale in*w, no output scale) | high (FP32), medium (selecting bit) |
| Stride 2 (7 convs) | native: output size at input resolution, real strides, word 20 bit 30 set on exactly these | medium-high |
| Post scale | same floating-point encoding as Mesa's HW_V83 path (resize decodes to 1/255 exactly) | high |
| Per-channel (T527 pcq) | `per_channel_post_mul` (word 18 bit 26) = 1 on every NN op, coefficient zero point 0; per-channel values are not in the descriptor, so they are in the coefficient stream (not decoded) | high (bit), low (layout) |

T527 yolov5s for contrast (no SP): SiLU = 1546 TP "ActivationLayer" ops; Add fused into the
conv ("ConvolutionReluPoolingAddLayer", 112 of 872 NN ops); 42 TP "ReorgLayer2"; MaxPool 3 SH
(+3 SH TensorCopy).

## Container (NBG version 0x1001e)

Header: magic `VPMN`, version, hardware target (A733 0x1000003b, T527 0x10000016), name;
at 0x4c layer count 73, op count 74, inputs 1, outputs 3, core count 8 (A733); section table
at 0x178 (27 offset/size pairs): 0/1 inputs/outputs (0x74 bytes each: dims, format, f32
scale, name), 2 layers (0x4c each), 3 ops (32 bytes: type, engine index, layer, id, patch
start/count), **6 NN descriptors (69 x 192 bytes)**, 8 SH op data, 9 patch table (340 x 40
bytes), 18-20 SH instructions/params/per-op load-state chunks, 22 LCD table (62 = 60 convs +
2 resizes), 23 LCD blob (coefficients etc.), 24-26 index tables. Op types: 0xffff init,
1 SH, 2 NN, 3 TP (T527 only), 6 NN+SP.

Patch sources: 1 input, 2 output, 3 memory pool, 5 LCD blob, 8 AXI-SRAM, 6 SH, 0 runtime.
Descriptor patch targets: word 5 kernel address, 6/7 input/output, **34 the Add's second
input**, 19/21 circular-buffer end addresses, 35 (all SP ops, unknown).

Per-op load states: plain NN `0x3930=0x04b1e040`, `0x3968=0x00451440`, `0x10a0=desc+1`;
TensorAdd and Resize `0x3930=0x04b1f040`; FP32-output convs `0x10a0=desc+0` then
`0x10a4=0`; NN+SP: `0x396c` = SP program start, then 7 x (0x3970, 0x3974) with the same
program for all 57 ops (SP instruction RAM 256 entries).

## Descriptor fields where Mesa's HW_V83 output differs from the vendor

| Word / field | Vendor | Mesa (0001-0010) | Status |
| :--- | :--- | :--- | :--- |
| **26 (further1)** | `(out_slice >> 16) << 16 \| (in_slice >> 16)`: high bits of the slice strides | 0, so planes over 64 KiB get a truncated stride | **high confidence; fixed in mesa-npu (fixes SSD 300x300)** |
| stride 2 | native (word 20 bit 30) | input reshuffle | try native |
| caching | image and kernel FULL in VIP SRAM | image/kernel NO_CACHE on v8 in many cases | try |
| 27 (further2) | base 0x00025000 (+ SP bits, bit 21 FP32 out, bits 26-27 Add) | 0x00015000 | unknown meaning |
| 31 (further6) | 0x6000/0x7000/0x7800 (conv), 0xc000/0xe000 (Add) | 4 | unknown |
| 28 | extra bits on SP / Add / resize ops | 0 | unknown |
| 0 bit 30 (`prelu`) | set on conv/resize/output ops | 0 | unknown |
| 18 bit 28 | always 1 (A733 and T527) | 0 | unknown |
| 19 bits 26-27 | 0-3 | 0 | unknown |
| data type fields | 0 for a uint8 model | INT8 encoding (v7 comment) | check |
| `no_flush` | 0 on Adds | always 1 | check |
| NN_CONFIG 0x3930 | 0x04b1e040 (Add/Resize 0x04b1f040) | 0x0493e040 | differ by 0x00220000 |
| further4/5, word 35, 0x3968, 0x10a0 | — | match | ok |

Example decodes (details in `desc_raw_examples_a733.txt`): 1x1 conv + SP: prelu bit set,
caching FULL in VIP SRAM, word 23 = `0x2c000402 | zp_pre << 2` (zero point of the
pre-activation value), word 27 bit 31 enables the SP and bits [11:4] hold the SP start,
words 29/30 the clamp `[-zp_pre, 255-zp_pre]` as floats. Add: coefficient zero point = input-1
zero point = border constant, word 32 = in2 slice stride << 16 | in2 x stride, word 36 an
fp16 (plausibly a scale), no LCD blob. Resize: 20x20x256 → 20x20x1024 via 2x2 kernel.

Per-channel (T527 pcq): coefficient header has the layout of Mesa's `etna_nn_header_v8`
(version 0x10, run-length table, symbol map at byte 20, avg_bias at 24, per-core stream sizes
from 28); the per-channel records (9-24 bytes per output channel) are inside the compressed
stream, not decoded. T527 stores the y stride as image height, not W*H.

## Consequences for the Mesa lowering

1. **Set further1 for planes over 64 KiB** (done in mesa-npu; SSD MobileNetV1 300x300 input).
2. Native stride-2 and VIP-SRAM caching are candidates for speed (bench before/after).
3. The vendor runs ADD as an element-wise descriptor extension, not a 1x1 conv (0010). 0010 is
   bit-exact and fast; the extension is a possible further step once its scale fields are known.
4. SiLU on the NN needs the Stream Processor program and its scale fields; MaxPool 5x5 runs on
   the shader even in the vendor stack on the A733.
5. Open: SP program semantics and SiLU scales, Add scale fields (23, 29-31, 36), resize phase
   layout, per-channel coefficient record, meaning of word 0 bit 30, 18 bit 28, 19 bits 26-27,
   28 and 31.

The vendor op list and app notes carry confidentiality marks; this report only summarises
what the binaries contain.
