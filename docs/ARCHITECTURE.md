# Revelio Architecture

![Revelio External Working Memory Architecture](./assets/architecture-flow.jpg)

This document describes Revelio's system architecture, data model, Open Knowledge Format (OKF v0.3) storage layer, hybrid vector + FTS5 search engine, automated agent installer, and localhost web explorer.

---

## 1. High-Level System Overview

Revelio separates **authoritative human-readable knowledge storage** (OKF v0.3 Markdown files) from **fast derived search & graph indexing** (SQLite + `sqlite-vec` + FTS5).

```mermaid
flowchart TB
    subgraph Agents["AI Coding Agents"]
        AG["Antigravity / Gemini CLI"]
        CC["Claude Code"]
        CX["Codex / Cursor / Other Agents"]
    end

    subgraph Human["Human User"]
        CLIUser["Terminal CLI"]
        Browser["Web Browser (localhost:7383)"]
    end

    subgraph Revelio["revelio CLI & Web Server"]
        Installer["Installer Engine\n(SKILL.md & AGENTS.md markers)"]
        Commands["CLI Commands\n(start, log, decide, recall, context, show)"]
        WebAPI["FastAPI Server + Canvas UI\n(revelio browse)"]
    end

    subgraph Storage["~/.revelio/"]
        OKF["OKF v0.3 Bundle (Source of Truth)\nokf.yaml, index.md, log.md\nsessions/, turns/, decisions/, concepts/"]
        Embedder["Local ONNX Embedder\nfastembed (BAAI/bge-small-en-v1.5)\n+ offline hash fallback"]
        SQLite["index.sqlite (Derived Index)\nnodes + edges + FTS5 + sqlite-vec"]
    end

    AG & CC & CX -->|"recall / context (while thinking)"| Commands
    AG & CC & CX -->|"log / decide (after turn)"| Commands
    CLIUser --> Commands
    CLIUser --> Installer
    Browser --> WebAPI

    Installer -.->|"Injects SKILL.md & marker blocks"| Agents
    Commands -->|"1. Author OKF Markdown + cross-links"| OKF
    Commands -->|"2. Embed & upsert"| Embedder --> SQLite
    Commands -->|"Hybrid RRF + graph hops"| SQLite
    OKF -.->|"revelio reindex (full rebuild)"| SQLite
    WebAPI --> SQLite
    WebAPI -->|"Read raw OKF & log.md"| OKF
```

### Core Architectural Principle: OKF as Source of Truth
- **`~/.revelio/okf/`** is the single source of truth. Every node is a plain `.md` file with YAML frontmatter and relative Markdown cross-links.
- **`~/.revelio/index.sqlite`** is strictly a derived index. Deleting it and running `revelio reindex` reconstructs every node, edge, FTS5 full-text entry, and 384-dimensional vector embedding directly from disk.
- Users can track `~/.revelio/okf/` in Git, inspect or edit notes in any editor, or feed the bundle to any OKF-compatible tool.

---

## 2. Agent Memory Loop (Zero Extra LLM Cost)

Instead of calling a separate summarization LLM (which adds latency, API keys, and cost), Revelio delegates summarization and retrieval timing to the **agent already executing the conversation** via `SKILL.md` and `AGENTS.md`:

```mermaid
sequenceDiagram
    participant U as User
    participant A as Running AI Agent
    participant R as revelio CLI
    participant O as OKF v0.3 Bundle
    participant D as SQLite Hybrid Index

    U->>A: Sends task or question
    A->>R: revelio recall "<topic>" --compact
    R->>D: Hybrid search (sqlite-vec + FTS5 RRF) + 1-hop graph
    D-->>R: Top relevant Decisions, Turns, Concepts + links
    R-->>A: Compact, token-budgeted context
    A->>A: Reasons with recalled decisions & completes task
    A->>R: revelio log --stdin (JSON summary, outcome, why, decisions)
    R->>O: Write Turn, Decisions, upsert Concepts, update index.md & log.md
    R->>D: Embed text locally & upsert nodes + edges
    A-->>U: Delivers final response
```

