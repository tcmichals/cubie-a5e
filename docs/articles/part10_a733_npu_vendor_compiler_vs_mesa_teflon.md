# Two Ways to Run a Neural Network on the Allwinner A733: the Vendor Compiler and Mesa Teflon

**By Tim Michals**
*Embedded Linux, Edge AI & Robotics Engineering Blog*

*Updated 2026-12-22*

---

The Allwinner A733 on the Radxa Cubie A7A and A7Z has a 3 TOPS neural processing unit (NPU), a VeriSilicon VIP9000. There are two ways to use it: Allwinner's closed tools, or the open-source stack in this project, which is the mainline Linux `etnaviv` driver with Mesa's Teflon.

Both drive the same hardware at the same 1008 MHz clock. Allwinner's is still about twice as fast. This article explains how each one works, where that difference comes from, and how we are closing it.

## 1. What the hardware expects

The NPU does not know what a "model" is. Its eight NN cores run **jobs**. A job is roughly one layer: a convolution, perhaps with an activation function or pooling attached. Each job is described by a 192-byte block of settings, the **descriptor**, which says:

- where the input, the output and the weights are in memory
- the size of the image and of the kernel
- how to scale the 8-bit result
- how to cut the image into **tiles**, the pieces that fit into the NPU's small internal buffers
- how many filters each core handles at a time
- which data to keep in the NPU's own 512 KB of fast memory (SRAM)

The weights are stored in a compressed format that the NPU unpacks as it reads them.

Something has to turn a trained model into these descriptors and compressed weights. That is a compiler's job, and its choices decide the speed. A bad tile size gives the same answer, only later. An illegal one gives a wrong answer or hangs the chip.

The two stacks differ in **where and when that compiler runs**.

## 2. How Allwinner does it: compile on a PC, replay on the board

```mermaid
flowchart LR
    M["Trained model<br/>(ONNX, TFLite, ...)"] --> A["ACUITY on an x86 PC:<br/>quantize, optimize, plan"]
    A --> N[".nb file<br/>for one chip"]
    N --> V["VIPLite library<br/>on the board"]
    V --> K["Vendor kernel driver"]
    K --> H["NPU"]
```

1. **On a PC**, VeriSilicon's ACUITY tools import the model, convert it to 8 bits with sample images, and compile it.
2. The result is an **`.nb` file** (network binary). It holds finished descriptors, compressed weights and commands for one particular chip. A file built for the T527 does not run on the A733.
3. **On the board**, the VIPLite library loads the file, fills in memory addresses, and hands the commands to the vendor's kernel driver.

We read several `.nb` files for this chip to see where the speed comes from. The result was clear: **the work is done before the file reaches the board**. The YOLOv5s file lists only addresses to fill in when it is loaded. Tile sizes, memory use and the order of the work were all decided earlier, on the PC.

### What the offline compiler is good at

A PC has time to search. In the files we decoded, the compiler:

- **Compares tile sizes with a cost model** for each layer and picks a good one.
- **Merges layers.** In YOLOv5s all 57 SiLU activations are part of the convolution before them, so they cost no extra job.
- **Removes copies.** Joining two tensors (concat) costs nothing, because the layers before it write straight into the final buffer.
- **Plans the 512 KB SRAM.** In YOLOv5s, 35 of 69 NN jobs read or write a tensor there instead of in slower DRAM.
- **Uses the NN cores for more than convolutions**, for example to rearrange data or to double the size of an image.

### What it costs

- The compiler and the libraries are closed. When a result is wrong, you cannot look inside.
- Each chip needs its own `.nb` file.
- The kernel driver is outside mainline Linux and has to be ported when kernel interfaces change.

## 3. How Mesa and Teflon do it: compile on the board, at load time

Mesa is the open-source graphics project that provides most Linux GPU drivers. **Teflon** is the part of Mesa that runs neural networks. Tomeu Vizoso started it, together with the NPU support in `etnaviv`, Mesa's driver for Vivante hardware. The same Teflon front end also serves the Rockchip and Arm Ethos-U drivers in Mesa.

```mermaid
flowchart TD
    APP["Application with a normal .tflite file"] --> TFL["TensorFlow Lite"]
    TFL -- "which operators can you run?" --> TEF["Teflon (libteflon.so)"]
    TEF --> ETN["etnaviv in Mesa:<br/>tiles, weights, descriptors"]
    ETN --> DRM["etnaviv kernel driver<br/>(mainline Linux)"]
    DRM --> NPU["NPU"]
    TFL -- "everything else" --> CPU["CPU"]
```

