"""Domain models for Revelio's OKF v0.3 knowledge graph."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class NodeType(StrEnum):
    SESSION = "Session"
    TURN = "Turn"
    DECISION = "Decision"
    CONCEPT = "Concept"


class EdgeRelation(StrEnum):
    IN_SESSION = "IN_SESSION"
    FOLLOWS = "FOLLOWS"
    DECIDED = "DECIDED"
    CAUSED = "CAUSED"
    SUPERSEDES = "SUPERSEDES"
    RELATES_TO = "RELATES_TO"
    TOUCHES = "TOUCHES"


class LinkRef(BaseModel):
    """Directed edge reference stored in YAML frontmatter."""

    relation: str
    target: str


class GraphNode(BaseModel):
    """Canonical representation of an OKF concept file as a graph node."""

    id: str
    type: NodeType
    title: str
    description: str = ""
    body: str = ""
    session_id: str | None = None
    workspace: str = ""
    agent: str = "agent"
    status: str = "active"
    tags: list[str] = Field(default_factory=list)
    links: list[LinkRef] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)
    file_path: str = ""
    content_hash: str = ""


class GraphEdge(BaseModel):
    """Directed typed edge between two GraphNodes."""

    source_id: str
    target_id: str
    relation: str


class DecisionInput(BaseModel):
    """Input schema for creating a Decision node (standalone or inside a Turn)."""

    title: str
    rationale: str = ""
    alternatives: list[str] = Field(default_factory=list)
    outcome: str = ""
    status: str = "active"
    supersedes: str | None = None
    concepts: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class TurnInput(BaseModel):
    """Structured turn summary submitted by an agent via CLI or JSON stdin."""

    session_id: str | None = None
    session_title: str | None = None
    title: str
    user_intent: str = ""
    summary: str = ""
    outcome: str = ""
    why: str = ""
    workspace: str = ""
    agent: str = "agent"
    files: list[str] = Field(default_factory=list)
    concepts: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    parent_turn_id: str | None = None
    caused_by: list[str] = Field(default_factory=list)
    decisions: list[DecisionInput] = Field(default_factory=list)


class SearchResult(BaseModel):
    """Single ranked hit from Revelio hybrid/keyword/semantic recall."""

    node: GraphNode
    score: float
    vector_rank: int | None = None
    fts_rank: int | None = None
    snippet: str = ""
    neighbors: list[dict[str, str]] = Field(default_factory=list)


class ValidationIssue(BaseModel):
    """Single OKF conformance issue detected by `revelio validate`."""

    path: str
    level: str = "error"  # "error" or "warning"
    message: str
