# Allwinner A523 / A527 / T527 (sun55i) Message Box — Hardware Reference

The one place for how the message box hardware works. Driver rules live in
[LINUX_REMOTEPROC_AND_MAILBOX_DRIVER_GUIDE.md](../architecture/LINUX_REMOTEPROC_AND_MAILBOX_DRIVER_GUIDE.md);
decisions in [DESIGN_DECISIONS.md](../../upstream-remoteproc/DESIGN_DECISIONS.md).

Every fact is tagged with where it comes from:

| Tag | Source |
|---|---|
| **[silicon]** | measured or read back on our Cubie A5E |
| **[vendor]** | Allwinner's driver in Radxa's BSP: `github.com/radxa/allwinner-bsp`, branch `cubie-aiot-v1.4.6`, `drivers/msgbox/sunxi-msgbox.c` (`sun55iw3` hardware data) |
| **[ours]** | our drivers: `linux-cubie` `drivers/mailbox/sun55i-msgbox.{c,h}`, firmware `firmware/common/hal/msgbox.cpp` |
| **[datasheet]** | A733 Datasheet V0.93 §3.9.5 (overview only, no register text) |
| **[manual]** | T527 User Manual V0.94 (§2.12 MSGBOX, Table 2-15 GIC interrupt sources) and A733 User Manual V1.00 (§6.1), from `gitlab.com/tina5.0_aiot/product/docs` (branch `product-aiot-stable`), cloned to `~/projects/cubie/tina-source/docs`; text in `~/projects/cubie/tina-source/manuals-text/` |
| **[unverified]** | stated elsewhere, not yet checked here |

Where the manual or a silicon readback disagrees with the vendor DT or driver, the manual and the
silicon win (the vendor DT has the remote bank interrupt lines wrong, §4).

---

## 1. Model

- Four processors: **ARM** (Cortex-A55 host), **DSP** (HiFi4), **CPUS** (power core), **RV**
  (XuanTie E906). Processor IDs ARM 0, DSP 1, CPUS 2, RV 3. **[vendor]**
- Each processor has **its own register bank**. A sender writes the message into the
  **receiver's** bank; the receiver reads it from its own bank. **[vendor] [ours] [silicon]**
- Between two processors there are **4 channels**, each with an **8 × 32-bit FIFO** in each
  direction. **[datasheet] [vendor]**
- A bank is split into **ports** `n` (one per remote processor, `0x100` apart) and channels `p`
  (0–3) within a port. **[vendor] [ours]**

| Bank | Base | Line to the A55 | Notes |
|---|---|---|---|
| ARM | `0x03003000` | **SPI 0** (GIC 32): read IRQ, messages for the A55 | **[manual] [silicon]** |
| DSP | `0x07120000` | **SPI 181** (GIC 213): write IRQ for the A55 | **[manual] [silicon]**. Vendor DT says SPI 1: wrong |
| CPUS | `0x07094000` | **SPI 174** (GIC 206): write IRQ for the A55 | **[manual] [silicon]**. Vendor DT says SPI 181: wrong |
| RV | `0x07136000` | **SPI 205** (GIC 237): write IRQ for the A55 | **[manual] [silicon]**. Vendor DT says SPI 174: wrong. The RV bank's read IRQ goes to the E906 (its interrupt 17, `RISCV_MSGBOX_RISCV`; Tina `IRQ_MSGBOX = MAKE_IRQn(17, 0)`) **[manual] [Tina T527]** |

The manual also lists SPI 1 (GIC 33) as "CPUS MSGBOX write IRQ for CPUX"; on silicon the CPUS
bank's write IRQ (ARM link, `p` = 3) drove SPI 174, not SPI 1 (§6b).

## 2. Routing from the ARM side (Linux channel numbers)

| Linux channel | ARM port `n` | Remote | Remote port | **[vendor] = [ours]** |
|---|---|---|---|---|
| 0–3 | 0 | CPUS | 0 | |
| 4–7 | 1 | DSP | 0 | |
| 8–11 | 2 | RV (E906) | 2 | remoteproc uses channel 9 (`p = 1`) |

The vendor `sun55iw3` routing table (`to_coef_n` / `to_remote_id`) and our
`sun55i_msgbox_arm_routes[]` give the same mapping.

