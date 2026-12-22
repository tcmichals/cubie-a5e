# Upstream Review Feedback & Mailing List Archive: v4

- **Submission Date**: Mon, 21 Dec 2026 16:57 UTC
- **Lore Master Thread**: https://lore.kernel.org/linux-sunxi/20261221165702.2096171-1-tcmichals@gmail.com/
- **Sashiko**: https://sashiko.dev/#/patchset/20261221165702.2096171-1-tcmichals@gmail.com
- **Base**: next-20261218 (base-commit 1c7085b7b1c1af7a491a7c8275f02acb853e4045)
- **Total Review Emails Received**: 7 so far (1 human maintainer + 6 Sashiko bot as of 2026-12-22; thread has 15 messages)
- **Raw Email Archive Directory**: `upstream-remoteproc/v4/emails/`
- **Patch 1/7 (mailbox DT binding)**: **`Reviewed-by: Krzysztof Kozlowski <krzysztof.kozlowski@oss.qualcomm.com>`** (`2026-12-22`). Sashiko reported 0 High, 10 Medium, and 3 Low findings across patches 2–7 (0 on 1/7).

Section 2 is the email text copied by script from the `.eml` files (EMAIL_INGEST_GUIDE rule 1:
verbatim, never paraphrased). Section 1 is the resolution ledger for v5
([../v5/V4_TO_V5_RECONCILIATION_CHECKLIST.md](../v5/V4_TO_V5_RECONCILIATION_CHECKLIST.md)).

---

## 1. Resolution ledger (v5)

Status: **Decided** = the owner chose; **Planned** = fix follows from a decision or has nothing to
decide; **Open** = needs the owner's yes/no (or human maintainer feedback on v4). Every High/Medium
finding is fixed or put to the owner; none is closed as "left as is" (Lesson 6.1).

| ID | Patch | From | Finding | Repeat? | v5 plan | Status |
|----|-------|------|---------|---------|---------|--------|
| V4-KK1 | 1/7 | Krzysztof Kozlowski | `Reviewed-by: Krzysztof Kozlowski <krzysztof.kozlowski@oss.qualcomm.com>` | — | Carry `Reviewed-by:` trailer forward on Patch 1/7 in v5 (do not modify `allwinner,sun55i-a523-msgbox.yaml`) | Decided |
| V4-S1 | 3/7 | Sashiko (Medium) | Shared PRCM SRAM remap register (`0x07010364`) in required `reg` instead of syscon/regmap phandle | local review (D9) | Covered by D9 (`DESIGN_DECISIONS.md`: keep `remap` in `reg` and offer syscon/`allwinner,sram` in cover letter unless maintainers ask). Ask owner (Q1) / wait for DT & sunxi maintainer review on v4 before changing DT ABI | Open (Q1) |
| V4-S2 | 5/7 | Sashiko (Medium) | `sun55i-a523.dtsi`: raw shared PRCM `0x07010364` `reg` entry on `rproc` instead of R-PRCM syscon | local review (D9) | Same as V4-S1 | Open (Q1) |
| V4-S3 | 6/7 | Sashiko (Low) | `sun55i_msgbox_kunit.c`: missing `__force` on `__iomem` casts in `mock_decode()` and `create_mock_fixture()` | v3 7/7 pattern | Add `(__force uintptr_t)addr` and `(void __force __iomem *)fix->regs[i]`; verify with `C=2` sparse | Planned |
| V4-S4 | 7/7 | Sashiko (Medium) | `sunxi_rproc_kunit.c`: reusing static `mock_rst_node` and `mock_rproc_node` across tests triggers refcount-0 UAF under `CONFIG_DEBUG_KOBJECT_RELEASE` | no | Allocate unnamed per-test `struct software_node` copies with `kunit_kzalloc()` (or register once in `suite_init`/`suite_exit`); enable `CONFIG_DEBUG_KOBJECT_RELEASE=y` in KUnit test config | Planned |
| V4-S5 | 7/7 | Sashiko (Low) | `sunxi_rproc_kunit.c`: `mock_remove_swnode()` runs before `device_unregister(rst_dev)` unregisters `mp->rcdev`, freeing `rcdev.fwnode` while still on `reset_controller_list` | no | Register `mock_remove_swnode` via `devm_add_action_or_reset(dev, ...)` before `devm_reset_controller_register()` so devres unwinds `rcdev` before removing its `swnode` | Planned |
| V4-S6 | 2/7 | Sashiko (Medium) | Stale TX IRQ after a blocking send timeout (`-ETIME`) writes timed-out `msg1`, then `mbox_chan_txdone()` completes a new held `msg2` with `0` while leaving `msg2` unsent (dropped by `msg3`) | local review (C1) | Blocking-client timeout race documented per owner decision 2026-12-19 (`sunxi_rproc` uses `tx_block = false`). Ask owner (Q2): keep documented core limit (updating comment/cover letter for the dropped-held-message case), or re-arm `WR_IRQ_EN` when `tx_held` stays set / add generation guard | Open (Q2) |
| V4-S7 | 2/7 | Sashiko (Medium) | `sun55i_msgbox_tx_irq()` lacks active-channel check: remote firmware setting `WR_IRQ_EN_BIT` on an unbound sibling channel can call `mbox_chan_txdone()` with `chan->cl == NULL` | no | Track active channels under `mbox->lock` (set in `startup()`, clear in `shutdown()`); always mask and ack unexpected IRQ bits, but only write `tx_held_msg` and set `done` when the channel is active; add KUnit test | Planned |
| V4-S8 | 2/7 | Sashiko (Medium) | `sun55i_msgbox_shutdown()`: missing MMIO read-back of `READ_IRQ_ENABLE` and `WRITE_IRQ_ENABLE` before `synchronize_irq()` (cf. `sun6i-msgbox` `41cdea157165`) | no | Read back `READ_IRQ_ENABLE` (ARM bank) and `WRITE_IRQ_ENABLE` (remote bank) before unlocking and calling `synchronize_irq()` | Planned |
| V4-S9 | 2/7 | Sashiko (Medium) | `sun55i_msgbox_probe()`: missing MMIO read-back after masking/clearing `READ_IRQ_ENABLE`, `READ_IRQ_STATUS`, and `WRITE_IRQ_ENABLE` before `devm_request_irq()` | no | Flush posted disable/clear writes with dummy read-backs on the ARM bank and each remote bank before `devm_request_irq()` | Planned |
| V4-S10 | 2/7 | Sashiko (Medium) | `sun55i_msgbox_tx_irq()` and `sun55i_msgbox_irq()`: missing MMIO read-back before GICv3 EOI can allow spurious re-entry (`IRQ_NONE`) while posted clear writes cross AHB/APB bridges | no | Read back the status/enable register before unlocking and returning from `sun55i_msgbox_tx_irq()` and `sun55i_msgbox_irq()` | Planned |
| V4-S11 | 2/7 | Sashiko (Low) | `sun55i_msgbox_probe()`: `devm_reset_control_get_shared_by_index()` + `reset_control_deassert()` without `assert()` leaks `rstc->deassert_count` across unbind/rebind (unlike `sun6i-msgbox`, which uses exclusive resets) | no | All 4 msgbox bus resets in `sun55i-a523.dtsi` belong solely to `msgbox`: fetch all 4 with `devm_reset_control_get_exclusive_by_index()` first, then deassert in a second loop (no `deassert_count` leak, never asserts on failure/unbind) | Planned |
| V4-S12 | 4/7 | Sashiko (Medium) | `sunxi_rproc.c`: unlocked RMW on shared R-PRCM `remap` register (`0x07010364`) in `prepare()`/`unprepare()` | local review (D9) | Same as V4-S1 / V4-S2 | Open (Q1) |
| V4-S13 | 4/7 | Sashiko (Medium) | `sunxi_rproc.c`: keeping `priv->mbox_chan` open across `stop()`/`unprepare()` leaves stale `tx_held` and `chan->msg_data[]` kicks queued across restart after a firmware hang | no | Ask owner (Q3): release/re-request `priv->mbox_chan` across `stop()`/`start()` (or `unprepare()`/`prepare()` after a probe check, like `omap_remoteproc` / `imx_rproc` / `imx_dsp_rproc`), or keep `probe()`/`remove()` lifetime (like `stm32_rproc` / `ti_k3` / `xlnx_r5`) | Open (Q3) |