**TensorFlow Lite** has a plug-in interface called a **delegate**. The application loads `libteflon.so` as a delegate and changes nothing else:

```python
import tflite_runtime.interpreter as tflite

teflon = tflite.load_delegate("/usr/lib/libteflon.so")
model = tflite.Interpreter("mobilenet_v1_quant.tflite",
                           experimental_delegates=[teflon])
```

When the model loads:

1. **Teflon is asked about every operator.** It accepts those the NPU can do correctly. The rest stay on the CPU.
2. **TensorFlow Lite cuts the model into parts**, some for the NPU and some for the CPU.
3. **`etnaviv` compiles each NPU part.** It turns operators into jobs, picks tile sizes, compresses the weights and writes the descriptors. Compressed weights are kept on disk, so the next load can reuse them.

When the model runs:

4. Teflon copies the input into NPU memory and changes its layout. TensorFlow Lite keeps the channels of each pixel together; the NN cores want one channel after another.
5. The jobs go to the kernel driver, which runs them and reports when they are done.
6. The output is copied back, and TensorFlow Lite carries on with the next part.

### What this gives you

- One standard `.tflite` file, with no conversion step on a PC.
- An operator the NPU cannot do still works. It runs on the CPU.
- All of it is source code you can read, fix and rebuild, on a mainline kernel.

### What makes it harder

- **The compiler runs on the board while the user waits.** A long search for the best plan is not an option.
- **Every switch between CPU and NPU costs two copies.**
- **The A733 has no tensor processor (TP)**, a unit older Vivante NPUs have for rearranging data. Mesa relied on it. On the A733 that work has to go to the NN cores, the shader core or the CPU.
- **There is no public manual** for the descriptor. We learn it from existing Mesa code, vendor files and measurements.

## 4. Side by side

| | Allwinner (ACUITY + VIPLite) | Mesa Teflon + etnaviv |
| :--- | :--- | :--- |
| Compiler runs | on a PC, before deployment | on the board, at load time |
| File on the board | `.nb`, for one chip | standard `.tflite` |
| How tiles are chosen | cost model and search | a small rule, fitted to measurements |
| Intermediate data in SRAM | yes, planned | not yet; SRAM is used as a cache |
| Operators the NPU cannot do | handled when the model is converted | run on the CPU automatically |
| Kernel driver | vendor module | mainline Linux, plus our A733 patches |
| Source code | closed | open |

## 5. How we are closing the gap

We are not writing a second compiler. We add to Mesa what the vendor's compiler does, one step at a time, and measure each step on the board.

**Let the NN cores do more.** Activations, copies and stride-2 max pooling started out on the CPU or the shader core. They now run on the NN cores.

**Choose tiles by rule, not by search.** We timed 432 combinations of layer and tile size on the chip and looked for a pattern. A short rule now lands within 4 % of the best measured choice, and takes almost no time when a model loads.

**Stop copying for nothing.** The end of YOLOv8n has three small parts that were sent to the NPU. One spent 3.4 ms on copies for 0.8 ms of work. Leaving all three to the CPU took the model from 31.2 to 28.6 ms with exactly the same output.

**Use the SRAM.** Mesa uses it to cache input and weights. Keeping whole intermediate tensors there, as the vendor does, is a later step.

### Correct first, then fast

Our worst mistake was trusting a single number. We compared a whole YOLOv8n output with the CPU and got a similarity of 0.9995, which looked excellent. The boxes were nearly right, but **every class score was zero**: the model detected nothing. The merged activation was never being applied. We withdrew the times we had published for it.

Now every change has to pass these checks on the board:

- about 1,800 small test graphs (half of them random), judged by their largest error and not by an average
- a layer-by-layer comparison with exact arithmetic, because TensorFlow Lite's own CPU results are rounded too
- a 12,000-invoke repeatability run on YOLOv8n (and 1,000 invokes per other model) requiring identical output on every single invoke, after a subtle SRAM image-cache hazard produced one wrong result roughly every 2,000 runs (`c80f0f9`)

The random graphs earn their keep. One of them showed that our tile rule allowed slightly too much data per tile, which gave wrong results for 5×5 and 7×7 kernels. None of the benchmark models had noticed.

