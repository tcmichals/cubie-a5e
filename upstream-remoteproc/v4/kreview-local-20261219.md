# v4 /kreview Local Review Report (2026-12-19)

**Tree**: `/home/tcmichals/projects/cubie/linux-v4-review` (`v4-next-20261105-r2`, range `ddfe51b0a0f5..6de836483230`)
**Tools**: Chris Mason's `review-prompts` (`5865de7`), `semcode-v4` MCP (live, indexed at `5436e1a6`), `/kreview` 6-tier checklist, `DESIGN_DECISIONS.md`, peer driver comparison.
**Sashiko**: Patches 1–3 completed (`sashiko-local-review-20261219.txt`); Patches 4–7 hit Claude CLI 5-hour limit (resets **5:50pm America/Chicago**, continue with `--resume`).

## Reviewed Commits
1. `6229bd708e9d` `dt-bindings: mailbox: Add Allwinner A523 message box`
2. `a35b28481c43` `mailbox: sun55i: Add Allwinner A523 message box driver`
3. `7fd74de3f355` `dt-bindings: remoteproc: Add Allwinner A523 RISC-V remote processor`
4. `71f78289fd49` `remoteproc: sunxi: Add Allwinner A523 XuanTie E906 driver`
5. `77adc3e7db5f` `arm64: dts: allwinner: a523: Add message box and remoteproc nodes`
6. `59fb873f7572` `mailbox: sun55i: Add KUnit tests`
7. `6de836483230` `remoteproc: sunxi: Add KUnit tests`

## Verdict: **ACTION REQUIRED**

| Patch | Area | Status | Findings |
| :--- | :--- | :--- | :--- |
| 1 | DT binding: msgbox | PASS | 3 Low |
| 2 | Driver: `sun55i-msgbox` | ACTION REQUIRED | 1 High, 1 Low |
| 3 | DT binding: rproc | ACTION REQUIRED | 1 High (`CONFLICTS WITH DECISION D10`), 2 Medium, 2 Low |
| 4 | Driver: `sunxi_rproc` | PASS | 3 Low (D9 noted as settled) |
| 5 | DTS: `sun55i-a523.dtsi` | PASS | 1 Low |
| 6 | KUnit: msgbox | PASS | 4 Low |
| 7 | KUnit: rproc | PASS | 2 Low |

## High & Medium Findings

### [HIGH] Patch 2 — Stale `tx_irq` completion after blocking timeout
- **Location**: `drivers/mailbox/sun55i-msgbox.c:195-224`, `285-315`
- **Issue**: `sun55i_msgbox_tx_irq()` drops `mbox->lock` before calling `mbox_chan_txdone()`. If `msg_A` times out (`tx_tick(chan, -ETIME)` clears `active_req`), then `msg_B` is submitted and held (`tx_held_msg[n]`), a delayed `tx_irq` for `msg_A` calls `mbox_chan_txdone()` and prematurely completes `msg_B`. A subsequent `msg_C` then calls `__clear_bit(n, &tx_held)` and silently drops `msg_B` after reporting success.
- **Mitigation**: Snapshot a per-channel `tx_seq[n]` counter incremented in `send_data()` and check `READ_ONCE(mbox->tx_seq[n]) == seq[p]` before `mbox_chan_txdone()`. (A strictly race-free fix requires serializing with `tx_tick()` under `chan->lock` in mailbox core.)

### [HIGH — CONFLICTS WITH DECISION D10] Patch 3 — `minItems: 1` on `memory-region` / `memory-region-names`
- **Location**: `Documentation/devicetree/bindings/remoteproc/allwinner,sun55i-a523-rproc.yaml:83,90`
- **Issue**: Set for a firmware reason rather than hardware variability (previously rejected by Krzysztof in v2 and v3). Only `xlnx,zynqmp-r5fss.yaml` combines `minItems: 1` with positional `items:` (and it omits `memory-region-names`).

### [MEDIUM] Patch 3 — Asymmetric `dependencies:`
- **Location**: `Documentation/devicetree/bindings/remoteproc/allwinner,sun55i-a523-rproc.yaml:117-118`
- **Issue**: Allows `memory-region` without `memory-region-names`. Add `memory-region: [ memory-region-names ]`.

