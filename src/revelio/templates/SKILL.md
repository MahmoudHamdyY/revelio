---
name: revelio
description: >-
  Persistent local OKF v0.3 knowledge graph and vector/keyword memory for AI agents.
  Use at the start of every task, while thinking to recall prior context and decisions,
  and after completing each meaningful turn to store concise summaries, outcomes,
  rationale ("why"), and decisions.
---

# Revelio — Agent Memory & Knowledge Graph Skill

`revelio` is your local-first memory graph stored in **Open Knowledge Format (OKF v0.3)** and indexed with local vector + FTS5 hybrid search. Use it so you never lose context across turns, context compactions, or separate sessions—and so you don't need to hold raw chat history in your context window.

---

## Core Memory Loop (External Working Memory — Save Context Tokens)

Treat `revelio` as your **external working memory** so you do **not** keep long conversation history, old debugging trails, or repeated explanations sitting in your active context window:
- **Offload** distilled outcomes, decisions, and *why* after each meaningful step (`revelio log`).
- **Query on demand** (`revelio recall` / `revelio context`) whenever you need earlier context from the **same** conversation (e.g., after compaction or a topic switch) or from **other** sessions.
- **Stay lean:** Always use `--compact --max-tokens` first and only call `revelio show <id>` on the 1–2 nodes where full details are genuinely needed.

### 1. Orient & Recall (Query On Demand Instead of Holding History in Context)
Whenever you begin a session, recover from context compaction, switch topics, revisit a file/module, or need prior rationale, query `revelio` instead of scanning long chat logs or re-reading files blindly:

```bash
# Quick briefing for the current workspace (capped at ~400 tokens)
revelio context --compact --max-tokens 400

# Hybrid semantic + keyword search with 1-hop graph context (capped at ~500 tokens)
revelio recall "<topic, bug, decision, or question>" --compact --limit 5 --max-tokens 500

# Filter by Decisions only (great for checking architectural rules)
revelio recall "<topic>" --type Decision --compact --max-tokens 400

# Progressive drill-down: only inspect a full node when a compact hit isn't enough
revelio show <node-id>
```

**Always pass `--compact` (with `--max-tokens`) when recalling** so output stays ANSI-free, concise, and strictly within a tiny token budget. Only call `revelio show <id>` on the 1–2 specific nodes you truly need in full.

### 2. Summarize & Log (After Each Meaningful Turn — Including Read-Only / Research Sessions)
After completing a user request, **discovery/research investigation**, design discussion, debugging step, or code change, use **your own reasoning** to distill what happened and **why** that outcome came about, then store it via JSON stdin:

```bash
revelio log --stdin <<'EOF'
{
  "title": "Short descriptive title of this turn",
  "user_intent": "What the user asked for or aimed to achieve",
  "summary": "Concise summary of what was investigated or done",
  "outcome": "Concrete result or state after this turn",
  "why": "Key reasoning, constraints, or root cause behind this outcome",
  "files": ["path/to/file1.py", "path/to/file2.py"],
  "concepts": ["auth-flow", "sqlite-vec", "cli-ux"],
  "tags": ["bugfix", "architecture"],
  "sources": [
    {"kind": "google_doc", "title": "Design doc / Overview", "id": "<doc-id>", "tab_id": "t.0", "url": "https://...", "note": "optional"}
  ],
  "decisions": [
    {
      "title": "Use local sqlite-vec + FTS5 hybrid search",
      "rationale": "Zero API keys, sub-50ms local queries, works offline",
      "alternatives": ["Cloud embeddings", "Keyword-only search"],
      "outcome": "Adopted BAAI/bge-small-en-v1.5 with RRF fusion",
      "supersedes": null,
      "concepts": ["sqlite-vec", "vector-search"]
    }
  ]
}
EOF
```

- You do **not** need to pass `session_id` on every call—`revelio` automatically tracks the active session per workspace (or start a fresh one with `revelio start --title "..." --goal "..."`).
- Omit `"decisions"` (or pass `[]`) when a turn had no durable decision.
- Add `"sources"` (turns and decisions) for docs, sheets, design files, or tickets you read. Each needs `kind` and `title`; `id`, `url`, `tab_id`, `gid`, `node_id`, and `note` are optional. They are stored in frontmatter and rendered as a `## Sources` section. Unknown JSON keys are ignored with a warning on stderr.
- When changing a previous decision, set `"supersedes": "<old-decision-id>"` so the graph marks the old decision `superseded` and records the evolution!

### 3. Standalone Decisions
If a major decision arises outside a full turn log:

```bash
revelio decide \
  --title "Short decision title" \
  --outcome "What was decided" \
  --rationale "Why this option won" \
  --alternative "Option B" \
  --concept "topic-slug"
```

### 4. Amend an Existing Node
Add sources, tags, concepts, or a note to a node you already logged instead of logging a duplicate turn. Sources are merged and deduplicated, and the `## Sources` section is rewritten in place:

```bash
revelio amend <node-id> --stdin <<'EOF'
{
  "sources": [{"kind": "google_sheet", "title": "Roadmap / Items", "id": "<sheet-id>", "gid": "403747798", "url": "https://..."}],
  "concepts": ["roadmap"],
  "tags": ["planning"],
  "note": "Cross-checked against the roadmap sheet."
}
EOF
```

Retitle a session (and its turns' session links) with `revelio rename-session <session-id> --title "..."`. Find nodes that cite a source with `revelio recall "<topic>" --source <id|tab_id|gid|node_id|url-fragment> --compact`.

---

## High-Signal Memory Best Practices

1. **Always capture the _WHY_:** Future you (and the user) can read git diffs to see *what* changed, but only `revelio` remembers *why* a choice was made and what alternatives were rejected.
2. **Use consistent kebab-case `concepts`:** Reusing concept names like `authentication`, `okf-format`, `deployment`, or `payment-api` links separate conversations into one cross-session graph.
3. **Keep entries crisp:** 1–3 sentences per field. Do not paste full transcripts or raw file dumps.
4. **Never store secrets:** Never write API keys, passwords, bearer tokens, or private credentials into `revelio`.
5. **Offload early so context stays small:** Log completed milestones promptly so neither you nor the user need to keep long chat transcripts in context—you can safely compact or start a fresh chat and retrieve exact history on demand via `revelio recall` / `revelio context`.
6. **Never skip logging in read-only or sandboxed sessions:** Discovery, exploration, planning, and research conversations are some of the highest-value memories to preserve. Read commands (`revelio context`, `revelio recall`, `revelio show`) work strictly read-only without writing to `~/.revelio`. When calling write commands (`revelio log`, `revelio amend`, `revelio decide`) from a sandboxed or read-only terminal that restricts writes outside the active workspace, **explicitly request permission** to run the `revelio` command (e.g., asking for unsandboxed approval for `~/.revelio`) instead of silently abandoning memory logging.
