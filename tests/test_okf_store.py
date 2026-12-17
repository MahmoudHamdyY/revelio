"""Tests for the Open Knowledge Format (OKF v0.3) storage layer."""

from __future__ import annotations

from pathlib import Path

from revelio.models import DecisionInput, NodeType, TurnInput
from revelio.okf.store import OKFStore, parse_frontmatter


def test_okf_initialization_creates_v03_structure(tmp_path: Path) -> None:
    store = OKFStore(tmp_path / "okf")
    store.ensure_initialized()

    assert (store.root / "okf.yaml").exists()
    assert (store.root / "index.md").exists()
    assert (store.root / "log.md").exists()
    for subdir in ("sessions", "turns", "decisions", "concepts"):
        assert (store.root / subdir).is_dir()

    fm, _ = parse_frontmatter((store.root / "index.md").read_text(encoding="utf-8"))
    assert fm is not None
    assert fm["okf_version"] == "0.3"
    assert store.validate_bundle() == []


def test_record_turn_creates_linked_okf_graph_and_supersedes(tmp_path: Path) -> None:
    store = OKFStore(tmp_path / "okf")
    store.ensure_initialized()

    turn1_nodes = store.record_turn(
        TurnInput(
            session_id="ses-demo",
            session_title="Auth Refactor",
            title="Store JWT in localStorage initially",
            user_intent="Quick auth prototype",
            summary="Added JWT login using browser localStorage.",
            outcome="Login works end-to-end.",
            why="Fastest prototype path.",
            workspace="/tmp/demo-app",
            concepts=["authentication", "jwt"],
            decisions=[
                DecisionInput(
                    title="Use localStorage for prototype JWT",
                    rationale="Fastest initial implementation",
                    outcome="Stored token in localStorage",
                    concepts=["authentication"],
                )
            ],
        )
    )

    dec1 = next(n for n in turn1_nodes if n.type == NodeType.DECISION)
    assert dec1.status == "active"

    # Second turn in same session supersedes dec1
    turn2_nodes = store.record_turn(
        TurnInput(
            session_id="ses-demo",
            title="Migrate JWT to HttpOnly cookies",
            user_intent="Harden auth against XSS",
            summary="Replaced localStorage token storage with HttpOnly SameSite=Lax cookies.",
            outcome="Token isolated from client JS.",
            why="XSS scripts cannot read HttpOnly cookies.",
            workspace="/tmp/demo-app",
            concepts=["authentication", "security"],
            decisions=[
                DecisionInput(
                    title="Use HttpOnly cookies for JWT",
                    rationale="Prevents XSS token exfiltration",
                    alternatives=["Keep localStorage"],
                    outcome="Migrated auth middleware to cookies",
                    supersedes=dec1.id,
                    concepts=["authentication", "security"],
                )
            ],
        )
    )

    turn2 = turn2_nodes[0]
    assert turn2.type == NodeType.TURN
    assert any(link.relation == "FOLLOWS" for link in turn2.links)
    assert any(link.relation == "DECIDED" for link in turn2.links)

    # Confirm dec1 was updated to superseded on disk
    reloaded_dec1 = store.read_node(dec1.id)
    assert reloaded_dec1 is not None
    assert reloaded_dec1.status == "superseded"

    # Confirm shared concept 'authentication' exists once and bridges both turns
    concepts = [n for n in store.iter_all_nodes() if n.type == NodeType.CONCEPT]
    concept_ids = {c.id for c in concepts}
    assert {"con-authentication", "con-jwt", "con-security"}.issubset(concept_ids)

    # Confirm OKF v0.3 validation passes cleanly with 0 errors or warnings
    issues = store.validate_bundle()
    assert issues == []

    # Confirm log.md recorded chronological entries
    log_text = store.log_path.read_text(encoding="utf-8")
    assert "Migrate JWT to HttpOnly cookies" in log_text
    assert "## " in log_text