## 6. Where we are today

Cubie A7Z v2, one Cortex-A76 core, 8-bit models:

| Model | Mesa Teflon | Allwinner (published) | Ratio |
| :--- | ---: | ---: | ---: |
| MobileNetV1 224×224 | 3.6 ms | 1.8 ms | 2.0× |
| MobileNetV2 224×224 | 4.3 ms | 2.0 ms | 2.2× |
| SSD-MobileNetV1 300×300 | 9.7 ms | not published | |
| InceptionV1 224×224 | 8.7 ms | not published | |
| YOLOv8n 640×640, network only | 20.3 ms | 12.6 ms | 1.6× |
| YOLOv8n with box decoding on the CPU | 25.8 ms | not published | |

Please read the comparison with care. Allwinner's times in the table are the ones in Radxa's documentation. We ran the vendor stack on the same board with the two ready-made models we could find, and they confirm Radxa's figures within about 5 %: YOLOv5s took 20.05 ms on the NPU (published: 20.1) and ResNet50 7.6 ms (published: 7.3). We did not run the models of the table on it: that needs Allwinner's compiler, whose licence forbids to disassemble, decompile or reverse engineer it. We did not want to risk that for an open-source driver, so we never ran it, and no ready-made A733 files for these models are public. We also do not know whether its YOLOv8n is cut at exactly the same point as ours.

## 7. What remains open in Mesa

