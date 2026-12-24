"""Tests for node sources, amend, exact-ID recall, and session rename."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from revelio.cli import app
from revelio.index.db import GraphIndexDB
from revelio.index.embedder import HashEmbedder
from revelio.models import AmendInput, SourceRef, TurnInput
from revelio.okf.store import OKFStore, parse_frontmatter, section_lines

runner = CliRunner()

FIGMA = {
    "kind": "figma_file",
    "title": "DF board",
    "id": "abc123",
    "node_id": "1340:2652",
    "url": "https://www.figma.com/design/abc123?node-id=1340-2652",
    "note": "current vs target",
}
DOC = {"kind": "google_doc", "title": "Onboarding doc", "id": "doc1", "tab_id": "t.0"}


def _store_and_db(tmp_path: Path) -> tuple[OKFStore, GraphIndexDB]:
    store = OKFStore(tmp_path / "okf")
    store.ensure_initialized()
    db = GraphIndexDB(tmp_path / "index.sqlite", embedder=HashEmbedder())
    db.connect()
    return store, db


def test_log_with_sources_writes_frontmatter_body_and_recall_line(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("REVELIO_EMBEDDER", "hash")
    home = tmp_path / ".revelio"
    payload = {
        "title": "Map DF figma board",
        "summary": "Mapped the current vs target data flow board.",
        "concepts": ["data-foundations"],
        "sources": [FIGMA, {"kind": "local_file", "title": "Notes"}],
        "zz": 1,
        "decisions": [{"title": "Track board by node id", "sources": [DOC], "qq": 2}],
    }
    res = runner.invoke(
        app,
        ["log", "--stdin", "--workspace", str(tmp_path), "--home", str(home), "--json"],
        input=json.dumps(payload),
    )
    assert res.exit_code == 0, res.output
    assert "unknown TurnInput key 'zz'" in res.stderr
    assert "unknown TurnInput key 'decisions[0].qq'" in res.stderr
    out = json.loads(res.stdout)

    fm, body = parse_frontmatter(Path(out["file_path"]).read_text(encoding="utf-8"))
    assert fm is not None
    assert fm["sources"][0] == FIGMA
    assert fm["sources"][1] == {"kind": "local_file", "title": "Notes"}
    assert section_lines(body, "## Sources") == [
        "- **DF board** (figma_file; id: `abc123`, node_id: `1340:2652`): "
        "https://www.figma.com/design/abc123?node-id=1340-2652 — current vs target",
        "- **Notes** (local_file)",
    ]
    assert body.index("## Sources") < body.index("## Links")

    dec_id = next(i for i in out["indexed_nodes"] if i.startswith("dec-"))
    dec_raw = (home / "okf" / "decisions" / f"{dec_id}.md").read_text(encoding="utf-8")
    assert "- **Onboarding doc** (google_doc; id: `doc1`, tab_id: `t.0`)" in dec_raw

    res = runner.invoke(app, ["recall", "Map DF figma board", "--compact", "--home", str(home)])
    assert res.exit_code == 0
    assert "   Sources: DF board; Notes" in res.stdout


def test_hand_patched_flow_mapping_sources_parse(tmp_path: Path) -> None:
    store, db = _store_and_db(tmp_path)
    (store.root / "turns" / "trn-hand.md").write_text(
        "---\n"
        "type: Turn\n"
        "id: trn-hand\n"
        "title: Hand patched\n"
        "sources:\n"
        '- {"kind": "google_sheet", "title": "Roadmap / Items", "id": "sheet1", "gid": 403747798, '
        '"url": "https://example.com/sheet1", "note": "rows"}\n'
        '- {"title": "missing kind"}\n'
        "---\n\n# Hand patched\n",
        encoding="utf-8",
    )
    node = store.read_node("trn-hand")
    assert node is not None
    refs = SourceRef.from_extra(node.extra)
    assert refs == [
        SourceRef(
            kind="google_sheet",
            title="Roadmap / Items",
            id="sheet1",
            gid="403747798",
            url="https://example.com/sheet1",
            note="rows",
        )
    ]
    db.close()


def test_amend_merges_sources_without_duplicating_sections(tmp_path: Path) -> None:
    store, db = _store_and_db(tmp_path)
    turn = store.record_turn(
        TurnInput(title="Read DF onboarding doc", summary="Read it.", sources=[SourceRef(**DOC)])
    )[0]

    for _ in range(2):
        changed = store.amend_node(
            turn.id,
            AmendInput(
                sources=[SourceRef(**DOC, note="dup"), SourceRef(**FIGMA)],
                tags=["df"],
                concepts=["Data Foundations"],
                note="Board cross-checked.",
            ),
        )
        db.upsert_nodes(changed)

    amended = store.read_node(turn.id)
    assert amended is not None
    assert [s["title"] for s in amended.extra["sources"]] == ["Onboarding doc", "DF board"]
    assert amended.body.count("## Sources") == 1
    assert amended.body.count("## Notes") == 1
    assert amended.body.count("## Links") == 1
    assert section_lines(amended.body, "## Notes") == ["Board cross-checked.", "", "Board cross-checked."]
    links = section_lines(amended.body, "## Links")
    assert links.count("- Concept: [Data Foundations](../concepts/con-data-foundations.md)") == 1
    assert amended.body.index("## Notes") < amended.body.index("## Sources") < amended.body.index("## Links")
    assert amended.tags == ["df"]
    assert any(link.target == "con-data-foundations" for link in amended.links)
    assert "Amended [Read DF onboarding doc]" in store.log_path.read_text(encoding="utf-8")
    assert not [i for i in store.validate_bundle() if i.level == "error"]

    with pytest.raises(KeyError):
        store.amend_node("trn-missing", AmendInput(note="x"))
    with pytest.raises(ValueError):
        store.amend_node(turn.id, AmendInput())
    db.close()


def test_amend_cli_and_unknown_id(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("REVELIO_EMBEDDER", "hash")
    home = tmp_path / ".revelio"
    res = runner.invoke(
        app,
        ["log", "--title", "Plain turn", "--workspace", str(tmp_path), "--home", str(home), "--json"],
    )
    turn_id = json.loads(res.stdout)["turn_id"]

    res = runner.invoke(
        app,
        ["amend", turn_id, "--stdin", "--tag", "df", "--home", str(home), "--json"],
        input=json.dumps({"sources": [FIGMA], "note": "added board"}),
    )
    assert res.exit_code == 0, res.output
    assert json.loads(res.stdout)["sources"] == 1

    res = runner.invoke(app, ["recall", "1340:2652", "--compact", "--home", str(home)])
    assert turn_id in res.stdout.splitlines()[0]

    res = runner.invoke(app, ["amend", "trn-missing", "--note", "x", "--home", str(home)])
    assert res.exit_code == 1
    assert "trn-missing" in res.stderr


@pytest.mark.parametrize(
    ("query", "expected_title"),
    [
        ("1340:2652", "Target board frame"),
        ("t.hwjfe0r9e4pe", "Strategy tab"),
        ("catalog/65", "Catalog sixty five"),
    ],
)
def test_exact_identifier_queries_rank_target_first(tmp_path: Path, query: str, expected_title: str) -> None:
    store, db = _store_and_db(tmp_path)
    turns = [
        ("Target board frame", "Figma frame node 1340:2652 holds the target state."),
        ("Frame 1340 has 2652 layers", "Frame 1340 and 2652 layers."),
        ("Tab t then hwjfe0r9e4pe", "Tab t then hwjfe0r9e4pe."),
        ("Catalog of 65 tables", "Catalog of 65 tables."),
        ("Strategy tab", "Doc tab t.hwjfe0r9e4pe covers the data strategy."),
        ("Catalog sixty five", "Ticket catalog/65 tracks metadata onboarding."),
    ]
    for title, summary in turns:
        db.upsert_nodes(store.record_turn(TurnInput(title=title, summary=summary)))

    hits = db.search(query, mode="hybrid", limit=5)
    assert hits[0].node.title == expected_title
    db.close()


def test_source_filter_restricts_results(tmp_path: Path) -> None:
    store, db = _store_and_db(tmp_path)
    db.upsert_nodes(store.record_turn(TurnInput(title="Board work", summary="board", sources=[SourceRef(**FIGMA)])))
    db.upsert_nodes(store.record_turn(TurnInput(title="Board other", summary="board")))

    hits = db.search("board", mode="hybrid", source="1340:2652", limit=5)
    assert [h.node.title for h in hits] == ["Board work"]
    assert db.search("board", mode="hybrid", source="figma.com/design/abc123", limit=5)[0].node.title == "Board work"
    db.close()


def test_source_citation_outranks_plain_mention(tmp_path: Path) -> None:
    store, db = _store_and_db(tmp_path)
    db.upsert_nodes(store.record_turn(TurnInput(title="Recall gaps", summary="Example query 1340:2652.")))
    db.upsert_nodes(
        store.record_turn(
            TurnInput(
                title="Data vault section",
                summary="The data vault describes the target platform. " * 8 + "Section 1340:2652.",
                sources=[SourceRef(**FIGMA)],
            )
        )
    )

    hits = db.search("1340:2652", mode="hybrid", limit=5)
    assert hits[0].node.title == "Data vault section"
    db.close()


def test_rename_session_updates_title_and_turn_links(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("REVELIO_EMBEDDER", "hash")
    home = tmp_path / ".revelio"
    res = runner.invoke(
        app,
        ["log", "--title", "First turn", "--session-title", "Figma blocked", "--workspace", str(tmp_path), "--home", str(home), "--json"],
    )
    session_id = json.loads(res.stdout)["session_id"]
    runner.invoke(app, ["log", "--title", "Second turn", "--workspace", str(tmp_path), "--home", str(home)])

    res = runner.invoke(
        app, ["rename-session", session_id, "--title", "Data Foundations onboarding", "--home", str(home), "--json"]
    )
    assert res.exit_code == 0, res.output
    out = json.loads(res.stdout)
    assert out["title"] == "Data Foundations onboarding"
    assert len(out["indexed_nodes"]) == 3

    store = OKFStore(home / "okf")
    session = store.read_node(session_id)
    assert session is not None
    assert session.title == "Data Foundations onboarding"
    assert session.body.startswith("# Data Foundations onboarding")
    turns = [n for n in store.iter_all_nodes() if n.session_id == session_id and n.id != session_id]
    assert len(turns) == 2
    assert all("- Session: [Data Foundations onboarding](" in t.body for t in turns)
    assert "Data Foundations onboarding" in store.index_path.read_text(encoding="utf-8")

    res = runner.invoke(app, ["sessions", "--json", "--home", str(home)])
    assert json.loads(res.stdout)[0]["title"] == "Data Foundations onboarding"

    res = runner.invoke(app, ["rename-session", "ses-missing", "--title", "x", "--home", str(home)])
    assert res.exit_code == 1
