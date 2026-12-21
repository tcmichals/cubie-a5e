# v4 Review Feedback → v5 Reconciliation

Every comment from the v4 review ([../v4/COMMENTS.md](../v4/COMMENTS.md), 6 emails so far as of
2026-12-21; re-ingest as human maintainer replies arrive), with the v5 change and how it is
verified. Status: **DECIDED** (owner chose), **PLANNED** (fix follows from a decision or needs
none), **OPEN** (owner yes/no needed), **FIXED** (in the v5 code, with evidence), **EXPLAINED**
(answered, no code change; only with the owner's OK).

v5 patches: **1** mailbox binding, **2** mailbox driver, **3** rproc binding, **4** rproc
driver, **5** DTS, **6** mailbox KUnit, **7** rproc KUnit.

> **On hold (owner, 2026-12-21):** no code changes until human maintainers review v4; their comments set the v5 scope. PLANNED rows below are proposals, not work. Claude's check: S8 matches sun6i `41cdea157165` (Chen-Yu reviewed, Jassi merged); S9/S10 mostly false alarms (handlers read the enable register under `mbox->lock` first, so no delivery to a freed channel; worst case one spurious IRQ_NONE); S11 disputed (shared resets since v2, never asserting is the intent); S13 a real recovery bug.

## Open for the owner

| Q | Question (Yes / No) | Context & Peer Precedent (Lesson 6.4) | Affects |
|:--|:--|:--|:--|
| **Q1** | Keep the shared PRCM remap register (`0x07010364`) as `reg-names = "remap"` for now, moving to a syscon / `allwinner,sram` phandle only if human DT/sunxi maintainers ask on v4? | Covered by [../DESIGN_DECISIONS.md](../DESIGN_DECISIONS.md) D9 (settled 2026-10-28) and disclosed in the v4 cover letter ("Notes for review"). No mainline HiFi4 DSP or R-PRCM syscon node exists on `sun55i-a523.dtsi` today. Peers: `st,stm32-rproc` and `fsl,imx-rproc` use `syscon` phandles for shared system-controller control bits; `ti,k3-*-rproc` uses `ti,sci` / syscon; Allwinner sunxi drivers sharing SRAM switch bits (`sun4i-a10-sram` / `allwinner,sram`) claim an SRAM slice via `drivers/soc/sunxi/sunxi_sram.c`. | V4-S1, V4-S2, V4-S12; patches 3, 4, 5, 7 |
| **Q2** | For a blocking mailbox send that times out (`-ETIME`) while `tx_held` is armed: **(A)** keep the 2026-12-19 decision (no code change, update the `sun55i_msgbox_tx_irq()` comment and cover letter to note that a stale completion can also leave a subsequent held message unsent), or **(B)** re-arm `WR_IRQ_EN` in `sun55i_msgbox_tx_irq()` / add a per-channel generation check so a new held message is not left stranded? | Covered by [../DESIGN_DECISIONS.md](../DESIGN_DECISIONS.md) ("Blocking clients", 2026-12-19). `sunxi_rproc` sets `tx_block = false` and never hits `-ETIME`. Sashiko traced one extra step beyond C1: if `msg1` times out and `msg2` is submitted while the FIFO is refilled by `msg1`, `msg1`'s `mbox_chan_txdone()` completes `msg2` with `0` while masking `WR_IRQ_EN`, leaving `msg2` in `tx_held_msg` until `msg3` clears `tx_held` (silently dropping `msg2` after reporting `0`). Note: full race closure against `tx_tick()` still requires `chan->lock` in `drivers/mailbox/mailbox.c`. | V4-S6; patch 2, 6, cover letter |
| **Q3** | Move `mbox_request_channel()` / `mbox_free_channel()` in `sunxi_rproc.c` from `probe()`/`remove()` to the boot/shutdown lifecycle (`prepare()`/`unprepare()`, after a probe-time deferral check) so stopping a hung E906 flushes any pending host `tx_held` and `chan->msg_data[]` kicks before the next boot? | All 7 mainline mailbox-based remoteproc peers checked (`linux-v4-71` / `next-20261218`):<br>• **Per-run (`start`/`stop` or `prepare`/`unprepare`)**: `omap_remoteproc.c` (`omap_rproc_start` / `omap_rproc_stop`); `imx_rproc.c` (probes mailbox in `probe()` for `-EPROBE_DEFER` when not already running, frees and re-requests across `imx_rproc_prepare` / `imx_rproc_unprepare`); `imx_dsp_rproc.c` (`imx_dsp_rproc_start` / `imx_dsp_rproc_stop`).<br>• **Device lifetime (`probe`/`remove`)**: `stm32_rproc.c`, `st_remoteproc.c`, `ti_k3_common.c` (`k3_rproc_request_mbox`), `xlnx_r5_remoteproc.c` — same as `sunxi_rproc.c` in v4.<br>Trade-off: per-run (`prepare`/`unprepare`) guarantees `sun55i_msgbox_shutdown()` and `mbox_clean_and_put_channel()` clear `tx_held` and `chan->msg_data[]` when recovering a wedged E906 (note: any kicks already inside the E906 hardware FIFO remain until firmware drains its RX FIFO at boot). Keeping `probe`/`remove` matches `stm32_rproc` / `ti_k3` and avoids `cancel_work_sync(&priv->vq_work)` ordering subtleties under `rproc->lock` (`unprepare()` runs under `rproc->lock`, while `vq_work` takes `rproc->lock` — so `unprepare()` must NOT call `cancel_work_sync()`, whereas freeing the mailbox in `unprepare()` is safe because `sun55i_msgbox_shutdown()` only waits on `synchronize_irq()`). | V4-S13; patch 4, 7 |

## Maintainers

*(No human maintainer replies on v4 yet as of 2026-12-21. Add rows here as `fetch_lore_reviews.py` ingests them.)*

| ID | Reviewer | Patch | Comment | Repeat | v5 change | Status | Evidence in v5 |
|:---|:---|:--:|:---|:--:|:---|:--:|:---|
| – | – | – | *(awaiting maintainer review on v4)* | – | – | – | – |

## Sashiko

| ID | Patch | Sev | Finding | Repeat | v5 change | Status | Evidence in v5 |
|:---|:--:|:--:|:---|:--:|:---|:--:|:---|
| V4-S1 | 3 | Med | `allwinner,sun55i-a523-rproc.yaml`: shared PRCM SRAM remap register (`0x07010364`) in required `reg` instead of syscon/regmap | local (D9) | Pending Q1 / maintainer feedback on v4 | OPEN (Q1) | – |
| V4-S2 | 5 | Med | `sun55i-a523.dtsi`: raw shared PRCM `0x07010364` `reg` entry on `rproc` instead of syscon | local (D9) | Same as V4-S1 | OPEN (Q1) | – |
| V4-S3 | 6 | Low | `sun55i_msgbox_kunit.c`: missing `__force` on `__iomem` casts in `mock_decode()` and `create_mock_fixture()` | v3 7/7 pattern | Use `(__force uintptr_t)addr` and `(void __force __iomem *)fix->regs[i]` | PLANNED | Pending `C=2` sparse build |
| V4-S4 | 7 | Med | `sunxi_rproc_kunit.c`: reusing static `mock_rst_node` and `mock_rproc_node` across consecutive tests causes refcount-0 UAF under `CONFIG_DEBUG_KOBJECT_RELEASE` | – | Allocate per-test `struct software_node` structs via `kunit_kzalloc()` (or register once in `suite_init`/`suite_exit`); test with `CONFIG_DEBUG_KOBJECT_RELEASE=y` | PLANNED | Pending UML + board KUnit with `DEBUG_KOBJECT_RELEASE=y` |
| V4-S5 | 7 | Low | `sunxi_rproc_kunit.c`: `mock_remove_swnode()` runs before `device_unregister(rst_dev)` unregisters `mp->rcdev` | – | Move `mock_remove_swnode` to `devm_add_action_or_reset(dev, ...)` registered before `devm_reset_controller_register()` | PLANNED | Pending KUnit teardown test |
| V4-S6 | 2 | Med | `sun55i-msgbox.c`: stale TX IRQ after blocking timeout (`-ETIME`) writes timed-out `msg1` and completes new held `msg2` with `0`, leaving `msg2` unsent until `msg3` drops it | local (C1) | Pending Q2 | OPEN (Q2) | – |
| V4-S7 | 2 | Med | `sun55i-msgbox.c`: `sun55i_msgbox_tx_irq()` lacks active-channel check; unexpected `WR_IRQ_EN` on an unbound sibling channel can call `mbox_chan_txdone()` with `chan->cl == NULL` | – | Track active channels under `mbox->lock` (`chan_active` bitmap set in `startup()`, cleared in `shutdown()`); always mask & ack unexpected bits, only write `tx_held_msg` / set `done` when active; add KUnit test | PLANNED | Pending KUnit regression test |
| V4-S8 | 2 | Med | `sun55i-msgbox.c`: missing MMIO read-back of `READ_IRQ_ENABLE` and `WRITE_IRQ_ENABLE` in `sun55i_msgbox_shutdown()` before `synchronize_irq()` (cf. `sun6i-msgbox` `41cdea157165`) | – | Add dummy read-backs of both enable registers before `spin_unlock_irqrestore()` and `synchronize_irq()` | PLANNED | Pending code + KUnit check |
| V4-S9 | 2 | Med | `sun55i-msgbox.c`: missing MMIO read-back after disabling/clearing IRQs in `sun55i_msgbox_probe()` before `devm_request_irq()` | – | Add dummy read-backs on ARM bank and each remote bank before `devm_request_irq()` | PLANNED | Pending code + KUnit check |
| V4-S10 | 2 | Med | `sun55i-msgbox.c`: missing MMIO read-back before GICv3 EOI in `sun55i_msgbox_tx_irq()` and `sun55i_msgbox_irq()` | – | Read back status/enable register before unlocking and returning from both IRQ handlers | PLANNED | Pending code + board IRQ count check |
| V4-S11 | 2 | Low | `sun55i-msgbox.c`: `devm_reset_control_get_shared_by_index()` + `reset_control_deassert()` without `assert()` leaks `rstc->deassert_count` across unbind/rebind | – | All 4 msgbox resets in `sun55i-a523.dtsi` are dedicated to `msgbox`: fetch all 4 exclusive handles first (`devm_reset_control_get_exclusive_by_index()`), then deassert each in a second loop (matching `sun6i-msgbox`) | PLANNED | Pending 10x unbind/rebind check |
| V4-S12 | 4 | Med | `sunxi_rproc.c`: unlocked RMW on shared R-PRCM `remap` register (`0x07010364`) in `prepare()`/`unprepare()` | local (D9) | Same as V4-S1 | OPEN (Q1) | – |
| V4-S13 | 4 | Med | `sunxi_rproc.c`: keeping `priv->mbox_chan` open across `stop()`/`unprepare()` leaves stale `tx_held` and `chan->msg_data[]` kicks across restart after firmware hang | – | Pending Q3 | OPEN (Q3) | – |
