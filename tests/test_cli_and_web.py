"""End-to-end tests for the Revelio CLI and FastAPI localhost explorer."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from revelio.cli import app
from revelio.config import load_config
from revelio.web.server import create_web_app

runner = CliRunner()


def test_cli_end_to_end_workflow(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("REVELIO_EMBEDDER", "hash")
    home = tmp_path / ".revelio"

    res = runner.invoke(app, ["help"])
    assert res.exit_code == 0
    assert "REVELIO" in res.stdout

    res = runner.invoke(app, ["help", "recall"])
    assert res.exit_code == 0
    assert "hybrid" in res.stdout.lower()

    res = runner.invoke(app, ["init", "--home", str(home)])
    assert res.exit_code == 0

    res = runner.invoke(
        app,
        [
            "start",
            "--title",
            "Checkout Service Debugging",
            "--goal",
            "Fix duplicate webhook charges",
            "--workspace",
            str(tmp_path),
            "--home",
            str(home),
            "--json",
        ],
    )
    assert res.exit_code == 0
    session_data = json.loads(res.stdout)
    session_id = session_data["id"]

    turn_payload = json.dumps(
        {
            "title": "Add idempotency key check on Stripe webhook handler",
            "user_intent": "Stop duplicate orders when Stripe retries webhooks",
            "summary": "Added unique index on stripe_event_id and early 200 return on duplicates.",
            "outcome": "Webhook handler is now safely idempotent.",
            "why": "Stripe delivers webhooks at-least-once; network retries caused duplicate inserts.",
            "files": ["src/payments/webhooks.py"],
            "concepts": ["stripe-webhooks", "idempotency"],
            "decisions": [
                {
                    "title": "Enforce webhook idempotency in Postgres unique constraint",
                    "rationale": "Atomic across concurrent workers unlike Redis TTL locks",
                    "alternatives": ["In-memory cache", "Redis SETNX"],
                    "outcome": "Added UNIQUE(stripe_event_id) constraint",
                    "concepts": ["stripe-webhooks", "idempotency"],
                }
            ],
        }
    )
    res = runner.invoke(
        app,
        ["log", "--stdin", "--workspace", str(tmp_path), "--home", str(home), "--json"],
        input=turn_payload,
    )
    assert res.exit_code == 0
    logged = json.loads(res.stdout)
    assert logged["session_id"] == session_id
    turn_id = logged["turn_id"]

    res = runner.invoke(
        app,
        ["recall", "duplicate stripe webhook", "--compact", "--max-tokens", "500", "--home", str(home)],
    )
    assert res.exit_code == 0
    assert "idempotency" in res.stdout.lower()

    # Tight token budget truncates gracefully rather than overflowing agent context
    tight = runner.invoke(
        app,
        ["recall", "duplicate stripe webhook", "--compact", "--max-tokens", "40", "--home", str(home)],
    )
    assert tight.exit_code == 0
    assert "omitted to stay within ~40 tokens" in tight.stdout

    res = runner.invoke(
        app,
        ["context", "--workspace", str(tmp_path), "--compact", "--max-tokens", "400", "--home", str(home)],
    )
    assert res.exit_code == 0
    assert "Stripe" in res.stdout or "idempotency" in res.stdout.lower()

    res = runner.invoke(app, ["show", turn_id, "--home", str(home)])
    assert res.exit_code == 0
    assert "idempotency" in res.stdout.lower()

    res = runner.invoke(app, ["graph", turn_id, "--format", "mermaid", "--home", str(home)])
    assert res.exit_code == 0
    assert "flowchart LR" in res.stdout

    res = runner.invoke(app, ["validate", "--home", str(home)])
    assert res.exit_code == 0

    res = runner.invoke(app, ["reindex", "--home", str(home)])
    assert res.exit_code == 0

    res = runner.invoke(app, ["status", "--home", str(home)])
    assert res.exit_code == 0
    assert "Revelio" in res.stdout


def test_web_explorer_api_and_static_ui(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("REVELIO_EMBEDDER", "hash")
    home = tmp_path / ".revelio"
    runner.invoke(app, ["init", "--home", str(home)])
    runner.invoke(
        app,
        [
            "log",
            "--title",
            "Design OKF web graph",
            "--summary",
            "Built FastAPI explorer with interactive force graph.",
            "--why",
            "Makes browsing past decisions effortless.",
            "--concept",
            "web-explorer",
            "--workspace",
            str(tmp_path),
            "--home",
            str(home),
        ],
    )

    cfg = load_config(home)
    web_app = create_web_app(cfg)
    client = TestClient(web_app)

    r_root = client.get("/")
    assert r_root.status_code == 200
    assert "Revelio" in r_root.text

    r_stats = client.get("/api/stats")
    assert r_stats.status_code == 200
    assert r_stats.json()["total_nodes"] >= 3

    r_graph = client.get("/api/graph")
    assert r_graph.status_code == 200
    graph = r_graph.json()
    assert len(graph["nodes"]) >= 3
    assert len(graph["edges"]) >= 2

    r_search = client.get("/api/search", params={"q": "FastAPI force graph", "mode": "hybrid"})
    assert r_search.status_code == 200
    hits = r_search.json()["results"]
    assert len(hits) >= 1

    first_id = hits[0]["node"]["id"]
    r_detail = client.get(f"/api/nodes/{first_id}")
    assert r_detail.status_code == 200
    assert "---" in r_detail.json()["raw_okf"]

    assert client.get("/api/sessions").status_code == 200
    assert client.get("/api/decisions").status_code == 200
    assert client.get("/api/log").status_code == 200


def test_read_only_commands_work_without_write_permissions(tmp_path: Path, monkeypatch) -> None:
    """Read-only commands must never mkdir or write to SQLite when ~/.revelio is read-only."""
    monkeypatch.setenv("REVELIO_EMBEDDER", "hash")

    # 1. Uninitialized non-existent home should succeed cleanly without creating directories
    missing_home = tmp_path / "does-not-exist"
    for cmd in (
        ["context", "--compact", "--home", str(missing_home)],
        ["recall", "anything", "--compact", "--home", str(missing_home)],
        ["sessions", "--home", str(missing_home)],
        ["decisions", "--home", str(missing_home)],
        ["status", "--home", str(missing_home)],
    ):
        res = runner.invoke(app, cmd)
        assert res.exit_code == 0, f"{cmd} failed: {res.stdout}"
    assert not missing_home.exists()

    # 2. Populated home locked strictly read-only (0555 dirs / 0444 files)
    home = tmp_path / "locked-revelio"
    res = runner.invoke(
        app,
        [
            "log",
            "--title",
            "Research nozzle clearances",
            "--summary",
            "Documented 0.2mm sliding clearance for 0.4mm nozzle.",
            "--why",
            "Prevents fused moving parts on Bambu P2S.",
            "--workspace",
            str(tmp_path),
            "--home",
            str(home),
            "--json",
        ],
    )
    assert res.exit_code == 0
    turn_id = json.loads(res.stdout)["turn_id"]

    # Lock every file and directory read-only
    all_paths = sorted(home.rglob("*"), key=lambda p: len(p.parts), reverse=True)
    for p in all_paths:
        p.chmod(0o555 if p.is_dir() else 0o444)
    home.chmod(0o555)

    try:
        for cmd in (
            ["context", "--workspace", str(tmp_path), "--compact", "--home", str(home)],
            ["recall", "nozzle clearance", "--compact", "--home", str(home)],
            ["show", turn_id, "--home", str(home)],
            ["sessions", "--home", str(home)],
            ["decisions", "--home", str(home)],
            ["graph", turn_id, "--home", str(home)],
            ["status", "--home", str(home)],
        ):
            r = runner.invoke(app, cmd)
            assert r.exit_code == 0, f"{cmd} failed under read-only home: {r.stdout}"
    finally:
        # Restore permissions so pytest tmp_path cleanup succeeds
        home.chmod(0o755)
        for p in sorted(home.rglob("*"), key=lambda p: len(p.parts)):
            p.chmod(0o755 if p.is_dir() else 0o644)

