"""Tests for SQLite + sqlite-vec + FTS5 hybrid search and graph indexing."""

from __future__ import annotations

from pathlib import Path

from revelio.index.db import GraphIndexDB
from revelio.index.embedder import HashEmbedder
from revelio.models import DecisionInput, NodeType, TurnInput
from revelio.okf.store import OKFStore


def _seed_store(tmp_path: Path) -> tuple[OKFStore, GraphIndexDB]:
    store = OKFStore(tmp_path / "okf")
    store.ensure_initialized()
    db = GraphIndexDB(tmp_path / "index.sqlite", embedder=HashEmbedder())
    db.connect()

    nodes1 = store.record_turn(
        TurnInput(
            session_id="ses-storage",
            session_title="Storage Architecture",
            title="Select SQLite with sqlite-vec for vector memory",
            user_intent="Need local offline vector search with zero external servers",
            summary="Evaluated LanceDB, Chroma, and sqlite-vec; chose sqlite-vec + FTS5 inside one SQLite file.",
            outcome="Single-file index.sqlite supports hybrid RRF search.",
            why="Zero daemon processes, atomic backups, and easy rebuild from OKF files.",
            workspace="/workspace/revelio",
            concepts=["sqlite-vec", "vector-search", "okf"],
            decisions=[
                DecisionInput(
                    title="Use sqlite-vec and FTS5 hybrid search",
                    rationale="Single local file with both cosine vectors and BM25 keyword search",
                    alternatives=["Chroma server", "Pinecone cloud"],
                    outcome="Adopted sqlite-vec + FTS5 with RRF fusion",
                    concepts=["sqlite-vec", "vector-search"],
                )
            ],
        )
    )
    db.upsert_nodes(nodes1)

    nodes2 = store.record_turn(
        TurnInput(
            session_id="ses-frontend",
            session_title="Explorer UI",
            title="Build Canvas force-directed graph explorer",
            user_intent="Visualize thoughts and decisions on localhost",
            summary="Implemented HTML5 Canvas physics layout with zero CDN dependencies.",
            outcome="revelio browse renders interactive graph offline.",
            why="Works reliably offline without requiring a Node build step.",
            workspace="/workspace/revelio",
            concepts=["web-ui", "graph-visualization"],
        )
    )
    db.upsert_nodes(nodes2)
    return store, db


def test_hybrid_keyword_and_semantic_search(tmp_path: Path) -> None:
    _, db = _seed_store(tmp_path)

    hybrid_hits = db.search("sqlite-vec hybrid RRF search", mode="hybrid", limit=5)
    assert len(hybrid_hits) >= 1
    top_ids = [h.node.id for h in hybrid_hits[:3]]
    assert any(i.startswith(("dec-", "trn-")) for i in top_ids)
    assert any("sqlite-vec" in h.node.title.lower() for h in hybrid_hits[:3])

    kw_hits = db.search("Canvas offline", mode="keyword", limit=5)
    assert len(kw_hits) >= 1
    assert "canvas" in kw_hits[0].node.title.lower()

    sem_hits = db.search("vector memory sqlite", mode="semantic", limit=5)
    assert len(sem_hits) >= 1

    dec_only = db.search("sqlite-vec", mode="hybrid", node_types=[NodeType.DECISION], limit=5)
    assert len(dec_only) == 1
    assert dec_only[0].node.type == NodeType.DECISION
    db.close()


def test_graph_neighborhood_and_full_rebuild_from_okf(tmp_path: Path) -> None:
    store, db = _seed_store(tmp_path)
    stats_before = db.get_stats()
    assert stats_before["total_nodes"] >= 7
    assert stats_before["edges"] >= 5

    # Expand 1-hop around the shared sqlite-vec concept
    nodes, edges = db.get_neighborhood(["con-sqlite-vec"], hops=1)
    node_types = {n.type for n in nodes}
    assert NodeType.CONCEPT in node_types
    assert NodeType.TURN in node_types or NodeType.DECISION in node_types
    assert len(edges) >= 2

    # Destroy DB and rebuild completely from OKF files
    db.close()
    (tmp_path / "index.sqlite").unlink()

    rebuilt_db = GraphIndexDB(tmp_path / "index.sqlite", embedder=HashEmbedder())
    rebuilt_stats = rebuilt_db.rebuild_from_okf(store)
    assert rebuilt_stats["nodes"] == stats_before["total_nodes"]
    assert rebuilt_stats["edges"] == stats_before["edges"]

    hits = rebuilt_db.search("sqlite-vec", mode="hybrid", limit=5)
    assert len(hits) >= 1
    rebuilt_db.close()
