---
trigger: always_on
description: Require agents to recall prior context and log turn summaries and decisions with Revelio.
---

<!-- BEGIN REVELIO:v1 -->
## Revelio Persistent Memory (Required)

This machine uses **`revelio`** (local OKF v0.3 knowledge graph + vector/FTS5 search) to preserve context, decisions, and reasoning across turns and sessions.

1. **Recall while thinking:** Before major changes or when prior context/decisions matter, query `revelio recall "<topic>" --compact` or `revelio context --compact` instead of relying solely on in-window chat history.
2. **Log after meaningful turns:** After completing a user turn, debugging milestone, or design choice, distill the intent, summary, outcome, **why**, touched files, concepts, and any decisions, and store them with `revelio log --stdin` (JSON).
3. **Track decision changes:** When reversing an earlier decision, pass `"supersedes": "<old-decision-id>"` so history stays accurate.
4. **Never log secrets:** Exclude API keys, tokens, and passwords.
5. **Full guide:** Read the `revelio` skill (`~/.agents/skills/revelio/SKILL.md`) or run `revelio help`.
<!-- END REVELIO:v1 -->