### [MEDIUM] Patch 3 — E906 SRAM in `/reserved-memory`
- **Location**: `Documentation/devicetree/bindings/remoteproc/allwinner,sun55i-a523-rproc.yaml:79`
- **Issue**: Matches owner decision; cover letter should explain and offer `sram` phandle only if maintainers ask.

## Low Polish Items
- `MAINTAINERS`: add `F: drivers/mailbox/tests/sun55i_msgbox_kunit.c` and `F: drivers/remoteproc/tests/sunxi_rproc_kunit.c`.
- Commit messages: Patch 6 says 37 KUnit tests (actual: 35); Patch 7 says 23 (actual: 22).
- `sun55i_msgbox_kunit.c`: fix stale header comment on handler re-arming and inaccurate claim that core calls `shutdown()` after failed `startup()`; add a core-integrated timeout + `tx_irq` test.
- `sunxi_rproc.c`: optional `devm_of_reserved_mem_device_init()` cleanup and subtraction-based bounds checks in `sunxi_rproc_sys_to_da()` / `sunxi_rproc_sram_va()`.
- `allwinner,sun55i-a523-msgbox.yaml`: `"rv"` vs `"riscv"` naming, `"E906"` in item descriptions, optional `|` block scalar.
- `allwinner,sun55i-a523-rproc.yaml`: note why `mboxes` is optional; consider adding a `reserved-memory` node to `examples:`.
- `sun55i-a523.dtsi`: `msgbox` enabled by default while `rproc` is `status = "disabled"` (matches `dma`/`sid`/`gic`).

## Owner Answers (2026-12-19)
1. `tx_seq` guard: no. Comment in `sun55i_msgbox_tx_irq()` and a cover letter note; same for a held message sent after `-ETIME`.
2. D10 (`minItems: 1`, fixed order): kept, plus one sentence in the binding on the unsupported layouts.
3. `dependencies:`: left as it is.
4. SRAM in `/reserved-memory`: kept; `sram` phandle only if a maintainer asks.
5. D12 (clocks released on unbind): kept.
6. `power-domains` on the msgbox DSP and RISC-V banks: not needed. A5E, 7.1 `435c5deac538`, 2026-12-20: with the DSP, RISCV and SRAM power domains off and the bank clocks on, the driver rebinds with no fault, and a value written to an unused write threshold register reads back in both banks (DSP `0x0712008C`, RISC-V `0x0713628C`). The banks are not in those domains.

## Owner Questions (Yes/No)
1. **Msgbox High**: Add a per-channel `tx_seq` generation guard to mitigate the delayed `tx_irq` completion after `tx_tick(chan, -ETIME)`?
2. **Rproc High (D10)**: Keep `minItems: 1` and strict positional `items:` (`vram`, `dram`, `trace`) for v4 despite v2/v3 rejections?
3. **Rproc Medium**: Add `memory-region: [ memory-region-names ]` to `dependencies:`?
4. **Rproc Medium**: Keep allowing E906 SRAM in `/reserved-memory` for `memory-region[0]`?

## Sashiko Local Review Findings (Patches 1–3; Patches 4–7 hit 10:50pm quota limit)
- **Patch 1**:
  - High `missing Signed-off-by:` (expected on draft commits; owner adds DCO before sending).
  - **Low [NEW, 2nd run]**: `power-domains` not described for DSP and RISC-V banks. `sun20i-ppu.c` registers both domains without an always-on flag; worth checking on silicon/manual whether host accesses to those msgbox banks work while DSP/RISCV power domains are off.
- **Patch 2 (`sun55i-msgbox.c`)**:
  - High `missing Signed-off-by:` (draft commit).
  - **Medium [NEW]**: Held message (`tx_held`) stays armed and is sent after the core reported `-ETIME` on a blocking send timeout.
  - **Low**: Late `mbox_chan_txdone()` can complete a newer request (same race as our local High / C1).
  - **Medium [NEW — `CONFLICTS WITH DECISION D12`, KEPT]**: `devm_clk_bulk_get_all_enabled()` disables all 4 bank clocks on unbind or probe failure. Owner decided (2026-12-19) to keep D12 as-is, matching `sun6i-msgbox`; any always-on requirement for remote banks belongs in the CCU driver (`CLK_IS_CRITICAL`).
  - **Low [NEW]**: `reset_control_array_deassert()` rolls back by calling `reset_control_assert()` on already-deasserted entries if a later reset fails; deasserting individually avoids wiping FIFOs.
