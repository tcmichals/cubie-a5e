---
trigger: model_decision
description: "Mandatory self-review prompt for a kernel driver before commit, format-patch or send-email."
---
# Linux Kernel Driver Code Review Prompt

## Purpose

This is the **mandatory self-review prompt** to run against every Linux kernel driver
before `git commit`, before `git format-patch`, and before `git send-email`.

When writing or reviewing any kernel driver patch, apply **every question below** to the
code. If any answer is "I'm not sure", stop and fix it. A "works on my board" answer is
not acceptable.

---

## HOW TO USE

Paste this prompt to yourself (or an AI reviewer) with the full driver source:

> "You are a Linux kernel maintainer performing a pre-submission review.
> Apply every check in the linux-kernel-review-prompt.md rule to the following
> driver code. For each check, quote the exact line(s) of concern and explain
> the specific failure mode. Do not summarize — be exhaustive."

---

## CHECK GROUP 1: Integer Overflow in Address Arithmetic

For every expression of the form `da + len`, `base + offset`, `phys + size`:

1. Is `da` or `base` a `u64`? If yes: **can it be close to `U64_MAX`?**
2. Does the code check `da > U64_MAX - len` (or equivalent) BEFORE using `da + len` in a comparison?
3. If a crafted ELF segment sets `da = 0xFFFFFFFF00000000` and `len = 0x100000001`, does `da + len` wrap to a value that passes the upper-bound check?
4. Does every branch of `da_to_va()` (or equivalent address translation) share a single overflow guard at the top, or does each branch independently risk overflow?

**Expected answer:** A single `if (da > U64_MAX - len) return NULL;` guard appears before any `da + len` comparison. Zero branches bypass it.

---

## CHECK GROUP 2: Async Kernel APIs, Shared Payloads & SMP Data Races

For every call to `mbox_send_message()`, `dma_async_memcpy_pg_offload()`, `call_rcu()`, timer callbacks, or any API documented as non-blocking or deferred:

1. What is the type and storage class of the `data` pointer argument?
2. Is the pointer a local stack variable? If so:
   - Does the underlying driver's `send_data` callback copy the payload synchronously before returning (e.g., via `memcpy` or `writel`)?
   - If yes: a local stack variable is safe and avoids shared-state races.
   - If no (the framework or driver queues the pointer itself): the pointer MUST point to memory that remains valid until completion.
3. If message data lives in a writable shared variable or `struct` member:
   - Can multiple CPUs call this function concurrently (e.g., virtqueue kicks on different cores)?
   - If yes: concurrent calls overwrite the shared variable while it is still queued. Immutable storage (e.g. a `static const` value per vring, as the sunxi driver uses) avoids this without a lock.
4. Does the client set `cl.knows_txdone = true`?
   - Does the underlying controller already manage TX completion via `txdone_poll = true` or `txdone_irq = true`?
   - If the controller manages TX completion, the client must NOT set `cl.knows_txdone = true` and must NEVER call `mbox_client_txdone()`. Calling it immediately breaks the controller's FIFO pacing. (Project decision: `knows_txdone = false` — see `upstream-patch-submissions.md` §3.)
5. Execution context of `rx_callback`:
   - `include/linux/mailbox_client.h` documents it as an atomic callback. Does the client call anything that can sleep (mutexes, `rproc_vq_interrupt()` → virtio/rpmsg receive path)?
   - If yes: it must defer to a work item. PREEMPT_RT test boards hide this bug; it shows on non-RT kernels with `CONFIG_DEBUG_ATOMIC_SLEEP`.

---

## CHECK GROUP 3: ERR_PTR Passed as Non-NULL to Free Functions

For every error path in `probe()` that goes to a cleanup label:

1. Which pointers were set by `mbox_request_channel_byname()`, `devm_clk_get()`, `request_irq()`, or similar?
2. On the `-EPROBE_DEFER` or non-NULL error path, do any of these pointers hold `ERR_PTR(-EPROBE_DEFER)` (i.e., non-NULL but not a valid pointer)?
3. Does the cleanup code check `IS_ERR()` before calling `mbox_free_channel()`, `clk_put()`, `free_irq()`, etc.?