On the E906, the ARM link is its bank's port 2 (`RV base + 0x200`); its `MsgBox::Channel0..3`
are `p` 0–3 of that port. **[ours]**

## 3. Registers (per bank; `n` = port, `p` = channel)

Offsets from the bank base; `OFF(n) = 0x100 * n`. **[vendor] [ours]**

| Offset | Name | Bits | Meaning |
|---|---|---|---|
| `0x20 + OFF(n)` | READ_IRQ_ENABLE | bit `2p` | enable "message waiting" interrupt for channel `p` |
| `0x24 + OFF(n)` | READ_IRQ_STATUS | bit `2p`, write 1 to clear | message waiting. Can only be cleared once the FIFO is empty **[vendor comment]** |
| `0x30 + OFF(n)` | WRITE_IRQ_ENABLE | bit `2p + 1` | enable the write interrupt for channel `p` |
| `0x34 + OFF(n)` | WRITE_IRQ_STATUS | bit `2p + 1`, write 1 to clear | write interrupt pending |
| `0x50 + OFF(n) + 4p` | FIFO_STATUS | bit 0 | `FIFO_NOT_AVA_FLAG`: 1 = FIFO full **[manual]**. Defined by both drivers, used by neither |
| `0x60 + OFF(n) + 4p` | MSG_STATUS | `[3:0]` | number of messages in the FIFO (0–8) |
| `0x70 + OFF(n) + 4p` | MSG_FIFO | 32 | write = send (into the receiver's bank), read = pop |
| `0x80 + OFF(n) + 4p` | WRITE_IRQ_THRESHOLD | `[1:0]` | write IRQ fires when **free** slots reach: `0` = 1, `1` = 2, `2` = 4, `3` = 8 **[vendor] [silicon §6a]**. Our driver writes `0` (`WR_IRQ_THR_ONE_FREE`) in `startup()`; the A55's write has no effect on this silicon (HARSH D6, V4-THRESH), and the value read is the reset value, 1 free slot. **[ours]** |

## 4. Interrupts

- **Read interrupt:** raised in the **receiver's** bank when a message is waiting, on that
  bank's GIC line. Linux takes the ARM bank's (SPI 0). **[silicon]**
- **Write interrupt:** its enable, status and threshold live in the **receiver's** bank too, but
  each bank has a separate output per sender: a bank's **read** interrupt goes to its owner, and
  its **write** interrupt for the A55 goes to the A55 on that bank's own GIC line (§1 table:
  DSP SPI 181, CPUS SPI 174, RV SPI 205). **[manual Table 2-15] [silicon §6b]**
- **The vendor DT has these lines wrong** (it lists SPI 0, 1, 181, 174 for arm, dsp, cpus, rv);
  we copied it. Correct: **SPI 0, 181, 174, 205**. Fixed in the dtsi and binding example
  (2026-10-17, `98e26bbd53e6` `f441eb024f6e`, in v3). Our driver requests SPI 0, plus a remote bank's write line
  while a channel to that bank is started (v4; v3 needed `allwinner,tx-done-irq`). **[ours]**
- The write status is **latched**: it sets while free slots ≥ threshold and stays set after the
  FIFO fills again until written 1 (the clear only takes while the condition is false). Enabling
  the IRQ with a stale status fires at once. **[silicon §6b]**
- Vendor comment on the write interrupt: *"triggered if the empty level in FIFO reaches the write
  IRQ threshold. It means that there is empty space in FIFO."* **[vendor]**
- Both are level interrupts (`IRQ_TYPE_LEVEL_HIGH`). The vendor enables the write interrupt only
  at channel startup and disables it in its handler and at shutdown; its send path does not
  re-enable it. As we read it, after the first TX-done interrupt it stays off, so later sends
  would never be reported done — possibly why the option is off by default. **[vendor, our
  reading, not tested]** An interrupt-driven TX-done would have to enable it on every send.
  Re-read 2026-10-17 (§5a): `sunxi_msgbox_send_data()` only checks for a full FIFO and writes;
  the only `WRITE_IRQ_ENABLE` set is in `sunxi_msgbox_startup()`.

## 4a. The E906 side: CLIC, not PLIC (2026-10-21) [silicon]