This solves three problems simultaneously:
1. **Context-token efficiency (hard-budgeted recall):** Instead of keeping 25k–100k+ tokens of raw chat transcripts in the LLM context window (or re-scanning files across new sessions), the always-on instruction block costs only ~150 tokens, and `revelio recall --compact --max-tokens 500` / `revelio context --compact --max-tokens 400` emit ANSI-free, strictly token-budgeted summaries. Agents drill into a full note with `revelio show <id>` only when needed.
2. **Zero extra LLM cost & cross-agent memory:** Because the running agent summarizes turns using context it already holds, Revelio requires zero LLM API keys—and Antigravity, Claude Code, Codex, and other agents all share the exact same local OKF graph.
3. **Cross-session continuity & rationale preservation:** Shared `Concept` nodes (`con-<slug>`) stitch together separate sessions, while `Decision` nodes and `SUPERSEDES` edges preserve *why* architectural choices were made and how they evolved.

---

## 3. Knowledge Graph & OKF v0.3 Data Model

Revelio models memory as a typed directed property graph serialized into four OKF v0.3 collections:

```mermaid
erDiagram
    SESSION ||--o{ TURN : "IN_SESSION (incoming)"
    SESSION ||--o{ DECISION : "IN_SESSION (incoming)"
    TURN ||--o| TURN : "FOLLOWS"
    TURN ||--o{ DECISION : "DECIDED"
    TURN }o--o{ CONCEPT : "RELATES_TO"
    DECISION }o--o{ CONCEPT : "RELATES_TO"
    DECISION ||--o| DECISION : "SUPERSEDES"
    TURN }o--o{ TURN : "CAUSED"
```

### Node Types
| Type | Directory | ID Format | Purpose |
| :--- | :--- | :--- | :--- |
| `Session` | `okf/sessions/` | `ses-YYYYMMDD-HHMMSS-<rand>-<slug>` | Groups a conversation with its goal, workspace, and agent |
| `Turn` | `okf/turns/` | `trn-YYYYMMDD-HHMMSS-<rand>-<slug>` | Captures one meaningful exchange: user intent, what happened, outcome, **why**, and touched files |
| `Decision` | `okf/decisions/` | `dec-YYYYMMDD-HHMMSS-<rand>-<slug>` | Durable choice with rationale, alternatives considered, status (`active` / `superseded`), and superseding chain |
| `Concept` | `okf/concepts/` | `con-<slug>` | Deterministic topic/module/entity node that bridges multiple sessions |

### OKF v0.3 Conformance Rules
Every non-reserved Markdown file includes:
- Valid YAML frontmatter with required `type`, plus `id`, `title`, `description`, `status`, `tags`, `workspace`, `generated: { by, at }`, `updated_at`, and structured `links: [{ relation, target }]`.
- Optional `sources: [{ kind, title, id?, url?, tab_id?, gid?, node_id?, note? }]` on Turns and Decisions, mirrored in a `## Sources` body section before `## Links`. `revelio amend` merges new sources (deduplicated on `kind`, `id`, `tab_id`, `gid`, `node_id`, `url`), tags, concepts, and `## Notes` into an existing node.
- Human-readable Markdown body containing standard relative links (`[Title](../decisions/dec-....md)`).
- Reserved bundle files:
  - `okf/okf.yaml` — bundle manifest (`okf_version: "0.3"`).
  - `okf/index.md` — root entry point declaring `okf_version: "0.3"` and categorized Markdown links.
  - `okf/log.md` — chronological append-only timeline grouped under `## YYYY-MM-DD`.

`revelio validate` verifies frontmatter parseability, required `type` fields, root `okf_version`, and link integrity across the bundle.

---

## 4. Hybrid Search & Retrieval Engine

`revelio/index/db.py` combines three SQLite capabilities inside a single local WAL-mode file (`index.sqlite`):

1. **Relational Graph (`nodes` + `edges`)**:
   - Fast filtering by `type`, `session_id`, `workspace`, `status`, and `created_at`.
   - Bidirectional adjacency queries (`source_id` / `target_id` indexes) for 1-hop / N-hop BFS expansion.
