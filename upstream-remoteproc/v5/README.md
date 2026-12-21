# v5 patch series workspace

v5 of "Add Allwinner A523 message box and XuanTie E906 remoteproc support".
Same layout as [../v4/](../v4/).

| | |
|:--|:--|
| Previous version | v4, sent 2026-12-21: https://lore.kernel.org/linux-sunxi/20261221165702.2096171-1-tcmichals@gmail.com/ |
| v4 reviews | [../v4/COMMENTS.md](../v4/COMMENTS.md) (6 Sashiko emails ingested 2026-12-21, raw in [../v4/emails/](../v4/emails/); awaiting human maintainer reviews) |
| Status | **In prep**: 13 Sashiko findings ingested (0 High, 10 Medium, 3 Low); 8 code/KUnit fixes planned, 3 owner yes/no questions open (`Q1`–`Q3` in [V4_TO_V5_RECONCILIATION_CHECKLIST.md](V4_TO_V5_RECONCILIATION_CHECKLIST.md)), awaiting human maintainer reviews on v4 before exporting |
| Work branch | `linux-v4-71`: v5 fixes land on `cubie-linux-7.1` first (board test), then are folded onto `next-sun55i-rproc-msgbox` on the current `linux-next` tag |
| Patches | 7, same order as v4 unless Q1 adds a syscon/SRAM change: 1 mailbox binding, 2 mailbox driver, 3 rproc binding, 4 rproc driver, 5 DTS, 6 mailbox KUnit, 7 rproc KUnit |

## Files

| File | What |
|:--|:--|
| [V4_TO_V5_RECONCILIATION_CHECKLIST.md](V4_TO_V5_RECONCILIATION_CHECKLIST.md) | Every v4 review comment → v5 change, owner questions (`Q1`–`Q3`), peer driver citations, status, and evidence |
| [PRESEND_CHECKLIST.md](PRESEND_CHECKLIST.md) | Build, test, review, changelog, and signing gates before sending v5 (Lessons 6.1–6.8) |
| [COVER_LETTER_DRAFT.txt](COVER_LETTER_DRAFT.txt) | Draft v5 cover letter (update as v4 feedback and v5 fixes settle) |
| `review/` | Local `/kreview`, concurrency pass, and Sashiko runs on the v5 draft |
| `v5-*.patch` | Exported series (not yet; `git format-patch -v5 --cover-letter --base=...`) |

## Rules (from the v3 & v4 lessons)

- New top-level thread, no `--in-reply-to` (Krzysztof, v2).
- Wait for human maintainer feedback on v4 before sending v5; re-run `fetch_lore_reviews.py --version v4 --msgid 20261221165702.2096171-1-tcmichals@gmail.com` to capture every incoming review.
- Nothing is sent without the owner's go-ahead; the owner adds his own `Signed-off-by` above `---` via `git interpret-trailers` (Lesson 6.8).
- Every High/Medium finding is fixed or put to the owner as a yes/no (Lesson 6.1). Nothing is closed silently as "left as is".
- Every hunk changed between v4 and v5 gets an explicit changelog note, and all counts in commit messages are verified from code (Lesson 6.7).