**Expected answer:** Every cleanup of a channel/resource pointer uses `if (ptr && !IS_ERR(ptr))`, not just `if (ptr)`.

---

## CHECK GROUP 4: Uninitialized Work Struct on Error Path

In `probe()`:

1. Where exactly is `INIT_WORK(&priv->vq_work, ...)` called?
2. Is there any `goto` label reached before `INIT_WORK` that leads to `cancel_work_sync(&priv->vq_work)`?
3. Calling `cancel_work_sync()` on an uninitialized `work_struct` triggers a kernel BUG. Is there any code path where this can happen?

**Expected answer:** `INIT_WORK()` appears **before** the first `goto` that targets any label calling `cancel_work_sync()`.

---

## CHECK GROUP 5: Hardware Register Access Under Reset (Bus Fault)

In `start()` and `recovery` paths:

1. Is there a `writel()` or `readl()` to a peripheral register block before `reset_control_deassert()` has been called for that block's bus/fabric reset?
2. On a recovery path (`stop()` followed by `start()` without `prepare()`), which resets are still asserted?
3. If `rst_cfg` is asserted (as it would be after `stop()` without `unprepare()`), and the code writes to `STA_ADD_REG` (which is inside the CFG block's address space), what happens on ARM64?

**Expected answer:** Boot vector register writes happen **after** the relevant reset is deasserted. The order is: `reset_control_deassert()` → `writel(boot_addr)`.

---

## CHECK GROUP 6: Teardown and Error-Unwind Order (Preventing Use-After-Free)

In `remove()` (remoteproc client with a mailbox):

1. **`rproc_del()` FIRST:** it stops the core and removes the virtio devices. Virtio removal can still kick, so the tx channel must still exist. Freeing the mailbox before `rproc_del()` is a use-after-free on the channel.
2. **Free the mailbox channels SECOND:** after `mbox_free_channel()` returns, no rx callback can run or re-queue work.
3. **Drain work LAST:** `cancel_work_sync()` (or let a devm workqueue be destroyed by devres after `remove()`).
   - Nothing in the core protects `rproc_vq_interrupt()` against vring teardown: there is no vq SRCU. The `notifyids` lookup is unlocked, so a vq work item running while `rproc_del()` removes the virtio devices can race it. Every mailbox-driven driver (imx, stm32, ours) shares this; it is a core issue, not a driver finding (corrected 2026-10-27, the earlier text claimed an SRCU that does not exist).
   - Precedent: `stm32_rproc` and the Allwinner vendor BSP (`rproc_del()` → free mailbox → `destroy_workqueue()`).

In `probe()` error unwind (`err_mbox_release`):

1. Does `mbox_free_channel()` run **before** `cancel_work_sync()`?
2. If `cancel_work_sync()` runs before freeing the channel, an incoming interrupt can re-queue the work item *after* the cancellation. When probe fails and devres frees `priv`, the work item executes on freed memory.

In `stop()`:

1. `reset_control_assert()` (halt core) only. The mailbox stays open: virtio teardown in `rproc_stop()` happens before `ops->stop()` and may still kick. (v4 has no crash interrupt; no SoC DTS wires one.)

**Expected answer:**
- `remove()`: `rproc_del()` → `mbox_free_channel()` → `cancel_work_sync()`
- `probe()` error: `mbox_free_channel()` → `cancel_work_sync()`
- `stop()`: `reset_control_assert()`, mailbox left open
- ❌ Flag as a bug: freeing mailbox channels before `rproc_del()`, or `cancel_work_sync()` before `mbox_free_channel()`.

---

## CHECK GROUP 7: Ambiguous/Overlapping Address Region Mapping

In `da_to_va()` or any address translation function:

1. Does any DA alias appear in more than one `if` branch?
2. Specifically: if both `r_sram` (Space 0) and `r_sram1` (Space 1) are present, and both check `da >= 0x40000000`, which branch wins?
3. Does mapping `0x40000000` in the Space 0 block silently redirect what should be Space 1 accesses into the wrong SRAM window?
4. For each constant DA alias used: is it documented which hardware space it belongs to, and does only one `if` branch handle it?
   - Verified E906 map (silicon + vendor Tina `sun55iw3/memory.c`): Space 0 = DA `0x3FFC0000` ↔ PA `0x07280000`; Space 1 = DA `0x40000000` ↔ PA `0x072C0000`; DA `0x40040000`+ = DRAM 1:1; `0x00020000` = HiFi4 DSP RAM. Any other SRAM alias (e.g. `0x3FF80000`, `0x40040000`→Space 1, `0x00020000`→Space 0) is a bug.

**Expected answer:** Each DA alias appears in exactly one branch. Ambiguous aliases (like `0x40000000` shared by Space 0 and Space 1) are resolved by checking which resource is present, or removed from the wrong block.

---

## CHECK GROUP 8: Redundant Mapping with Conflicting Cache Attributes

1. Does `probe()` call both a `register_mem()` function AND a `parse_memory_regions()` function?
2. Do both functions independently map the same physical memory regions from the Device Tree?
3. Is any physical address range mapped first with `ioremap_wc()` (Write-Combining) and later with `memremap(MEMREMAP_WB)` (Write-Back cacheable), or vice versa?
4. On ARM64, does having two PTEs for the same PA with different memory type attributes (WC vs. WB) violate the architecture's memory aliasing rules?
5. Does execution fall through without a `continue` or `return` between the "named region" handling and the generic `ioremap_wc()` fallback, causing a third mapping of the same PA?

**Expected answer:** Each physical address is mapped exactly once, with one consistent cache attribute, from one code path.

---

## CHECK GROUP 9: IRQ Failure Handling

1. For every `request_irq()` or `devm_request_irq()` call: what happens if it returns an error?
2. Does the code use `dev_warn()` and continue, or does it propagate the error?
3. If the IRQ handler is not registered but the hardware interrupt source is enabled and unmasked, can the CPU receive an unhandled interrupt that storms the interrupt line?

**Expected answer:** `request_irq()` failures are either fatal (propagated as an error) or the interrupt source is explicitly masked to prevent storms.

---

## CHECK GROUP 10: Reset Control Leak on Remove/Error

1. In `probe()` error paths and in `remove()`: is `reset_control_assert()` called for every reset that was previously deasserted?
2. Does `remove()` mirror every `reset_control_deassert()` from `prepare()` with a corresponding `reset_control_assert()`?
3. If the driver is unbound and rebound, does the hardware start from a clean reset state?

**Expected answer:** Every deasserted reset is re-asserted on the corresponding error unwind or in `remove()`/`unprepare()`.

---

## CHECK GROUP 11: DT Binding Schema Completeness

1. Run `make dt_binding_check` — does it pass with zero errors?
2. Do all examples in the YAML compile without errors under `dtc`?
3. Are all examples syntactically complete (matching `{` and `}`, valid property syntax)?
4. Are `memory-region` / `memory-region-names` listed positionally with `items:` and `- const:` names (never `enum:`; UPSTREAM_LESSONS_LEARNED.md Lessons 1.1 and 1.5)?
5. Does the schema enforce that at least one SRAM region (`r_sram` or `r_sram1`) is required?
6. Are there `status: true` or other inherited-base-schema properties redeclared unnecessarily?
7. Are unused includes (`#include <dt-bindings/...>`) present in examples?

---

## CHECK GROUP 12: Compatible String Policy

1. Are A523, A527, and T527 (or equivalent SoC variants) confirmed to have different IP block implementations, or are they the same die?
2. If same die: is there only one `compatible` string?
3. Are there any catch-all fallback compatible strings (e.g. `allwinner,sunxi-rproc`) that would match unknown future hardware?
4. Does the `of_match` table match the binding YAML `compatible` enum exactly?

---

## CHECK GROUP 13: DTS Node Ordering and Correctness

1. Are all `simple-bus` child nodes sorted by their `reg` base address in ascending order?
2. Does the `compatible` string in the DTS match the binding schema exactly (no extra or missing strings)?
3. Are all required properties from the binding schema present in the DTS example?

---

## FINAL GATE: Before Every `git send-email`

Run this checklist and confirm ALL pass:

- [ ] `checkpatch.pl --strict` → 0 errors, 0 warnings
- [ ] `make dt_binding_check` → 0 errors
- [ ] `make dtbs_check` on affected `.dtsi` → 0 errors
- [ ] All 13 check groups above answered with "Expected answer"
- [ ] KUnit tests added for any new pure-logic code
- [ ] Cover letter references the previous version's thread
- [ ] Full CC list on every patch (no split CC across patches)
- [ ] Commit messages explain WHY, not just what

---

## CHECK GROUP 14: Kernel Base and DTC Compilation of Examples

**This is what Rob Herring's bot caught that our local check missed.**

1. Is the series based on `linux-next` or the latest `-rc1`? If based on an older tag, is that noted in the cover letter?
2. Does the DT binding example DTS use symbolic macro constants (e.g. `CLK_BUS_MCU_RISCV_CFG`) from a header introduced by another patch in the series?
3. If yes: are those constants available in `linux-next` (i.e. already merged)? If not, does the patch use raw hex values in the example, or does the cover letter state the dependency?
4. Was `make dt_binding_check` actually run (full DTC compilation), or just `yaml.safe_load()`? These are completely different. Only `make dt_binding_check` compiles the example DTS.
5. Is `dtschema` up to date? (`pip3 install dtschema --upgrade`)

**Expected answer:** `make dt_binding_check` passes with zero errors against a `linux-next`-based tree with all series patches applied in order.

---

## CHECK GROUP 15: DT Binding YAML Style (Krzk/Rob Policy)

These are not caught by automated tools — they are upstream maintainer style requirements:

1. `minItems == maxItems`? → Drop `minItems`, only use `maxItems`.
2. `description: |` on a one-liner? → Remove the `|` block literal marker.
3. Description just restates the property name (e.g. `clocks: description: bus clock`)? → Drop it.
4. `items:` lists use `- const:` per entry? (Not `enum:` arrays inline under `items:`)
5. `firmware-name` using `$ref: /schemas/types.yaml`? → Use `maxItems: 1` per existing drivers.
6. `memory-region` / `memory-region-names` using freeform `description:`? → Use `items:` with per-entry descriptions.
7. `status: true` present? → Drop it. Inherited from base schema.
8. Commit subject ends with "binding"? (e.g. `dt-bindings: remoteproc: add foo binding`) → Drop "binding" — the `dt-bindings:` prefix already says so.
9. `get_maintainer.pl` CC output in commit message body above `Signed-off-by:`? → Move it below the `---` separator.

---

## CHECK GROUP 16: KUnit Test Design — Direct Execution, Zero Duplication

**This is what Sashiko caught in our v1 KUnit test suites.**

1. **Does the test duplicate or mirror driver code?** If the test file defines its own `test_da_to_va()`, `test_chan_to_route()`, or copies `routes[]`, **REJECT IT**. Testing a duplicate copy proves nothing about the driver and creates silent coverage gaps when the driver changes.
2. **Does the test invoke the actual driver functions?** Internal driver functions under test must be exposed via an internal header (`driver.h`) and exported with `#if IS_ENABLED(CONFIG_*_KUNIT_TEST) EXPORT_SYMBOL_GPL(func); #endif`.
3. **Does the test exercise subsystem ops?** Tests should call through the formal subsystem callbacks (`rproc->ops->da_to_va()`, `chan->ops->send_data()`, `startup()`, `shutdown()`).
4. **Does the test use mock hardware registers?** Pure logic is not enough. Provide a mock MMIO array to simulate register responses (`MSG_STATUS`, `FIFO`, `IRQ_ENABLE`) and verify the driver's register manipulation.
5. **Are boundary and hostile inputs covered?** Zero-length requests, `U64_MAX` overflows, full FIFOs, invalid channel IDs.

**Expected answer:** Tests call the compiled driver code directly. Zero duplicate functions in test files. Mock MMIO buffers verify register side-effects.

---

## CHECK GROUP 17: Probe Error Ladder and IRQ / Clock Race Safety

1. **Allocation order:** Resources that do not depend on hardware (data structures, channel arrays) MUST be allocated first. Failure exits immediately before any MMIO, clock, or reset is touched.
2. **Reverse LIFO unwind:** Every `goto err_*` must strictly unwind resources acquired up to that line in exact reverse order.
3. **No unclocked ISR execution:** If an interrupt is registered (`devm_request_irq` or `request_irq`), hardware interrupt enable registers must be masked to zero (`writel(0, ...)`) before any error path disables the peripheral clock or asserts reset.
4. **Shared reset balancing:** If `reset_control_deassert()` is called in `probe()`, every subsequent error path must call `reset_control_assert()` to balance the refcount.
5. **Level IRQ storm prevention:** A level interrupt that stays asserted (e.g. the msgbox write IRQ while the FIFO has room) MUST be masked in its handler before it is acked, and re-armed only by the next send.

**Expected answer:** Probe allocates memory before clocks/resets; unwinds strictly in reverse LIFO order; masks hardware interrupts before disabling clocks; masks level interrupts in their handler.

---

---

## CHECK GROUP 18: SMP Concurrency, Shared ISRs, and State Flag Data Races

1. **Shared Interrupt Handlers on SMP:**
   - If the same ISR handler is registered for multiple interrupts via `request_irq()`, can two remote cores fire interrupts simultaneously on CPU 0 and CPU 1?
   - If both CPUs execute the ISR concurrently, does the ISR inspect, clear, or drain hardware registers/FIFOs without a spinlock?
   - **Rule:** Status register read, status clear, and FIFO read MUST be enclosed in `spin_lock_irqsave(&lock, flags)` to prevent TOCTOU races where a second CPU reads from an empty FIFO (hardware underflow / corrupt packet).
2. **State Flag Concurrency Across Process and Interrupt Context:**
   - Are boolean flags like `crash_irq_enabled` checked and modified locklessly?
   - If `stop()` or `remove()` executes `if (priv->crash_irq_enabled) disable_irq()` concurrently with the ISR doing the same, both can call `disable_irq_nosync()`. This increments the IRQ disable depth to 2, causing the IRQ to be permanently masked when `start()` only calls `enable_irq()` once.
   - **Rule:** Make the enabled/disabled transition atomic with `test_and_clear_bit()` / `test_and_set_bit()` on a flags word, so exactly one path calls `disable_irq*()`. Do **not** hold a spinlock around `disable_irq()`: it calls `synchronize_irq()` and sleeps (UPSTREAM_LESSONS_LEARNED.md Lesson 3.1b; the sunxi driver uses `SUNXI_RPROC_CRASH_IRQ_ARMED`).
3. **Interrupt Handler Teardown Synchronization:**
   - Does `remove()` call `devm_free_irq()` or `synchronize_irq()` BEFORE freeing or deleting data structures (like `rproc` or `priv`) accessed by the ISR?
   - **Rule:** Never rely solely on devres to free interrupts at the very end of remove. Explicitly free or synchronize IRQs before unregistering core frameworks.

---

## CHECK GROUP 19: Architecture Portability, Endianness & Test Dependencies

1. **MMIO Endianness in Unit Tests:**
   - Device accessors `readl()` and `writel()` enforce little-endian byte order and perform automatic byte-swapping on Big-Endian architectures (s390, Sparc).
   - If a KUnit test fixture uses a native `u32` array for mock memory, does the test assert directly against the raw array (e.g. `mock_regs[index]`)?
   - **Rule:** Tests must use `readl()` or `le32_to_cpu()` when asserting mock register state written by driver `writel()` calls.
2. **Kconfig Dependencies for Unit Tests:**
   - Does `config FOO_KUNIT_TEST` declare `depends on FOO && KUNIT`?
   - If it only declares `depends on KUNIT`, and `FOO` is built as a module (`=m`) while `FOO_KUNIT_TEST` is built-in (`=y`), linking `vmlinux` will fail with undefined references.

---

## CHECK GROUP 20: Subsystem API Semantic Contracts

1. **Mailbox TX completion (write IRQ)** — owner decision, DESIGN_DECISIONS.md
   "Message box TX completion"; do not flag it as a bug:
   - For the sun55i msgbox a kick is a doorbell (data is in the vrings).
   - From v4, TX done is only by the receiver bank's write interrupt (`txdone_irq`): no poll
     mode, no `last_tx_done()`, no device-tree property. `send_data()` arms the interrupt after
     every send (OMAP model, manual §2.12.4.1 / §6.1.5.1).
   - **Check instead:** the latched write status is cleared and the interrupt armed in the same
     lock section as the FIFO write; a full FIFO is never written (writing a full FIFO corrupts
     the count, reference §6a) — the message is held and the handler writes it; the handler
     disables the (level) interrupt and acks it before calling `mbox_chan_txdone()` outside the
     lock; `send_data()` returns `-ESHUTDOWN` once `shutdown()` has started.
2. **RemoteProc Address Translation Fall-through:**
   - In `da_to_va()`, if an address matches an Address Translation Table (ATT) entry (`sunxi_rproc_da_to_sys() == 0`), the address is definitively an ATT-governed core address.
   - If that translated system address does not fall within any mapped hardware window (SRAM, DRAM carveout), it MUST return `NULL` immediately.
   - **Rule:** Never fall through from a failed ATT match to compare core `da` against host physical addresses (`trace_phys`). A numerical overlap will return an invalid kernel virtual pointer!
3. **RemoteProc Execution Reset vs Bus Reset:**
   - If a core reset (`rst_core`) and a bus/config reset (`rst_cfg`) both exist, never fall back to deasserting `rst_cfg` as the execution start if `rst_cfg` was already deasserted in `prepare()`. Doing so causes premature code execution before firmware is loaded.

---

## CHECK GROUP 21: Device Tree Input Bounds and MMIO Posted Writes

1. **Unbounded Device Tree Array Properties:**
   - Does the driver retrieve `platform_irq_count(pdev)` or count phandles with `of_count_phandle_with_args()` and loop without an upper bound check?
   - **Rule:** If the driver stores results in a fixed-size array (e.g. `mbox->irqs[4]`), explicitly assert:
     `if (irq_cnt > ARRAY_SIZE(mbox->irqs)) return -EINVAL;`
2. **MMIO Posted Writes Before Reset Deassertion:**
   - On modern ARM/ARM64 SoC interconnects (AXI/AHB), memory-mapped writes (`writel`) are posted.
   - If the CPU writes the boot vector (`STA_ADD_REG`) and immediately deasserts the core execution reset without a read-back, the reset deassertion can arrive at the hardware block before the boot address write finishes posting.
   - **Rule:** Always perform a dummy read-back (`readl()`) of the control/boot register immediately following `writel()` to flush posted interconnect transactions before deasserting reset.

---

## UPDATED FINAL GATE: Before Every `git send-email`

- [ ] `checkpatch.pl --strict` → 0 errors, 0 warnings
- [ ] `pip3 install dtschema --upgrade` run this submission cycle
- [ ] `make dt_binding_check` → 0 errors (full run, DT_SCHEMA_FILES unset)
- [ ] `make dtbs_check` on affected `.dtsi` → 0 errors
- [ ] Compiled with target toolchain (`ARCH=arm64 CROSS_COMPILE=...`) → 0 warnings
- [ ] DT binding examples use raw hex constants OR cross-patch dependency is documented
- [ ] Patch series based on `linux-next` or latest `-rc1` (noted in cover letter if different)
- [ ] All 21 check groups above answered with "Expected answer"
- [ ] KUnit tests call real driver functions directly (zero duplicate/mirrored code)
- [ ] KUnit tests pass on both Little-Endian and Big-Endian architectures
- [ ] Cover letter references the previous version's thread
- [ ] Full CC list on every patch (no split CC across patches)
- [ ] Commit messages explain WHY, not just what
- [ ] `get_maintainer.pl` output below `---` separator only, not in commit body
- [ ] No word "binding" at end of `dt-bindings:` commit subjects
