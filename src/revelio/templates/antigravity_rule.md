---
trigger: always_on
description: Require agents to recall prior context and log turn summaries and decisions with Revelio.
---

<!-- BEGIN REVELIO:v1 -->
## Revelio Persistent Memory (Required)

This machine uses **`revelio`** (local OKF v0.3 knowledge graph + vector/FTS5 search) as your **external working memory** so you don't store or repeat long chat history in your active context window.

1. **Query instead of holding history in context:** Before major changes, after compaction, or when revisiting a topic from this or earlier sessions, query `revelio recall "<topic>" --compact --max-tokens 500` or `revelio context --compact --max-tokens 400`; drill in with `revelio show <id>` only when needed.
2. **Offload after meaningful turns:** After completing a user turn, debugging milestone, or design choice, distill the intent, summary, outcome, **why**, touched files, concepts, and any decisions, and store them with `revelio log --stdin` (JSON) so future turns don't need the raw transcript in context.
3. **Track decision changes:** When reversing an earlier decision, pass `"supersedes": "<old-decision-id>"` so history stays accurate.
4. **Never log secrets:** Exclude API keys, tokens, and passwords.
5. **Full guide:** Read the `revelio` skill (`~/.agents/skills/revelio/SKILL.md`) or run `revelio help`.
<!-- END REVELIO:v1 -->
