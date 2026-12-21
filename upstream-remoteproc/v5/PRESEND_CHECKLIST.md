# v5 Pre-Send Checklist

Tick each line with the date, commit and result. A box without evidence is not done.

## 1. Build (on the linux-next base, each patch on its own)

- [ ] `W=1`, GCC and clang, built in and as modules (full `Image modules` so modpost runs), 0 driver warnings
- [ ] `C=2` sparse clean on all 4 C files (`sun55i-msgbox.c`, `sun55i_msgbox_kunit.c`, `sunxi_rproc.c`, `sunxi_rproc_kunit.c`); verify `CHECK` lines appear in build log (V4-S3)
- [ ] `CONFIG_PM=n` build check (`sun55i-msgbox` + msgbox KUnit build cleanly; `sunxi_rproc` and its KUnit disabled cleanly via `depends on PM`)
- [ ] `CONFIG_COMPILE_TEST` on a non-arm64 arch (32-bit ARM clang `W=1`, `ARCH_SUNXI=n`, drivers and KUnit as modules)
- [ ] `make dt_binding_check DT_SCHEMA_FILES=...` for both bindings, and `CHECK_DTBS=y` (`dtbs_check`) for `sun55i-a527-cubie-a5e.dtb`: 0 new warnings/errors
- [ ] `scripts/checkpatch.pl --strict` on every exported `v5-*.patch` (with `.venv-kernel-tools` on `PATH` so `ply` / `spdxcheck.py` runs)

## 2. Tests

- [ ] KUnit under UML (`kunit.py run`) with `PROVE_LOCKING`, `DEBUG_PREEMPT`, `DEBUG_ATOMIC_SLEEP`, `KASAN`, and **`CONFIG_DEBUG_KOBJECT_RELEASE=y`** (added for V4-S4): 100% pass, 0 `WARNING:`/`BUG:`/`refcount_t` in kernel log
- [ ] New KUnit cases for v4 findings (e.g. V4-S7 unbound sibling `WR_IRQ_EN`, V4-S4/S5 `swnode` lifecycle) fail on the v4 code and pass on v5
- [ ] KUnit on the board (Cubie A5E), built in and as modules (`modprobe` twice + `rmmod`, `CONFIG_DEBUG_KOBJECT_RELEASE=y` tested at least once)
- [ ] Board (Cubie A5E): full sweep (all 3 profiles PASS: DDR RPMsg, SRAM RPMsg, UIO + FreeRTOS), mailbox unbind/bind loop (verifying `V4-S11` exclusive resets), 100 remoteproc stop/start cycles, crash recovery, and s2idle sleep refusal (`-EBUSY` while running, RTC wake while stopped), under both `PREEMPT_RT` and `PREEMPT` with `PROVE_LOCKING` + `DEBUG_ATOMIC_SLEEP`: `debug_locks: 1`, 0 driver warnings
- [ ] Line coverage check (`gcov` UML + board) after v5 changes

## 3. Review (v3 & v4 lessons)

- [ ] Re-run `python3 upstream-remoteproc/scripts/fetch_lore_reviews.py --version v4 --msgid 20261221165702.2096171-1-tcmichals@gmail.com` before finalizing v5 to confirm zero late v4 emails were missed
- [ ] Concurrency pass through `drivers/mailbox/mailbox.c` and `drivers/remoteproc/remoteproc_core.c` for any v5 lifecycle changes (especially if Q3 changes mailbox channel lifetime)
- [ ] Every v1–v4 finding re-checked against the v5 code by re-running its failure scenario (Lesson 6.2)
- [ ] Every precedent argument cites all peer drivers, including those that do it differently (Lesson 6.4)
- [ ] Every High/Medium finding from lore or local `/kreview` + local Sashiko is fixed or answered by the owner (yes/no, recorded with date; Lesson 6.1)
- [ ] Local `/kreview` (with `semcode-v4` re-indexed on the final 7.1 commit) and local `sashiko` run on all 7 patches

## 4. Send (owner — Lessons 6.6, 6.7, 6.8)

- [ ] Changelog audit (Lesson 6.7): file-by-file `git diff` against sent v4; every hunk has a `"Changes in v5:"` note; every count in commit messages (`grep -c KUNIT_CASE`, channel/vring counts) matches the code; commit messages wrapped within 72 columns; code wrapped cleanly to 80 columns
- [ ] No first person (`we`/`our`/`us`) or `sorry` in code comments, commit messages, cover letter, or replies
- [ ] Cover letter `TBD`s filled in; v4 lore link added (`v5/COVER_LETTER_DRAFT.txt`)
- [ ] Release metadata sync (Lesson 6.6): `v5/README.md`, `v5/COVER_LETTER_DRAFT.txt`, `SUBMISSION_TRACKER.md`, `LORE_ARCHIVE_AND_SUBMISSION_INDEX.md`, `README.md`, and `TODO.md` synced; `v1/`–`v4/` archives untouched
- [ ] Owner `Signed-off-by: Tim Michals <tcmichals@gmail.com>` added **above `---`** using `git interpret-trailers` (Lesson 6.8); zero AI trailers
- [ ] `git format-patch -v5 --cover-letter --base=<next tag>` and `git am` verification in a scratch worktree (every applied commit has `Signed-off-by` and no `"Changes in"` text)
- [ ] Re-run `scripts/get_maintainer.pl` on `v5/v5-*.patch`
- [ ] Independent top-level thread (`--suppress-cc=all`, **no `--in-reply-to`**), `--dry-run` first, sent only with the owner's explicit go-ahead
