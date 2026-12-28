"""Open Knowledge Format (OKF v0.3) storage, serialization, and validation."""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from revelio.models import (
    AmendInput,
    DecisionInput,
    EdgeRelation,
    GraphNode,
    LinkRef,
    NodeType,
    SourceRef,
    TurnInput,
    ValidationIssue,
    merge_sources,
    utc_now_iso,
)

OKF_VERSION = "0.3"

TYPE_TO_DIR: dict[NodeType, str] = {
    NodeType.SESSION: "sessions",
    NodeType.TURN: "turns",
    NodeType.DECISION: "decisions",
    NodeType.CONCEPT: "concepts",
}

RESERVED_ROOT_FILES = {"index.md", "log.md", "okf.yaml"}

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.DOTALL)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


def slugify(text: str, max_len: int = 44) -> str:
    """Convert arbitrary text into a clean ASCII kebab-case slug."""
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    if not cleaned:
        cleaned = "untitled"
    return cleaned[:max_len].rstrip("-") or "untitled"


def make_node_id(node_type: NodeType, title: str) -> str:
    """Generate a readable, collision-resistant ID for an OKF node."""
    slug = slugify(title, max_len=36)
    if node_type == NodeType.CONCEPT:
        return f"con-{slug}"
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    suffix = secrets.token_hex(2)
    prefix = {
        NodeType.SESSION: "ses",
        NodeType.TURN: "trn",
        NodeType.DECISION: "dec",
    }[node_type]
    return f"{prefix}-{stamp}-{suffix}-{slug}"


def compute_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def parse_frontmatter(raw: str) -> tuple[dict[str, Any] | None, str]:
    """Parse YAML frontmatter and markdown body from an OKF file."""
    match = _FRONTMATTER_RE.match(raw)
    if not match:
        return None, raw
    fm_raw, body = match.group(1), match.group(2)
    try:
        loaded = yaml.safe_load(fm_raw)
    except yaml.YAMLError:
        return None, raw
    if not isinstance(loaded, dict):
        return None, raw
    return loaded, body.lstrip("\n")


def render_okf_markdown(frontmatter: dict[str, Any], body: str) -> str:
    """Render an OKF v0.3 document with YAML frontmatter + Markdown body."""
    fm_yaml = yaml.safe_dump(frontmatter, sort_keys=False, allow_unicode=True).strip()
    clean_body = body.strip()
    return f"---\n{fm_yaml}\n---\n\n{clean_body}\n"


def source_lines(sources: list[SourceRef]) -> list[str]:
    """Render `## Sources` bullet lines for a node body."""
    lines: list[str] = []
    for ref in sources:
        ids = ", ".join(
            f"{name}: `{value}`"
            for name in ("id", "tab_id", "gid", "node_id")
            if (value := getattr(ref, name))
        )
        line = f"- **{ref.title}** ({f'{ref.kind}; {ids}' if ids else ref.kind})"
        if ref.url:
            line += f": {ref.url}"
        if ref.note:
            line += f" — {ref.note}"
        lines.append(line)
    return lines


def sources_extra(sources: list[SourceRef]) -> list[dict[str, str]]:
    return [ref.model_dump(exclude_none=True) for ref in sources]


def _section_bounds(lines: list[str], heading: str) -> tuple[int, int] | None:
    if heading not in lines:
        return None
    start = lines.index(heading)
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    return start, end


def section_lines(body: str, heading: str) -> list[str]:
    """Return the content lines under a `## ` heading, without surrounding blank lines."""
    lines = body.split("\n")
    bounds = _section_bounds(lines, heading)
    if not bounds:
        return []
    content = lines[bounds[0] + 1 : bounds[1]]
    while content and not content[0].strip():
        content.pop(0)
    while content and not content[-1].strip():
        content.pop()
    return content