- **Patch 3 (`allwinner,sun55i-a523-rproc.yaml`)**:
  - High `missing Signed-off-by:` (draft commit).
  - **Medium (`CONFLICTS WITH DECISION D9`, settled)**: Shared PRCM `remap` register modelled as private `reg`.
  - **Low**: Positional `memory-region` list rejects `dram`-only (no virtio) and `vram`+`trace` (no `dram`) firmware layouts.

## Build & Validation Checks Run
- `dt_binding_check` (`dt-validate` 2026.9, `linux-v4-review`, `O=kbuild-v4-dt`):
  - `mailbox/allwinner,sun55i-a523-msgbox.yaml`: **PASS** (`CHKDT`, `LINT`, `STYLE`, `DTEX`, `DTC [C]`, 0 warnings/errors).
  - `remoteproc/allwinner,sun55i-a523-rproc.yaml`: **PASS** (`CHKDT`, `LINT`, `STYLE`, `DTEX`, `DTC [C]`, 0 warnings/errors).
- 2026-12-20, with the edits below: UML KUnit 63/63 (35 msgbox and 22 rproc cases, none skipped with `DEBUG_SPINLOCK`); arm64 GCC `W=1 C=2`, GCC `W=1` with `CONFIG_PM=n` (built in), clang `W=1`: no warnings in these files; `dt_binding_check` clean.
- Pending: Sashiko on patches 4-7 (the 2026-12-19 22:52 run did not happen); board retest.

## Applied Fixes (Uncommitted in `linux-v4-review`)
- `MAINTAINERS`: added `F: drivers/mailbox/tests/sun55i_msgbox_kunit.c` and `F: drivers/remoteproc/tests/sunxi_rproc_kunit.c`.
- `drivers/mailbox/tests/sun55i_msgbox_kunit.c`: fixed stale handler re-arming comment and inaccurate claim that core calls `shutdown()` after failed `startup()`.
- `Documentation/devicetree/bindings/remoteproc/allwinner,sun55i-a523-rproc.yaml`: added `"Required only when exchanging notifications with the host."` to `mboxes` (re-verified with `dt_binding_check`, 0 warnings/errors).
- `drivers/mailbox/sun55i-msgbox.c`: replaced `devm_reset_control_array_get_shared()` + `reset_control_deassert()` with per-index `devm_reset_control_get_shared_by_index()` + `reset_control_deassert()` so a partial probe failure cannot roll back and assert already-deasserted resets (Sashiko Patch 2 Low).
- `drivers/remoteproc/sunxi_rproc.c`: switched to `devm_of_reserved_mem_device_init()` (dropping `sunxi_rproc_release_dma_pool()`) and subtraction-based bounds checks in `sunxi_rproc_sys_to_da()` / `sunxi_rproc_sram_va()` (local `/kreview` Low).

## Settled Decisions (Not Re-opened)
- `sunxi_rproc.c` remap register `0x07010364` RMW (D9).
- `compatible: allwinner,sun55i-a523-rproc` (2026-10-27).
- No `dev_pm_ops` / suspend support (2026-10-27).
- Crash IRQ removed (2026-11-03).
- `txdone_irq` only, no `allwinner,tx-done-irq` (2026-11-03).

## Final pass on the folded series (2026-12-20)
Range `ddfe51b0a0f5..d89deeb8b54f` (branch `v4-next-20261105-r2`), review-prompts `5865de7`, project tiers 1-6. Focus: the code
changed on 2026-12-19. No new High, Medium or Low finding in the changed code.
- `devm_of_reserved_mem_device_init()`: same release call and same devres position as the action it replaces; nothing is
  left behind if it fails. Eight in-tree files use or define it. 7.1 needs the backport `be91967713b3`.