Measured by the AbstractX session on the A5E (AbstractX `370206e`, engineering_log 2026-10-21).

- The E906 has a T-Head **CLIC** at `0xE0800000` (control words at `0xE0801000 + 4*id`). There is
  no PLIC; `mcause & 0xFFF` is the CLIC line.
- `mtvec` must be MODE=3 (CLIC) and 64-byte aligned. `mie` reads 0 in CLIC mode and is ignored;
  each line is enabled in its CLIC control word.
- Lines: **7** machine timer, **17** message box (RV bank read IRQ), **90** UART3, **91** TWI1.
- UART3 and TWI1 reach the CLIC through the S_INTC router, `GINTC_CONFIG_REG0` at `0x070210C0`:
  bit = GIC − 32 (UART3 GIC 37 → bit 5, TWI1 GIC 43 → bit 11), CLIC line = 90 + (GIC − 32) / 8.
  The CLIC line's IP stays 0 until the router bit is set.
- Not measured: DMA (manual: line 88), SPI0 (by the rule: 92).
- `mtime` is at `0xE000BFF8`, `mtimecmp` at `0xE0004000`, 24 MHz. `mcycle` runs at 200 MHz.
  Nothing answers at `0x1400xxxx`.
- The E906 has no D extension: code built for `ilp32d` locks the core on the first `fsd` in the
  trap entry. cubie firmware builds `rv32imac`/`ilp32` (`firmware/common/common.mk`).

## 5. "Was my message read?" — TX completion

There is no interrupt named "message read". The options:

| Method | Meaning | Who uses it |
|---|---|---|
| Poll the receiver's `MSG_STATUS` until 0 | receiver has read everything | **[ours, v2 / v3 draft]**: `last_tx_done()` returned `count == 0`, mailbox core polls every **1 ms**. Replaced 2026-10-16 (next row). Upstream `sun6i-msgbox` (older Allwinner) polls every 5 ms with the same idea (receiver's IRQ status). |
| Poll the receiver's `MSG_STATUS` until `< 8` | FIFO has room for the next message | **[vendor default]**: poll every **5 ms**. **[ours, v3, 2026-10-16]**: poll every 1 ms (default); dropped in v4 |
| Write IRQ, threshold 1 | FIFO has room for the next message (*not* "read") | **[vendor]**, optional: `CONFIG_AW_MAILBOX_SUPPORT_TXDONE_IRQ`, no default (off), see §5a. **[ours, v4]**: the only mode: armed after every send (OMAP model, manual §2.12.4.1), one TX interrupt per kick; a message for a full FIFO is held and the IRQ writes it (v3: optional, `allwinner,tx-done-irq`). **Works on silicon on SPI 205 (§6b)** once the DT names the right line. |
| Write IRQ, threshold 8 | all 8 slots free = receiver has read everything — the same meaning as our poll | nobody yet. Behaviour on our silicon **[unverified]** |

The poll only delays a message that is queued behind one the receiver has not read yet; an idle
channel sends at once. Measured after the 2026-10-15 firmware fix: one message at a time, RTT
jitter 7–8 µs, no 1 ms stalls **[silicon]**. With 16 messages in flight each takes ~1.3 ms end to
end (`stress_rpmsg`), which may or may not be the poll — not measured yet (the board kernel has
no tracing).

### 5a. Vendor TX completion, read from source (2026-10-17) [vendor]

Source: `linux-aw2501` `bsp` (where it is on each PC: RADXA_CUBIE_A5E_LEGACY_DRIVER_AND_HARDWARE_DISCOVERY.md §4.0) (Radxa `allwinner-bsp`, branch
`cubie-aiot-v1.4.6`, commit `2045a3ca2a01`), `drivers/msgbox/sunxi-msgbox.c`. One driver serves
the T527 (`allwinner,sun55iw3-msgbox`) and the A733 (`allwinner,sun60iw2-msgbox`, §9).

```c
#if IS_ENABLED(CONFIG_AW_MAILBOX_SUPPORT_TXDONE_IRQ)
	chip->controller.txdone_irq	= true;
#else
	chip->controller.txdone_irq	= false;
	chip->controller.txdone_poll	= true;
	chip->controller.txpoll_period	= 5;
#endif
```