def replace_section(
    body: str, heading: str, content: list[str], before: tuple[str, ...] = ()
) -> str:
    """Replace a `## ` section in place, or insert it before the first `before` heading (else append)."""
    lines = body.rstrip("\n").split("\n")
    block = [heading, "", *content, ""]
    bounds = _section_bounds(lines, heading)
    if bounds:
        start, end = bounds
    else:
        start = next((i for i, line in enumerate(lines) if line in before), len(lines))
        end = start
        if start == len(lines) and lines[-1].strip():
            block.insert(0, "")
    lines[start:end] = block
    return "\n".join(lines).strip()


class OKFStore:
    """Manages an Open Knowledge Format (OKF v0.3) directory bundle."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    @property
    def manifest_path(self) -> Path:
        return self.root / "okf.yaml"

    @property
    def index_path(self) -> Path:
        return self.root / "index.md"

    @property
    def log_path(self) -> Path:
        return self.root / "log.md"

    def ensure_initialized(self) -> None:
        """Create the OKF v0.3 directory layout and reserved files if missing."""
        if not self.root.is_dir():
            self.root.mkdir(parents=True, exist_ok=True)
        for subdir in TYPE_TO_DIR.values():
            sub_path = self.root / subdir
            if not sub_path.is_dir():
                sub_path.mkdir(parents=True, exist_ok=True)

        if not self.manifest_path.exists():
            manifest = {
                "name": "revelio-memory",
                "okf_version": OKF_VERSION,
                "description": "Local AI agent session, turn, decision, and concept knowledge graph managed by Revelio.",
                "created_at": utc_now_iso(),
                "collections": list(TYPE_TO_DIR.values()),
            }
            self.manifest_path.write_text(
                yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True),
                encoding="utf-8",
            )

        if not self.log_path.exists():
            self.log_path.write_text(
                "# Revelio Chronological Log\n\n"
                "Append-only timeline of sessions, turns, and decisions recorded in OKF v0.3.\n",
                encoding="utf-8",
            )

        if not self.index_path.exists():
            self.refresh_index()

    def path_for_node(self, node_type: NodeType, node_id: str) -> Path:
        return self.root / TYPE_TO_DIR[node_type] / f"{node_id}.md"

    def relative_link(self, from_path: Path, to_path: Path) -> str:
        """Return POSIX relative Markdown path from one OKF file to another."""
        from_dir = from_path.parent
        rel = Path(
            *[".."] * len(from_dir.relative_to(self.root).parts),
            *to_path.relative_to(self.root).parts,
        )
        return rel.as_posix()

    def find_node_path(self, node_id: str) -> Path | None:
        for subdir in TYPE_TO_DIR.values():
            candidate = self.root / subdir / f"{node_id}.md"
            if candidate.exists():
                return candidate
        return None

    def read_node(self, node_id: str) -> GraphNode | None:
        path = self.find_node_path(node_id)
        if not path:
            return None
        return self.parse_file(path)

    def read_raw(self, node_id: str) -> str | None:
        path = self.find_node_path(node_id)
        if not path:
            return None
        return path.read_text(encoding="utf-8")

    def parse_file(self, path: Path) -> GraphNode | None:
        raw = path.read_text(encoding="utf-8")
        fm, body = parse_frontmatter(raw)
        if not fm or "type" not in fm:
            return None
        raw_type = str(fm["type"])
        try:
            node_type = NodeType(raw_type)
        except ValueError:
            return None

        node_id = str(fm.get("id") or path.stem)
        title = str(fm.get("title") or node_id)
        description = str(fm.get("description") or "")
        status = str(fm.get("status") or "active")
        workspace = str(fm.get("workspace") or "")
        session_id = fm.get("session_id")
        generated = fm.get("generated") if isinstance(fm.get("generated"), dict) else {}
        agent = str(fm.get("agent") or generated.get("by") or "agent")
        created_at = str(fm.get("created_at") or generated.get("at") or utc_now_iso())
        updated_at = str(fm.get("updated_at") or created_at)
        tags = [str(t) for t in (fm.get("tags") or []) if str(t).strip()]

        links: list[LinkRef] = []
        for item in fm.get("links") or []:
            if isinstance(item, dict) and item.get("relation") and item.get("target"):
                links.append(LinkRef(relation=str(item["relation"]), target=str(item["target"])))

        known_keys = {
            "id",
            "type",
            "title",
            "description",
            "status",
            "workspace",
            "session_id",
            "agent",
            "generated",
            "created_at",
            "updated_at",
            "tags",
            "links",
        }
        extra = {k: v for k, v in fm.items() if k not in known_keys}

        return GraphNode(
            id=node_id,
            type=node_type,
            title=title,
            description=description,
            body=body.strip(),
            session_id=str(session_id) if session_id else None,
            workspace=workspace,
            agent=agent,
            status=status,
            tags=tags,
            links=links,
            extra=extra,
            created_at=created_at,
            updated_at=updated_at,
            file_path=path.relative_to(self.root).as_posix(),
            content_hash=compute_hash(raw),
        )

    def write_node(self, node: GraphNode) -> GraphNode:
        """Write a GraphNode as an OKF v0.3 Markdown file."""
        self.ensure_initialized()
        path = self.path_for_node(node.type, node.id)

        # Deduplicate links cleanly while preserving order
        seen: set[tuple[str, str]] = set()
        unique_links: list[dict[str, str]] = []
        for link in node.links:
            key = (link.relation, link.target)
            if key not in seen and link.target != node.id:
                seen.add(key)
                unique_links.append({"relation": link.relation, "target": link.target})

        frontmatter: dict[str, Any] = {
            "type": node.type.value,
            "id": node.id,
            "title": node.title,
            "description": node.description,
            "status": node.status,
            "tags": sorted(set(node.tags)),
            "workspace": node.workspace,
            "generated": {
                "by": node.agent,
                "at": node.created_at,
            },
            "updated_at": node.updated_at,
        }
        if node.session_id:
            frontmatter["session_id"] = node.session_id
        if unique_links:
            frontmatter["links"] = unique_links
        for k, v in node.extra.items():
            if v is not None and v != [] and v != "":
                frontmatter[k] = v

        raw = render_okf_markdown(frontmatter, node.body)
        path.write_text(raw, encoding="utf-8")

        node.file_path = path.relative_to(self.root).as_posix()
        node.content_hash = compute_hash(raw)
        return node

    def iter_all_nodes(self) -> list[GraphNode]:
        """Load every valid OKF node from sessions/, turns/, decisions/, concepts/."""
        if not self.root.exists():
            return []
        nodes: list[GraphNode] = []
        for subdir in TYPE_TO_DIR.values():
            folder = self.root / subdir
            if not folder.exists():
                continue
            for md_file in sorted(folder.glob("*.md")):
                parsed = self.parse_file(md_file)
                if parsed:
                    nodes.append(parsed)
        return nodes

    # ------------------------------------------------------------------
    # High-level OKF authoring helpers
    # ------------------------------------------------------------------

    def create_or_get_session(
        self,
        *,
        session_id: str | None = None,
        title: str | None = None,
        goal: str = "",
        workspace: str = "",
        agent: str = "agent",
        tags: list[str] | None = None,
    ) -> GraphNode:
        """Create a new Session OKF file or return the existing one."""
        self.ensure_initialized()
        if session_id:
            existing = self.read_node(session_id)
            if existing and existing.type == NodeType.SESSION:
                return existing

        resolved_title = title or (f"Session {session_id}" if session_id else "Working Session")
        resolved_id = session_id or make_node_id(NodeType.SESSION, resolved_title)
        now = utc_now_iso()
        body_lines = [f"# {resolved_title}", ""]
        if goal:
            body_lines.extend(["## Goal", "", goal, ""])
        if workspace:
            body_lines.extend([f"- **Workspace:** `{workspace}`", f"- **Agent:** `{agent}`", ""])

        node = GraphNode(
            id=resolved_id,
            type=NodeType.SESSION,
            title=resolved_title,
            description=goal or f"Conversation session in {workspace or 'local workspace'}",
            body="\n".join(body_lines).strip(),
            session_id=resolved_id,
            workspace=workspace,
            agent=agent,
            status="active",
            tags=tags or [],
            created_at=now,
            updated_at=now,
            extra={"goal": goal} if goal else {},
        )
        saved = self.write_node(node)
        self.append_log(f"Started session [{saved.title}]({saved.file_path}) (`{saved.id}`)")
        return saved

    def upsert_concept(
        self,
        name: str,
        *,
        workspace: str = "",
        agent: str = "agent",
        description: str = "",
    ) -> GraphNode:
        """Create or update a cross-session Concept node."""
        self.ensure_initialized()
        clean_name = name.strip()
        concept_id = make_node_id(NodeType.CONCEPT, clean_name)
        existing = self.read_node(concept_id)
        if existing:
            existing.updated_at = utc_now_iso()
            if description and not existing.description:
                existing.description = description
            return self.write_node(existing)

        now = utc_now_iso()
        desc = description or f"Recurring topic, module, or entity: {clean_name}."
        body = f"# {clean_name}\n\n{desc}\n"
        node = GraphNode(
            id=concept_id,
            type=NodeType.CONCEPT,
            title=clean_name,
            description=desc,
            body=body,
            workspace=workspace,
            agent=agent,
            status="active",
            tags=[slugify(clean_name, max_len=24)],
            created_at=now,
            updated_at=now,
        )
        return self.write_node(node)

    def create_decision(
        self,
        decision: DecisionInput,
        *,
        session_id: str | None = None,
        workspace: str = "",
        agent: str = "agent",
        source_turn_id: str | None = None,
    ) -> tuple[GraphNode, list[GraphNode]]:
        """Write a Decision OKF node, upsert linked concepts, and mark superseded decisions."""
        self.ensure_initialized()
        now = utc_now_iso()
        dec_id = make_node_id(NodeType.DECISION, decision.title)
        dec_path = self.path_for_node(NodeType.DECISION, dec_id)

        links: list[LinkRef] = []
        md_links: list[str] = []
        touched_nodes: list[GraphNode] = []

        if session_id:
            links.append(LinkRef(relation=EdgeRelation.IN_SESSION.value, target=session_id))
            ses_path = self.path_for_node(NodeType.SESSION, session_id)
            if ses_path.exists():
                md_links.append(
                    f"- Session: [{session_id}]({self.relative_link(dec_path, ses_path)})"
                )

        if decision.supersedes:
            links.append(
                LinkRef(relation=EdgeRelation.SUPERSEDES.value, target=decision.supersedes)
            )
            old_dec = self.read_node(decision.supersedes)
            if old_dec:
                old_dec.status = "superseded"
                old_dec.updated_at = now
                touched_nodes.append(self.write_node(old_dec))
                old_path = self.path_for_node(old_dec.type, old_dec.id)
                md_links.append(
                    f"- Supersedes: [{old_dec.title}]({self.relative_link(dec_path, old_path)})"
                )

        for concept_name in decision.concepts:
            if not concept_name.strip():
                continue
            concept_node = self.upsert_concept(
                concept_name,
                workspace=workspace,
                agent=agent,
            )
            touched_nodes.append(concept_node)
            links.append(LinkRef(relation=EdgeRelation.RELATES_TO.value, target=concept_node.id))
            c_path = self.path_for_node(NodeType.CONCEPT, concept_node.id)
            md_links.append(
                f"- Concept: [{concept_node.title}]({self.relative_link(dec_path, c_path)})"
            )

        body_parts = [f"# {decision.title}", ""]
        if decision.outcome:
            body_parts.extend(["## Outcome", "", decision.outcome, ""])
        if decision.rationale:
            body_parts.extend(["## Why (Rationale)", "", decision.rationale, ""])
        if decision.alternatives:
            body_parts.append("## Alternatives Considered")
            body_parts.append("")
            for alt in decision.alternatives:
                body_parts.append(f"- {alt}")
            body_parts.append("")
        if decision.sources:
            body_parts.extend(["## Sources", "", *source_lines(decision.sources), ""])
        if md_links:
            body_parts.append("## Links")
            body_parts.append("")
            body_parts.extend(md_links)
            body_parts.append("")

        desc = decision.outcome or decision.rationale or decision.title
        dec_node = GraphNode(
            id=dec_id,
            type=NodeType.DECISION,
            title=decision.title,
            description=desc[:280],
            body="\n".join(body_parts).strip(),
            session_id=session_id,
            workspace=workspace,
            agent=agent,
            status=decision.status or "active",
            tags=decision.tags,
            links=links,
            extra={
                "rationale": decision.rationale,
                "alternatives": decision.alternatives,
                "outcome": decision.outcome,
                "supersedes": decision.supersedes,
                "source_turn_id": source_turn_id,
                "sources": sources_extra(decision.sources),
            },
            created_at=now,
            updated_at=now,
        )
        saved_dec = self.write_node(dec_node)
        self.append_log(f"Decision: [{saved_dec.title}]({saved_dec.file_path}) (`{saved_dec.id}`)")
        return saved_dec, touched_nodes

    def record_turn(self, turn_input: TurnInput) -> list[GraphNode]:
        """Persist a full Turn + Session + Decisions + Concepts into OKF v0.3.

        Returns all newly written or modified GraphNodes so the caller can index them.
        """
        self.ensure_initialized()
        now = utc_now_iso()
        changed_nodes: list[GraphNode] = []

        session_node = self.create_or_get_session(
            session_id=turn_input.session_id,
            title=turn_input.session_title or turn_input.title,
            goal=turn_input.user_intent,
            workspace=turn_input.workspace,
            agent=turn_input.agent,
            tags=turn_input.tags,
        )
        changed_nodes.append(session_node)

        # Auto-chain to the most recent turn in this session if parent_turn_id wasn't specified
        parent_turn_id = turn_input.parent_turn_id
        if not parent_turn_id:
            session_turns = [
                n
                for n in self.iter_all_nodes()
                if n.type == NodeType.TURN and n.session_id == session_node.id
            ]
            if session_turns:
                session_turns.sort(key=lambda n: n.created_at)
                parent_turn_id = session_turns[-1].id

        turn_id = make_node_id(NodeType.TURN, turn_input.title)
        turn_path = self.path_for_node(NodeType.TURN, turn_id)

        links: list[LinkRef] = [
            LinkRef(relation=EdgeRelation.IN_SESSION.value, target=session_node.id)
        ]
        md_links: list[str] = [
            f"- Session: [{session_node.title}]({self.relative_link(turn_path, self.path_for_node(NodeType.SESSION, session_node.id))})"
        ]

        if parent_turn_id and parent_turn_id != turn_id:
            links.append(LinkRef(relation=EdgeRelation.FOLLOWS.value, target=parent_turn_id))
            parent_node = self.read_node(parent_turn_id)
            if parent_node:
                p_path = self.path_for_node(parent_node.type, parent_node.id)
                md_links.append(
                    f"- Follows: [{parent_node.title}]({self.relative_link(turn_path, p_path)})"
                )

        for cause_id in turn_input.caused_by:
            if cause_id and cause_id != turn_id:
                links.append(LinkRef(relation=EdgeRelation.CAUSED.value, target=cause_id))
                c_node = self.read_node(cause_id)
                if c_node:
                    c_path = self.path_for_node(c_node.type, c_node.id)
                    md_links.append(
                        f"- Caused by: [{c_node.title}]({self.relative_link(turn_path, c_path)})"
                    )

        # Upsert concepts linked to this turn
        for concept_name in turn_input.concepts:
            if not concept_name.strip():
                continue
            c_node = self.upsert_concept(
                concept_name,
                workspace=turn_input.workspace,
                agent=turn_input.agent,
            )
            changed_nodes.append(c_node)
            links.append(LinkRef(relation=EdgeRelation.RELATES_TO.value, target=c_node.id))
            c_path = self.path_for_node(NodeType.CONCEPT, c_node.id)
            md_links.append(
                f"- Concept: [{c_node.title}]({self.relative_link(turn_path, c_path)})"
            )

        # Create decisions spawned by this turn
        for dec_in in turn_input.decisions:
            dec_node, extra_nodes = self.create_decision(
                dec_in,
                session_id=session_node.id,
                workspace=turn_input.workspace,
                agent=turn_input.agent,
                source_turn_id=turn_id,
            )
            changed_nodes.append(dec_node)
            changed_nodes.extend(extra_nodes)
            links.append(LinkRef(relation=EdgeRelation.DECIDED.value, target=dec_node.id))
            d_path = self.path_for_node(NodeType.DECISION, dec_node.id)
            md_links.append(
                f"- Decision: [{dec_node.title}]({self.relative_link(turn_path, d_path)})"
            )

        body_parts = [f"# {turn_input.title}", ""]
        if turn_input.user_intent:
            body_parts.extend(["## User Intent", "", turn_input.user_intent, ""])
        if turn_input.summary:
            body_parts.extend(["## What Happened", "", turn_input.summary, ""])
        if turn_input.outcome:
            body_parts.extend(["## Outcome", "", turn_input.outcome, ""])
        if turn_input.why:
            body_parts.extend(["## Why", "", turn_input.why, ""])
        if turn_input.files:
            body_parts.append("## Files Touched")
            body_parts.append("")
            for f in turn_input.files:
                body_parts.append(f"- `{f}`")
            body_parts.append("")
        if turn_input.sources:
            body_parts.extend(["## Sources", "", *source_lines(turn_input.sources), ""])
        if md_links:
            body_parts.append("## Links")
            body_parts.append("")
            body_parts.extend(md_links)
            body_parts.append("")

        desc = turn_input.summary or turn_input.outcome or turn_input.user_intent or turn_input.title
        turn_node = GraphNode(
            id=turn_id,
            type=NodeType.TURN,
            title=turn_input.title,
            description=desc[:280],
            body="\n".join(body_parts).strip(),
            session_id=session_node.id,
            workspace=turn_input.workspace,
            agent=turn_input.agent,
            status="recorded",
            tags=turn_input.tags,
            links=links,
            extra={
                "user_intent": turn_input.user_intent,
                "outcome": turn_input.outcome,
                "why": turn_input.why,
                "files": turn_input.files,
                "sources": sources_extra(turn_input.sources),
            },
            created_at=now,
            updated_at=now,
        )
        saved_turn = self.write_node(turn_node)
        changed_nodes.insert(0, saved_turn)

        # Update session timestamp
        session_node.updated_at = now
        self.write_node(session_node)

        self.append_log(
            f"Turn: [{saved_turn.title}]({saved_turn.file_path}) in session `{session_node.id}`"
        )
        self.refresh_index()

        # Deduplicate changed_nodes by id (keeping latest)
        dedup: dict[str, GraphNode] = {}
        for n in changed_nodes:
            dedup[n.id] = n
        return list(dedup.values())

    def amend_node(self, node_id: str, amend: AmendInput) -> list[GraphNode]:
        """Merge sources, tags, concepts, and a note into an existing node.

        Returns the amended node first, followed by any upserted concepts.
        """
        node = self.read_node(node_id)
        if not node:
            raise KeyError(f"No node with id '{node_id}' in {self.root}")
        note = amend.note.strip()
        concepts = [c.strip() for c in amend.concepts if c.strip()]
        if not (amend.sources or amend.tags or concepts or note):
            raise ValueError("Nothing to amend: provide sources, tags, concepts, or note.")

        path = self.path_for_node(node.type, node.id)
        body = node.body
        changed: list[GraphNode] = []

        if note:
            notes = section_lines(body, "## Notes")
            body = replace_section(
                body,
                "## Notes",
                [*notes, "", note] if notes else [note],
                before=("## Sources", "## Links"),
            )

        if amend.sources:
            sources = merge_sources(SourceRef.from_extra(node.extra), amend.sources)
            node.extra["sources"] = sources_extra(sources)
            body = replace_section(body, "## Sources", source_lines(sources), before=("## Links",))

        if concepts:
            link_lines = section_lines(body, "## Links")
            for name in concepts:
                c_node = self.upsert_concept(name, workspace=node.workspace, agent=node.agent)
                changed.append(c_node)
                node.links.append(LinkRef(relation=EdgeRelation.RELATES_TO.value, target=c_node.id))
                c_path = self.path_for_node(NodeType.CONCEPT, c_node.id)
                line = f"- Concept: [{c_node.title}]({self.relative_link(path, c_path)})"
                if line not in link_lines:
                    link_lines.append(line)
            body = replace_section(body, "## Links", link_lines)

        node.tags = list(dict.fromkeys([*node.tags, *(t for t in amend.tags if t.strip())]))
        node.body = body
        node.updated_at = utc_now_iso()
        saved = self.write_node(node)
        self.append_log(f"Amended [{saved.title}]({saved.file_path}) (`{saved.id}`)")
        self.refresh_index()
        return [saved, *changed]

    def rename_session(self, session_id: str, title: str) -> list[GraphNode]:
        """Retitle a Session and the `- Session:` link text in its member nodes.

        Returns the session first, followed by every member node whose body changed.
        """
        session = self.read_node(session_id)
        if not session or session.type != NodeType.SESSION:
            raise KeyError(f"No session with id '{session_id}' in {self.root}")
        new_title = title.strip()
        if not new_title:
            raise ValueError("Session title must not be empty.")

        old_title = session.title
        lines = session.body.split("\n")
        if lines and lines[0].startswith("# "):
            lines[0] = f"# {new_title}"
        else:
            lines[:0] = [f"# {new_title}", ""]
        session.title = new_title
        session.body = "\n".join(lines)
        session.updated_at = utc_now_iso()
        changed = [self.write_node(session)]

        old_link, new_link = f"- Session: [{old_title}](", f"- Session: [{new_title}]("
        for member in self.iter_all_nodes():
            if member.session_id != session_id or member.id == session_id:
                continue
            if old_link in member.body:
                member.body = member.body.replace(old_link, new_link)
                changed.append(self.write_node(member))

        self.append_log(
            f"Renamed session [{new_title}]({changed[0].file_path}) (`{session_id}`) from '{old_title}'"
        )
        self.refresh_index()
        return changed

    def append_log(self, entry: str) -> None:
        """Append a dated entry to OKF log.md grouped under ## YYYY-MM-DD."""
        self.ensure_initialized()
        now = datetime.now(UTC)
        date_header = f"## {now.strftime('%Y-%m-%d')}"
        time_str = now.strftime("%H:%M:%SZ")
        line = f"- `{time_str}` {entry}\n"

        existing = self.log_path.read_text(encoding="utf-8") if self.log_path.exists() else ""
        if date_header in existing:
            updated = existing.rstrip("\n") + "\n" + line
        else:
            updated = existing.rstrip("\n") + f"\n\n{date_header}\n\n" + line
        self.log_path.write_text(updated, encoding="utf-8")

    def refresh_index(self) -> None:
        """Regenerate OKF v0.3 root index.md with categorized links."""
        nodes = self.iter_all_nodes()
        by_type: dict[NodeType, list[GraphNode]] = {t: [] for t in NodeType}
        for node in nodes:
            by_type[node.type].append(node)
        for group in by_type.values():
            group.sort(key=lambda n: n.updated_at, reverse=True)

        lines = [
            "# Revelio Knowledge Graph",
            "",
            "Open Knowledge Format (OKF v0.3) memory bundle capturing sessions, turns, decisions, and cross-session concepts.",
            "",
        ]
        section_order = [
            (NodeType.SESSION, "Sessions"),
            (NodeType.DECISION, "Decisions"),
            (NodeType.CONCEPT, "Concepts"),
            (NodeType.TURN, "Recent Turns"),
        ]
        for node_type, heading in section_order:
            items = by_type[node_type]
            lines.append(f"## {heading} ({len(items)})")
            lines.append("")
            if not items:
                lines.append("_None yet._")
            else:
                cap = 50 if node_type == NodeType.TURN else len(items)
                for item in items[:cap]:
                    desc_part = f" — {item.description[:110]}" if item.description else ""
                    lines.append(f"- [{item.title}]({item.file_path}){desc_part}")
            lines.append("")

        fm = {
            "okf_version": OKF_VERSION,
            "title": "Revelio Knowledge Graph",
            "updated_at": utc_now_iso(),
            "counts": {t.value.lower() + "s": len(by_type[t]) for t in NodeType},
        }
        self.index_path.write_text(
            render_okf_markdown(fm, "\n".join(lines)),
            encoding="utf-8",
        )

    def validate_bundle(self) -> list[ValidationIssue]:
        """Validate OKF v0.3 conformance: frontmatter, required type, and relative links."""
        issues: list[ValidationIssue] = []

        if not self.root.exists():
            return [ValidationIssue(path=str(self.root), message="OKF directory does not exist.")]

        if not self.index_path.exists():
            issues.append(ValidationIssue(path="index.md", message="Missing root index.md"))
        else:
            fm, _ = parse_frontmatter(self.index_path.read_text(encoding="utf-8"))
            if not fm or str(fm.get("okf_version")) != OKF_VERSION:
                issues.append(
                    ValidationIssue(
                        path="index.md",
                        message=f"Root index.md must declare okf_version: '{OKF_VERSION}'",
                    )
                )

        if not self.log_path.exists():
            issues.append(ValidationIssue(path="log.md", level="warning", message="Missing log.md"))

        all_ids: set[str] = set()
        concept_files: list[Path] = []
        for md_file in sorted(self.root.rglob("*.md")):
            rel = md_file.relative_to(self.root).as_posix()
            if rel in RESERVED_ROOT_FILES:
                continue
            concept_files.append(md_file)

        parsed_files: list[tuple[Path, dict[str, Any], str]] = []
        for md_file in concept_files:
            rel = md_file.relative_to(self.root).as_posix()
            raw = md_file.read_text(encoding="utf-8")
            fm, body = parse_frontmatter(raw)
            if fm is None:
                issues.append(ValidationIssue(path=rel, message="Missing or invalid YAML frontmatter"))
                continue
            if not str(fm.get("type") or "").strip():
                issues.append(
                    ValidationIssue(path=rel, message="Frontmatter missing required 'type' field")
                )
            node_id = str(fm.get("id") or md_file.stem)
            all_ids.add(node_id)
            parsed_files.append((md_file, fm, body))

        # Validate frontmatter links & relative markdown links
        for md_file, fm, body in parsed_files:
            rel = md_file.relative_to(self.root).as_posix()
            for link in fm.get("links") or []:
                if isinstance(link, dict) and link.get("target"):
                    target = str(link["target"])
                    if target not in all_ids:
                        issues.append(
                            ValidationIssue(
                                path=rel,
                                level="warning",
                                message=f"Frontmatter link target '{target}' not found in bundle",
                            )
                        )
            for _, href in _MD_LINK_RE.findall(body):
                if href.startswith(("http://", "https://", "#", "mailto:")):
                    continue
                target_path = (md_file.parent / href).resolve()
                if not target_path.exists():
                    issues.append(
                        ValidationIssue(
                            path=rel,
                            level="warning",
                            message=f"Broken relative Markdown link: '{href}'",
                        )
                    )

        return issues
