# Revelio

> **The Revealing Charm for AI Agent Memory.**  
> Local-first **Open Knowledge Format (OKF v0.3)** knowledge graph, hybrid vector + FTS5 recall, automatic `SKILL.md` / `AGENTS.md` injection, and a localhost visual explorer.

[![Python 3.14+](https://img.shields.io/badge/python-3.14%2B-blue.svg)](https://www.python.org/)
[![OKF v0.3](https://img.shields.io/badge/format-OKF%20v0.3-emerald.svg)](https://openknowledgeformat.com/)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)](./LICENSE)

---

## Why Revelio?

AI coding agents lose context between sessions—and bloat their context window trying to keep long chat histories alive. Meanwhile, humans struggle to remember *why* a decision was made three weeks ago across ten different agent chats.

**Revelio solves both problems locally, with zero external API keys:**

1. **Zero-extra-LLM summarization:** Revelio installs its skill and concise instructions directly into your agent configs (`~/.agents/skills/`, `~/.gemini/`, `~/.claude/`, `~/.codex/`, and your workspace `AGENTS.md` files). The agent you are already running summarizes each turn—capturing *what happened*, *the outcome*, *decisions*, and ***why***—and queries Revelio while thinking.
2. **Open Knowledge Format (OKF v0.3) as source of truth:** Every session, turn, decision, and cross-session concept is stored as plain Markdown + YAML frontmatter under `~/.revelio/okf/`. It is 100% human-readable, Git-friendly, and portable.
3. **Fast local Vector + Keyword Hybrid Search:** A derived SQLite index (`~/.revelio/index.sqlite`) combines `sqlite-vec` offline ONNX embeddings (`BAAI/bge-small-en-v1.5`) with SQLite FTS5 BM25 via Reciprocal Rank Fusion (RRF) and graph-neighborhood expansion.
4. **Interactive Localhost Explorer (`revelio browse`):** Inspect your entire thought and decision graph, browse sessions chronologically, filter active vs. superseded decisions, and run instant keyword or semantic searches—completely offline.

---

## Quickstart

### Prerequisites
- Python **3.14+** (automatically managed by `uv` via `.python-version`)
- [`uv`](https://docs.astral.sh/uv/) and `make`

### Install in one command

By default, `make install` installs **globally only** (`~/.agents/skills/revelio/SKILL.md`, `~/.gemini/`, `~/.claude/`, `~/.codex/`) so your project Git repositories stay completely untouched.

```bash
git clone <your-repo-url> revelio
cd revelio

# Preview which global agent skill/config files will be created or updated:
make install-cli
make install-skills DRY_RUN=1

# Full install: global CLI + ~/.revelio init + global agent skills & rules
make install
```

#### Optional: Inject into specific project folders (`SCAN_DIRS` / `--scan`)

Most modern agents (Antigravity, Claude Code, Codex) already load global rules automatically for every repo. However, if you use a workspace-only agent/IDE that ignores global configs, you can **optionally** scan specific folders to inject Revelio into existing `AGENTS.md` / `CLAUDE.md` / `GEMINI.md` files:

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