- Range checks: `len <= size` is tested before the subtraction, so neither side wraps. Both callers of each helper checked.
  Window edges are covered by `test_da_to_va_sram_bounds`.
- Resets one by one: an earlier bank stays deasserted if a later get or deassert fails; nothing asserts it, as in `sun6i-msgbox`.
  No KUnit test covers this probe path.
- Vring work: `rproc->lock` and `RPROC_RUNNING`, as `stm32_rproc_mb_vq_work()` and `imx_dsp_rproc_vq_work()`.
- Changelogs: three "sorry" and one "Our" removed (patches 2, 3, 4); the 2026-11-08 wording check in PRESEND_CHECKLIST missed them.
- Limits: the semcode server still answered from `5436e1a6` (before the fixes), so the changed functions were read from
  source; semcode was used for callers only. This pass was done by the same AI session that folded the fixes.
- Sashiko on patches 4-7: **not done**. The 2026-12-20 run hit the Claude limit with no patch finished
  (5.1M input tokens). `sashiko-local-review-20261220-p4to7.txt` has no findings because it is incomplete, not because it is clean.

Verdict: ACTION REQUIRED: Sashiko on 4-7, rest of the board retest (rpmsg sweep), owner Signed-off-by.

## Code after the final pass (2026-12-20)
Sashiko on patches 4-7 is done (`sashiko-local-review-20261220-p4.txt` to `-p7.txt`). Changes after `d89deeb8b54f`, read again at
`d3d4d8517293` with the review-prompts and project tiers: system sleep refused with -EBUSY unless offline, kick payloads for 8 vrings
(index checked against the array), `depends on PM`, `SPARSE_IRQ` for the msgbox test. Semcode re-indexed on 7.1 `2d5b04a9ed7c`.
- Finding, Low: `sunxi_rproc_suspend()` reads `rproc->state` without `rproc->lock`. User space is frozen at that point, but an
  auto boot whose firmware load is still pending could start the core after the check. Only in the first moments after probe.
Verdict: no High or Medium finding open. 32-bit ARM build clean. Left: owner review and Signed-off-by.

## Rebase to next-20261218 (2026-12-20)
Branch `v4-next-20261105-r2` moved to `next-20261218`, range-diff: all 7 patches identical (tip `ecac7953c229`). UML KUnit 64/64; each patch
alone GCC 16.2 and clang 21.1 W=1: no warning in these files (one existing `/soc` unit-name DT warning). Focused pass with review-prompts
`5865de7` on the core changes between the two bases, read from source (semcode has no index of this base):
- `mbox_free_channel()` now holds `con_mutex` around `shutdown()`: order `con_mutex` -> `tx_irq_lock`, the same as in `startup()`; the
  vring work never takes `con_mutex`, and is cancelled after the channel is freed. No deadlock.
- Direct (sync) channels: `sync_caps` is 0 from `devm_kcalloc()`, so the channels stay queued; fwnode lookup unchanged for DT.
- remoteproc: `rvdevs` list removed, vring `da` reset to FW_RSC_ADDR_ANY, carveout range checks: the driver uses none of these directly.
- `sun6i-msgbox` now reads the IRQ enable back before `synchronize_irq()` (41cdea157165). Not needed here: the sun55i handlers read the
  enable register under the lock and ignore a channel that is disabled, so a late interrupt delivers nothing. Likely review question.
No new finding. Board tests ran on 7.1, not on this base.

## Sashiko on the rebased drivers (2026-12-20)
- Patch 2 (`dcb6bfb136a8`), complete: missing Signed-off-by (expected); clocks off on unbind (D12, kept); late txdone / held message after
  -ETIME (settled: core limit, blocking clients only; it now also shows a held message lost that way); Low, new: RX drain shares the lock with
  send (latency only). No change.
