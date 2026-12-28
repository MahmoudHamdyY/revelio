"""Command-line interface for Revelio."""

from __future__ import annotations

import json
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Annotated

import typer
import uvicorn
from pydantic import BaseModel
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from revelio import __version__
from revelio.config import RevelioConfig, load_config
from revelio.index.db import GraphIndexDB
from revelio.index.embedder import create_embedder
from revelio.installer.agent_installer import (
    DEFAULT_TARGET_FILENAMES,
    install_revelio,
    uninstall_revelio,
)
from revelio.models import (
    AmendInput,
    DecisionInput,
    GraphNode,
    NodeType,
    SourceRef,
    TurnInput,
    unknown_input_keys,
)
from revelio.okf.store import OKFStore
from revelio.web.server import create_web_app

app = typer.Typer(
    name="revelio",
    help="The Revealing Charm for AI agents — local OKF v0.3 knowledge graph, vector/FTS5 memory recall, AGENTS.md installer, and localhost explorer.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

console = Console()
err_console = Console(stderr=True)


def _runtime(
    home: Path | None = None,
    *,
    read_only: bool = False,
) -> tuple[RevelioConfig, OKFStore, GraphIndexDB]:
    cfg = load_config(home)
    store = OKFStore(cfg.okf_dir)
    if not read_only:
        store.ensure_initialized()
    embedder = create_embedder(model_name=cfg.embedding_model, dim=cfg.embedding_dim)
    db = GraphIndexDB(
        cfg.db_path,
        embedder=embedder,
        embedding_dim=cfg.embedding_dim,
        read_only=read_only,
    )
    db.connect()
    return cfg, store, db


def _resolve_workspace(workspace: str | None) -> str:
    if workspace:
        return str(Path(workspace).expanduser().resolve())
    return str(Path.cwd().resolve())


def _estimate_tokens(text: str) -> int:
    """Fast character-based token estimate (~4 chars/token) for budget enforcement."""
    return max(1, (len(text) + 3) // 4)


def _clip(text: str, max_chars: int) -> str:
    clean = " ".join(text.split())
    if len(clean) <= max_chars:
        return clean
    return clean[: max_chars - 1].rstrip() + "…"


def _sources_summary(node: GraphNode, shown: int, max_chars: int) -> str:
    titles = [_clip(ref.title, max_chars) for ref in SourceRef.from_extra(node.extra)]
    if not titles:
        return ""
    more = f" (+{len(titles) - shown})" if len(titles) > shown else ""
    return "; ".join(titles[:shown]) + more


def _warn_unknown_keys(model: type[BaseModel], payload: object) -> None:
    for path in unknown_input_keys(model, payload):
        typer.echo(f"Warning: ignoring unknown {model.__name__} key '{path}'", err=True)


def _parse_node_types(types: list[str] | None) -> list[NodeType] | None:
    if not types:
        return None
    parsed: list[NodeType] = []
    for raw in types:
        for piece in raw.split(","):
            cleaned = piece.strip()
            if not cleaned:
                continue
            matched = None
            for nt in NodeType:
                if nt.value.lower() == cleaned.lower():
                    matched = nt
                    break
            if matched is None:
                valid = ", ".join(nt.value for nt in NodeType)
                raise typer.BadParameter(f"Unknown node type '{cleaned}'. Expected one of: {valid}")
            parsed.append(matched)
    return parsed or None


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"revelio {__version__}")
        raise typer.Exit(0)


@app.callback()
def root_callback(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-v",
            help="Print Revelio version and exit.",
            callback=_version_callback,
            is_eager=True,
        ),
    ] = False,
) -> None:
    """Revelio CLI root callback."""


