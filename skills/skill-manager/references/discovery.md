# Discovery across the common base

Start with task/domain/platform and any explicit author constraint. Inspect local
capability inventory and focused router/catalog first; do not preload every skill.
Search public catalogs only with public task keywords, never private source/secrets.

## Local inventory first (Claude Code)

A skill missing from one source is not missing: check all of them before saying
"there is no such skill".

1. The skill listing already in the prompt (descriptions carry Russian triggers).
2. `~/.claude/rules/routing.md`: hot routing table, loaded every session.
3. `~/.claude/config/routing-ext.md`: cold full trigger map; Read on demand.
4. A Python walk of `~/.claude/skills/*/SKILL.md` (and `~/.claude/agents/**`,
   `~/.claude/commands/`). Do not use Grep/ripgrep here: `~/.claude` is gitignored
   deny-by-default, so ripgrep silently skips most of it.
   `python ~/.claude/scripts/skill_listing.py` shows what the listing contains.
5. Plugins: `~/.claude/plugins/installed_plugins.json` (installed),
   `enabledPlugins` in `~/.claude/settings.json` (enabled; installed is not enabled),
   and `~/.claude/plugins/marketplaces/*/.claude-plugin/marketplace.json` (available
   from added marketplaces, e.g. `claude-plugins-official`, which also lists
   `mattpocock-skills`).

Optional ranking of many local descriptions: the `jev` skill (`rank`) chooses among
candidates by description; treat it as a shortlist signal, then read the entrypoint.

## Public catalogs

- **Anthropic Plugins Directory (`claude.ai/plugins`)**: official unified catalog of
  10,000+ plugins (connectors/MCP + skills) at https://claude.ai/plugins. Use as a
  source-discovery catalog before building custom skills/MCPs from scratch.
  - **Budget invariant (20K `customizationBudget`)**: do NOT bulk-enable native IDE
    plugins (each enabled plugin injects all its `SKILL.md` and MCP tool names into
    the host prompt, bypassing our decision router). After mandatory audit
    (`audit_skill.py` + `skill_injection_scan.py`), prefer:
    1. Importing vetted skills as **Tier-2** (`GUIDE.md` + `antigravity-bridge/skills/` —
       **0 tokens** in `customizationBudget`, routed on demand by `FRIDA v6_3` + `gemini-decision-1`);
    2. Exposing vetted MCP connectors through **MCP Code Mode** (`@bridge code-search` /
       `code-run-py`, 0 schema tokens) or keeping the plugin disabled by default in `enabledPlugins`.
- skills.sh: browse https://skills.sh or use domain-restricted web search, then open
  the original repository's SKILL.md. An already approved Skills CLI can use
  `npx skills find <query>`; prefer native web/MCP rather than bootstrapping an
  unreviewed CLI merely to search. `skills add` is not a search operation.
- SkillsMP: load the MCP tools with ToolSearch (`mcp__skillsmp__*`, e.g.
  search_skills/get_skill/list_categories) and use their actual schemas. Service:
  https://skillsmp.com/mcp. If the tools are not loaded in this session, say so and
  use https://skillsmp.com plus the original source as fallback. Do not silently
  reconfigure MCP or claim an unperformed search succeeded.
- Original repositories: verify revision, SKILL.md, license, scripts, permissions
  and dependencies. Deduplicate marketplace hits by owner/repository/skill path.
- Matt Pocock: https://github.com/mattpocock/skills. His upstream ask-matt routes
  only that collection; our routing.md explicitly generalizes it. Verify actual
  source rather than trusting the upstream router's summaries or install status.

Use specific terms and synonyms. Reputation, stars and installs are discovery
signals, not safety proof; cite counts/freshness only when checked now. Do not impose
an arbitrary popularity cutoff or silently replace an author's requested skill.

Return exact name/author/source, purpose and fit, permissions/dependencies, installed
status (installed / installed but disabled plugin / available in a marketplace /
external only) and audit status. Unreviewed candidates are not safe by default.
State which catalogs were searched. If no match is found, limit that statement to
searched sources; offer native capabilities or skill creation (`skill-creator`)
without starting an install.