- Patch 4 (`5052eae2947b`), complete after a resume. **Fixed** (7.1 `0d226943889c`, folded into patches 4 and 7, tip `baa3c05b9ddd`):
  `sunxi_rproc_suspend()` checks the state under `rproc->lock` (a boot in progress was missed); `.stop()` returns the reset error, so the
  core does not free the vrings under a running core (new KUnit case). UML KUnit 65/65, GCC and clang W=1 clean for patches 4 to 7.
  Board (PREEMPT_RT, 7.1 `0d226943889c`): KUnit 35/35 and 24/24, sleep refused with -EBUSY while running, 100 start/stop cycles BAD=0,
  5 forced crashes recovered, 10 unbind/bind while running, 20000/20000 messages, no WARNING. Lockdep repeat: pending.
  Not fixed: an auto boot still waiting for its firmware load can start after the suspend check.
  Not changed, with the reason:
  - sleep refused with -EBUSY, auto boot on: owner's decision; the cover letter states the refusal.
  - SRAM pool by host address: known, in the cover letter; the firmware maps host SRAM addresses to its own view (SRAM suite passes).
  - vring work holds `rproc->lock` around client callbacks: same as `stm32_rproc_mb_vq_work()` and `imx_dsp_rproc_vq_work()`.
  - kick queue can fill in a long burst: known (UPSTREAM_LESSONS_LEARNED, -ENOBUFS); 100k stress passed. One pending kick per vring
    is a possible later improvement.
  - remap register and SRAM reset shared with the DSP: D9 and cover letter; no DSP driver in tree.
  - KUnit hooks without a user in patch 4: the tests are patch 7 of the same series.
  - Low, accepted: segment across both SRAMs is rejected; DMA pool also a carveout; `pm_sleep_ptr()` around the ops pointer.
- `draft-unsigned/` regenerated on next-20261218 with these fixes; final files follow the sign-off.