2. **Full-Text Keyword Search (`nodes_fts`, SQLite FTS5)**:
   - Uses `porter unicode61` stemming across `title`, `description`, `body`, and `tags` with field-weighted BM25 ranking `(4.0, 2.5, 1.0, 2.0)`.
   - Input queries are tokenized and quoted so punctuation (`sqlite-vec`, paths, questions) never triggers FTS5 syntax errors. Standalone words become prefix terms (`"auth"*`); punctuation-joined identifiers such as `1340:2652`, `t.hwjfe0r9e4pe`, `catalog/65`, or `DAF-4` become exact phrases (`"1340 2652"`) so they match the adjacent index tokens; single-character words are dropped. Terms are OR-ed.
   - `recall --source <value>` keeps only nodes whose frontmatter `sources` cite that `id`/`tab_id`/`gid`/`node_id` or URL fragment.
3. **Dense Vector Search (`nodes_vec`, `sqlite-vec` `vec0`)**:
   - Stores 384-dimensional L2-normalized float32 embeddings with cosine distance.
   - Default embedder: lazy-loaded `fastembed` (`BAAI/bge-small-en-v1.5`, ~67 MB one-time download, 100% local ONNX execution).
   - Fallback embedder: deterministic 384-dim token + character-trigram hash embedder (`REVELIO_EMBEDDER=hash` or offline fallback), ensuring CLI writes never fail even without network access.

### Reciprocal Rank Fusion (RRF)
In default `hybrid` mode, semantic and keyword ranks are fused via RRF ($k = 60$):

$$\text{score}(d) = \frac{1}{60 + r_{\text{vec}}(d)} + \frac{1.2}{60 + r_{\text{fts}}(d)}$$

Active `Decision` nodes receive a small `1.08×` boost so current architectural decisions surface reliably alongside matching turns. Nodes whose frontmatter `sources` cite a queried identifier (`id`, `tab_id`, `gid`, or `node_id`) receive a `1.1×` boost, so the node that used a source outranks notes that only mention its ID.

---

## 5. Idempotent Agent Installer

`revelio/installer/agent_installer.py` ensures every AI agent on the machine discovers and uses Revelio safely:

- **Global Skills & Rules** (Revelio-owned files):
  - `~/.agents/skills/revelio/SKILL.md` (universal `.agents` standard)
  - `~/.factory/skills/revelio/SKILL.md` (Factory Droid CLI, when `~/.factory` / `droid` exists, `--agent factory`, or `--all-agents`)
  - `~/.claude/skills/revelio/SKILL.md` (Claude Code, when `~/.claude` / `claude` exists, `--agent claude`, or `--all-agents`)
  - `~/.gemini/config/rules/revelio.md` (Antigravity `always_on` rule when `~/.gemini` exists, `--agent gemini`, or `--all-agents`)
- **Managed Instruction Blocks** (non-destructive marker injection):
  - Updates global files (`~/.factory/AGENTS.md`, `~/.claude/CLAUDE.md`, `~/.gemini/AGENTS.md` / `GEMINI.md`, `~/.codex/AGENTS.md`) by default so project Git repos remain untouched.
  - Optionally scans project folders when explicitly requested via `--scan <dir>` / `SCAN_DIRS="..."` (skipping `.git`, `node_modules`, `.venv`, `Library`, `dist`, `build`, etc.).
  - Wraps injected text in `<!-- BEGIN REVELIO:v1 -->` ... `<!-- END REVELIO:v1 -->` so re-running `revelio install` is idempotent and `revelio install --uninstall` cleanly strips only Revelio's block.
  - Records all managed paths in `~/.revelio/installed_targets.json` for auditability (`revelio status`) and clean removal.

---

## 6. Localhost Visual Explorer (`revelio browse`)

`revelio/web/server.py` runs a local FastAPI app on `127.0.0.1:7383` serving both JSON APIs (`/api/stats`, `/api/graph`, `/api/search`, `/api/nodes/{id}`, `/api/sessions`, `/api/decisions`, `/api/log`) and a zero-dependency vanilla HTML/CSS/JS frontend:

- **Zero CDN / Zero Node build step:** Works completely offline and installs cleanly with Python alone.
- **Custom HTML5 Canvas Force-Directed Graph:** Supports pan, zoom, node dragging, hover labels, search-match highlighting, and 1-hop neighborhood isolation.
- **Four Views:** Interactive Graph, Sessions narrative browser, Active/Superseded Decisions ledger, and rendered `log.md` Timeline—plus a slide-out Inspector displaying structured rationale and raw OKF v0.3 Markdown.
