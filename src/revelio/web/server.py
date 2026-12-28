"""FastAPI backend serving the Revelio localhost graph & search explorer."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from revelio.config import RevelioConfig
from revelio.index.db import GraphIndexDB
from revelio.index.embedder import create_embedder
from revelio.models import NodeType
from revelio.okf.store import OKFStore

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _parse_types(raw_types: str | None) -> list[NodeType] | None:
    if not raw_types:
        return None
    parsed: list[NodeType] = []
    for item in raw_types.split(","):
        cleaned = item.strip()
        if not cleaned:
            continue
        for nt in NodeType:
            if nt.value.lower() == cleaned.lower():
                parsed.append(nt)
                break
    return parsed or None


def create_web_app(config: RevelioConfig) -> FastAPI:
    """Create the FastAPI application bound to the given RevelioConfig."""
    app = FastAPI(title="Revelio Explorer", version="0.1.0")
    store = OKFStore(config.okf_dir)
    if not config.okf_dir.is_dir():
        store.ensure_initialized()
    embedder = create_embedder(model_name=config.embedding_model, dim=config.embedding_dim)
    try:
        db = GraphIndexDB(config.db_path, embedder=embedder, embedding_dim=config.embedding_dim)
        db.connect()
    except (OSError, sqlite3.OperationalError):
        db = GraphIndexDB(
            config.db_path,
            embedder=embedder,
            embedding_dim=config.embedding_dim,
            read_only=True,
        )
        db.connect()

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", response_class=HTMLResponse)
    def index_page() -> FileResponse:
        index_html = STATIC_DIR / "index.html"
        if not index_html.exists():
            raise HTTPException(status_code=404, detail="Static UI not found")
        return FileResponse(index_html)

    @app.get("/api/stats")
    def api_stats() -> dict[str, Any]:
        stats = db.get_stats()
        stats["okf_dir"] = str(config.okf_dir)
        stats["db_path"] = str(config.db_path)
        return stats

    @app.get("/api/graph")
    def api_graph(
        workspace: str | None = Query(default=None),
        session_id: str | None = Query(default=None),
        types: str | None = Query(default=None),
        q: str | None = Query(default=None),
        mode: str = Query(default="hybrid"),
        limit: int = Query(default=300, ge=1, le=1000),
    ) -> dict[str, Any]:
        parsed_types = _parse_types(types)
        graph = db.get_full_graph(
            workspace=workspace or None,
            session_id=session_id or None,
            node_types=parsed_types,
            limit=limit,
        )
        matched_ids: list[str] = []
        if q and q.strip():
            hits = db.search(
                q.strip(),
                mode=mode,
                node_types=parsed_types,
                session_id=session_id or None,
                workspace=workspace or None,
                limit=30,
                hops=0,
            )
            matched_ids = [h.node.id for h in hits]
        graph["matched_ids"] = matched_ids
        return graph

    @app.get("/api/search")
    def api_search(
        q: str = Query(default=""),
        mode: str = Query(default="hybrid"),
        types: str | None = Query(default=None),
        workspace: str | None = Query(default=None),
        session_id: str | None = Query(default=None),
        status: str | None = Query(default=None),
        limit: int = Query(default=20, ge=1, le=100),
        hops: int = Query(default=1, ge=0, le=2),
    ) -> dict[str, Any]:
        parsed_types = _parse_types(types)
        if not q.strip():
            nodes = db.list_nodes(
                node_type=parsed_types[0] if parsed_types and len(parsed_types) == 1 else None,
                session_id=session_id or None,
                workspace=workspace or None,
                status=status or None,
                limit=limit,
            )
            return {
                "query": q,
                "mode": mode,
                "results": [
                    {
                        "node": n.model_dump(),
                        "score": 1.0,
                        "vector_rank": None,
                        "fts_rank": None,
                        "snippet": n.description,
                        "neighbors": [],
                    }
                    for n in nodes
                ],
            }
        results = db.search(
            q.strip(),
            mode=mode,
            node_types=parsed_types,
            session_id=session_id or None,
            workspace=workspace or None,
            status=status or None,
            limit=limit,
            hops=hops,
        )
        return {
            "query": q,
            "mode": mode,
            "results": [r.model_dump() for r in results],
        }

    @app.get("/api/nodes/{node_id}")
    def api_node_detail(node_id: str) -> dict[str, Any]:
        node = db.get_node(node_id)
        if not node:
            raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found")
        edges = db.get_edges_for_node(node_id)
        raw_okf = store.read_raw(node_id) or ""
        return {
            "node": node.model_dump(),
            "edges": edges,
            "raw_okf": raw_okf,
        }

    @app.get("/api/sessions")
    def api_sessions(
        workspace: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        sessions = db.list_nodes(
            node_type=NodeType.SESSION,
            workspace=workspace or None,
            limit=limit,
        )
        enriched: list[dict[str, Any]] = []
        for ses in sessions:
            turns = db.list_nodes(node_type=NodeType.TURN, session_id=ses.id, limit=200)
            turns.sort(key=lambda t: t.created_at)
            decisions = db.list_nodes(node_type=NodeType.DECISION, session_id=ses.id, limit=100)
            decisions.sort(key=lambda d: d.created_at)
            enriched.append(
                {
                    "session": ses.model_dump(),
                    "turn_count": len(turns),
                    "decision_count": len(decisions),
                    "turns": [t.model_dump() for t in turns],
                    "decisions": [d.model_dump() for d in decisions],
                }
            )
        return {"sessions": enriched}

    @app.get("/api/decisions")
    def api_decisions(
        status: str | None = Query(default=None),
        workspace: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=300),
    ) -> dict[str, Any]:
        decisions = db.list_nodes(
            node_type=NodeType.DECISION,
            status=status or None,
            workspace=workspace or None,
            limit=limit,
        )
        return {"decisions": [d.model_dump() for d in decisions]}

    @app.get("/api/log")
    def api_log() -> dict[str, Any]:
        content = store.log_path.read_text(encoding="utf-8") if store.log_path.exists() else ""
        return {"log_markdown": content}

    return app
