"""Domain models for Revelio's OKF v0.3 knowledge graph."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError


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


class SourceRef(BaseModel):
    """External source (doc tab, sheet, design node, file) that a node was derived from."""

    model_config = ConfigDict(coerce_numbers_to_str=True)

    kind: str
    title: str
    id: str | None = None
    url: str | None = None
    tab_id: str | None = None
    gid: str | None = None
    node_id: str | None = None
    note: str | None = None

    @property
    def key(self) -> tuple[str | None, ...]:
        return (self.kind, self.id, self.tab_id, self.gid, self.node_id, self.url)

    @classmethod
    def from_extra(cls, extra: dict[str, Any]) -> list[SourceRef]:
        """Parse `sources` from node frontmatter extras, skipping malformed entries."""
        refs: list[SourceRef] = []
        for item in extra.get("sources") or []:
            try:
                refs.append(cls.model_validate(item))
            except ValidationError:
                continue
        return refs


def merge_sources(*groups: list[SourceRef]) -> list[SourceRef]:
    """Concatenate source lists, dropping later duplicates by `SourceRef.key`."""
    merged: dict[tuple[str | None, ...], SourceRef] = {}
    for group in groups:
        for ref in group:
            merged.setdefault(ref.key, ref)
    return list(merged.values())


def unknown_input_keys(model: type[BaseModel], data: Any, prefix: str = "") -> list[str]:
    """Return dotted paths of keys in `data` that `model` (or its nested models) ignores."""
    if not isinstance(data, dict):
        return []
    unknown: list[str] = []
    for key, value in data.items():
        path = f"{prefix}{key}"
        field = model.model_fields.get(key)
        if field is None:
            unknown.append(path)
            continue
        nested = next(
            (
                a
                for a in (field.annotation, *get_args(field.annotation))
                if isinstance(a, type) and issubclass(a, BaseModel)
            ),
            None,
        )
        if nested is None:
            continue
        if isinstance(value, list):
            for i, item in enumerate(value):
                unknown.extend(unknown_input_keys(nested, item, f"{path}[{i}]."))
        else:
            unknown.extend(unknown_input_keys(nested, value, f"{path}."))
    return unknown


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
    sources: list[SourceRef] = Field(default_factory=list)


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
    sources: list[SourceRef] = Field(default_factory=list)


class AmendInput(BaseModel):
    """Additive changes applied to an existing node via `revelio amend`."""

    sources: list[SourceRef] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    concepts: list[str] = Field(default_factory=list)
    note: str = ""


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
