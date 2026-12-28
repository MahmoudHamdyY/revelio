"""SQLite + sqlite-vec + FTS5 hybrid search and graph index."""

from __future__ import annotations

import json
import re
import sqlite3
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np
import sqlite_vec

from revelio.config import DEFAULT_EMBEDDING_DIM
from revelio.index.embedder import Embedder
from revelio.models import GraphEdge, GraphNode, LinkRef, NodeType, SearchResult, SourceRef
from revelio.okf.store import OKFStore

_FTS_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+")
_RRF_K = 60.0
_SOURCE_CITATION_BOOST = 1.1
_ID_EDGE_PUNCT = ".,;!?()[]{}<>\"'`"


def _sanitize_fts_query(query: str) -> str:
    """Turn arbitrary user input into a safe FTS5 MATCH expression.

    Punctuation-joined tokens (`1340:2652`, `catalog/65`, `DAF-4`) stay together as an exact
    phrase so identifiers match adjacent index tokens instead of scattering into broad OR terms.
    """
    parts: list[str] = []
    for chunk in query.split():
        tokens = _FTS_TOKEN_RE.findall(chunk)
        if len(tokens) > 1:
            parts.append(f'"{" ".join(tokens)}"')
        elif tokens and len(tokens[0]) > 1:
            parts.append(f'"{tokens[0]}"*')
    # OR keeps multi-word natural queries recalling smoothly while BM25 ranks
    # documents matching more terms highest.
    return " OR ".join(parts[:16])


def _has_source(extra_json: str, source: str) -> bool:
    for ref in SourceRef.from_extra(json.loads(extra_json or "{}")):
        if source in (ref.id, ref.tab_id, ref.gid, ref.node_id) or (ref.url and source in ref.url):
            return True
    return False


def _cites_identifier(extra_json: str, identifiers: set[str]) -> bool:
    return any(
        identifiers & {ref.id, ref.tab_id, ref.gid, ref.node_id}
        for ref in SourceRef.from_extra(json.loads(extra_json or "{}"))
    )


def _node_embedding_text(node: GraphNode) -> str:
    """Assemble the semantic representation embedded into sqlite-vec."""
    parts = [
        f"{node.type.value}: {node.title}",
        node.description,
        " ".join(node.tags),
        node.body[:2400],
    ]
    return "\n".join(p for p in parts if p).strip()


def _serialize_vec(vec: np.ndarray) -> bytes:
    return sqlite_vec.serialize_float32(vec.astype(np.float32).tolist())


