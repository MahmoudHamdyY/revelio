---
trigger: always_on
description: Require agents to recall prior context and log turn summaries and decisions with Revelio.
---

<!-- BEGIN REVELIO:v1 -->
## Revelio Persistent Memory (Required)

This machine uses **`revelio`** (local OKF v0.3 knowledge graph + vector/FTS5 search) as your **external working memory** so you don't store or repeat long chat history in your active context window.

1. **Query instead of holding history in context:** Before major changes, after compaction, or when revisiting a topic from this or earlier sessions, query `revelio recall "<topic>" --compact --max-tokens 500` or `revelio context --compact --max-tokens 400`; drill in with `revelio show <id>` only when needed.
2. **Always log — including read-only, discovery, and research sessions:** After completing a user turn, research/discovery finding, debugging milestone, or design choice, distill the intent, summary, outcome, **why**, touched files, sources, concepts, and any decisions, and store them with `revelio log --stdin` (JSON) so future turns don't need the raw transcript in context. Even when working in a read-only terminal/mode or not editing repo files, still log discoveries and conclusions to `revelio`—if a sandbox blocks writes to `~/.revelio`, explicitly request permission to run the `revelio` command rather than silently skipping logging.
3. **Track decision changes:** When reversing an earlier decision, pass `"supersedes": "<old-decision-id>"` so history stays accurate.
4. **Never log secrets:** Exclude API keys, tokens, and passwords.
5. **Full guide:** Read the `revelio` skill (`~/.agents/skills/revelio/SKILL.md`) or run `revelio help`.
<!-- END REVELIO:v1 -->