- **Default (option off): timer.** The mailbox core polls `last_tx_done()` every **5 ms**; done
  means `count < 8` ("the FIFO is not full"). No TX interrupt.
- **Option on: ISR only**, no timer (`last_tx_done = NULL`). The write IRQ (threshold 1) is
  enabled once in `startup()`; `sunxi_msgbox_write_handler()` disables it, calls
  `mbox_chan_txdone()`, then clears the pending bit. Nothing re-enables it (§4), so as we read it
  the channel stalls on the first message that has to wait for TX done.
- `send_data()` refuses a full FIFO (`-EBUSY`, "FIFO is full"), as ours did up to v3; v4 holds the message and returns 0 (V3-S2).
- The handler serves every bank line and always returns `IRQ_HANDLED`, so a line it does not
  own (open question 2) would never trip the kernel's spurious-interrupt check. Ours returns
  `IRQ_NONE` when no enabled write bit is pending.
- **Nobody ships the option on.** No vendor defconfig sets `CONFIG_AW_MAILBOX_SUPPORT_TXDONE_IRQ`
  or even `CONFIG_AW_MSGBOX` (`configs/linux-{5.15,6.1,6.6}/sun55iw3p1_*`, `sun60iw2p1_*`).
  Radxa's shipped A733 kernel has `# CONFIG_AW_MSGBOX is not set`
  (`vendor-a733-reference/boot_configs/config-5.15.147-21-a733`). The vendor ISR path has no
  known silicon run on either SoC.

| | Vendor default | Vendor ISR option | Ours, v3 timer | Ours, v3 `allwinner,tx-done-irq` | Ours, v4 |
|---|---|---|---|---|---|
| Done when | `count < 8` | write IRQ (1 slot free) | `count < 8` | `count < 8`, or write IRQ when full | write IRQ (1 slot free) |
| Timer | 5 ms | none | 1 ms | 1 ms, kept | none |
| Write IRQ enabled | never | once, at startup | never | after every send (first version: only while full) | after every send |
| Full FIFO | — | — | not written | not written | message held, IRQ writes it |
| Lines requested | all banks | all banks | SPI 0 | SPI 0 + remote banks | SPI 0 + a remote bank's line while a channel to it is started |

## 6. Clocks and resets — every bank has its own

| Bank | Clock | Reset | Clock controller |
|---|---|---|---|
| ARM | `CLK_BUS_MSGBOX` | `RST_BUS_MSGBOX` | main CCU |
| RV (E906) | `CLK_BUS_MCU_RISCV_MSGBOX` | `RST_BUS_MCU_RISCV_MSGBOX` | MCU CCU, register `0x128` (gate bit 0, reset bit 16) |
| DSP | `CLK_BUS_MCU_DSP_MSGBOX` | `RST_BUS_MCU_DSP_MSGBOX` | MCU CCU, register `0x068` |
| CPUS | `CLK_BUS_R_MSGBOX` | `RST_BUS_R_MSGBOX` | R CCU |

**[ours: clock driver tables]** Gate = bit 0, reset (1 = deasserted) = bit 16 of each bank's BGR
register: ARM `0x0200171C`, DSP `0x07102068`, CPUS `0x0701017C`, RV `0x07102128`.

**Board check (2026-10-17) [silicon]**, `tools/msgbox_clock_reset_check.sh`: bound, all four BGR
registers read `0x00010001`, each bank answers (register `0x010` reads `0x00020000`) and
`clk_summary` shows one user per bank clock. After unbinding the remoteproc and the message box all
four read `0x00000000` (gate off, reset asserted), every bank reads 0 and the enable counts are 0.
Binding again restores all four (fw_devlink re-probes the remoteproc on its own) and rpmsg runs
10000/10000 with exactly one SPI 0 interrupt per message. The write-IRQ threshold registers cannot
be written from the A55, not even in the ARM ports of the remote banks.