## /kreview with semcode after the three Sashiko fixes (2026-12-20)
Tree `linux-v4-71` `dc4e72b1d90f` (re-indexed; the MCP server still reports `5436e1a6`, the core files are unchanged between them), review-prompts
`5865de7`: review-core, callstack, false-positive, subsystem pm, locking, workqueue, kunit. v4 series `v4-next-20261105-r2` on next-20261218,
tip `b25b74b7e623`, driver files identical to 7.1.
- Sleep fix `dc4e72b1d90f`: suspend sets `priv->sleeping` under `rproc->lock` when offline; `prepare()` refuses with -EBUSY while it is set;
  resume (also thaw/restore through DEFINE_SIMPLE_DEV_PM_OPS, and the PM core's resume after a later device fails) clears it. Callers of
  `prepare()` (semcode): `rproc_fw_boot()` and `rproc_attach()` through `rproc_prepare_device()`, both under `rproc->lock` from `rproc_boot()`.
  Refused boot: `rproc_fw_boot()` unwinds (disable_iommu), `rproc_boot()` drops `power`. An auto boot refused this way does not retry: the
  core stays offline after resume until started from sysfs ("can't prepare rproc: -16" in the log). Lock order device_lock -> rproc->lock,
  the same as unbind (`rproc_del()`); runtime PM in prepare() takes no device lock. Attach path: a DETACHED core is refused by the state check.
- Stop error: `rproc_stop()` returns before `RPROC_OFFLINE`; `rproc_shutdown()` restores `power` and frees nothing; `rproc_boot_recovery()`
  leaves the state CRASHED. `rproc_del()` ignores the shutdown result (core behaviour, the same for stm32 and imx, whose stop also returns
  reset errors). The A523 reset ops return 0.
- PM guide: `pm_sleep_ptr()` around the ops pointer is accepted (only sleep callbacks; many drivers use it); no change.
- Tier 1 to 5: no change since the earlier passes (bindings, msgbox, teardown order, peers). W=1 GCC and clang, sparse C=2 clean;
  CONFIG_PM=n not applicable (depends on PM). UML KUnit 66/66.
Verdict: CLEAN for code. Open: board run of the final code (the lockdep run in progress has the suspend lock, not the sleeping flag).

## Full /kreview of both drivers with semcode (2026-12-20)
Final code: 7.1 `dc4e72b1d90f` = v4 tip `b25b74b7e623` (driver files identical), semcode index at `dc4e72b1d90f`
(`file_survey`, `find_function`, `find_callers` of prepare/stop/rproc_prepare_device/rproc_stop, core functions read). review-prompts
`5865de7`: review-core, callstack, false-positive, pm, locking, workqueue, kunit.
- Tier 1 (bindings): unchanged since the 2026-12-19 pass; dt_binding_check clean on next-20261218. PASS.
- Tier 2 (msgbox): FIFO never written full (count read under the lock, message held); write status cleared and armed in the same locked
  section as the FIFO write; RX pending cleared after the drain (D13); drain capped at FIFO_MAX; `mbox_chan_received_data()` and
  `mbox_chan_txdone()` called outside `mbox->lock`; send_data() returns 0 and holds the message (no dangling `msg_data`); a held message is
  dropped by the next send_data() after a timeout (core calls send_data() only with no active request). PASS.
- Tier 3 (rproc unwinding): prepare() unwinds in reverse; parse_fw() allocates every entry before adding any; probe failure after
  `mbox_request_channel()` only at `rproc_add()`, which frees the channel; remove: `rproc_del()`, then the channel, then `cancel_work_sync()`;
  the ordered workqueue is devm and outlives remove(); devm order: runtime PM disabled before the power domains are detached. PASS.
- Tier 4 (races): RX handler vs shutdown: enable checked under the lock, `synchronize_irq(mbox->irq)` before the core clears `chan->cl`;
  TX handler vs shutdown: `free_irq()`/`synchronize_irq()` on the TX line before return; vq_work takes `rproc->lock` and runs only in
  RUNNING (an rx before `rproc_add()` or after stop does nothing); no crash IRQ in this driver; suspend/prepare/resume serialised by
  `rproc->lock`. PREEMPT_RT: handlers are forced threaded, `synchronize_irq()` waits for the threads. PASS.
- Tier 5 (peers): vq_work as stm32/imx_dsp; stop returns the reset error as stm32/imx; no msgbox PM as sun6i-msgbox. PASS.
- Tier 6: no finding conflicts with a decision.
Findings: none High or Medium. Low, new: the msgbox has no resume handler; the RX enable and the write threshold are written only in
startup(). If a suspend-to-RAM cut the msgbox power (no power domain in the DT, the CCU does not save it; depends on TF-A, not measured;
s2idle keeps it), a channel requested by the rproc would lose its RX interrupt until rebind. sun6i-msgbox has the same limit. Known Low,
unchanged: kick burst can fill the core queue (-ENOBUFS, 100k stress passed). Builds: W=1 GCC 16.2 and clang 21.1, sparse C=2, UML KUnit 66/66.
Verdict: CLEAN for code; one Low for the owner (msgbox resume).

## Sashiko on the final patches 4 and 7 (2026-12-21)

Run after the changelog audit and the 80-column wrap (`sashiko-final-20261221-p4.txt`, `-p7.txt`).

| Patch | Finding | Severity | Result |
|---|---|---|---|
| 4, 7 | No Signed-off-by | High | Expected before signing. It showed that `git rebase --signoff` would put the trailer below the `---` notes, where `git am` drops it (tested). Signing command changed to `git interpret-trailers` (Lesson 6.8). |
| 4 | Auto boot plus refused suspend blocks sleep by default | Medium | Owner decision 2026-12-20 (DESIGN_DECISIONS, "No system suspend support", do not re-raise). No change. |
| 4 | SRAM carveout registered with the host address as da | Medium | By design (DESIGN_DECISIONS, "Vring pool in DRAM or SRAM"): virtio writes host addresses into the descriptors, the firmware maps them. Code comment added in `parse_fw()` (`3ab29be72255`), comment only. |
| 4 | `.pm` uses `pm_sleep_ptr()`, not `pm_ptr()` | Low | Not changed: with `DEFINE_SIMPLE_DEV_PM_OPS`, 470 drivers in next-20261218 use `pm_sleep_ptr()` and 38 `pm_ptr()`. |
| 7 | `test_prepare_unprepare_order()` skips `unprepare()` if `start()`/`stop()` fails | Low | Fixed (`3ab29be72255`): EXPECT instead of ASSERT. Checked by making `start()` fail: the test fails at that line, `unprepare()` runs, no clock warnings. UML KUnit 66/66. |