---

## 2. Verbatim review emails

### 1. Maintainer reviews

---

### 1.1. Krzysztof Kozlowski <krzk@kernel.org> — Re: [PATCH v4 1/7] dt-bindings: mailbox: Add Allwinner A523 message box
- **Date**: Tue, 22 Dec 2026 09:27:39 +0100
- **Message-ID**: `<20261222-thankful-daring-caracara-797d15@quoll>`
- **Lore Link**: https://lore.kernel.org/linux-sunxi/20261222-thankful-daring-caracara-797d15@quoll/
- **Raw Email File**: `v4/emails/15_20261222-thankful-daring-caracara-797d15_quoll.eml`

#### Verbatim text
````text
On Mon, 21 Dec 2026 10:56:55 -0600, Tim Michals wrote:
> The Allwinner A523, A527 and T527 (sun55i) message box connects the
> Cortex-A55 host with the HiFi4 DSP, the CPUS power management core and
> the XuanTie E906 RISC-V core. Each processor has its own register bank.
> A sender writes a message into the receiving processor's bank, and a
> channel has an 8-entry FIFO in each direction.
>
> The host bank has 12 channels, four for each remote processor. The
> binding lists all four banks, since the host writes to and reads the
> FIFO status of the remote banks, and lists the bank interrupts in the
> same order: the host bank read interrupt and the write interrupts of
> the three remote banks, which every A523 has. Each bank has its own bus
> clock and reset, and an unclocked bank drops writes, so all four are
> described.
>
> Signed-off-by: Tim Michals <tcmichals@gmail.com>
>
> ---
> Changes in v4:
> - Drop allwinner,tx-done-irq: it only chose how the driver detects TX
>   done, on hardware every A523 has (Krzysztof, Sashiko)
> [...]

Reviewed-by: Krzysztof Kozlowski <krzysztof.kozlowski@oss.qualcomm.com>

Best regards,
Krzysztof
````

---

### 2. Automated / bot reviews

---