**Finding (2026-10-16) [silicon]:** our DT gives the message box only the ARM bank's clock and
reset (decision D12). Nobody enables the others, and the kernel turns unused clocks off at boot,
so the RV, DSP and CPUS banks are gated and held in reset: from the A55 every register of those
banks reads 0 (MCU CCU `0x128` = 0; clock summary: `bus-riscv-msgbox` enable count 0). With
`0x128` set to `0x00010001` by hand the RV bank answers like the ARM bank (`0x010 = 0x00020000`,
`0x034 = 0xAA`). Consequences:

- **Linux's doorbells to the E906 never arrived.** The kicks are written into the gated bank.
  rpmsg still worked because the E906 firmware polls the vrings and never waits for a kick.
- **v3 `last_tx_done()` always reported "done" at once**: it reads the remote bank's count, and a
  gated bank reads 0. The 1 ms TX-done poll never actually waited.
- **Why the vendor kernel did not hit this** (most likely, not proven for the T527):
  - **In Allwinner's design each processor's RTOS enables its own bank.** The vendor RTOS HAL's
    `hal_msgbox_init()` deasserts the reset and enables the clock of the bank it lives in
    (`RST_BUS_MSGBOX1` / `CLK_BUS_MSGBOX1` on the sun8iw20 DSP), then requests that bank's
    interrupt. Linux only ever enables the ARM bank. Our E906 firmware is bare metal and never
    did this, so the RV bank stayed off. **[vendor: Allwinner `sunxi-hal`
    `msgbox_amp/msgbox_amp.c`, checked against the T527 Tina RTOS HAL]** See §11 below.
  - The vendor T527 DT (`allwinner-bsp` `configs/linux-5.15/sun55iw3p1.dtsi`) also gives the
    message box only the ARM bank's clock and reset (`CLK_MSGBOX0`, `RST_BUS_MSGBOX0`), and its
    `e906_rproc` node only the SRAM, core and config clocks. **[vendor]**
  - The vendor's RV message box gate (`riscv-msg`, MCU CCU `0x128` bit 0, reset bit 16) has no
    flags, so nothing protects it from being switched off as unused. **[vendor:
    `drivers/clk/sunxi-ng/ccu-sun55iw3-mcu.c`]**
  - The vendor kernel boots with **`clk_ignore_unused`** (Radxa A733 image `extlinux.conf`), which
    skips the switch-off of unused clocks, so gates the boot chain enabled stay on. The T527
    image's command line and boot chain have not been checked. On our board even the reset bit of
    `0x128` was 0, i.e. nothing in our boot chain ever touched it.
  - The vendor A733 DT (`allwinner,sun60iw2-msgbox`, two banks) likewise lists one clock.

D12 has to be revisited: the message box needs the remote banks' clocks and resets too (at least
the RV bank, for the E906). Two ways: Linux enables every bank (the 7.1 fix, 2026-10-16: the
binding lists four clocks and resets, `arm`, `dsp`, `cpus`, `rv`), or each remote firmware
enables its own bank as the vendor RTOS does. The Linux way does not depend on the firmware;
the owner decides which goes into v3.
- With the bank bound to `generic-uio`, nothing enables the clock: writes are dropped and every
  register reads 0, so no interrupt ever fires (`bus-msgbox` enable count 0). **[silicon]**
  The project-only `sun55i-msgbox-uio` driver keeps it on.

## 6a. Write-IRQ status, measured step by step (2026-10-16) [silicon]

Test: `firmware/riscv-firmware/apps/testMsgboxStep/` (E906 pops exactly one message per command)
plus `msgbox_step_test.sh` on the board. Linux channel 11 (E906 bank, port 2, channel 3), RV bank
clock enabled by hand, write-IRQ enable left off (status bits only).

| Threshold field | Status set when | Measured |
|---|---|---|
| 0 (1 free) | count ≤ 7 | ✓ |
| 1 (2 free) | count ≤ 6 | ✓ |
| 2 (4 free) | count ≤ 4 | ✓ |
| 3 (8 free) | count = 0 | ✓ |

- Status = 1 exactly when free slots (8 − count) ≥ threshold, both while filling and draining.
- **Level, not edge:** writing 1 to clear has no effect while the condition holds (it reads 1 again
  at once); it clears once the condition is false. A driver must mask it in its handler.
- At threshold 8 the bit was set by the E906 reading the last message (raw read 1 without a
  clear in between) — the "receiver has read everything" event.
