<p align="center">
  <img src="./docs/assets/banner.jpg" alt="Revelio — Local OKF v0.3 Knowledge Graph & Memory for AI Agents" width="100%" />
</p>

<p align="center">
  <strong>The Revealing Charm for AI Agent Memory.</strong><br/>
  Local-first <strong>Open Knowledge Format (OKF v0.3)</strong> knowledge graph, hybrid vector + FTS5 recall, automatic <code>SKILL.md</code> / <code>AGENTS.md</code> installer, and a localhost visual explorer.
</p>

<p align="center">
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/python-3.14%2B-blue.svg" alt="Python 3.14+" /></a>
  <a href="https://openknowledgeformat.com/"><img src="https://img.shields.io/badge/format-OKF%20v0.3-10b981.svg" alt="OKF v0.3" /></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-f59e0b.svg" alt="License: MIT" /></a>
</p>

---

## Why This Is Nice

AI coding agents lose context between sessions—and burn huge amounts of context tokens trying to keep long chat histories alive. Meanwhile, humans struggle to remember *why* a decision was made three weeks ago across ten different agent chats.

**Revelio fixes both—locally, privately, and with zero API keys:**

1. **Saves massive agent context tokens (smaller, sharper prompts):** Instead of dragging 30k–100k tokens of old chat transcripts and tool output through every turn—or re-explaining your architecture from scratch in every new chat—agents pull only the **~200–500 tokens** of distilled decisions, outcomes, and *why* relevant to the current step via `revelio recall --compact --max-tokens 500`.
2. **Captures the _why_, not just the _what_:** Git shows *what* code changed; Revelio remembers *why* that option won, what alternatives were rejected, and when an earlier decision was `SUPERSEDED`.
3. **Zero extra LLM cost or API keys:** Revelio reuses the running agent's own reasoning (via a tiny ~150-token rule + on-demand `SKILL.md`) and generates embeddings locally on CPU via ONNX (`fastembed: BAAI/bge-small-en-v1.5`).
4. **Shared memory across every agent you use:** Start a design in **Factory Droid CLI**, continue in **Claude Code**, **Antigravity**, or **Codex**, and every agent reads and writes the same local `~/.revelio/` knowledge graph.
5. **Human-readable & Git-portable (OKF v0.3):** Nothing is trapped in a proprietary database. Every session, turn, decision, and concept is a plain Markdown + YAML file in `~/.revelio/okf/`, and `index.sqlite` is 100% rebuildable via `revelio reindex`.
6. **Clean by default:** Global-only installation leaves your project Git repositories untouched unless you explicitly opt in to `--scan`.
7. **Visual localhost explorer (`revelio browse`):** Explore your entire thought & decision graph, filter active vs. superseded decisions, and run instant keyword or semantic searches—completely offline.

---

## How Revelio Saves Agent Context Tokens

Long agent conversations waste context window budget (and degrade reasoning quality) when full historical turns, failed debugging attempts, and verbose tool logs stay pinned in context—or when a fresh session has to re-read dozens of files to rediscover past decisions.

| Pattern | Typical Context Cost | What the Agent Gets |
| :--- | :--- | :--- |
| Carrying raw multi-hour chat history | **25,000 – 100,000+ tokens** | Noisy transcript, stale attempts, higher latency & cost |
| Starting a fresh session with no memory | **0 tokens (then 10,000+ re-exploring)** | Re-asks settled questions, risks reversing past decisions |
| **Revelio progressive retrieval** | **~150-token rule + ~300–500 tokens per recall** | Exact active decisions, *why* they were made, and linked graph nodes |

**How Revelio keeps agent context windows lean:**
- **External working memory (offload & query):** Agents offload distilled outcomes, decisions, and rationale to `revelio` after each step, then query `revelio` on demand instead of keeping large chat histories pinned in context.
- **Tiny always-on footprint:** The injected `AGENTS.md` / rule block is ~160 tokens; the full `SKILL.md` loads progressively only when needed.
- **ANSI-free `--compact` mode with hard `--max-tokens` caps:** Both `revelio recall --compact --max-tokens 500` and `revelio context --compact --max-tokens 400` strip terminal formatting, clip verbose fields cleanly, and stop emitting items once the token budget is reached.
- **Two-stage progressive drill-down:** Agents skim compact 3-line hits first and only run `revelio show <id>` on the 1–2 nodes where full detail actually matters.
- **Fearless compaction & fresh chats:** Because every decision and rationale is indexed in `revelio`, you can `/compact` or open a fresh session anytime and the agent pulls exact prior context in a single ~400-token query.

---

## How It Works

![Revelio External Working Memory Architecture](./docs/assets/architecture-flow.jpg)