@app.command("help")
def help_cmd(
    command: Annotated[
        str | None,
        typer.Argument(help="Optional command name to inspect in detail (e.g. 'recall', 'log')."),
    ] = None,
) -> None:
    """Show the Revelio quickstart guide, command cheatsheet, or detailed help for a command."""
    if command:
        click_app = typer.main.get_command(app)
        sub = click_app.commands.get(command)
        if not sub:
            err_console.print(f"[red]Unknown command:[/red] {command}")
            console.print("Run [cyan]revelio help[/cyan] to see all available commands.")
            raise typer.Exit(1)
        with click_app.make_context("revelio", [command, "--help"]) as ctx:
            console.print(sub.get_help(ctx))
        return

    header = Text.assemble(
        ("REVELIO ", "bold cyan"),
        (f"v{__version__}", "dim"),
        (" — The Revealing Charm for AI Agent Memory\n", "bold white"),
        ("Local-first Open Knowledge Format (OKF v0.3) graph + SQLite/sqlite-vec/FTS5 hybrid search", "dim"),
    )
    console.print(Panel(header, border_style="cyan", expand=False))

    table = Table(show_header=True, header_style="bold cyan", box=None, pad_edge=False)
    table.add_column("Command", style="bold green", no_wrap=True)
    table.add_column("What it does")

    rows = [
        ("revelio init", "Initialize ~/.revelio/okf (OKF v0.3 bundle) and index.sqlite"),
        ("revelio install", "Install global SKILL.md/rules (and optionally inject into --scan project AGENTS.md files)"),
        ("revelio start", "Start a named session and set it active for the current workspace"),
        ("revelio log", "Record a turn summary, outcome, why, concepts, and decisions (--stdin JSON or flags)"),
        ("revelio decide", "Record or supersede a standalone architectural/product decision"),
        ("revelio amend <id>", "Add sources, tags, concepts, or a note to an existing node (--stdin JSON or flags)"),
        ("revelio rename-session <id>", "Retitle a session and its turns' session links (--title)"),
        ("revelio recall <q>", "Hybrid vector + keyword search with graph neighborhood expansion"),
        ("revelio context", "Quick catch-up briefing of recent turns, active decisions, and concepts"),
        ("revelio show <id>", "Inspect any Session, Turn, Decision, or Concept + its graph links"),
        ("revelio sessions", "List recorded sessions across workspaces"),
        ("revelio decisions", "Browse recorded decisions (filter by --status active|superseded)"),
        ("revelio graph [id]", "Print graph neighborhood edges as table, Mermaid diagram, or JSON"),
        ("revelio browse", "Launch the localhost interactive graph & search web explorer"),
        ("revelio reindex", "Rebuild index.sqlite (FTS5 + embeddings) from ~/.revelio/okf"),
        ("revelio validate", "Validate OKF v0.3 frontmatter & internal links"),
        ("revelio status", "Show bundle counts, embedder status, and managed AGENTS.md targets"),
        ("revelio help [cmd]", "Show this guide or detailed flags for any command"),
    ]
    for cmd, desc in rows:
        table.add_row(cmd, desc)
    console.print(table)

    console.print(
        "\n[bold]Quick Examples:[/bold]\n"
        "  [cyan]revelio install --scan ~/workspace --dry-run[/cyan]   # Preview AGENTS.md updates\n"
        "  [cyan]revelio recall \"authentication token\" --compact[/cyan] # Search past context & decisions\n"
        "  [cyan]revelio browse[/cyan]                                  # Open visual graph at localhost:7383\n"
        "  [cyan]revelio help log[/cyan]                                # Detailed options for 'log'\n"
    )


@app.command("init")
def init_cmd(
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
    download_model: Annotated[
        bool,
        typer.Option("--download-model", help="Pre-download the local ONNX embedding model now."),
    ] = False,
) -> None:
    """Initialize the local OKF v0.3 bundle, config.yaml, and SQLite hybrid index."""
    cfg, store, db = _runtime(home)
    cfg.save()
    if download_model:
        console.print(f"[cyan]Loading local embedding model ({cfg.embedding_model})...[/cyan]")
        _ = db.embedder.embed_one("revelio warmup")
        db._set_meta("embedder", db.embedder.name)
        db.connect().commit()
    db.close()
    console.print(f"[green]Initialized Revelio[/green] at [bold]{cfg.home_dir}[/bold]")
    console.print(f"  OKF bundle : {store.root}")
    console.print(f"  Vector DB  : {cfg.db_path}")


@app.command("install")
def install_cmd(
    scan: Annotated[
        list[Path] | None,
        typer.Option("--scan", help="Optional directory to recursively scan for project AGENTS.md files (repeatable; global-only if omitted)."),
    ] = None,
    targets: Annotated[
        str,
        typer.Option("--targets", help="Comma-separated filenames to update when scanning."),
    ] = ",".join(DEFAULT_TARGET_FILENAMES),
    agent: Annotated[
        list[str] | None,
        typer.Option(
            "--agent",
            "-a",
            help="Target specific agent(s): factory (or droid), claude, gemini, codex (repeatable; auto-detects installed agents if omitted).",
        ),
    ] = None,
    all_agents: Annotated[
        bool,
        typer.Option("--all-agents", help="Install global skills/rules for all supported agents (Factory Droid, Claude Code, Antigravity/Gemini, Codex)."),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Preview changes without writing any files."),
    ] = False,
    uninstall: Annotated[
        bool,
        typer.Option("--uninstall", help="Cleanly remove Revelio skills and AGENTS.md marker blocks."),
    ] = False,
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
) -> None:
    """Install Revelio's SKILL.md and inject managed instruction blocks into AGENTS.md files."""
    cfg = load_config(home)
    cfg.home_dir.mkdir(parents=True, exist_ok=True)
    if not cfg.config_path.exists():
        cfg.save()

    if uninstall:
        report = uninstall_revelio(cfg, extra_scan_roots=scan, dry_run=dry_run)
        title = "Revelio Uninstall Preview (Dry Run)" if dry_run else "Revelio Uninstalled"
    else:
        target_tuple = tuple(t.strip() for t in targets.split(",") if t.strip())
        try:
            report = install_revelio(
                cfg,
                scan_roots=scan,
                target_filenames=target_tuple or DEFAULT_TARGET_FILENAMES,
                agents=agent,
                all_agents=all_agents,
                dry_run=dry_run,
            )
        except ValueError as exc:
            err_console.print(f"[red]Error:[/red] {exc}")
            raise typer.Exit(1) from exc
        title = "Revelio Install Preview (Dry Run)" if dry_run else "Revelio Installed"

    table = Table(title=title, show_header=True, header_style="bold cyan")
    table.add_column("Action", style="bold")
    table.add_column("Kind", style="dim")
    table.add_column("Path")

    color_map = {
        "created": "green",
        "updated": "yellow",
        "unchanged": "dim",
        "removed": "red",
        "would_create": "green",
        "would_update": "yellow",
        "would_remove": "red",
    }
    for act in report.actions:
        col = color_map.get(act.action, "white")
        table.add_row(f"[{col}]{act.action}[/{col}]", act.kind, act.path)

    if not report.actions:
        console.print("[dim]No matching files required changes.[/dim]")
    else:
        console.print(table)