### 2.1. sashiko-bot@kernel.org — Re: [PATCH v4 3/7] dt-bindings: remoteproc: Add Allwinner A523 RISC-V remote processor
- **Date**: Mon, 21 Dec 2026 17:07:02 +0000
- **Message-ID**: `<sashiko-outbox-281992@kernel.org>`
- **Lore Link**: https://lore.kernel.org/linux-sunxi/sashiko-outbox-281992@kernel.org/
- **Raw Email File**: `v4/emails/09_sashiko-outbox-281992_kernel.org.eml`

#### Verbatim text
````text
Thank you for your contribution! Sashiko AI review found 1 potential
issue to consider:
- [Medium] dt-bindings: remoteproc: shared PRCM remap register in
  required reg
--

commit 52708e8075ae988636d0e6b4cdecb6d6e3533aaf
Author: Tim Michals <tcmichals@gmail.com>

dt-bindings: remoteproc: Add Allwinner A523 RISC-V remote processor

This commit adds the Device Tree binding schema for the Allwinner
A523/A527/T527 XuanTie E906 RISC-V remote processor, describing its
registers, clocks, resets, power domains, mailbox, and optional reserved
memory regions.

> diff --git a/Documentation/devicetree/bindings/remoteproc/allwinner,sun55i-a523-rproc.yaml b/Documentation/devicetree/bindings/remoteproc/allwinner,sun55i-a523-rproc.yaml
> new file mode 100644
> index 0000000000000..372665b3aab7c
> --- /dev/null
> +++ b/Documentation/devicetree/bindings/remoteproc/allwinner,sun55i-a523-rproc.yaml
> @@ -0,0 +1,152 @@

[ ... ]

> +  reg:
> +    items:
> +      - description: Configuration block, including the boot address register
> +      - description: SRAM A3_0, the core's dedicated SRAM space 0
> +      - description: SRAM A3_1, the core's SRAM space 1
> +      - description: SRAM remap control register
> +
> +  reg-names:
> +    items:
> +      - const: cfg
> +      - const: sram-a3-0
> +      - const: sram-a3-1
> +      - const: remap

[Severity: Medium]
Should the shared PRCM SRAM remap register (0x07010364) be a required reg
entry on this remoteproc node?

As the description notes, this 4-byte PRCM register is shared with the
HiFi4 DSP.  Claiming it directly in reg causes an -EBUSY resource conflict
when a HiFi4 DSP driver reserves the same range, or forces drivers to
bypass reservation and race on read-modify-write updates to the register.

Referencing the shared PRCM register through a syscon/regmap phandle (or a
dedicated PRCM controller) would allow synchronized access without locking
in a conflicting DT ABI.

-- 
Sashiko AI review · https://sashiko.dev/#/patchset/20261221165702.2096171-1-tcmichals@gmail.com?part=3
````

---

### 2.2. sashiko-bot@kernel.org — Re: [PATCH v4 6/7] mailbox: sun55i: Add KUnit tests
- **Date**: Mon, 21 Dec 2026 17:08:29 +0000
- **Message-ID**: `<sashiko-outbox-281995@kernel.org>`
- **Lore Link**: https://lore.kernel.org/linux-sunxi/sashiko-outbox-281995@kernel.org/
- **Raw Email File**: `v4/emails/10_sashiko-outbox-281995_kernel.org.eml`

#### Verbatim text
````text
Thank you for your contribution! Sashiko AI review found 1 potential
issue to consider:
- [Low] mailbox: sun55i: missing __force on __iomem casts in KUnit tests
--

commit c6a542b7db2212e4e7aa4bee624a131155e532e3
Author: Tim Michals <tcmichals@gmail.com>

mailbox: sun55i: Add KUnit tests

This commit adds a KUnit test suite for the Allwinner sun55i message box
driver, using KUnit static stubs to redirect register accesses to mock
banks and a dummy irq chip for TX-done line tests.

> diff --git a/drivers/mailbox/tests/sun55i_msgbox_kunit.c b/drivers/mailbox/tests/sun55i_msgbox_kunit.c
> new file mode 100644
> index 0000000000000..e546f4efd3e23
> --- /dev/null
> +++ b/drivers/mailbox/tests/sun55i_msgbox_kunit.c

[ ... ]