- The A55 cannot pop the E906's FIFO: reading `MSG_FIFO` of the remote bank returns 0 and leaves
  the count unchanged.
- Writing into a full FIFO corrupts it: the count went 9 … 15, then wrapped to 0. Never write a
  full FIFO (our driver and firmware check first).
- The interrupt line itself: SPI 205 for the E906 bank (§6b).

## 6b. Remote bank write IRQs reach the A55 on SPI 181 / 174 / 205 (2026-10-17) [silicon]

Board: Cubie A5E, 7.1 kernel from the 2026-10-17 `bld.a5e` build, all four bank clocks on
(MCU CCU `0x128` = `0x00010001`). Scripts in `firmware/riscv-firmware/apps/testMsgboxStep/`:
`msgbox_wrirq_map.sh`, `msgbox_wrirq_gic_probe.sh`, `msgbox_txirq_test.sh`.

**Which line each bank drives.** For each bank, the ARM link's write IRQ (`p` = 3, threshold 0,
FIFO not full) was enabled while `GICD_ISPENDR` (`0x03400000 + 0x200`, GIC IDs 32–319) was read
before and after; lines Linux has not requested stay disabled, so a level source shows as pending:

| Bank | GIC ID that went pending | SPI | Manual Table 2-15 |
|---|---|---|---|
| DSP | 213 | 181 | `DSP_MSGBOX_CPUX` |
| CPUS | 206 | 174 | `CPUS_MSGBOX_CPUX` |
| RV (E906) | 237 | 205 | `RISCV_MSGBOX_CPUX` |

**TX FIFO full → E906 pops one → interrupt.** E906 bank, channel 11, E906 running
`testMsgboxStep` (pops one message per command): FIFO filled to 8, status cleared, enable set →
GIC 237 **not** pending; E906 pops (8 → 7) → GIC 237 **pending**; enable cleared → not pending.

**Through the driver** (corrected DTB, overlay `cubie-a5e-msgbox-txirq`, lines requested as
`3003000.mailbox-tx1/2/3` on GIC 213 / 206 / 237): the handler ran on each write IRQ, cleared the
enable and acked; `/proc/irq/*/spurious` 0 on all four lines. The unused channel 11 has no
mailbox client, so the core logs "Controller can't run the TX ticker" for it (expected).

**rpmsg end to end**, `ping_rpmsg -n 10000 -D 0`:

| E906 firmware | TX mode | Result | Avg / jitter / max | Queue overflows | TX-done IRQs (SPI 205) |
|---|---|---|---|---|---|
| current (2026-10-16) | write IRQ | 10000/10000, PASS | 166 / 6.3 / 241 µs | 0 | 0 (FIFO never full) |
| current (2026-10-16) | 1 ms timer | 10000/10000, PASS | 171 / 10.9 / 510 µs | 0 | — |
| 2026-10-12 (stale, in the rootfs) | write IRQ | 10000/10000, PASS | 1451 / 599 µs | 1,598 | 21 |
| 2026-10-12 (stale, in the rootfs) | 1 ms timer | 10000/10000 | 786 / 766 µs | 1,598 | — |

With the current firmware the E906's FIFO never fills, so neither mode waits; the write IRQ only
matters when the receiver is slow to drain. With the stale firmware the E906 rarely drains, so its
latency is set by the firmware, not by Linux's TX completion.

**Earlier mistake, same day:** a first round concluded "no remote bank interrupt reaches the A55".
It pulsed the remote banks' *read* interrupts (which go to their owners) and watched SPI 174 for
the RV bank's write IRQ — the vendor DT's wrong line. The manual's interrupt table pointed to the
right lines.

### v3 timer mode on the same board (2026-10-17)

`ping_rpmsg -n 10000 -D 0`, Profile 1, `last_tx_done()` = `count < 8`, 1 ms poll, all banks clocked:

