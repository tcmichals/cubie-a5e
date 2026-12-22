# Instructions for AI assistants

This file is the single entry point for the two AI tools used on this project: **Claude Code**
and **Gemini (Antigravity)**. Both load the same instructions automatically:

| | Claude Code | Gemini / Antigravity |
| :--- | :--- | :--- |
| This file | via `CLAUDE.md` (`@AGENTS.md`) | natively (`AGENTS.md`, always on) |
| Always-on and glob rules in `.agents/rules/` | via symlinks in `.claude/rules/` (`paths:` for glob rules) | natively (`trigger: always_on` / `glob`) |
| On-demand rules (`trigger: model_decision`) | read when the task needs them (links below) | description shown, read on demand |
| Skills (`.agents/skills/<name>/SKILL.md`) | via symlinks in `.claude/skills/` | natively |

Rules have exactly one copy, in `.agents/rules/`. Each file starts with YAML frontmatter
(`trigger`, `description`, and for glob rules both `globs` and `paths`); Antigravity silently drops
a rule without it. `python3 -m unittest testing/test_ai_config.py` checks all of this. Do not add
other tool files (`.cursorrules`, copilot instructions, `GEMINI.md`). The rules themselves point
to project documents that people read too; do not copy rules into tool-specific files.

## Read before changing code, bindings, docs or tests

1. **[upstream-remoteproc/DESIGN_DECISIONS.md](upstream-remoteproc/DESIGN_DECISIONS.md)** —
   the owner's decisions (DRAM firmware, memory-region layout, shared remap register,
   KUnit, A733 placeholders, workflow). A review that disagrees does not change them:
   raise it with the owner.
2. **[upstream-remoteproc/UPSTREAM_LESSONS_LEARNED.md](upstream-remoteproc/UPSTREAM_LESSONS_LEARNED.md)** —
   what kernel maintainers and review bots told us, and the pre-submission checklist.
3. **[TODO.md](TODO.md)** — the only task tracker. The v3 fix tracker is §5.6a, the v4 one §5.6b. Do not
   create other TODO files.

## Rules (`.agents/rules/`)

Always on: [centralized-todo](.agents/rules/centralized-todo.md),
[git-identity](.agents/rules/git-identity.md), [project-decisions](.agents/rules/project-decisions.md),
[testing-strict-pass](.agents/rules/testing-strict-pass.md),
[kernel-branch-discipline](.agents/rules/kernel-branch-discipline.md),
[repo-layout-and-build](.agents/rules/repo-layout-and-build.md).

By file type: [devicetree-hardware-configuration](.agents/rules/devicetree-hardware-configuration.md)
(`*.dts`, `*.dtsi`, `*.dtso`, bindings), [riscv-embedded-cpp](.agents/rules/riscv-embedded-cpp.md)
(`firmware/riscv-firmware/`). Kernel trees are outside this repo, so open these by hand when
working there.

Read when the task needs it:
- kernel C code: [.agents/rules/linux-kernel-expert.md](.agents/rules/linux-kernel-expert.md)
- before a kernel commit, `format-patch` or `send-email`: [.agents/rules/linux-kernel-review-prompt.md](.agents/rules/linux-kernel-review-prompt.md)
- upstream series work: [.agents/rules/upstream-patch-submissions.md](.agents/rules/upstream-patch-submissions.md)
- A733 USB: [.agents/rules/usb-hardware-bringup.md](.agents/rules/usb-hardware-bringup.md)
- flight-loop / PREEMPT_RT code: [.agents/rules/realtime-flight-loop.md](.agents/rules/realtime-flight-loop.md)

Skills: `kreview` (kernel patch review), `kseries` (review feedback and series assembly).

## Project overview

[README.md](README.md) and [repo-layout-and-build](.agents/rules/repo-layout-and-build.md)
describe the repo layout and build. NPU: `docs/common/NPU_ACCELERATION_GUIDE.md` (the one NPU guide: build, op/driver map,
gap plan, test bench, audits); top rule "fastest and best
tested" in DESIGN_DECISIONS.md.

## Ground rules

- Work happens on more than one PC: commit and push the kernel branches (`cubie-linux-7.1` for the
  A5E in `linux-v4-71`, `a7a_remoteproc_camera_usb` for the A7A in `linux-cubie`) and
  `cubie-a5e` (`main`) when a piece of work is done.
- Never push upstream submission branches or send patches to a mailing list without the
  owner's explicit go-ahead.
- Develop and compile-check in `linux-cubie`. `bld.a5e/` and `bld.a7a/` are Buildroot
  output, for builds only: never edit or run `make` inside them (see DESIGN_DECISIONS.md).
- Hardware facts come from silicon readbacks or the vendor BSP, not from project docs alone.
- Before pushing back on the owner's kernel or device-tree design, search mainline
  (`drivers/`, `Documentation/devicetree/bindings/`) for a driver that already does it, and cite
  it. A general rule ("DT describes hardware, not policy") is not a reason to argue when a mainline
  binding already does the same thing (e.g. `ti,mbox-send-noirq`). When the owner asks a yes/no
  question, answer yes or no first, then explain. Once the owner decides, record it in
  DESIGN_DECISIONS.md and implement it.
- Commits never carry `Co-Authored-By` (or other) AI trailers, and an AI never adds a `Signed-off-by`: the owner adds his own after reviewing. Project-authored commits use `Tim Michals <tcmichals@gmail.com>`; imported third-party patches/files MUST preserve their original `Author:`, copyright headers, and `Signed-off-by:` via `git am` / `git cherry-pick` / `--author` with local changes in separate commits on top and explicit credit in docs (see [git-identity](.agents/rules/git-identity.md)). Upstream kernel series disclose AI assistance in a short "Tools" section of the cover letter, as `Documentation/process/generated-content.rst` asks (decided 2026-10-15).
- One guide per subsystem (owner, 2026-11-14): camera/CSI/ISP in `docs/common/CAMERA_V4L2_GUIDE.md`, video encoder in `docs/common/A733_VE_ENCODER_GUIDE.md`. New findings go into the existing guide, TODO.md or a dated `logs/` folder. Do not create a new top-level document without asking the owner.
- A733 board register reads (`devmem`, debug code): only with that block's power domain on and clocks running (device resumed); never read VE_ENC `+0x900` (VCU). Breaking this hung the board three times (2026-11-14).