```mermaid
flowchart LR
    A["AI Agent\n(Antigravity · Claude · Codex)"]
    R["revelio recall --compact\n(~300–500 tokens on demand)"]
    L["revelio log --stdin\n(Summary + Outcome + Why + Decisions)"]
    O[("~/.revelio/okf/\nOKF v0.3 Markdown Graph\nSource of Truth")]
    S[("~/.revelio/index.sqlite\nsqlite-vec ONNX + FTS5 BM25\nRebuildable Index")]
    W["revelio browse\nlocalhost:7383 Explorer"]

    A -->|"1. Query before acting"| R --> S
    S -->|"Top decisions + graph links"| A
    A -->|"2. Offload after turn"| L --> O
    L -->|"Embed locally & index"| S
    O -.->|"revelio reindex"| S
    S --> W
    O --> W
```

---

## Quickstart

### Prerequisites
- Python **3.14+** (`uv` selects an available Python 3.14 patch release via `.python-version`, downloading one if needed; your system Python is unchanged)
- [`uv`](https://docs.astral.sh/uv/) and `make`

### Install in one command

By default, `make install` installs **globally only**—automatically detecting installed agents on your machine (**Factory Droid CLI**, **Claude Code**, **Antigravity / Gemini CLI**, **Codex CLI**, plus universal `~/.agents/skills/`)—so your project Git repositories stay completely untouched.

```bash
git clone https://github.com/MahmoudHamdyY/revelio.git
cd revelio

# Preview which global agent skill/config files will be created or updated:
make install-cli
make install-skills DRY_RUN=1

# Full install: global CLI + ~/.revelio init + global agent skills & rules
make install
```

#### Targeting specific agents (e.g. Factory Droid + Claude Code on a work laptop)

```bash
# Install specifically for Factory Droid CLI and Claude Code (even before ~/.factory or ~/.claude exist)
make install AGENTS="factory claude"

# Or install for every supported agent at once
make install ALL_AGENTS=1
```

| Agent | Auto-Detection | Installed Global Skill / Rule | Installed Global Instructions |
| :--- | :--- | :--- | :--- |
| **Factory Droid CLI** (`droid`) | `~/.factory` or `droid` on `PATH` | `~/.factory/skills/revelio/SKILL.md` | `~/.factory/AGENTS.md` |
| **Claude Code** (`claude`) | `~/.claude` or `claude` on `PATH` | `~/.claude/skills/revelio/SKILL.md` | `~/.claude/CLAUDE.md` |
| **Antigravity / Gemini CLI** | `~/.gemini` | `~/.gemini/config/rules/revelio.md` | `~/.gemini/AGENTS.md` / `GEMINI.md` |
| **Codex CLI** (`codex`) | `~/.codex` or `codex` on `PATH` | `~/.agents/skills/revelio/SKILL.md` | `~/.codex/AGENTS.md` |
| **Universal `.agents` spec** | Always installed | `~/.agents/skills/revelio/SKILL.md` | — |

#### Optional: Inject into specific project folders (`SCAN_DIRS` / `--scan`)

Most modern agents (Factory Droid, Claude Code, Antigravity, Codex) already load global rules automatically for every repo. However, if you use a workspace-only agent/IDE that ignores global configs, you can **optionally** scan specific folders to inject Revelio into existing `AGENTS.md` / `CLAUDE.md` / `GEMINI.md` files:

```bash
# Preview project-folder injection first
make install-skills SCAN_DIRS="$HOME/workspace $HOME/projects" DRY_RUN=1

# Apply with project scanning enabled
make install SCAN_DIRS="$HOME/workspace $HOME/projects"
```

> **Note on Git repos:** Scanning project folders modifies existing tracked `AGENTS.md` / `CLAUDE.md` / `GEMINI.md` files inside those repos, which will appear in `git status`. Stick with the default **global-only** install if you work in shared or public repositories where teammates don't use Revelio.

Verify installation:

```bash
revelio help
revelio status
```

---

## Everyday Commands

Run `revelio help` for the built-in cheatsheet, or `revelio help <command>` for detailed flags.

| Command | Description |
| :--- | :--- |
| `revelio help [cmd]` | Quickstart cheatsheet or detailed help for any subcommand |
| `revelio init` | Initialize `~/.revelio/okf/` (OKF v0.3) and `index.sqlite` |
| `revelio install` | Install global `SKILL.md` / rules (and optionally inject into `--scan` project `AGENTS.md` files) |
| `revelio start` | Start a named session and set it active for the current workspace |
| `revelio log` | Store a turn summary, outcome, why, files, concepts, and decisions (`--stdin` JSON or flags) |
| `revelio decide` | Record or supersede a standalone `Decision` |
| `revelio recall "<q>"` | Hybrid semantic + keyword search with 1-hop graph context (`--compact`, `--mode`, `--type`) |
| `revelio context` | Quick catch-up briefing of active decisions, recent turns, and concepts |
| `revelio show <id>` | Inspect any Session, Turn, Decision, or Concept + incoming/outgoing links (`--raw` for OKF) |
| `revelio sessions` | List recorded sessions across workspaces |
| `revelio decisions` | List decisions filtered by `--status active\|superseded` |
| `revelio graph [id]` | Export graph neighborhood as `table`, `mermaid`, or `json` |
| `revelio browse` | Launch the interactive localhost web explorer at `http://127.0.0.1:7383` |
| `revelio reindex` | Rebuild `index.sqlite` (FTS5 + vector embeddings) directly from `~/.revelio/okf/` |
| `revelio validate` | Validate OKF v0.3 frontmatter & relative links |
| `revelio status` | Show OKF counts, embedder status, and installed agent targets |

---

## Example Usage

### Logging a turn (what agents run automatically)

```bash
revelio log --stdin <<'EOF'
{
  "title": "Switch token storage to HttpOnly cookies",
  "user_intent": "Harden web auth against XSS token theft",
  "summary": "Moved JWT access tokens out of localStorage into SameSite=Lax HttpOnly cookies.",
  "outcome": "Auth tests pass and CSRF double-submit header middleware is enabled.",
  "why": "localStorage is readable by any injected third-party script; HttpOnly cookies isolate tokens from JS.",
  "files": ["src/auth/middleware.py", "src/web/login.ts"],
  "concepts": ["authentication", "security", "cookies"],
  "decisions": [
    {
      "title": "Store session JWT in HttpOnly SameSite=Lax cookie",
      "rationale": "Eliminates XSS token exfiltration with minimal UX impact",
      "alternatives": ["Keep localStorage + strict CSP", "Opaque server-side Redis sessions"],
      "outcome": "Adopted HttpOnly cookies with CSRF header check",
      "concepts": ["authentication", "security"]
    }
  ]
}
EOF
```

### Recalling context before/while thinking

```bash
# Compact hybrid recall for agent context windows
revelio recall "why are we using cookies for auth" --compact

# Keyword-only search across decisions
revelio recall "HttpOnly" --mode keyword --type Decision

# Catch up on the current workspace
revelio context --compact
```

### Browsing the visual graph locally

```bash
revelio browse
# Opens http://127.0.0.1:7383
```

![Revelio Localhost Knowledge Graph Explorer](./docs/assets/explorer-preview.jpg)

---

## Safe `AGENTS.md` Injection & Clean Uninstall

- **Global-only by default:** `make install` and `revelio install` only touch user-level agent directories unless you explicitly pass `SCAN_DIRS="..."` or `--scan <dir>`.
- **Non-destructive marker blocks:** Revelio **never** overwrites your existing `AGENTS.md`, `CLAUDE.md`, or `GEMINI.md` files. It only inserts or updates a compact instruction block strictly bounded by:

```markdown
<!-- BEGIN REVELIO:v1 -->
...
<!-- END REVELIO:v1 -->
```

To preview or cleanly revert everything:

```bash
# Preview global-only install
revelio install --dry-run

# Or preview optional project-folder scan without modifying disk
revelio install --scan ~/workspace --dry-run

# Remove all Revelio skills, rules, and marker blocks (leaving your content untouched)
make uninstall-skills

# Full uninstall (skills + global CLI)
make uninstall
```

---

## OKF v0.3 Storage Layout

All memory lives at `~/.revelio/` (configurable via `REVELIO_HOME` or `--home`):

```text
~/.revelio/
├── config.yaml           # Local configuration
├── okf/                  # Portable Open Knowledge Format (OKF v0.3) source of truth
│   ├── okf.yaml          # Bundle manifest
│   ├── index.md          # Root index (okf_version: "0.3")
│   ├── log.md            # Chronological append-only timeline (## YYYY-MM-DD)
│   ├── sessions/         # type: Session
│   ├── turns/            # type: Turn
│   ├── decisions/        # type: Decision
│   └── concepts/         # type: Concept (links separate sessions together)
└── index.sqlite          # Derived SQLite + sqlite-vec + FTS5 index (rebuildable via `revelio reindex`)
```

You can version-control `~/.revelio/okf/` with Git, edit files manually, and run `revelio reindex` to refresh the search database at any time.

---

## Architecture & Development

See [docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md) for full system diagrams, OKF schema specifications, hybrid RRF search math, and design trade-offs.

```bash
make dev        # Set up local virtual environment with dev tools
make test       # Run automated test suite (fast offline mode)
make lint       # Run ruff linter
make browse     # Launch localhost explorer
```

---

## License

MIT — see [LICENSE](./LICENSE).