> +/* The mock register behind a driver address: bank, port n, offset */
> +static u32 *mock_decode(void __iomem *addr, int *bank, u32 *n, u32 *reg)
> +{
> +	struct mock_msgbox_fixture *fix = kunit_get_current_test()->priv;
> +	uintptr_t a = (uintptr_t)addr;

[ ... ]

> +static struct mock_msgbox_fixture *create_mock_fixture(struct kunit *test)

[ ... ]

> +	for (i = 0; i < SUN55I_MAX_PROCESSORS; i++)
> +		fix->mbox.regs[i] = (void __iomem *)fix->regs[i];

[Severity: Low]
Should both of these casts use __force to avoid Sparse address-space
warnings?

In mock_decode(), casting void __iomem * directly to uintptr_t drops the
__iomem qualifier, and in create_mock_fixture(), casting fix->regs[i] to
void __iomem * adds it.  Using (__force uintptr_t)addr and
(__force void __iomem *)fix->regs[i] keeps make C=1 builds clean.

-- 
Sashiko AI review · https://sashiko.dev/#/patchset/20261221165702.2096171-1-tcmichals@gmail.com?part=6
````

---

### 2.3. sashiko-bot@kernel.org — Re: [PATCH v4 5/7] arm64: dts: allwinner: a523: Add message box and remoteproc nodes
- **Date**: Mon, 21 Dec 2026 17:10:53 +0000
- **Message-ID**: `<sashiko-outbox-281997@kernel.org>`
- **Lore Link**: https://lore.kernel.org/linux-sunxi/sashiko-outbox-281997@kernel.org/
- **Raw Email File**: `v4/emails/11_sashiko-outbox-281997_kernel.org.eml`

#### Verbatim text
````text
Thank you for your contribution! Sashiko AI review found 1 potential
issue to consider:
- [Medium] arm64: dts: allwinner: a523: raw shared PRCM reg in rproc
  instead of syscon
--

commit 15fd89c9c6b49a16f4a55433b2f5b9a578006977
Author: Tim Michals <tcmichals@gmail.com>

arm64: dts: allwinner: a523: Add message box and remoteproc nodes

This commit adds the message box and XuanTie E906 remoteproc device nodes
to the Allwinner A523 SoC dtsi.

> diff --git a/arch/arm64/boot/dts/allwinner/sun55i-a523.dtsi b/arch/arm64/boot/dts/allwinner/sun55i-a523.dtsi
> index 78e16af38dff5..d15349d739b97 100644
> --- a/arch/arm64/boot/dts/allwinner/sun55i-a523.dtsi
> +++ b/arch/arm64/boot/dts/allwinner/sun55i-a523.dtsi

[ ... ]

> @@ -1142,5 +1167,27 @@ npu: npu@7122000 {
>  			resets = <&mcu_ccu RST_BUS_MCU_NPU>;
>  			power-domains = <&ppu PD_NPU>;
>  		};
> +
> +		rproc: remoteproc@7130000 {
> +			compatible = "allwinner,sun55i-a523-rproc";
> +			reg = <0x07130000 0x1000>,
> +			      <0x07280000 0x40000>,
> +			      <0x072c0000 0x40000>,
> +			      <0x07010364 0x4>;
> +			reg-names = "cfg", "sram-a3-0", "sram-a3-1", "remap";

[Severity: Medium]
Should the shared remap register at 0x07010364 be exposed through a syscon
phandle rather than as a raw reg entry on the remoteproc node?

Register 0x07010364 sits in the R-PRCM block and is shared with the HiFi4
DSP, with the E906 driver owning only bit 1.  Passing it as a raw reg entry
forces sunxi_rproc_register_mem() to map it unclaimed via devm_ioremap(),
and sunxi_rproc_prepare()/sunxi_rproc_unprepare() do unlocked RMWs on it.

Once a HiFi4 DSP driver or R-PRCM syscon node is added, the reg ranges will
overlap and concurrent updates to other bits in 0x07010364 will race.
Exposing the R-PRCM block as a syscon lets consumers serialize updates with
regmap_update_bits() without overlapping reg declarations.

-- 
Sashiko AI review · https://sashiko.dev/#/patchset/20261221165702.2096171-1-tcmichals@gmail.com?part=5
````

---

### 2.4. sashiko-bot@kernel.org — Re: [PATCH v4 7/7] remoteproc: sunxi: Add KUnit tests
- **Date**: Mon, 21 Dec 2026 17:12:34 +0000
- **Message-ID**: `<sashiko-outbox-281998@kernel.org>`
- **Lore Link**: https://lore.kernel.org/linux-sunxi/sashiko-outbox-281998@kernel.org/
- **Raw Email File**: `v4/emails/12_sashiko-outbox-281998_kernel.org.eml`

#### Verbatim text
````text
Thank you for your contribution! Sashiko AI review found 2 potential
issues to consider:
- [Medium] remoteproc: sunxi: kunit: static software_node reuse causes
  UAF
- [Low] remoteproc: sunxi: kunit: swnode freed before reset controller
  unregistration
--

commit 24eeecdac7bcd2d4520cb0575a3a35af4b0799db
Author: Tim Michals <tcmichals@gmail.com>

remoteproc: sunxi: Add KUnit tests

This commit adds 25 KUnit tests for the Allwinner sunxi remoteproc driver,
using KUnit static stubs for MMIO along with fake clocks and a fake reset
controller on a software node.

> diff --git a/drivers/remoteproc/tests/sunxi_rproc_kunit.c b/drivers/remoteproc/tests/sunxi_rproc_kunit.c
> new file mode 100644
> index 0000000000000..c75b648b83b47
> --- /dev/null
> +++ b/drivers/remoteproc/tests/sunxi_rproc_kunit.c

[ ... ]

> +static const struct software_node mock_rst_node = {
> +	.name = "sunxi-rproc-test-rst",
> +	.properties = (const struct property_entry[]) {
> +		PROPERTY_ENTRY_U32("#reset-cells", 1),
> +		{ }
> +	},
> +};

[ ... ]

> +static void mock_remove_swnode(void *dev)
> +{
> +	device_remove_software_node(dev);
> +}
> +
> +static struct device *mock_swnode_device(struct kunit *test, const char *name,
> +					 const struct software_node *node)
> +{
> +	struct device *dev = kunit_device_register(test, name);
> +
> +	KUNIT_ASSERT_NOT_ERR_OR_NULL(test, dev);
> +	KUNIT_ASSERT_EQ(test, device_add_software_node(dev, node), 0);
> +	KUNIT_ASSERT_EQ(test, kunit_add_action_or_reset(test, mock_remove_swnode, dev), 0);
> +	return dev;
> +}

[Severity: Medium]
Can reusing the static mock_rst_node and mock_rproc_node across consecutive
tests trigger a use-after-free under CONFIG_DEBUG_KOBJECT_RELEASE?

At test exit, device_remove_software_node() drops the swnode's kobject
refcount to zero via swnode_put() without unlinking it from swnode_kset.
With CONFIG_DEBUG_KOBJECT_RELEASE enabled, kobject_release() delays
__kobject_del() and software_node_release() by 1 to 4 seconds.

When the next test immediately calls device_add_software_node() with the
same static software_node, software_node_to_swnode() matches the dying
swnode by pointer equality and swnode_get() increments its zero refcount,
causing a refcount addition-on-0 warning before the delayed release frees
the swnode while later tests are still using it.

Registering the static software nodes once in suite_init (and unregistering
them in suite_exit), or allocating unnamed per-test software_node structs,
avoids re-acquiring a dying swnode.

> +
> +static struct mock_providers *use_mock_providers(struct kunit *test,
> +						 struct test_context *ctx)
> +{

[ ... ]

> +	/* The reset controller; every line starts asserted */
> +	rst_dev = mock_swnode_device(test, "sunxi-rproc-test-rcdev",
> +				     &mock_rst_node);
> +	mp->rcdev.ops = &mock_rst_ops;
> +	mp->rcdev.owner = THIS_MODULE;
> +	mp->rcdev.dev = rst_dev;
> +	mp->rcdev.nr_resets = NR_RST;
> +	for (i = 0; i < NR_RST; i++)
> +		mp->asserted[i] = true;
> +	KUNIT_ASSERT_EQ(test,
> +			devm_reset_controller_register(rst_dev, &mp->rcdev), 0);

[Severity: Low]
Does teardown remove and free rst_dev's software node while mp->rcdev is
still registered on reset_controller_list?

mock_swnode_device() adds mock_remove_swnode() after
kunit_device_register()'s unregister action, while
devm_reset_controller_register() ties reset_controller_unregister() to
rst_dev's devres cleanup inside device_unregister().  Because
reset_controller_register() caches dev_fwnode(rst_dev) in mp->rcdev.fwnode
without taking a reference, a concurrent reset lookup can race with the
inverted teardown:

CPU0 (kunit teardown)             CPU1 (concurrent probe)
mock_remove_swnode(rst_dev)
  device_remove_software_node()
    swnode_put()  (frees swnode)
                                  reset_control_get()
                                    __reset_find_rcdev()
                                      device_is_compatible(rcdev->dev, ...)
                                        <-- use-after-free
device_unregister(rst_dev)
  devres_release_all()
    reset_controller_unregister()

Unregistering mp->rcdev via a KUnit action added after mock_swnode_device(),
or moving mock_remove_swnode() to a devm action registered before
devm_reset_controller_register(), keeps teardown in reverse order.

-- 
Sashiko AI review · https://sashiko.dev/#/patchset/20261221165702.2096171-1-tcmichals@gmail.com?part=7
````

---

### 2.5. sashiko-bot@kernel.org — Re: [PATCH v4 2/7] mailbox: sun55i: Add Allwinner A523 message box driver
- **Date**: Mon, 21 Dec 2026 17:13:40 +0000
- **Message-ID**: `<sashiko-outbox-281999@kernel.org>`
- **Lore Link**: https://lore.kernel.org/linux-sunxi/sashiko-outbox-281999@kernel.org/
- **Raw Email File**: `v4/emails/13_sashiko-outbox-281999_kernel.org.eml`

#### Verbatim text
````text
Thank you for your contribution! Sashiko AI review found 6 potential
issues to consider:
- [Medium] mailbox: sun55i: stale TX IRQ after timeout drops succeeded
  held message
- [Medium] mailbox: sun55i: sun55i_msgbox_tx_irq() lacks active-channel
  check
- [Medium] mailbox: sun55i: missing MMIO read-back in
  sun55i_msgbox_shutdown()
- [Medium] mailbox: sun55i: missing MMIO read-back in
  sun55i_msgbox_probe()
- [Medium] mailbox: sun55i: missing MMIO read-back before EOI in IRQ
  handlers
- [Low] mailbox: sun55i: unbalanced deassert on shared resets in probe()
--

commit e8618805584f682ae3ca0c0e395ade81ff5f0d7f
Author: Tim Michals <tcmichals@gmail.com>

mailbox: sun55i: Add Allwinner A523 message box driver

This commit adds a mailbox controller driver for the Allwinner sun55i
(A523) message box, providing 12 channels across the CPUS, HiFi4 DSP,
and XuanTie E906 RISC-V coprocessors with interrupt-driven RX and TX
completion.

> diff --git a/drivers/mailbox/sun55i-msgbox.c b/drivers/mailbox/sun55i-msgbox.c
> new file mode 100644
> index 0000000000000..6aaccc865f1b8
> --- /dev/null
> +++ b/drivers/mailbox/sun55i-msgbox.c

[ ... ]

> +	en = sun55i_msgbox_readl(base + SUN55I_MSGBOX_WRITE_IRQ_ENABLE(route->remote_n));
> +	pend = sun55i_msgbox_readl(base + SUN55I_MSGBOX_WRITE_IRQ_STATUS(route->remote_n));
> +
> +	for (p = 0; p < SUN55I_CHANS_PER_PROC; p++) {
> +		int n = tx->local_n * SUN55I_CHANS_PER_PROC + p;
> +
> +		if (!(en & pend & SUN55I_MSGBOX_WR_IRQ_PEND_BIT(p)))
> +			continue;

[Severity: Medium]
Can sun55i_msgbox_tx_irq() call mbox_chan_txdone() on an unbound sibling
channel and dereference a NULL chan->cl?

WRITE_IRQ_ENABLE lives in the remote processor bank and tx->irq is shared
across all four channels on a route.  If remote firmware sets a write IRQ
enable bit for an unbound sibling channel that was previously freed with
queued TX messages, mbox_clean_and_put_channel() leaves chan->msg_count
non-zero while setting chan->cl to NULL.  When sun55i_msgbox_tx_irq()
calls mbox_chan_txdone() -> tx_tick() -> msg_submit(), msg_submit()
dereferences chan->cl->tx_prepare in hardirq context.

Checking that channel n is started and not shutting down before setting
done (while still masking and acking the unexpected IRQ bit) would prevent
this.

[ ... ]

> +		/* Level: mask it before acking */
> +		en &= ~SUN55I_MSGBOX_WR_IRQ_EN_BIT(p);
> +		sun55i_msgbox_writel(en, base + SUN55I_MSGBOX_WRITE_IRQ_ENABLE(route->remote_n));
> +		sun55i_msgbox_writel(SUN55I_MSGBOX_WR_IRQ_PEND_BIT(p),
> +				     base + SUN55I_MSGBOX_WRITE_IRQ_STATUS(route->remote_n));
> +		__set_bit(p, &done);
> +	}
> +
> +	spin_unlock_irqrestore(&mbox->lock, flags);

[Severity: Medium]
Will the level-triggered write IRQ re-fire spuriously here because the
posted MMIO writes are not read back before GICv3 EOI?

On ARM64, writel() uses Device-nGnRE with early write acknowledgement,
and gic_eoi_irq() only writes ICC_EOIR1_EL1 without flushing posted
writes to peripheral banks behind the r_ccu and mcu_ccu bridges.  At the
end of a TX burst when mbox_chan_txdone() submits no further message, the
level-high interrupt line can still be asserted at EOI and re-trigger
sun55i_msgbox_tx_irq() with IRQ_NONE.

sun55i_msgbox_rx_drain() has the same gap for the final route
(local_n == 2) in sun55i_msgbox_irq(), where no subsequent read from the
ARM bank flushes the write to READ_IRQ_STATUS before EOI.  Reading back
the status or enable register before returning from each handler flushes
the posted writes.

[ ... ]

> +	/*
> +	 * The core calls send_data() only with no request active, so a message
> +	 * still held here is one it gave up on (a blocking send timed out):
> +	 * drop it rather than send it after this newer one.
> +	 */
> +	__clear_bit(n, &mbox->tx_held);
> +
> +	/*
> +	 * Writing a full FIFO corrupts its count, so never do it. If full,
> +	 * hold the message and arm the write IRQ to send it once a slot frees.
> +	 * Returning 0 ensures the mailbox core tracks active_req and does not
> +	 * leave dangling pointers in msg_data.
> +	 */
> +	full = sun55i_msgbox_tx_count(mbox, remote_id, remote_n, p) >= SUN55I_FIFO_MAX;
> +	if (!full) {
> +		sun55i_msgbox_writel(msg, mbox->regs[remote_id] +
> +				     SUN55I_MSGBOX_MSG_FIFO(remote_n, p));
> +	} else {
> +		mbox->tx_held_msg[n] = msg;
> +		__set_bit(n, &mbox->tx_held);
> +	}

[Severity: Medium]
Can a stale TX interrupt after a blocking timeout falsely complete a new
held message and cause the next send to silently drop it?

When a blocking mbox_send_message() times out, the mailbox core clears
chan->active_req and returns -ETIME without notifying the driver, leaving
tx_held and the write IRQ armed.  Because sun55i_msgbox_tx_irq() drops
mbox->lock before calling mbox_chan_txdone(), a subsequent send can race
with the stale completion:

CPU0                                 CPU1
mbox_send_message(msg1) -> -ETIME
  (tx_held[n] and WR_IRQ stay set)
                                     sun55i_msgbox_tx_irq()
                                       lock(&mbox->lock)
                                       write tx_held_msg[n] (msg1) to FIFO
                                       unlock(&mbox->lock)
mbox_send_message(msg2)
  sun55i_msgbox_send_data(msg2)
    FIFO full (refilled by msg1)
    tx_held_msg[n] = msg2
    set tx_held[n]
                                       mbox_chan_txdone()
                                         completes msg2 with 0
mbox_send_message(msg3)
  sun55i_msgbox_send_data(msg3)
    __clear_bit(n, &mbox->tx_held)   <-- msg2 silently dropped

msg2 returns success to its caller even though it was never written to
the hardware FIFO, and either the next send or sun55i_msgbox_shutdown()
discards it.  msg1 is also sent after its caller received -ETIME.

[ ... ]

> +	spin_lock_irqsave(&mbox->lock, flags);
> +	set_bit(n, &mbox->shutting_down);
> +	val = sun55i_msgbox_readl(base +
> +				  SUN55I_MSGBOX_READ_IRQ_ENABLE(local_n));
> +	val &= ~SUN55I_MSGBOX_RD_IRQ_EN_BIT(p);
> +	sun55i_msgbox_writel(val,
> +			     base + SUN55I_MSGBOX_READ_IRQ_ENABLE(local_n));
> +	__clear_bit(n, &mbox->tx_held);
> +	__sun55i_msgbox_tx_irq_enable(mbox, remote_id, remote_n, p, false);
> +	spin_unlock_irqrestore(&mbox->lock, flags);
> +
> +	/* The handler delivers outside the lock: let it finish */
> +	synchronize_irq(mbox->irq);
> +
> +	/* Release the line only if this channel's startup() got it */
> +	if (test_and_clear_bit(n, &mbox->tx_irq_held))
> +		sun55i_msgbox_tx_irq_put(mbox, local_n);

[Severity: Medium]
Should sun55i_msgbox_shutdown() read back READ_IRQ_ENABLE and
WRITE_IRQ_ENABLE before unlocking and calling synchronize_irq()?

Neither spin_unlock_irqrestore() nor synchronize_irq() flushes posted
Device-nGnRE writes across AXI/AHB bridges on ARM64, and reading
WRITE_IRQ_ENABLE on the remote bank does not flush the earlier write to
the ARM bank.  If an interrupt fires while either disable write is still
in flight, synchronize_irq() can return before the handler runs, allowing
the ISR to observe chan->cl == NULL in mbox_chan_received_data() or
tx_tick() after mbox_clean_and_put_channel() tears down the channel.

sun6i_msgbox_shutdown() reads back its enable register before calling
synchronize_irq() for this reason, as added in 41cdea157165 ("mailbox:
sun6i-msgbox: Synchronise IRQ during channel shutdown").

[ ... ]

> +	for (i = 0; i < SUN55I_MAX_PROCESSORS; i++) {
> +		rst = devm_reset_control_get_shared_by_index(dev, i);
> +		if (IS_ERR(rst))
> +			return dev_err_probe(dev, PTR_ERR(rst),
> +					     "failed to get reset %d\n", i);
> +
> +		ret = reset_control_deassert(rst);
> +		if (ret)
> +			return dev_err_probe(dev, ret,
> +					     "failed to deassert reset %d\n", i);
> +	}

[Severity: Low]
Does leaving these shared reset controls deasserted leak
rstc->deassert_count?

For shared reset controls, Documentation/driver-api/reset.rst requires
reset_control_deassert() and reset_control_assert() calls to be balanced,
and devm_reset_control_release() only drops the handle reference without
asserting.  If another consumer shares any of these reset lines, each
probe deferral, probe failure, or bind/unbind cycle leaks
rstc->deassert_count, preventing the line from ever being asserted or
causing reset_control_reset() to fail with -EINVAL.

Unlike sun6i-msgbox, which uses exclusive reset controls where
deassert_count is unused, this driver requests shared handles.  If this
driver is the sole Linux owner and intends to leave the lines deasserted,
fetching all four exclusive handles before deasserting any would avoid
the leak.

[ ... ]

> +	for (local_n = 0; local_n < SUN55I_NUM_ROUTES; local_n++) {
> +		const struct sun55i_route *route =
> +			&sun55i_msgbox_routes[local_n];
> +		void __iomem *base = mbox->regs[SUN55I_PROC_ARM];
> +		void __iomem *wr_en =
> +			mbox->regs[route->remote_id] +
> +			SUN55I_MSGBOX_WRITE_IRQ_ENABLE(route->remote_n);
> +		u32 val = sun55i_msgbox_readl(wr_en);
> +		int p;
> +
> +		sun55i_msgbox_writel(0, base + SUN55I_MSGBOX_READ_IRQ_ENABLE(local_n));
> +		sun55i_msgbox_writel(U32_MAX, base + SUN55I_MSGBOX_READ_IRQ_STATUS(local_n));
> +
> +		for (p = 0; p < SUN55I_CHANS_PER_PROC; p++)
> +			val &= ~SUN55I_MSGBOX_WR_IRQ_EN_BIT(p);
> +		sun55i_msgbox_writel(val, wr_en);
> +	}
> +
> +	/* The ARM bank interrupt signals messages received by this processor */
> +	irq = platform_get_irq_byname(pdev, "arm");
> +	if (irq < 0)
> +		return irq;
> +
> +	ret = devm_request_irq(dev, irq, sun55i_msgbox_irq, 0,
> +			       dev_name(dev), mbox);

[Severity: Medium]
Is an MMIO read-back needed here before devm_request_irq() unmasks the
ARM bank interrupt?

devm_request_irq() unmasks the interrupt in the GIC before
devm_mbox_controller_register() runs, while every chan->cl is still NULL.
If firmware or an earlier kernel left a read interrupt armed, the posted
Device-nGnRE writes to READ_IRQ_ENABLE and READ_IRQ_STATUS may not have
landed before the GIC unmasks the line, allowing sun55i_msgbox_irq() to
run and dereference chan->cl in mbox_chan_received_data().

Reading back READ_IRQ_ENABLE from the ARM bank (and WRITE_IRQ_ENABLE from
each remote bank) after clearing them would flush the posted writes
before requesting the interrupt.

-- 
Sashiko AI review · https://sashiko.dev/#/patchset/20261221165702.2096171-1-tcmichals@gmail.com?part=2
````

---

### 2.6. sashiko-bot@kernel.org — Re: [PATCH v4 4/7] remoteproc: sunxi: Add Allwinner A523 XuanTie E906 driver
- **Date**: Mon, 21 Dec 2026 17:17:36 +0000
- **Message-ID**: `<sashiko-outbox-282005@kernel.org>`
- **Lore Link**: https://lore.kernel.org/linux-sunxi/sashiko-outbox-282005@kernel.org/
- **Raw Email File**: `v4/emails/14_sashiko-outbox-282005_kernel.org.eml`

#### Verbatim text
````text
Thank you for your contribution! Sashiko AI review found 2 potential
issues to consider:
- [Medium] remoteproc: sunxi: unlocked RMW on shared R-PRCM remap
  register
- [Medium] remoteproc: sunxi: stale mailbox state persists across stop
  and restart
--

commit aa0ab68ade177ec74453cece157fbdfcae58b81f
Author: Tim Michals <tcmichals@gmail.com>

remoteproc: sunxi: Add Allwinner A523 XuanTie E906 driver

This commit adds a remoteproc driver for the XuanTie E906 RISC-V core on
Allwinner A523, A527, and T527 SoCs, handling power domains, resets, clocks,
SRAM mapping, reserved memory carveouts, and mailbox-based virtio kicks.

> diff --git a/drivers/remoteproc/sunxi_rproc.c b/drivers/remoteproc/sunxi_rproc.c
> new file mode 100644
> index 0000000000000..79b96ef6596b2
> --- /dev/null
> +++ b/drivers/remoteproc/sunxi_rproc.c

[ ... ]

> +	/*
> +	 * The remap register sits in the PRCM block and is shared with the DSP,
> +	 * so map it without claiming the region.
> +	 */
> +	res = platform_get_resource_byname(pdev, IORESOURCE_MEM, "remap");
> +	if (!res)
> +		return dev_err_probe(dev, -EINVAL,
> +				     "missing 'remap' register\n");
> +	priv->remap_va = devm_ioremap(dev, res->start, resource_size(res));

[Severity: Medium]
Can the unlocked read-modify-write on priv->remap_va in sunxi_rproc_prepare()
and sunxi_rproc_unprepare() clobber concurrent updates to this shared
register?

Both functions run sunxi_rproc_readl() and sunxi_rproc_writel() under
rproc->lock, which does not serialize against another consumer such as a
HiFi4 DSP driver updating other bits in the same R-PRCM register.  Exposing
a raw 4-byte slice of the shared R-PRCM block via reg also locks an
unclaimable overlapping mapping into the DT ABI.  Modeling the PRCM block as
a syscon and toggling bit 1 with regmap_update_bits() would serialize
cross-driver updates and avoid the overlapping region.

[ ... ]

> +		/* One channel: kicks to the core and notifications from it */
> +		priv->mbox_chan = mbox_request_channel(&priv->cl, 0);
> +		if (IS_ERR(priv->mbox_chan)) {
> +			ret = PTR_ERR(priv->mbox_chan);
> +			priv->mbox_chan = NULL;
> +			return dev_err_probe(dev, ret,
> +					     "failed to request mailbox\n");
> +		}

[Severity: Medium]
Does keeping priv->mbox_chan open across sunxi_rproc_stop() and
sunxi_rproc_unprepare() leave stale mailbox TX state behind when the core is
restarted?

If the E906 hangs and stops draining its 8-entry RX FIFO while the host
keeps kicking, the 8th kick fills the FIFO, arms the RV write IRQ in
sun55i_msgbox_send_data(), and leaves chan->active_req pending in the
mailbox core.  Subsequent kicks then accumulate in chan->msg_data[] up to
MBOX_TX_QUEUE_LEN.

Because sunxi_rproc_free_mbox() only runs on probe failure or driver
removal, neither sun55i_msgbox_shutdown() nor mbox_clean_and_put_channel()
runs when the core is stopped and powered off.  On the next boot, new kicks
either fail immediately with -ENOBUFS or flush up to 20 stale kicks from the
previous run into the new firmware once it reads from its FIFO.  Releasing
the channel on stop or unprepare and re-requesting it on prepare or start
would reset both the mailbox core and sun55i-msgbox cleanly across runs.

-- 
Sashiko AI review · https://sashiko.dev/#/patchset/20261221165702.2096171-1-tcmichals@gmail.com?part=4
````