class GraphIndexDB:
    """Derived SQLite index combining relational graph, FTS5 BM25, and sqlite-vec."""

    def __init__(
        self,
        db_path: Path,
        embedder: Embedder,
        embedding_dim: int = DEFAULT_EMBEDDING_DIM,
        read_only: bool = False,
    ) -> None:
        self.db_path = db_path.resolve()
        self.embedder = embedder
        self.embedding_dim = embedding_dim
        self.read_only = read_only
        self._conn: sqlite3.Connection | None = None

    def _open_readonly(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            conn = sqlite3.connect(":memory:", check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.enable_load_extension(True)
            sqlite_vec.load(conn)
            conn.enable_load_extension(False)
            self._conn = conn
            self._init_schema()
            return conn

        wal_path = self.db_path.with_name(self.db_path.name + "-wal")
        uris = (
            [
                f"file:{self.db_path.as_posix()}?mode=ro",
                f"file:{self.db_path.as_posix()}?mode=ro&immutable=1",
            ]
            if wal_path.exists()
            else [f"file:{self.db_path.as_posix()}?mode=ro&immutable=1"]
        )
        last_err: Exception | None = None
        for uri in uris:
            conn: sqlite3.Connection | None = None
            try:
                conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
                conn.row_factory = sqlite3.Row
                conn.enable_load_extension(True)
                sqlite_vec.load(conn)
                conn.enable_load_extension(False)
                # Probe readability immediately so WAL/shm sandbox denials fall back cleanly.
                conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
                self._conn = conn
                return conn
            except sqlite3.OperationalError as exc:
                last_err = exc
                if conn is not None:
                    conn.close()
        assert last_err is not None
        raise last_err

    def connect(self) -> sqlite3.Connection:
        if self._conn is not None:
            return self._conn
        if self.read_only:
            return self._open_readonly()
        if not self.db_path.parent.is_dir():
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        # DELETE journal mode keeps index.sqlite self-contained without lingering -wal/-shm
        # files, allowing sandboxed read-only queries to read the latest state with zero writes.
        conn.execute("PRAGMA journal_mode=DELETE;")
        conn.execute("PRAGMA foreign_keys=OFF;")
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)
        self._conn = conn
        self._init_schema()
        return conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _init_schema(self) -> None:
        assert self._conn is not None
        self._conn.executescript(
            f"""
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS nodes (
                row_id INTEGER PRIMARY KEY AUTOINCREMENT,
                id TEXT UNIQUE NOT NULL,
                type TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                body TEXT NOT NULL DEFAULT '',
                session_id TEXT,
                workspace TEXT NOT NULL DEFAULT '',
                agent TEXT NOT NULL DEFAULT 'agent',
                status TEXT NOT NULL DEFAULT 'active',
                tags_json TEXT NOT NULL DEFAULT '[]',
                extra_json TEXT NOT NULL DEFAULT '{{}}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                file_path TEXT NOT NULL DEFAULT '',
                content_hash TEXT NOT NULL DEFAULT ''
            );

            CREATE INDEX IF NOT EXISTS idx_nodes_type ON nodes(type);
            CREATE INDEX IF NOT EXISTS idx_nodes_session ON nodes(session_id);
            CREATE INDEX IF NOT EXISTS idx_nodes_workspace ON nodes(workspace);
            CREATE INDEX IF NOT EXISTS idx_nodes_updated ON nodes(updated_at DESC);

            CREATE TABLE IF NOT EXISTS edges (
                source_id TEXT NOT NULL,
                target_id TEXT NOT NULL,
                relation TEXT NOT NULL,
                PRIMARY KEY (source_id, target_id, relation)
            );

            CREATE INDEX IF NOT EXISTS idx_edges_source ON edges(source_id);
            CREATE INDEX IF NOT EXISTS idx_edges_target ON edges(target_id);

            CREATE VIRTUAL TABLE IF NOT EXISTS nodes_fts USING fts5(
                title,
                description,
                body,
                tags,
                tokenize='porter unicode61'
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS nodes_vec USING vec0(
                embedding float[{self.embedding_dim}] distance_metric=cosine
            );
            """
        )
        self._conn.commit()

    def _set_meta(self, key: str, value: str) -> None:
        conn = self.connect()
        conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def get_meta(self, key: str, default: str = "") -> str:
        conn = self.connect()
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else default

    def upsert_nodes(self, nodes: list[GraphNode]) -> int:
        """Embed and upsert a batch of OKF GraphNodes and their outgoing edges."""
        if not nodes:
            return 0
        conn = self.connect()
        texts = [_node_embedding_text(n) for n in nodes]
        vectors = self.embedder.embed(texts)

        for node, vec in zip(nodes, vectors, strict=True):
            existing = conn.execute(
                "SELECT row_id FROM nodes WHERE id = ?", (node.id,)
            ).fetchone()
            tags_json = json.dumps(node.tags, ensure_ascii=False)
            extra_json = json.dumps(node.extra, ensure_ascii=False)
            tags_text = " ".join(node.tags)

            if existing:
                row_id = int(existing["row_id"])
                conn.execute(
                    """
                    UPDATE nodes SET
                        type = ?, title = ?, description = ?, body = ?,
                        session_id = ?, workspace = ?, agent = ?, status = ?,
                        tags_json = ?, extra_json = ?, created_at = ?, updated_at = ?,
                        file_path = ?, content_hash = ?
                    WHERE row_id = ?
                    """,
                    (
                        node.type.value,
                        node.title,
                        node.description,
                        node.body,
                        node.session_id,
                        node.workspace,
                        node.agent,
                        node.status,
                        tags_json,
                        extra_json,
                        node.created_at,
                        node.updated_at,
                        node.file_path,
                        node.content_hash,
                        row_id,
                    ),
                )
                conn.execute("DELETE FROM nodes_fts WHERE rowid = ?", (row_id,))
                conn.execute("DELETE FROM nodes_vec WHERE rowid = ?", (row_id,))
            else:
                cur = conn.execute(
                    """
                    INSERT INTO nodes (
                        id, type, title, description, body,
                        session_id, workspace, agent, status,
                        tags_json, extra_json, created_at, updated_at,
                        file_path, content_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        node.id,
                        node.type.value,
                        node.title,
                        node.description,
                        node.body,
                        node.session_id,
                        node.workspace,
                        node.agent,
                        node.status,
                        tags_json,
                        extra_json,
                        node.created_at,
                        node.updated_at,
                        node.file_path,
                        node.content_hash,
                    ),
                )
                assert cur.lastrowid is not None
                row_id = int(cur.lastrowid)

            conn.execute(
                "INSERT INTO nodes_fts(rowid, title, description, body, tags) VALUES (?, ?, ?, ?, ?)",
                (row_id, node.title, node.description, node.body, tags_text),
            )
            conn.execute(
                "INSERT INTO nodes_vec(rowid, embedding) VALUES (?, ?)",
                (row_id, _serialize_vec(vec)),
            )

            # Replace outgoing edges for this node
            conn.execute("DELETE FROM edges WHERE source_id = ?", (node.id,))
            for link in node.links:
                if link.target and link.target != node.id:
                    conn.execute(
                        "INSERT OR IGNORE INTO edges(source_id, target_id, relation) VALUES (?, ?, ?)",
                        (node.id, link.target, link.relation),
                    )

        self._set_meta("embedder", self.embedder.name)
        conn.commit()
        return len(nodes)

    def rebuild_from_okf(self, store: OKFStore) -> dict[str, int]:
        """Completely rebuild nodes, edges, FTS5, and sqlite-vec from the OKF bundle."""
        conn = self.connect()
        conn.execute("DELETE FROM edges")
        conn.execute("DELETE FROM nodes_fts")
        conn.execute("DELETE FROM nodes_vec")
        conn.execute("DELETE FROM nodes")
        conn.commit()

        nodes = store.iter_all_nodes()
        indexed = self.upsert_nodes(nodes)
        edge_count = int(conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0])
        return {"nodes": indexed, "edges": edge_count}

    # ------------------------------------------------------------------
    # Row hydration & queries
    # ------------------------------------------------------------------

    def _row_to_node(self, row: sqlite3.Row, include_links: bool = False) -> GraphNode:
        links: list[LinkRef] = []
        if include_links:
            conn = self.connect()
            edge_rows = conn.execute(
                "SELECT relation, target_id FROM edges WHERE source_id = ?",
                (row["id"],),
            ).fetchall()
            links = [LinkRef(relation=r["relation"], target=r["target_id"]) for r in edge_rows]

        return GraphNode(
            id=row["id"],
            type=NodeType(row["type"]),
            title=row["title"],
            description=row["description"],
            body=row["body"],
            session_id=row["session_id"],
            workspace=row["workspace"],
            agent=row["agent"],
            status=row["status"],
            tags=json.loads(row["tags_json"] or "[]"),
            links=links,
            extra=json.loads(row["extra_json"] or "{}"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            file_path=row["file_path"],
            content_hash=row["content_hash"],
        )

    def get_node(self, node_id: str) -> GraphNode | None:
        conn = self.connect()
        row = conn.execute("SELECT * FROM nodes WHERE id = ?", (node_id,)).fetchone()
        return self._row_to_node(row, include_links=True) if row else None

    def list_nodes(
        self,
        *,
        node_type: NodeType | None = None,
        session_id: str | None = None,
        workspace: str | None = None,
        status: str | None = None,
        limit: int = 50,
    ) -> list[GraphNode]:
        conn = self.connect()
        clauses: list[str] = []
        params: list[Any] = []
        if node_type is not None:
            clauses.append("type = ?")
            params.append(node_type.value)
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)
        if workspace:
            clauses.append("workspace LIKE ?")
            params.append(f"%{workspace}%")
        if status:
            clauses.append("status = ?")
            params.append(status)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM nodes {where_sql} ORDER BY updated_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(sql, params).fetchall()
        return [self._row_to_node(r, include_links=True) for r in rows]

    def get_edges_for_node(self, node_id: str) -> dict[str, list[dict[str, str]]]:
        """Return outgoing and incoming edges enriched with neighbor titles & types."""
        conn = self.connect()
        outgoing_rows = conn.execute(
            """
            SELECT e.relation, e.target_id AS peer_id, n.title, n.type, n.status
            FROM edges e
            LEFT JOIN nodes n ON n.id = e.target_id
            WHERE e.source_id = ?
            """,
            (node_id,),
        ).fetchall()
        incoming_rows = conn.execute(
            """
            SELECT e.relation, e.source_id AS peer_id, n.title, n.type, n.status
            FROM edges e
            LEFT JOIN nodes n ON n.id = e.source_id
            WHERE e.target_id = ?
            """,
            (node_id,),
        ).fetchall()
        return {
            "outgoing": [
                {
                    "direction": "outgoing",
                    "relation": r["relation"],
                    "id": r["peer_id"],
                    "title": r["title"] or r["peer_id"],
                    "type": r["type"] or "Unknown",
                    "status": r["status"] or "",
                }
                for r in outgoing_rows
            ],
            "incoming": [
                {
                    "direction": "incoming",
                    "relation": r["relation"],
                    "id": r["peer_id"],
                    "title": r["title"] or r["peer_id"],
                    "type": r["type"] or "Unknown",
                    "status": r["status"] or "",
                }
                for r in incoming_rows
            ],
        }

    def get_neighborhood(
        self, seed_ids: list[str], hops: int = 1, max_nodes: int = 40
    ) -> tuple[list[GraphNode], list[GraphEdge]]:
        """BFS expand N hops around seed_ids across both incoming and outgoing edges."""
        conn = self.connect()
        visited: set[str] = set()
        queue: deque[tuple[str, int]] = deque((sid, 0) for sid in seed_ids if sid)
        collected_edges: set[tuple[str, str, str]] = set()

        while queue and len(visited) < max_nodes:
            curr, depth = queue.popleft()
            if curr in visited:
                continue
            visited.add(curr)
            if depth >= hops:
                continue
            rows = conn.execute(
                "SELECT source_id, target_id, relation FROM edges WHERE source_id = ? OR target_id = ?",
                (curr, curr),
            ).fetchall()
            for r in rows:
                s, t, rel = r["source_id"], r["target_id"], r["relation"]
                collected_edges.add((s, t, rel))
                nxt = t if s == curr else s
                if nxt not in visited and len(visited) + len(queue) < max_nodes:
                    queue.append((nxt, depth + 1))

        if not visited:
            return [], []

        placeholders = ",".join("?" for _ in visited)
        node_rows = conn.execute(
            f"SELECT * FROM nodes WHERE id IN ({placeholders})",
            list(visited),
        ).fetchall()
        nodes = [self._row_to_node(r) for r in node_rows]
        valid_ids = {n.id for n in nodes}
        edges = [
            GraphEdge(source_id=s, target_id=t, relation=rel)
            for (s, t, rel) in sorted(collected_edges)
            if s in valid_ids and t in valid_ids
        ]
        return nodes, edges

    def _matches_filters(
        self,
        row: sqlite3.Row,
        *,
        node_types: list[NodeType] | None = None,
        session_id: str | None = None,
        workspace: str | None = None,
        status: str | None = None,
        since: str | None = None,
        source: str | None = None,
    ) -> bool:
        if node_types and row["type"] not in {t.value for t in node_types}:
            return False
        if session_id and row["session_id"] != session_id and row["id"] != session_id:
            return False
        if workspace and workspace.lower() not in (row["workspace"] or "").lower():
            return False
        if status and row["status"] != status:
            return False
        if since and (row["created_at"] or "") < since:
            return False
        if source and not _has_source(row["extra_json"], source):
            return False
        return True

    def search(
        self,
        query: str,
        *,
        mode: str = "hybrid",
        node_types: list[NodeType] | None = None,
        session_id: str | None = None,
        workspace: str | None = None,
        status: str | None = None,
        since: str | None = None,
        source: str | None = None,
        limit: int = 10,
        hops: int = 1,
    ) -> list[SearchResult]:
        """Hybrid (sqlite-vec + FTS5 RRF), keyword-only, or semantic-only search."""
        conn = self.connect()
        total_nodes = int(conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0])
        if total_nodes == 0:
            return []

        # Source filtering happens after retrieval, so widen retrieval to every node.
        fetch_k = total_nodes if source else min(max(limit * 6, 40), total_nodes)
        vec_ranks: dict[int, int] = {}
        fts_ranks: dict[int, int] = {}
        fts_snippets: dict[int, str] = {}
        identifiers = {chunk.strip(_ID_EDGE_PUNCT) for chunk in query.split()} - {""}

        if mode in {"hybrid", "semantic"} and query.strip():
            q_vec = self.embedder.embed_one(query)
            vec_rows = conn.execute(
                """
                SELECT rowid, distance
                FROM nodes_vec
                WHERE embedding MATCH ?
                  AND k = ?
                ORDER BY distance
                """,
                (_serialize_vec(q_vec), fetch_k),
            ).fetchall()
            for rank, vr in enumerate(vec_rows, start=1):
                vec_ranks[int(vr["rowid"])] = rank

        if mode in {"hybrid", "keyword"} and query.strip():
            fts_expr = _sanitize_fts_query(query)
            if fts_expr:
                try:
                    fts_rows = conn.execute(
                        """
                        SELECT
                            rowid,
                            bm25(nodes_fts, 4.0, 2.5, 1.0, 2.0) AS rank_score,
                            snippet(nodes_fts, 2, '[', ']', '...', 18) AS snip
                        FROM nodes_fts
                        WHERE nodes_fts MATCH ?
                        ORDER BY rank_score
                        LIMIT ?
                        """,
                        (fts_expr, fetch_k),
                    ).fetchall()
                    for rank, fr in enumerate(fts_rows, start=1):
                        rid = int(fr["rowid"])
                        fts_ranks[rid] = rank
                        fts_snippets[rid] = str(fr["snip"] or "")
                except sqlite3.OperationalError:
                    pass

        candidate_rowids = set(vec_ranks.keys()) | set(fts_ranks.keys())
        if not candidate_rowids:
            return []

        placeholders = ",".join("?" for _ in candidate_rowids)
        rows = conn.execute(
            f"SELECT * FROM nodes WHERE row_id IN ({placeholders})",
            list(candidate_rowids),
        ).fetchall()

        scored: list[SearchResult] = []
        for row in rows:
            if not self._matches_filters(
                row,
                node_types=node_types,
                session_id=session_id,
                workspace=workspace,
                status=status,
                since=since,
                source=source,
            ):
                continue
            rid = int(row["row_id"])
            v_rank = vec_ranks.get(rid)
            f_rank = fts_ranks.get(rid)

            if mode == "semantic" and v_rank is not None:
                score = 1.0 / (_RRF_K + v_rank)
            elif mode == "keyword" and f_rank is not None:
                score = 1.0 / (_RRF_K + f_rank)
            else:
                score = 0.0
                if v_rank is not None:
                    score += 1.0 / (_RRF_K + v_rank)
                if f_rank is not None:
                    score += 1.2 / (_RRF_K + f_rank)

            # Citing the queried identifier as a source beats merely mentioning it in text.
            if identifiers and _cites_identifier(row["extra_json"], identifiers):
                score *= _SOURCE_CITATION_BOOST

            # Slight recency/active decision boost so active decisions surface cleanly
            if row["type"] == NodeType.DECISION.value and row["status"] == "active":
                score *= 1.08

            node = self._row_to_node(row, include_links=True)
            neighbors: list[dict[str, str]] = []
            if hops > 0:
                edge_info = self.get_edges_for_node(node.id)
                neighbors = (edge_info["outgoing"] + edge_info["incoming"])[:8]

            snippet = fts_snippets.get(rid) or node.description or node.body[:180].replace("\n", " ")
            scored.append(
                SearchResult(
                    node=node,
                    score=round(score, 6),
                    vector_rank=v_rank,
                    fts_rank=f_rank,
                    snippet=snippet,
                    neighbors=neighbors,
                )
            )

        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:limit]

    def get_full_graph(
        self,
        *,
        workspace: str | None = None,
        session_id: str | None = None,
        node_types: list[NodeType] | None = None,
        limit: int = 300,
    ) -> dict[str, Any]:
        """Return nodes and edges formatted for visualization and graph export."""
        conn = self.connect()
        clauses: list[str] = []
        params: list[Any] = []
        if workspace:
            clauses.append("workspace LIKE ?")
            params.append(f"%{workspace}%")
        if session_id:
            clauses.append("(session_id = ? OR id = ?)")
            params.extend([session_id, session_id])
        if node_types:
            ph = ",".join("?" for _ in node_types)
            clauses.append(f"type IN ({ph})")
            params.extend([t.value for t in node_types])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"SELECT * FROM nodes {where_sql} ORDER BY updated_at DESC LIMIT ?",
            [*params, limit],
        ).fetchall()

        nodes = [self._row_to_node(r) for r in rows]
        node_ids = {n.id for n in nodes}

        edges: list[dict[str, str]] = []
        if node_ids:
            ph = ",".join("?" for _ in node_ids)
            id_list = list(node_ids)
            edge_rows = conn.execute(
                f"SELECT source_id, target_id, relation FROM edges WHERE source_id IN ({ph}) AND target_id IN ({ph})",
                [*id_list, *id_list],
            ).fetchall()
            edges = [
                {
                    "source": r["source_id"],
                    "target": r["target_id"],
                    "relation": r["relation"],
                }
                for r in edge_rows
            ]

        return {
            "nodes": [
                {
                    "id": n.id,
                    "type": n.type.value,
                    "title": n.title,
                    "description": n.description,
                    "session_id": n.session_id,
                    "workspace": n.workspace,
                    "agent": n.agent,
                    "status": n.status,
                    "tags": n.tags,
                    "created_at": n.created_at,
                    "updated_at": n.updated_at,
                }
                for n in nodes
            ],
            "edges": edges,
        }

    def get_stats(self) -> dict[str, Any]:
        """Return aggregate counts, distinct workspaces, and active embedder info."""
        conn = self.connect()
        counts = {t.value: 0 for t in NodeType}
        for row in conn.execute("SELECT type, COUNT(*) AS cnt FROM nodes GROUP BY type").fetchall():
            counts[row["type"]] = int(row["cnt"])
        edge_count = int(conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0])
        ws_rows = conn.execute(
            "SELECT DISTINCT workspace FROM nodes WHERE workspace != '' ORDER BY workspace"
        ).fetchall()
        return {
            "total_nodes": sum(counts.values()),
            "counts": counts,
            "edges": edge_count,
            "workspaces": [r["workspace"] for r in ws_rows],
            "embedder": self.get_meta("embedder", self.embedder.name),
        }
