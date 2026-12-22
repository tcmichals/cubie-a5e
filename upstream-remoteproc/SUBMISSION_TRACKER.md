# Allwinner sun55i RemoteProc & Mailbox Upstream Submission Tracker

This dashboard tracks all upstream Linux kernel submissions, mailing list threads, Devicetree reviews, reviewer feedback, and verification statuses for the Allwinner sun55i (A523, A527, T527) and sun60i (A733) RemoteProc and Message Box drivers.

---

## 1. Upstream Patch Series Status

| Version | Submission Date | Thread URL / Message ID | Status & Key Changes |
| :---: | :---: | :--- | :--- |
| **RFC v1** | 2026-09-22 | [`20260922034711.190253-1-tcmichals@gmail.com`](https://lore.kernel.org/linux-sunxi/CAGb2v66_AaPnwErV72eF=KQ2k15spXA2UJcugnOcGcp5PAKVXw@mail.gmail.com/) | **Superseded**<br>Initial RFC submission (7 patches). Reviewed by Krzysztof Kozlowski, Rob Herring, and Chen-Yu Tsai. |
| **v2** | 2026-09-26 | [`20260927002021.797069-1-tcmichals@gmail.com`](https://lore.kernel.org/linux-sunxi/20260927002021.797069-1-tcmichals@gmail.com/) | **Reviewed**<br>Added 68 in-tree KUnit tests. Flagged for: `last_tx_done` pacing (`M2`), big-endian mock MMIO (`K2`), DT `reg-names` enum (`D1`), and unconstrained interrupts (`D2`). |
| **v3** | 2026-11-01 | [lore](https://lore.kernel.org/linux-sunxi/20261101185735.762559-1-tcmichals@gmail.com/)<br>Standalone top-level thread | **Sent; reviewed (archived)**<br>• 8 replies: Krzysztof (1/7, 3/7), Uwe (2/7, 4/7), Sashiko (1/7, 2/7, 4/7, 7/7), kernel test robot (7/7). Ledger and verbatim emails: [v3/COMMENTS.md](v3/COMMENTS.md). |
| **v4** | 2026-12-21 | [lore](https://lore.kernel.org/linux-sunxi/20261221165702.2096171-1-tcmichals@gmail.com/)<br>Standalone top-level thread | **Sent; under review**<br>• Based on `next-20261218`. Reply to Krzysztof's v3 3/7 in `v4/replies/krzysztof-v3-3of7.eml`.<br>• **Patch 1/7 (`sun55i-a523-msgbox.yaml`)**: `Reviewed-by: Krzysztof Kozlowski <krzysztof.kozlowski@oss.qualcomm.com>` (`2026-12-22`).<br>• 6 Sashiko replies ingested (0 High, 10 Medium, 3 Low; 0 on 1/7); awaiting remaining maintainer reviews. Ledger and verbatim emails: [v4/COMMENTS.md](v4/COMMENTS.md). |
| **v5** | On hold | Not sent yet | **Workspace created (`v5/`, holding pattern)**<br>• Sashiko findings triaged + 3 owner yes/no questions (`Q1`–`Q3`) tracked in [v5/V4_TO_V5_RECONCILIATION_CHECKLIST.md](v5/V4_TO_V5_RECONCILIATION_CHECKLIST.md); no v5 code changes until human maintainers review v4. |

---

## 2. Key Documentation & Reference Links

* **[Gemini Pro 2M Context Audit Bundle](GEMINI_PRO_AUDIT_BUNDLE.md)**:  
  Self-contained 2M-token audit bundle containing complete driver code, DT bindings, KUnit suites, and adversarial review prompt.
* **[Upstream Lessons Learned & Rules Ledger](UPSTREAM_LESSONS_LEARNED.md)**:  
  Detailed breakdown of why specific patterns were rejected by maintainers (Krzysztof Kozlowski, Rob Herring, Jassi Brar, Bjorn Andersson) and the exact code patterns required.
* **[Design Decisions](DESIGN_DECISIONS.md)**:  
  The owner's decisions for the drivers and bindings. Check before acting on a review comment.
* **[v3 Pre-Send Review](v3/review/CLAUDE_REVIEW.md)**:  
  Review of the first v3 draft (findings F1-F12); the fixes are tracked as D1-D16 in [TODO.md](../TODO.md) §5.6a.
* **[v2 Review Comments](v2/COMMENTS.md)** & **[v2 Audit Report](v2/AUDIT.md)**:  
  Archived verbatim emails and flagged issues from v2 review cycle.
* **[v1 Review Comments](v1/COMMENTS.md)**:  
  Archived verbatim emails from RFC v1.
* **[Lore Email Ingest Pipeline Guide (EMAIL_INGEST_GUIDE.md)](EMAIL_INGEST_GUIDE.md)**:  
  Architecture, scripts, and workflow for pulling Lore email archives and generating COMMENTS.md.

---

## 3. Directory Layout

```text
upstream-remoteproc/
├── README.md                   # Directory landing page & overview
├── SUBMISSION_TRACKER.md       # Upstream version dashboard & Lore status (this file)
├── GEMINI_PRO_AUDIT_BUNDLE.md  # 2M-token self-contained code & audit prompt bundle
├── UPSTREAM_LESSONS_LEARNED.md # Engineering rules & anti-pattern learning ledger
├── scripts/                    # Review fetching and adversarial audit tools
│   ├── fetch_lore_reviews.py   # Scrapes Lore threads and populates v<N>/emails/
│   ├── run_adversarial_audit.py # Multi-stage 5-tier kernel static audit harness
│   └── sashiko_protocols.md    # Multi-stage review specifications
├── v1/                         # RFC v1 patch series (Sep 22, 2026)
│   ├── 0000-cover-letter.patch .. 0005-*.patch
│   ├── emails/                 # 11 raw review .eml files from Lore
│   └── COMMENTS.md             # Verbatim parsed feedback from reviewers
├── v2/                         # v2 patch series (Sep 26, 2026)
│   ├── v2-0000-cover-letter.patch .. v2-0007-*.patch
│   ├── v1_to_v2_drivers_and_bindings.diff
│   ├── emails/                 # 8 raw review .eml files from Lore
│   ├── COMMENTS.md             # Verbatim parsed feedback from Krzysztof & Sashiko
│   └── AUDIT.md                # v2 audit report (flagged M2, K2)
├── v3/                         # v3 patch series archive (sent 2026-11-01; frozen)
│   ├── v3-*.patch              # archived v3 series
│   ├── COVER_LETTER_DRAFT.txt  # archived v3 cover letter
│   └── review/                 # pre-send reviews and the scoring answer key
├── v4/                         # v4 patch series archive (sent 2026-12-21)
│   ├── v4-*.patch              # archived v4 series (next-20261218)
│   ├── emails/                 # 6 raw Sashiko review .eml files from Lore (so far)
│   ├── COMMENTS.md             # verbatim v4 review emails & v5 resolution ledger
│   └── review/                 # v4 concurrency, coverage, and kreview/sashiko reports
└── v5/                         # v5 patch series workspace (active)
    ├── README.md               # v5 workspace status
    ├── V4_TO_V5_RECONCILIATION_CHECKLIST.md # 1-to-1 v4 → v5 reconciliation & Q1–Q3
    ├── PRESEND_CHECKLIST.md    # build, test, review, and §4 Send gates
    └── COVER_LETTER_DRAFT.txt  # v5 cover letter draft
```

---

## 4. Upstream Submission Workflow (Submitting v4)

Follow [v4/PRESEND_CHECKLIST.md](v4/PRESEND_CHECKLIST.md) §4 (all build/test/review gates in §1–§3 are complete):

1. **Final patch changelogs & `Signed-off-by`**: verify each patch changelog answers every v3 comment (marking v2/v3 repeats explicitly) and add the owner's `Signed-off-by` to all 7 patches.
2. **Export v4** from `linux-cubie` (`next-20261105` base):
   ```bash
   git format-patch -v4 --cover-letter --base=<next-tag> -o ../cubie-a5e/upstream-remoteproc/v4/ <base>..HEAD
   ```
3. **Cover letter**: paste `v4/COVER_LETTER_DRAFT.txt` into `v4-0000-cover-letter.patch` (never use archived `v3/COVER_LETTER_DRAFT.txt`).
4. **Dispatch as Independent Thread** (re-run `get_maintainer.pl`; Chen-Yu at `wens@kernel.org`; Cc Uwe Kleine-König):
   ```bash
   # DO NOT use --in-reply-to!  Send only with the owner's go-ahead.
   git send-email \
       --to="Jassi Brar <jassisinghbrar@gmail.com>" \
       --to="Bjorn Andersson <andersson@kernel.org>" \
       --to="Mathieu Poirier <mathieu.poirier@linaro.org>" \
       --cc="Rob Herring <robh@kernel.org>" \
       --cc="Krzysztof Kozlowski <krzk+dt@kernel.org>" \
       --cc="Conor Dooley <conor+dt@kernel.org>" \
       --cc="Chen-Yu Tsai <wens@kernel.org>" \
       --cc="Jernej Skrabec <jernej.skrabec@gmail.com>" \
       --cc="Samuel Holland <samuel@sholland.org>" \
       --cc="Uwe Kleine-König <u.kleine-koenig@baylibre.com>" \
       --cc=linux-sunxi@lists.linux.dev \
       --cc=linux-remoteproc@vger.kernel.org \
       --cc=devicetree@vger.kernel.org \
       --cc=linux-arm-kernel@lists.infradead.org \
       --cc=linux-kernel@vger.kernel.org \
       v4/v4-*.patch
   ```
