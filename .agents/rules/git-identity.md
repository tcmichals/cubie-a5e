---
trigger: always_on
description: "Project commits as Tim Michals <tcmichals@gmail.com>; preserve third-party authorship; no AI trailers or AI Signed-off-by."
---
# Git Author Identity, Email & Third-Party Provenance Policy

## 1. MANDATORY IDENTITY FOR PROJECT-AUTHORED WORK
Across ALL Git repositories, commits, patches, and configurations authored in this project:

* **Name**: `Tim Michals`
* **Email**: `tcmichals@gmail.com`
* Before running any `git commit`, verify that `user.name` is `Tim Michals` and `user.email` is `tcmichals@gmail.com`.

## 2. STRICT PROHIBITION (IDENTITY & AI TRAILERS)
* **NEVER** use `tcmichals@verityinst.com`, `tmichals@verityinst.com`, or any `@verityinst.com` domain.
* **NEVER** include `Co-Authored-By` (or other) trailers for AI assistants (e.g. Claude, Gemini, ChatGPT) in commit messages.
* An AI **never** adds a `Signed-off-by` (only a human can certify the DCO, `Documentation/process/coding-assistants.rst`); the owner adds his own after reviewing.
* Upstream kernel series **disclose** AI assistance in a short "Tools" section of the cover letter (`Documentation/process/generated-content.rst`). Decided 2026-10-15.

## 3. MANDATORY THIRD-PARTY AUTHORSHIP & PROVENANCE PRESERVATION
When importing, backporting, or adapting patches/files from `lore.kernel.org`, upstream trees, vendor BSPs, or community repositories:

* **NEVER overwrite or strip original authorship (`Author:`), copyright headers, or `Signed-off-by:` tags.**
* Apply external patches with `git am` or `git cherry-pick` so the original `Author:` and `Signed-off-by:` remain intact. If importing from an unformatted tree or diff, pass `--author="Original Author <email>"` and record the exact upstream repo/commit/Link in the commit body.
* **NEVER squash local adaptations into a third-party import commit.** Import the external base commit untouched first, then commit our board/SoC changes as separate follow-up commits on top.
* **Documentation honesty**: Always credit external base series/repos in the matching subsystem guide (`docs/common/*.md`) and `TODO.md`; never describe imported base code as "written by us".