@app.command("start")
def start_cmd(
    title: Annotated[str, typer.Option("--title", "-t", help="Human-readable session title.")],
    goal: Annotated[str, typer.Option("--goal", "-g", help="Primary goal of this session.")] = "",
    session_id: Annotated[str | None, typer.Option("--session-id", "-s", help="Optional custom session ID.")] = None,
    workspace: Annotated[str | None, typer.Option("--workspace", "-w", help="Workspace directory path.")] = None,
    agent: Annotated[str, typer.Option("--agent", "-a", help="Agent name (e.g., antigravity, claude, codex).")] = "agent",
    tag: Annotated[list[str] | None, typer.Option("--tag", help="Tag (repeatable).")] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
) -> None:
    """Start a new conversation session and set it active for the current workspace."""
    cfg, store, db = _runtime(home)
    ws = _resolve_workspace(workspace)
    session_node = store.create_or_get_session(
        session_id=session_id,
        title=title,
        goal=goal,
        workspace=ws,
        agent=agent,
        tags=tag or [],
    )
    store.refresh_index()
    db.upsert_nodes([session_node])
    cfg.set_active_session(ws, session_node.id)
    db.close()

    if as_json:
        typer.echo(json.dumps(session_node.model_dump(), indent=2))
    else:
        console.print(f"[green]Started session:[/green] [bold]{session_node.id}[/bold] — {session_node.title}")


@app.command("log")
def log_cmd(
    stdin: Annotated[bool, typer.Option("--stdin", help="Read structured TurnInput JSON from stdin.")] = False,
    title: Annotated[str | None, typer.Option("--title", "-t", help="Short title for this turn.")] = None,
    intent: Annotated[str, typer.Option("--intent", help="What the user asked for.")] = "",
    summary: Annotated[str, typer.Option("--summary", help="Concise summary of what happened.")] = "",
    outcome: Annotated[str, typer.Option("--outcome", help="Concrete result of this turn.")] = "",
    why: Annotated[str, typer.Option("--why", help="Reasoning, root cause, or rationale behind the outcome.")] = "",
    session: Annotated[str | None, typer.Option("--session", "-s", help="Session ID (auto-uses active session if omitted).")] = None,
    session_title: Annotated[str | None, typer.Option("--session-title", help="Title if creating a new session.")] = None,
    workspace: Annotated[str | None, typer.Option("--workspace", "-w", help="Workspace path.")] = None,
    agent: Annotated[str, typer.Option("--agent", "-a", help="Agent name.")] = "agent",
    file: Annotated[list[str] | None, typer.Option("--file", "-f", help="Touched file path (repeatable).")] = None,
    concept: Annotated[list[str] | None, typer.Option("--concept", "-c", help="Linked concept/topic (repeatable).")] = None,
    tag: Annotated[list[str] | None, typer.Option("--tag", help="Tag (repeatable).")] = None,
    parent: Annotated[str | None, typer.Option("--parent", help="Parent turn ID to link via FOLLOWS.")] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
) -> None:
    """Summarize and store a conversation turn, its reasoning, concepts, and decisions."""
    cfg, store, db = _runtime(home)

    if stdin:
        raw_input = sys.stdin.read().strip()
        if not raw_input:
            err_console.print("[red]Error:[/red] --stdin specified, but stdin was empty.")
            raise typer.Exit(1)
        try:
            payload = json.loads(raw_input)
            turn_in = TurnInput.model_validate(payload)
        except Exception as exc:
            err_console.print(f"[red]Invalid TurnInput JSON:[/red] {exc}")
            raise typer.Exit(1) from exc
        _warn_unknown_keys(TurnInput, payload)
    else:
        if not title:
            err_console.print("[red]Error:[/red] Provide --title or pass JSON via --stdin.")
            raise typer.Exit(1)
        turn_in = TurnInput(
            session_id=session,
            session_title=session_title,
            title=title,
            user_intent=intent,
            summary=summary,
            outcome=outcome,
            why=why,
            workspace=workspace or "",
            agent=agent,
            files=file or [],
            concepts=concept or [],
            tags=tag or [],
            parent_turn_id=parent,
        )

    if not turn_in.workspace:
        turn_in.workspace = _resolve_workspace(workspace)
    else:
        turn_in.workspace = _resolve_workspace(turn_in.workspace)

    if not turn_in.session_id:
        active = cfg.get_active_session(turn_in.workspace)
        if active:
            turn_in.session_id = active

    changed_nodes = store.record_turn(turn_in)
    db.upsert_nodes(changed_nodes)

    turn_node = changed_nodes[0]
    if turn_node.session_id:
        cfg.set_active_session(turn_in.workspace, turn_node.session_id)
    db.close()

    if as_json:
        out = {
            "turn_id": turn_node.id,
            "session_id": turn_node.session_id,
            "indexed_nodes": [n.id for n in changed_nodes],
            "file_path": str(store.root / turn_node.file_path),
        }
        typer.echo(json.dumps(out, indent=2))
    else:
        console.print(
            f"[green]Recorded turn[/green] [bold]{turn_node.id}[/bold] "
            f"(session: [cyan]{turn_node.session_id}[/cyan], {len(changed_nodes)} OKF nodes indexed)"
        )


