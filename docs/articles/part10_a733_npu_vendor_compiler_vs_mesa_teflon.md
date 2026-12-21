# Two Ways to Run a Neural Network on the Allwinner A733: the Vendor Compiler and Mesa Teflon

**By Tim Michals**
*Embedded Linux, Edge AI & Robotics Engineering Blog*

*Draft, 2026-12-17*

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

- about 1,400 small test graphs, half of them random, judged by their largest error and not by an average
- a layer-by-layer comparison with exact arithmetic, because TensorFlow Lite's own CPU results are rounded too
- speed and repeatability runs of the complete models

The random graphs earn their keep. One of them showed that our tile rule allowed slightly too much data per tile, which gave wrong results for 5×5 and 7×7 kernels. None of the benchmark models had noticed.

## 6. Where we are today

Cubie A7Z, one Cortex-A76 core, 8-bit models:

| Model | Mesa Teflon | Allwinner (published) | Ratio |
| :--- | ---: | ---: | ---: |
| MobileNetV1 224×224 | 3.6 ms | 1.8 ms | 2.0× |
| MobileNetV2 224×224 | 4.3 ms | 2.0 ms | 2.2× |
| YOLOv8n 640×640, network only | 20.3 ms | 12.6 ms | 1.6× |
| YOLOv8n with box decoding on the CPU | 25.8 ms | not published | |
| InceptionV1 224×224 | 8.7 ms | not published | |

Please read the comparison with care. Allwinner's times in the table are the ones in Radxa's documentation. We ran the vendor stack on the same board with the two ready-made models we could find, and they confirm Radxa's figures within about 5 %: YOLOv5s took 20.05 ms on the NPU (published: 20.1) and ResNet50 7.6 ms (published: 7.3). We did not run the models of the table on it: that needs Allwinner's compiler, whose licence forbids to disassemble, decompile or reverse engineer it. We did not want to risk that for an open-source driver, so we never ran it, and no ready-made A733 files for these models are public. We also do not know whether its YOLOv8n is cut at exactly the same point as ours.

## 7. What remains

- **The YOLOv8n activations.** They still run as separate jobs and take up to 9 ms. The vendor merges them, but every vendor file we have seen does so with one weight scale per layer, while our model has one per channel, which is usually more accurate. We will test a one-scale version on real images and use it only if the detections stay good.
- **Copies and layout changes** at the start and end of a model, which are a large share of the small MobileNets.
- **The CPU steps inside YOLOv8n's NPU part**: 2× resize and 5×5 max pooling, about 2.5 ms. The box decoding itself takes only 0.25 ms.
- **Planning the SRAM**, once the steps above are measured.

## Which one should you use?

If you need the highest speed today, and a fixed model on a vendor kernel is fine, the vendor tools are ahead. If you want mainline Linux, ordinary `.tflite` files and code you can inspect and repair, the open stack works now on the A733 and is getting faster.

The code is at [`tcmichals/mesa-cubie`](https://github.com/tcmichals/mesa-cubie) (branch `cubie-npu-26.1`). The engineering details, including the failures, are in the [NPU guide](../common/NPU_ACCELERATION_GUIDE.md).

*Related: [what is inside the NPU](part6_a733_npu_nn_vs_shaders_best_uses.md) and [the problems we solved to get it running](part7_a733_npu_silicon_debugging_problems_solved.md). Older articles show the speeds of their time; the table above is the current one.*