We have stopped active NPU speed tuning at this point: `3.6 ms` on MobileNetV1, `9.7 ms` on SSD-MobileNetV1, and `20.3 ms` (`25.8 ms` end-to-end) on YOLOv8n are fast enough for our live 30+30 FPS stereo vision pipeline, and the `cubie-npu-26.1` branch in [`tcmichals/mesa-cubie`](https://github.com/tcmichals/mesa-cubie) is public for anyone who wants to push further:

- **The YOLOv8n activations.** In per-channel quantized models, the 59 SiLU activations still run as separate NN jobs (~8.5 ms). Every vendor `.nb` file we inspected fuses SiLU using per-tensor weights (one weight scale per layer); anyone exporting a per-tensor YOLOv8n model can fuse them if real-image detection accuracy holds up.
- **Copies and layout changes** at the start and end of a model, which account for a large share of tiny networks like MobileNetV1.
- **The remaining CPU steps inside YOLOv8n**: 2× resize and 5×5 stride-1 max pooling (~2.5 ms on Cortex-A76). Box decoding itself takes only 0.25 ms.
- **Full intermediate-tensor planning in the 512 KB VIP SRAM** beyond input/weight caching.

---

## 8. Series Wrap-Up & Holding Pattern (December 2026)

This article wraps up our mainline Linux 7.1 `PREEMPT_RT` bring-up phase across the Allwinner A733 (Radxa Cubie A7Z v2 and Cubie A7A) and T527 (Cubie A5E). Here is where the whole platform stands and what comes next:

1. **Unified A733 Mainline Stack Complete (Cubie A7Z v2 & Cubie A7A)**:
   - **Boot, Power & Storage**: A single unified Buildroot `sdcard.img` boots both the A7A and A7Z v2 via U-Boot `${fdtfile}` on stock BL31 (no closed `scp.fex`), with AXP8191/AXP318 DVFS (`416–1794 MHz` A55, `416–2002 MHz` A76), five calibrated thermal zones with passive CPU/NPU cooling, 128 GB UFS 3.x (`757 MB/s`), and AIC8800D80 5 GHz Wi-Fi 6 (`80 MHz`).
   - **Stereo Vision, Hardware ISP 602, Cedrus & NPU**: Dual 4-lane Sony IMX214 cameras (`95.4 FPS` combined RAW10) time-division multiplexed through TDM200 and Hardware ISP 602 (`sun60i-isp`, 6/6 V4L2 nodes `49/49` compliant, closed-loop 3A) feed zero-copy `dma-buf` frames into Cedrus H.264 (`62.97 FPS`, 0 P-frame errors) / H.265 (`72.62 FPS`) and Mesa 26.1.7 Teflon on the 3.0 TOPS VIP9000 NPU.
   - **C++20 `Boost.Asio` Coroutine Streamer on A55 Cores**: The board daemon (`/usr/bin/vision-stream-board`) now runs a single-threaded `Boost.Asio` `io_context{1}` `epoll` coroutine reactor + `concurrent_channel` zero-copy V4L2/Cedrus TCP framer on Cortex-A55 `CPU 1` and a LUT+NEON NPU worker on Cortex-A55 `CPU 2` (`-35.3%` CPU time and `-58.5%` fewer context switches than the legacy pthread/malloc baseline) — leaving **both Cortex-A76 cores (`CPU 6` and `CPU 7`) 100% free** for hard real-time flight control (`isolcpus=7`) and autonomy.
   - **XuanTie RISC-V Co-Processors**: E902 on A733 (`82.5 µs` RPMsg RTT, `20,000/20,000` messages with 0 drops in System SRAM A2) and E906 on T527 (`14.5 µs` shared-SRAM / `141.7 µs` RPMsg RTT).
2. **Flight Hardware Consolidation on Cubie A7Z v2 + Tang FPGA**:
   - Because the Cubie A5E's compact 25×25×10 mm fanless heatsink cannot sustain heavy continuous load without active airflow, we retired the A5E from flight duty. All flight sensors (GPS, ICM-42688-P IMU, HMC5883L compass) and the Sipeed Tang FPGA (`SPI2` dual-SPI) move permanently to the **Cubie A7Z v2** 40-pin header + E902 I/O firmware.
3. **Upstream Linux Kernel Submissions**:
   - **Allwinner `sun55i` RemoteProc & Message Box (`v4`)**: Posted to `linux-remoteproc` and `linux-sunxi` with `60/60` KUnit tests and 100% line coverage; Patch `1/7` (`allwinner,sun55i-a523-msgbox.yaml`) has already received `Reviewed-by: Krzysztof Kozlowski`, and `v5` is in a holding pattern awaiting remaining maintainer reviews.
   - **Next Upstream Series**: Allwinner A733 thermal sensor (`sun8i_thermal`) support, followed by coordinating A523/A733 CSI & MIPI D-PHY upstreaming with original A523 base author Nick Sl (`nickslkr/orangepi-4a-imx219`) and Cedrus encoder upstreaming with Bootlin (`cedrus/h264-encoding`).
4. **Waiting on Radxa & Allwinner License Clarification**:
   - Some users may still want the vendor offline `.nb` runtime speed on a mainline Linux 7.1 kernel. While the vendor `vipcore` kernel module (`drivers/npu/aw_nna_vip/vip2`) is MIT/GPL, the userspace `npu-runtime` package (`vpm_run`, `libVIPlite`, `libNBGlinker`) currently ships without an explicit license or redistribution file, and the license of the generated ISP 602 tuning headers remains open (`radxa/allwinner-isp6xx` issue #2).
   - We have sent a status report and license inquiry to Radxa and Allwinner developer relations and are **holding off on any `vipcore` mainline port or runtime redistribution until we receive written clarification** on the usage and redistribution terms (and any public A733 `.nb` builds of MobileNetV1/V2 or YOLOv8n for direct model-for-model comparison).

## Which stack should you use?

If you need the absolute lowest inference latency today on a fixed model and a vendor 5.15 kernel is acceptable, Allwinner's offline `.nb` stack is still ~1.6–2.2× faster. If you want mainline Linux 7.1 `PREEMPT_RT`, standard `.tflite` models with zero offline PC conversion, zero-copy integration with V4L2/ISP/Cedrus, and 100% open source code you can inspect and repair, the `etnaviv` + Mesa Teflon stack works today on the Cubie A7Z v2 and A7A.

Code and guides: [`tcmichals/cubie-a5e`](https://github.com/tcmichals/cubie-a5e) and [`tcmichals/mesa-cubie`](https://github.com/tcmichals/mesa-cubie) (branch `cubie-npu-26.1`), with full benchmarks and verification gates in the [NPU Acceleration Guide](../common/NPU_ACCELERATION_GUIDE.md) and [Camera & V4L2 Guide](../common/CAMERA_V4L2_GUIDE.md).

*Related: [dual 1080p30 stereo cameras, ISP 602, Cedrus & NPU vision pipeline](part9_a733_dual_camera_tdm_isp_cedrus_npu_vision_pipeline.md), [what is inside the NPU](part6_a733_npu_nn_vs_shaders_best_uses.md), and [the silicon problems we solved to get it running](part7_a733_npu_silicon_debugging_problems_solved.md). Older articles show the speeds of their time; the table above is the current one.*