@app.command("decide")
def decide_cmd(
    title: Annotated[str, typer.Option("--title", "-t", help="Decision title.")],
    outcome: Annotated[str, typer.Option("--outcome", "-o", help="What was decided.")] = "",
    rationale: Annotated[str, typer.Option("--rationale", "-r", help="Why this decision was chosen.")] = "",
    alternative: Annotated[list[str] | None, typer.Option("--alternative", help="Alternative considered (repeatable).")] = None,
    supersedes: Annotated[str | None, typer.Option("--supersedes", help="Previous decision ID superseded by this one.")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s", help="Session ID (defaults to active session).")] = None,
    workspace: Annotated[str | None, typer.Option("--workspace", "-w", help="Workspace path.")] = None,
    agent: Annotated[str, typer.Option("--agent", "-a", help="Agent name.")] = "agent",
    concept: Annotated[list[str] | None, typer.Option("--concept", "-c", help="Linked concept (repeatable).")] = None,
    tag: Annotated[list[str] | None, typer.Option("--tag", help="Tag (repeatable).")] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
) -> None:
    """Record or supersede a standalone Decision node in the OKF graph."""
    cfg, store, db = _runtime(home)
    ws = _resolve_workspace(workspace)
    resolved_session = session or cfg.get_active_session(ws)
    dec_in = DecisionInput(
        title=title,
        rationale=rationale,
        alternatives=alternative or [],
        outcome=outcome,
        supersedes=supersedes,
        concepts=concept or [],
        tags=tag or [],
    )
    dec_node, touched = store.create_decision(
        dec_in,
        session_id=resolved_session,
        workspace=ws,
        agent=agent,
    )
    store.refresh_index()
    db.upsert_nodes([dec_node, *touched])
    db.close()

    if as_json:
        typer.echo(json.dumps(dec_node.model_dump(), indent=2))
    else:
        console.print(f"[green]Recorded decision:[/green] [bold]{dec_node.id}[/bold] — {dec_node.title}")


@app.command("amend")
def amend_cmd(
    node_id: Annotated[str, typer.Argument(help="ID of the node to amend.")],
    stdin: Annotated[bool, typer.Option("--stdin", help="Read AmendInput JSON (sources, tags, concepts, note) from stdin.")] = False,
    note: Annotated[str, typer.Option("--note", help="Note appended under '## Notes'.")] = "",
    concept: Annotated[list[str] | None, typer.Option("--concept", "-c", help="Concept to link (repeatable).")] = None,
    tag: Annotated[list[str] | None, typer.Option("--tag", help="Tag to add (repeatable).")] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
) -> None:
    """Add sources, tags, concepts, or a note to an existing node without rewriting it."""
    _, store, db = _runtime(home)
    amend_in = AmendInput()
    if stdin:
        raw_input = sys.stdin.read().strip()
        if not raw_input:
            err_console.print("[red]Error:[/red] --stdin specified, but stdin was empty.")
            raise typer.Exit(1)
        try:
            payload = json.loads(raw_input)
            amend_in = AmendInput.model_validate(payload)
        except Exception as exc:
            err_console.print(f"[red]Invalid AmendInput JSON:[/red] {exc}")
            raise typer.Exit(1) from exc
        _warn_unknown_keys(AmendInput, payload)
    amend_in.concepts.extend(concept or [])
    amend_in.tags.extend(tag or [])
    if note:
        amend_in.note = f"{amend_in.note}\n\n{note}".strip()

    try:
        changed = store.amend_node(node_id, amend_in)
    except (KeyError, ValueError) as exc:
        db.close()
        err_console.print(f"[red]Error:[/red] {exc.args[0]}")
        raise typer.Exit(1) from exc
    db.upsert_nodes(changed)
    db.close()

    node = changed[0]
    if as_json:
        out = {
            "node_id": node.id,
            "sources": len(node.extra.get("sources") or []),
            "indexed_nodes": [n.id for n in changed],
            "file_path": str(store.root / node.file_path),
        }
        typer.echo(json.dumps(out, indent=2))
    else:
        console.print(f"[green]Amended[/green] [bold]{node.id}[/bold] ({len(changed)} OKF nodes indexed)")


@app.command("rename-session")
def rename_session_cmd(
    session_id: Annotated[str, typer.Argument(help="Session ID to rename.")],
    title: Annotated[str, typer.Option("--title", "-t", help="New session title.")],
    as_json: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
) -> None:
    """Retitle a session and update the session link text in its turns."""
    _, store, db = _runtime(home)
    try:
        changed = store.rename_session(session_id, title)
    except (KeyError, ValueError) as exc:
        db.close()
        err_console.print(f"[red]Error:[/red] {exc.args[0]}")
        raise typer.Exit(1) from exc
    db.upsert_nodes(changed)
    db.close()

    if as_json:
        typer.echo(
            json.dumps(
                {"session_id": session_id, "title": changed[0].title, "indexed_nodes": [n.id for n in changed]},
                indent=2,
            )
        )
    else:
        console.print(
            f"[green]Renamed session[/green] [bold]{session_id}[/bold] — {changed[0].title} "
            f"({len(changed)} OKF nodes updated)"
        )


@app.command("recall")
def recall_cmd(
    query: Annotated[str, typer.Argument(help="Topic, question, keyword, or decision to search for.")],
    mode: Annotated[str, typer.Option("--mode", "-m", help="Search mode: hybrid, keyword, or semantic.")] = "hybrid",
    node_type: Annotated[list[str] | None, typer.Option("--type", "-t", help="Filter by node type (Session, Turn, Decision, Concept).")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s", help="Filter to a specific session ID.")] = None,
    workspace: Annotated[str | None, typer.Option("--workspace", "-w", help="Filter by workspace substring.")] = None,
    status: Annotated[str | None, typer.Option("--status", help="Filter by status (e.g. active, superseded).")] = None,
    since: Annotated[str | None, typer.Option("--since", help="Filter nodes created on/after ISO date (YYYY-MM-DD).")] = None,
    source: Annotated[str | None, typer.Option("--source", help="Only nodes citing this source id, tab_id, gid, node_id, or URL fragment.")] = None,
    limit: Annotated[int, typer.Option("--limit", "-n", help="Max results to return.")] = 8,
    hops: Annotated[int, typer.Option("--hops", help="Graph neighbor expansion depth (0 or 1).")] = 1,
    compact: Annotated[bool, typer.Option("--compact", help="Compact, ANSI-free, token-budgeted output designed for agent context.")] = False,
    max_tokens: Annotated[int, typer.Option("--max-tokens", help="Approximate token cap for --compact output (0 = unlimited).")] = 600,
    as_json: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
) -> None:
    """Search memory across all sessions using hybrid vector + FTS5 recall and graph context."""
    _, _, db = _runtime(home, read_only=True)
    parsed_types = _parse_node_types(node_type)
    results = db.search(
        query,
        mode=mode,
        node_types=parsed_types,
        session_id=session,
        workspace=workspace,
        status=status,
        since=since,
        source=source,
        limit=limit,
        hops=hops,
    )
    db.close()

    if as_json:
        typer.echo(json.dumps([r.model_dump() for r in results], indent=2))
        return

    if not results:
        if compact:
            typer.echo(f"No memories found matching '{query}'.")
        else:
            console.print(f"[dim]No memories found matching '{query}'.[/dim]")
        return

    if compact:
        used_tokens = 0
        emitted = 0
        for idx, res in enumerate(results, start=1):
            n = res.node
            block_lines = [f"{idx}. [{n.type.value}|{n.status}] {n.id} — {_clip(n.title, 110)}"]
            if n.description:
                block_lines.append(f"   Summary: {_clip(n.description, 180)}")
            why = n.extra.get("why") or n.extra.get("rationale")
            if why:
                block_lines.append(f"   Why: {_clip(str(why), 180)}")
            if sources := _sources_summary(n, shown=2, max_chars=60):
                block_lines.append(f"   Sources: {sources}")
            if res.neighbors:
                links_str = ", ".join(
                    f"{nb['relation']}->{nb['id']}({_clip(nb['title'], 28)})"
                    for nb in res.neighbors[:3]
                )
                block_lines.append(f"   Links: {links_str}")
            block = "\n".join(block_lines)
            block_tokens = _estimate_tokens(block)
            if max_tokens > 0 and emitted > 0 and used_tokens + block_tokens > max_tokens:
                remaining = len(results) - emitted
                typer.echo(
                    f"... (+{remaining} more omitted to stay within ~{max_tokens} tokens; "
                    "use 'revelio show <id>' for full details)"
                )
                break
            typer.echo(block)
            used_tokens += block_tokens
            emitted += 1
        return

    for idx, res in enumerate(results, start=1):
        n = res.node
        meta = f"[cyan]{n.type.value}[/cyan] • [dim]{n.id}[/dim] • status=[bold]{n.status}[/bold] • score={res.score:.4f}"
        body_lines = [meta]
        if n.description:
            body_lines.append(f"\n[bold]Summary:[/bold] {n.description}")
        why = n.extra.get("why") or n.extra.get("rationale")
        if why:
            body_lines.append(f"[bold]Why:[/bold] {why}")
        if sources := _sources_summary(n, shown=3, max_chars=80):
            body_lines.append(f"[bold]Sources:[/bold] {escape(sources)}")
        if res.neighbors:
            nb_str = ", ".join(f"{nb['relation']}→{nb['title']} ({nb['id']})" for nb in res.neighbors[:5])
            body_lines.append(f"[dim]Graph links: {nb_str}[/dim]")
        console.print(Panel("\n".join(body_lines), title=f"{idx}. {n.title}", border_style="blue"))


@app.command("context")
def context_cmd(
    workspace: Annotated[str | None, typer.Option("--workspace", "-w", help="Workspace path (defaults to cwd).")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s", help="Specific session ID.")] = None,
    limit: Annotated[int, typer.Option("--limit", "-n", help="Items per section.")] = 6,
    compact: Annotated[bool, typer.Option("--compact", help="Compact, ANSI-free, token-budgeted output for agent prompts.")] = False,
    max_tokens: Annotated[int, typer.Option("--max-tokens", help="Approximate token cap for --compact output (0 = unlimited).")] = 500,
    as_json: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
) -> None:
    """Print a concise briefing of active decisions, recent turns, and key concepts."""
    cfg, _, db = _runtime(home, read_only=True)
    ws = _resolve_workspace(workspace) if workspace is not None else str(Path.cwd().resolve())
    active_session = session or cfg.get_active_session(ws)

    decisions = db.list_nodes(
        node_type=NodeType.DECISION,
        workspace=ws if not session else None,
        session_id=session,
        status="active",
        limit=limit,
    )
    turns = db.list_nodes(
        node_type=NodeType.TURN,
        workspace=ws if not session else None,
        session_id=session,
        limit=limit,
    )
    concepts = db.list_nodes(
        node_type=NodeType.CONCEPT,
        workspace=ws if not session else None,
        limit=limit * 2,
    )
    db.close()

    if as_json:
        typer.echo(
            json.dumps(
                {
                    "workspace": ws,
                    "active_session": active_session,
                    "active_decisions": [d.model_dump() for d in decisions],
                    "recent_turns": [t.model_dump() for t in turns],
                    "concepts": [c.model_dump() for c in concepts],
                },
                indent=2,
            )
        )
        return

    if compact:
        lines: list[str] = [f"Workspace: {ws} | Active Session: {active_session or 'none'}"]
        lines.append("Active Decisions:")
        if decisions:
            for d in decisions:
                why = str(d.extra.get("rationale") or d.description)
                lines.append(f"  - {d.id}: {_clip(d.title, 90)} — {_clip(why, 140)}")
        else:
            lines.append("  (none)")
        lines.append("Recent Turns:")
        if turns:
            for t in turns:
                lines.append(
                    f"  - {t.id} [{t.created_at[:10]}]: {_clip(t.title, 80)} — {_clip(t.description, 120)}"
                )
        else:
            lines.append("  (none)")
        if concepts:
            lines.append("Concepts: " + ", ".join(c.title for c in concepts))

        used_tokens = 0
        for idx, line in enumerate(lines):
            t_cost = _estimate_tokens(line)
            if max_tokens > 0 and idx > 1 and used_tokens + t_cost > max_tokens:
                typer.echo(
                    f"... (trimmed at ~{max_tokens} tokens; use 'revelio recall' or 'revelio show <id>')"
                )
                break
            typer.echo(line)
            used_tokens += t_cost
        return

    console.print(f"[bold cyan]Context Briefing[/bold cyan] — [dim]{ws}[/dim]")
    if active_session:
        console.print(f"Active session: [bold]{active_session}[/bold]\n")

    dec_table = Table(title="Active Decisions", header_style="bold yellow")
    dec_table.add_column("ID", style="dim")
    dec_table.add_column("Decision", style="bold")
    dec_table.add_column("Rationale / Outcome")
    for d in decisions:
        dec_table.add_row(d.id, d.title, str(d.extra.get("rationale") or d.description)[:100])
    console.print(dec_table)

    trn_table = Table(title="Recent Turns", header_style="bold cyan")
    trn_table.add_column("ID", style="dim")
    trn_table.add_column("When", style="dim")
    trn_table.add_column("Title", style="bold")
    trn_table.add_column("Summary")
    for t in turns:
        trn_table.add_row(t.id, t.created_at[:16], t.title, t.description[:100])
    console.print(trn_table)


@app.command("show")
def show_cmd(
    node_id: Annotated[str, typer.Argument(help="Node ID (Session, Turn, Decision, or Concept).")],
    raw: Annotated[bool, typer.Option("--raw", help="Print the raw OKF v0.3 Markdown file.")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
) -> None:
    """Display full details and incoming/outgoing graph links for a single node."""
    _, store, db = _runtime(home, read_only=True)
    node = db.get_node(node_id)
    if not node:
        db.close()
        err_console.print(f"[red]Node not found:[/red] {node_id}")
        raise typer.Exit(1)
    edges = db.get_edges_for_node(node_id)
    raw_okf = store.read_raw(node_id) or ""
    db.close()

    if raw:
        typer.echo(raw_okf, nl=False)
        return
    if as_json:
        typer.echo(json.dumps({"node": node.model_dump(), "edges": edges, "raw_okf": raw_okf}, indent=2))
        return

    console.print(
        Panel(
            f"[bold]{node.title}[/bold]\n"
            f"[dim]id={node.id}  type={node.type.value}  status={node.status}  updated={node.updated_at}[/dim]\n\n"
            f"{node.body}",
            title=f"{node.type.value}: {node.id}",
            border_style="cyan",
        )
    )
    if edges["outgoing"] or edges["incoming"]:
        edge_table = Table(title="Graph Connections", header_style="bold magenta")
        edge_table.add_column("Dir")
        edge_table.add_column("Relation")
        edge_table.add_column("Peer ID", style="dim")
        edge_table.add_column("Type")
        edge_table.add_column("Title")
        for e in edges["outgoing"]:
            edge_table.add_row("→", e["relation"], e["id"], e["type"], e["title"])
        for e in edges["incoming"]:
            edge_table.add_row("←", e["relation"], e["id"], e["type"], e["title"])
        console.print(edge_table)


@app.command("sessions")
def sessions_cmd(
    workspace: Annotated[str | None, typer.Option("--workspace", "-w", help="Filter by workspace substring.")] = None,
    limit: Annotated[int, typer.Option("--limit", "-n", help="Max sessions to display.")] = 30,
    as_json: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
) -> None:
    """List recorded conversation sessions."""
    _, _, db = _runtime(home, read_only=True)
    sessions = db.list_nodes(node_type=NodeType.SESSION, workspace=workspace, limit=limit)
    db.close()

    if as_json:
        typer.echo(json.dumps([s.model_dump() for s in sessions], indent=2))
        return

    table = Table(title=f"Sessions ({len(sessions)})", header_style="bold cyan")
    table.add_column("Session ID", style="bold")
    table.add_column("Title")
    table.add_column("Workspace", style="dim")
    table.add_column("Updated", style="dim")
    for s in sessions:
        table.add_row(s.id, s.title, s.workspace, s.updated_at[:16])
    console.print(table)


@app.command("decisions")
def decisions_cmd(
    status: Annotated[str | None, typer.Option("--status", help="Filter by status (active, superseded).")] = None,
    workspace: Annotated[str | None, typer.Option("--workspace", "-w", help="Filter by workspace substring.")] = None,
    limit: Annotated[int, typer.Option("--limit", "-n", help="Max decisions to display.")] = 40,
    as_json: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
) -> None:
    """List recorded decisions and their rationale."""
    _, _, db = _runtime(home, read_only=True)
    decisions = db.list_nodes(
        node_type=NodeType.DECISION,
        status=status,
        workspace=workspace,
        limit=limit,
    )
    db.close()

    if as_json:
        typer.echo(json.dumps([d.model_dump() for d in decisions], indent=2))
        return

    table = Table(title=f"Decisions ({len(decisions)})", header_style="bold yellow")
    table.add_column("ID", style="dim")
    table.add_column("Status")
    table.add_column("Title", style="bold")
    table.add_column("Rationale")
    for d in decisions:
        col = "green" if d.status == "active" else "dim"
        table.add_row(
            d.id,
            f"[{col}]{d.status}[/{col}]",
            d.title,
            str(d.extra.get("rationale") or d.description)[:90],
        )
    console.print(table)


@app.command("graph")
def graph_cmd(
    node_id: Annotated[str | None, typer.Argument(help="Optional center node ID for neighborhood view.")] = None,
    hops: Annotated[int, typer.Option("--hops", help="Hops around node_id.")] = 1,
    workspace: Annotated[str | None, typer.Option("--workspace", "-w", help="Filter by workspace.")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s", help="Filter by session ID.")] = None,
    fmt: Annotated[str, typer.Option("--format", "-f", help="Output format: table, mermaid, or json.")] = "table",
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
) -> None:
    """Inspect or export the knowledge graph as a table, Mermaid flowchart, or JSON."""
    _, _, db = _runtime(home, read_only=True)
    if node_id:
        nodes, edges = db.get_neighborhood([node_id], hops=hops)
        graph_data = {
            "nodes": [n.model_dump() for n in nodes],
            "edges": [{"source": e.source_id, "target": e.target_id, "relation": e.relation} for e in edges],
        }
    else:
        graph_data = db.get_full_graph(workspace=workspace, session_id=session)
    db.close()

    if fmt == "json":
        typer.echo(json.dumps(graph_data, indent=2))
        return

    if fmt == "mermaid":
        lines = ["flowchart LR"]
        for n in graph_data["nodes"]:
            safe_id = n["id"].replace("-", "_")
            label = f"{n['type']}: {n['title']}".replace('"', "'")
            lines.append(f'    {safe_id}["{label}"]')
        for e in graph_data["edges"]:
            s = e["source"].replace("-", "_")
            t = e["target"].replace("-", "_")
            lines.append(f"    {s} -->|{e['relation']}| {t}")
        typer.echo("\n".join(lines))
        return

    table = Table(
        title=f"Graph ({len(graph_data['nodes'])} nodes, {len(graph_data['edges'])} edges)",
        header_style="bold magenta",
    )
    table.add_column("Source", style="cyan")
    table.add_column("Relation", style="bold")
    table.add_column("Target", style="green")
    for e in graph_data["edges"]:
        table.add_row(e["source"], e["relation"], e["target"])
    console.print(table)


@app.command("reindex")
def reindex_cmd(
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
) -> None:
    """Rebuild index.sqlite (nodes, edges, FTS5, and vector embeddings) from ~/.revelio/okf."""
    _, store, db = _runtime(home)
    store.refresh_index()
    stats = db.rebuild_from_okf(store)
    embedder_name = db.get_meta("embedder", db.embedder.name)
    db.close()
    console.print(
        f"[green]Reindexed OKF bundle:[/green] {stats['nodes']} nodes, "
        f"{stats['edges']} edges (embedder: [cyan]{embedder_name}[/cyan])"
    )


@app.command("validate")
def validate_cmd(
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
) -> None:
    """Validate OKF v0.3 conformance across ~/.revelio/okf."""
    cfg = load_config(home)
    store = OKFStore(cfg.okf_dir)
    issues = store.validate_bundle()
    errors = [i for i in issues if i.level == "error"]
    warnings = [i for i in issues if i.level != "error"]

    if not issues:
        console.print(f"[green]OKF v0.3 bundle valid![/green] ({store.root})")
        return

    for issue in issues:
        color = "red" if issue.level == "error" else "yellow"
        console.print(f"[{color}]{issue.level.upper()}[/{color}] {issue.path}: {issue.message}")

    console.print(f"\nSummary: {len(errors)} error(s), {len(warnings)} warning(s)")
    if errors:
        raise typer.Exit(1)


@app.command("status")
def status_cmd(
    as_json: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
) -> None:
    """Show OKF bundle statistics, vector DB embedder info, and managed agent targets."""
    cfg, store, db = _runtime(home, read_only=True)
    stats = db.get_stats()
    db.close()

    manifest = {"owned_files": [], "managed_blocks": []}
    if cfg.installed_manifest_path.exists():
        try:
            manifest = json.loads(cfg.installed_manifest_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    payload = {
        "version": __version__,
        "home_dir": str(cfg.home_dir),
        "okf_dir": str(store.root),
        "db_path": str(cfg.db_path),
        "stats": stats,
        "installed": manifest,
    }
    if as_json:
        typer.echo(json.dumps(payload, indent=2))
        return

    console.print(
        Panel(
            f"[bold]Revelio v{__version__}[/bold]\n"
            f"Home      : {cfg.home_dir}\n"
            f"OKF bundle: {store.root}\n"
            f"SQLite DB : {cfg.db_path}\n"
            f"Embedder  : [cyan]{stats['embedder']}[/cyan]\n"
            f"Graph     : {stats['total_nodes']} nodes "
            f"(Sessions={stats['counts']['Session']}, Turns={stats['counts']['Turn']}, "
            f"Decisions={stats['counts']['Decision']}, Concepts={stats['counts']['Concept']}), "
            f"{stats['edges']} edges",
            title="Revelio Status",
            border_style="cyan",
        )
    )

    owned = manifest.get("owned_files") or []
    managed = manifest.get("managed_blocks") or []
    if owned or managed:
        console.print("[bold]Managed Agent Installations:[/bold]")
        for p in owned:
            console.print(f"  [green]skill/rule[/green] {p}")
        for p in managed:
            console.print(f"  [yellow]AGENTS block[/yellow] {p}")
    else:
        console.print("[dim]No agent skills installed yet. Run 'revelio install' to configure agents.[/dim]")


@app.command("browse")
def browse_cmd(
    host: Annotated[str | None, typer.Option("--host", help="Bind host (default 127.0.0.1).")] = None,
    port: Annotated[int | None, typer.Option("--port", "-p", help="Bind port (default 7383).")] = None,
    no_open: Annotated[bool, typer.Option("--no-open", help="Do not automatically open the browser.")] = False,
    home: Annotated[Path | None, typer.Option("--home", help="Override Revelio home directory.")] = None,
) -> None:
    """Start the localhost Revelio web explorer to browse the graph, sessions, and search memories."""
    cfg = load_config(home)
    bind_host = host or cfg.browse_host
    bind_port = port or cfg.browse_port
    url = f"http://{bind_host}:{bind_port}"

    web_app = create_web_app(cfg)
    console.print(f"[bold cyan]Revelio Explorer[/bold cyan] running at [link={url}]{url}[/link]")
    console.print("[dim]Press Ctrl+C to stop.[/dim]")

    if not no_open:
        def _open_browser() -> None:
            time.sleep(0.7)
            webbrowser.open(url)

        threading.Thread(target=_open_browser, daemon=True).start()

    uvicorn.run(web_app, host=bind_host, port=bind_port, log_level="warning")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
