# Provenance and modifications

## NVIDIA

- Upstream: https://github.com/NVIDIA/SkillSpector
- Pinned commit: d162d9b343e559be13df8ebba093df3bc9d58c90
- Package: 2.11.2
- Skill: skills/skill-inspector/SKILL.md
- Skill SHA256: 89ab1550769752ffbad782ee63fee3c345d546bded672adaac5fd03d2941aa84
- NVIDIA-derived material: Apache-2.0, see bundled LICENSE.
- Original skill preserved in nvidia-upstream.md for comparison/attribution only,
  not additional execution instructions.

Modified: personal rules, Windows/Codex paths, isolated two-scanner runner,
credential-stripped child environment, Python-level network blocking, sanitized
reports, conservative completeness handling and Russian output policy.
Not NVIDIA-endorsed or a security certification.

## Owner's local material

Read-only sources:
- `~/.gemini/config/skills/skill-audit/SKILL.md`
- `~/.gemini/config/skills/skill-manager/scripts/skill_injection_scan.py`

Source SHA256, respectively:
- 8772e7d82e1164390239ad58b2a3bff6c6f21d0b025874776d3e2ded63c010e2
- b445d9f6f2221d0b11413270246f1714cf536186574866f54e8ee72312da9aa3

Copied with owner authorization for local use. Apache-2.0 is not claimed to cover
the owner's material. Original files were neither edited nor executed. The copied
scanner has an npm lifecycle reference target-containment fix.

## Runtime maintenance

Isolated Python 3.13 venv: `~/.codex/tools/skillspector`.
Upstream code is commit-pinned; transitive dependencies resolved at installation.
Installed versions are recorded in runtime-lock.txt. Review updates and rerun
regression tests; do not auto-update during an ordinary audit.

## Unified discovery and routing adaptation

This Codex-local skill-manager supersedes the active find-skills and skill-inspector
entrypoints. Discovery concepts are adapted from Vercel Labs find-skills:
https://github.com/vercel-labs/skills/tree/main/skills/find-skills

Routing is adapted from Matt Pocock ask-matt (MIT, see LICENSE-MATT):
https://github.com/mattpocock/skills/tree/c55ee46073ed923f86ce59a5eb3b6d895095d1b7/skills/engineering/ask-matt

Read upstream SKILL.md, PHASE-BOUNDARIES.md and agents/openai.yaml. No upstream
scripts/hooks/MCP were present. Both scanners found zero findings; NVIDIA marked
analysis partial because CONTEXT.md is mentioned as a future project artifact,
not bundled source. Manual inspection confirmed those are documentation references;
the adaptation does not depend on that artifact or install the named workflows.
This is not a claim of complete automatic analysis of all referenced skills.

Changes: replace one-author static map with local inventory/cold catalog plus
skills.sh and SkillsMP discovery; verify actual candidate entrypoints; retain
situation/flow branches and recommend-only boundary. Remove fixed context thresholds,
automatic delegation/context-clearing, blanket Matt setup prerequisite and implicit
assumptions about installed skills. Enable normal implicit discovery for the unified
skill, while execution/install decisions remain explicitly scoped.

Personal/NVIDIA scanner code and isolated runtime are unchanged. Old entrypoints
are backed up outside active roots. Claude/shared canonical sources are unchanged.

## Claude/Antigravity port

Adapted from the cross-agent export with unified discovery, routing, and dual-scanner auditing. Where earlier Codex notes conflict with this section, this section wins.

Export SHA256 of the files this port started from:

- SKILL.md: b2b6ee3c619f04b1d7355876d7ecc227deb3324559d99cc2eb393b98f0e07c1e (rewritten for Claude)
- references/audit.md: d68d36af5494e5521342ca77995cea0cea6f02c4d86442563f6e4b034f1f4413 (rewritten, skill-audit merged in)
- references/discovery.md: 1a92a0459306105e6d8820dfb61ad505f6036dc14e1a7eba11e6d167849e10bb (Claude inventory)
- references/install.md: 7226e8c61f9b43bbb49fd32ce01e3b1c6dfe366180ebbe9bba7617b7fefc1b9d (Claude install rules, validators)
- references/routing.md: 9fb547fac80434362983b5d0750f753b2f7772a5643ad07e985b40b805e09849 (Claude phase boundary)
- references/personal-rules.md: 100ba6c1e3692770a38a7152e50642ec20faa93c5bc9ae485c7de352064a4f0e (Claude note)
- references/provenance.md: 9a900541fa565f9012bb2766270e528a1922016de3a85f9dcd9ebad2e5f4fab3 (this section added)
- references/nvidia-upstream.md: 89ab1550769752ffbad782ee63fee3c345d546bded672adaac5fd03d2941aa84 (unchanged)
- references/runtime-lock.txt: a346b6091674cf9f3d8d399ed180d9d9c514966cf38eac579b7419ef5650c44a (unchanged)
- scripts/audit_skill.py: 9286e722cf311b054b074c338ba8f40daa280a90892defa7d068e7dca15fa590 (adapted, see below)
- scripts/nvidia_static.py: dc2f48a5914c227bd43cfb14831f9b6aca2b333a761244646e164a5d718f7ea2 (unchanged)
- LICENSE: 9f8785b47596b2993a17a3fa8d747ae63126a2c5e80a9e77195a907273d71839 (unchanged, Apache-2.0)
- LICENSE-MATT: 0e7ac423bf2c6e223b7c5b156f8cf72da49d748e56a1641402c31f22ad07dbb5 (unchanged, MIT)

Not ported: `agents/openai.yaml` (4f43998c..., Codex metadata; in Claude the
description decides auto-invocation) and `scripts/personal_scan.py` (6afe2e9e...).
The personal line is the canonical Claude scanner
`~/.claude/skills/leak-scan/scripts/skill_injection_scan.py`: its only difference
from `personal_scan.py`, the `fs.reference_escape` fix (4 hunks), was ported into it,
so it went from b445d9f6f2221d0b11413270246f1714cf536186574866f54e8ee72312da9aa3
(35 rules) to 6afe2e9e0db0427f6867757a5ac8ebd8670ba983beaf4ed113aea12a421e58a5
(36 rules), byte-identical to `personal_scan.py`. Backup beside it:
`skill_injection_scan.py.bak-codex-import`.

`scripts/audit_skill.py` changes: personal scanner path; `--nvidia-timeout`
(default 900 s instead of a fixed 180 s); a scanner timeout becomes
`{"status": "incomplete", "reason": "timeout"}` for that line instead of aborting
the whole report; reports are refused inside active skill/plugin roots
(`~/.claude/skills|plugins|agents|commands`, `~/.codex/skills`, `~/.agents`);
the report records `nvidia_timeout_seconds`. The NVIDIA runtime stays in an isolated
venv (`~/.codex/tools/skillspector`) and is used read-only.

The `skill-audit` workflow was merged into `references/audit.md` so there is one entry point for incoming audits.

Regression tests live outside the skill directory (never inside `~/.claude/skills` or `~/.gemini/config/skills`).
