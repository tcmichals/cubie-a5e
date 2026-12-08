#!/usr/bin/env python3
"""Check that Claude Code and Gemini (Antigravity) load the same project instructions.

  python3 -m unittest testing/test_ai_config.py -v

Layout (owner, 2026-12-08; only Claude and Gemini are used):
  AGENTS.md                 entry point. Antigravity loads it natively; Claude loads it
                            through CLAUDE.md ("@AGENTS.md").
  .agents/rules/*.md        the rules (single copy). Antigravity needs YAML frontmatter
                            with a valid `trigger` or it silently drops the file.
                            Claude reads `paths` (glob rules) and ignores the other keys.
  .claude/rules/<rule>.md   symlinks to every always_on and glob rule, so Claude
                            auto-loads the same set. model_decision rules are not linked:
                            Antigravity shows their description, Claude follows the
                            link in AGENTS.md (both load them on demand).
  .agents/skills/<n>/       the skills (Agent Skills format), linked from .claude/skills/<n>.
"""

import os
import re
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES = os.path.join(REPO, ".agents", "rules")
SKILLS = os.path.join(REPO, ".agents", "skills")
CLAUDE_RULES = os.path.join(REPO, ".claude", "rules")
CLAUDE_SKILLS = os.path.join(REPO, ".claude", "skills")

TRIGGERS = ("always_on", "model_decision", "glob", "manual")
ANTIGRAVITY_RULE_LIMIT = 24000          # bytes per rule file (truncated beyond)
ALWAYS_ON_BUDGET = 40000                # bytes; Antigravity budget is 20k tokens for all always-on text


def frontmatter(path):
    text = open(path, encoding="utf-8").read()
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return None, text
    fm, key = {}, None
    for line in m.group(1).splitlines():
        if re.match(r"^\s+-\s", line) and key:
            fm.setdefault(key, []).append(line.split("-", 1)[1].strip().strip('"'))
        elif ":" in line:
            key, val = line.split(":", 1)
            key, val = key.strip(), val.strip()
            fm[key] = val.strip('"') if val else []
    return fm, text


def rule_files():
    return sorted(f for f in os.listdir(RULES) if f.endswith(".md"))


class Entry(unittest.TestCase):
    def test_claude_md_imports_agents_md(self):
        text = open(os.path.join(REPO, "CLAUDE.md")).read()
        self.assertIn("@AGENTS.md", text)

    def test_no_other_tool_files(self):
        for f in (".cursorrules", ".github/copilot-instructions.md", "GEMINI.md", ".agents/AGENTS.md"):
            self.assertFalse(os.path.exists(os.path.join(REPO, f)),
                             f"{f}: only AGENTS.md is the entry point (Claude + Gemini)")


class Rules(unittest.TestCase):
    def test_frontmatter_valid_for_antigravity(self):
        for f in rule_files():
            fm, text = frontmatter(os.path.join(RULES, f))
            self.assertIsNotNone(fm, f"{f}: no frontmatter, Antigravity drops it silently")
            self.assertIn(fm.get("trigger"), TRIGGERS, f"{f}: bad trigger {fm.get('trigger')}")
            self.assertTrue(fm.get("description"), f"{f}: description missing")
            if fm["trigger"] == "glob":
                globs = [g.strip() for g in fm.get("globs", "").split(",") if g.strip()]
                self.assertTrue(globs, f"{f}: glob rule without globs")
                self.assertEqual(sorted(globs), sorted(fm.get("paths") or []),
                                 f"{f}: Antigravity globs and Claude paths differ")
            self.assertLessEqual(len(text.encode()), ANTIGRAVITY_RULE_LIMIT, f"{f}: over 24 KB")

    def test_claude_links_match(self):
        want = set()
        for f in rule_files():
            fm, _ = frontmatter(os.path.join(RULES, f))
            if fm and fm.get("trigger") in ("always_on", "glob"):
                want.add(f)
        have = set(os.listdir(CLAUDE_RULES)) if os.path.isdir(CLAUDE_RULES) else set()
        self.assertEqual(have, want, ".claude/rules must link exactly the always_on + glob rules")
        for f in have:
            p = os.path.join(CLAUDE_RULES, f)
            self.assertTrue(os.path.islink(p), f"{f}: must be a symlink, not a copy")
            self.assertEqual(os.path.realpath(p), os.path.realpath(os.path.join(RULES, f)))

    def test_on_demand_rules_linked_from_agents_md(self):
        agents = open(os.path.join(REPO, "AGENTS.md")).read()
        for f in rule_files():
            fm, _ = frontmatter(os.path.join(RULES, f))
            if fm and fm.get("trigger") in ("model_decision", "manual"):
                self.assertIn(f".agents/rules/{f}", agents, f"{f}: Claude only finds it through AGENTS.md")

    def test_always_on_budget(self):
        total = len(open(os.path.join(REPO, "AGENTS.md"), "rb").read())
        for f in rule_files():
            fm, text = frontmatter(os.path.join(RULES, f))
            if fm and fm.get("trigger") == "always_on":
                total += len(text.encode())
        self.assertLessEqual(total, ALWAYS_ON_BUDGET)


class Skills(unittest.TestCase):
    def test_skills_shared(self):
        names = sorted(d for d in os.listdir(SKILLS) if os.path.isdir(os.path.join(SKILLS, d)))
        self.assertTrue(names)
        for n in names:
            fm, _ = frontmatter(os.path.join(SKILLS, n, "SKILL.md"))
            self.assertIsNotNone(fm, f"{n}: SKILL.md without frontmatter")
            self.assertTrue(fm.get("description"), f"{n}: description missing")
            link = os.path.join(CLAUDE_SKILLS, n)
            self.assertTrue(os.path.islink(link), f".claude/skills/{n} missing")
            self.assertEqual(os.path.realpath(link), os.path.realpath(os.path.join(SKILLS, n)))
        extra = set(os.listdir(CLAUDE_SKILLS)) - set(names)
        self.assertFalse(extra, f".claude/skills has entries not in .agents/skills: {extra}")


if __name__ == "__main__":
    unittest.main()