| E906 firmware | Result | Avg / jitter | Queue overflows (`MBOX_TX_QUEUE_LEN`) | SPI 0 interrupts | E906 FIFO count during the run |
|---|---|---|---|---|---|
| `testPingRpmsg.elf` from 2026-10-12 (stale, on the board's rootfs) | 10000/10000 | 786 / 766 µs | 1,598 | 71,845 | stuck at 8 |
| current build (2026-10-16, drains every doorbell) | 10000/10000, integrity PASS | **171 / 10.9 µs** | **0** | **10,000** (1 per message) | 0 or 1 |

The read-pending fix (drain, then clear) gives exactly one interrupt per message. With the current
firmware the E906's FIFO never fills, so the poll never waits. The rootfs still ships the 10-12
firmware, which leaves kicks in the FIFO; it must be rebuilt into the image.

## 7. How each user drives it

| User | Interrupts | TX completion | RX |
|---|---|---|---|
| Linux `sun55i-msgbox` v4 (`cubie-linux-7.1`, `4931baf9d66b`) | SPI 0; + the write-IRQ line of each bank in use (SPI 205 for the E906) while a channel to it is started | write IRQ armed after every send (OMAP model); full FIFO: held, written by the IRQ | drain ≤ 8, then clear pending |
| Linux `sun55i-msgbox` v3 (`b957de4d382e`, 2026-10-17) | SPI 0; + bank write lines with `allwinner,tx-done-irq` | timer: poll `count < 8`, 1 ms; ISR: write IRQ armed after every send | drain ≤ 8, then clear pending |
| Vendor `sunxi-msgbox` | all four bank lines (vendor DT numbers: wrong for the remote banks) | poll 5 ms, or write IRQ threshold 1 | drain until empty (10 ms time limit), then clear pending |
| E906 firmware HAL | none (polls) | doorbell waits for FIFO space | drains every queued doorbell each pass |
| UIO profile (`sun55i-msgbox-uio`) | ARM bank (SPI 0) to userspace | E906 sends a doorbell only when Linux's FIFO is empty | userspace drains, clears pending, unmasks |

## 8. Open questions

1. ~~Does the write IRQ status at threshold 8 follow the receiver draining the FIFO?~~ Yes, §6a.
   ~~Does the A55 actually receive it on SPI 174 once enabled?~~ It arrives on **SPI 205**, not
   174 (2026-10-17, §6b; manual Table 2-15).
2. ~~Does the E906's *read* interrupt also reach Linux?~~ No: it is the E906's own interrupt 17
   (`RISCV_MSGBOX_RISCV`, manual Table 2-16); the A55 only gets the bank's write IRQ.
3. ~~Is the 1 ms poll the limit for 16-in-flight rpmsg throughput?~~ Moot from v4: there is
   no poll; the sweep benchmark measures write-IRQ throughput.
4. ~~D13: clear the read pending bit before or after draining?~~ Measured 2026-10-16: our driver
   clears it **before** draining, which the hardware ignores while the FIFO is not empty, so the
   interrupt fires a second time: **20,000 SPI 0 interrupts for 10,000 messages** (ping and stress
   alike). `sun6i-msgbox`, OMAP, the vendor Linux driver and the vendor RTOS HAL all drain first,
   then clear ("The IRQ can be cleared only once the FIFO is empty"). Fixed on 7.1 (2026-10-16). A message arriving after the clear sets the bit again,
   so draining first loses nothing.
5. ~~`FIFO_STATUS` (`0x50`): meaning unknown.~~ Bit 0 = `FIFO_NOT_AVA_FLAG`, FIFO full **[manual]**.
6. Why does the manual list SPI 1 as a second CPUS-bank line? Not seen on silicon for the ARM
   link's `p` = 3; untested for other channels.

## 9. A733 (sun60i, Cubie A7A): same block, two banks (2026-10-17) [vendor]

Same message box IP and register map as above (FIFO depth 8, 4 channels per pair, the same read
and write IRQ registers and threshold field), driven by the same vendor driver. The wiring differs:

| | T527 / A523 (A5E) | A733 (A7A) |
|---|---|---|
| Vendor compatible | `allwinner,sun55iw3-msgbox` | `allwinner,sun60iw2-msgbox` (hardware data shared with `sun55iw5`) |
| Banks | 4: ARM `0x03003000`, DSP `0x07120000`, CPUS `0x07094000`, RV `0x07136000` | 2: ARM `0x03004000`, CPUS `0x07094000` |
| Linux channels | 12 | 4 |
| Bank interrupts (vendor DT) | SPI 0, 1, 181, 174 — **wrong for the remote banks**; correct SPI 0, 181, 174, 205 (§1) | SPI 0, 211 **[unverified]** |
| Coprocessor on the other end | E906 (RV bank) | E902, which is the CPUS core (it runs `scp.fex`), so the CPUS bank |
| Clocks in vendor DT | one (`CLK_MSGBOX0`) | one (`CLK_MSGBOX0`) |
| Vendor DT status | enabled | `status = "disabled"` |

Sources: vendor `configs/linux-5.15/sun55iw3p1.dtsi` and `sun60iw2p1.dtsi`, `sun55iw5_hwdata`
in `sunxi-msgbox.c`; Radxa's shipped A733 kernel does not build the driver (§5a).

For our tree:
- On the A733, TX done for messages to the E902 would come on the CPUS bank's write-IRQ line: the
  vendor DT says SPI 211, but the vendor DT was wrong for the T527, so check it on silicon (the A733
  manual's interrupt table did not list the message box under that name).
- `sun55i-msgbox.c` has the 4-bank T527 routing table built in. The A733 needs its own compatible
  and per-SoC data (2 banks, 4 channels, its own clock/reset list), in line with the "A733
  placeholders stay" decision.
- The current `sun60i-a733-cubie-a7a.dts` node is an untested stub: 2 `reg` entries without
  `reg-names`, only SPI 211 (missing SPI 0, the ARM bank line where Linux receives), no
  `clock-names`/`reset-names`, and a `sun6i-a31-msgbox` fallback. It must be redone from the
  vendor dtsi before use.

---

## 11. Allwinner Tina RTOS: how the remote core drives the message box

*(Merged from `ALLWINNER_TINA_RTOS_MSGBOX.md`, 2026-12-11.)*

Checked against the T527 (`sun55iw3`) Tina RTOS HAL (`rtos-hal.git` `cc63790c369b`, `hal/source/msgbox/msgbox_amp/msgbox_amp.c`, `platform/msgbox-sun55iw3.h`, read 2026-10-17) and RT-Thread's `sunxi-hal` (`msgbox-sun8iw20.h`):

- **T527 platform data (`msgbox-sun55iw3.h`)**: banks ARM `0x03003000` (0), DSP `0x07120000` (1), CPUS `0x07094000` (2), RISCV `0x07136000` (3).
  - E906 (`CONFIG_ARCH_RISCV`): own bank `MSGBOX_RISCV`, `IRQ_MSGBOX = MAKE_IRQn(17, 0)` (T-Head CLIC line 17, `mcause` id 17, verified on silicon by `testFreeRTOS` and T527 manual Table 2-16), `RST_BUS_MCU_RV_MSG` / `CLK_BUS_MCU_RISCV_MSG`.
  - DSP: own bank `MSGBOX_DSP`, `IRQ_MSGBOX = 3`, `RST_BUS_DSP_MSG` / `CLK_BUS_DSP_MSG`.
  - Driver variant: `msgbox_amp` (`CONFIG_DRIVERS_MSGBOX_AMP`); `msgbox_sx` is an older IP.
- **Clocks and resets**: `hal_msgbox_init()` on each remote core deasserts reset and enables the bus clock of **its own bank**, then requests its read IRQ. Vendor Linux only enables the ARM bank (`CLK_MSGBOX0`). Because our bare-metal E906 firmware never enabled the RV bank, Linux on 7.1 enables all four banks (`arm`, `dsp`, `cpus`, `rv`).
- **Write (TX FIFO) interrupt**: `msgbox_amp.c` defines `MSGBOX_WR_IRQ_EN_REG` / `STA_REG` (`0x30` / `0x34`) but never uses them. Send (`msgbox_channel_send_data()`) busy-waits while the remote's `MSG_STATUS == 8` (bounded at `MAX_MSGBOX_TRY_SEND_CNT = 10,000,000`, returning `-1` if still full).
- **Receive interrupt — drain, then clear**: `irq_msgbox_channel_handler()` drains `MSG_FIFO` while `MSG_STATUS != 0`, and only then writes `1 << (read_ch * 2)` to `RD_IRQ_STA` (matching vendor Linux and `sun6i-msgbox`). Port index `n = remote < local ? remote : remote - 1`.
