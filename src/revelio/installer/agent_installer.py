"""Idempotent installer for Revelio skills, global rules, and AGENTS.md blocks."""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field
from importlib.resources import files as pkg_files
from pathlib import Path

from revelio.config import RevelioConfig

SUPPORTED_AGENTS = ("factory", "claude", "gemini", "codex")
_AGENT_ALIASES = {
    "factory": "factory",
    "droid": "factory",
    "factory-droid": "factory",
    "claude": "claude",
    "claude-code": "claude",
    "gemini": "gemini",
    "antigravity": "gemini",
    "codex": "codex",
}

BEGIN_MARKER = "<!-- BEGIN REVELIO:v1 -->"
END_MARKER = "<!-- END REVELIO:v1 -->"
_BLOCK_RE = re.compile(
    r"\n?<!-- BEGIN REVELIO:v1 -->.*?<!-- END REVELIO:v1 -->\n?",
    re.DOTALL,
)

DEFAULT_TARGET_FILENAMES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")

SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".tox",
    "dist",
    "build",
    "target",
    ".next",
    ".nuxt",
    ".cache",
    "Library",
    ".Trash",
    "Applications",
}


@dataclass
class InstallAction:
    path: str
    kind: str  # "skill", "rule", "agents_block"
    action: str  # "created", "updated", "unchanged", "removed", "would_create", "would_update", "would_remove"


@dataclass
class InstallReport:
    actions: list[InstallAction] = field(default_factory=list)
    dry_run: bool = False

    def add(self, path: Path, kind: str, action: str) -> None:
        self.actions.append(InstallAction(path=str(path), kind=kind, action=action))


def _load_template(filename: str) -> str:
    return pkg_files("revelio.templates").joinpath(filename).read_text(encoding="utf-8")


def _inject_block(existing_text: str, block_text: str) -> tuple[str, str]:
    """Insert or replace the Revelio marker block without altering surrounding text.

    Returns (new_text, status) where status is 'unchanged' or 'updated'.
    """
    clean_block = block_text.strip()
    if BEGIN_MARKER in existing_text and END_MARKER in existing_text:
        pattern = re.compile(
            re.escape(BEGIN_MARKER) + r".*?" + re.escape(END_MARKER),
            re.DOTALL,
        )
        new_text = pattern.sub(clean_block, existing_text, count=1)
        if new_text == existing_text:
            return existing_text, "unchanged"
        return new_text, "updated"

    sep = "\n\n" if existing_text.strip() else ""
    new_text = existing_text.rstrip() + sep + clean_block + "\n"
    return new_text, "updated"


def _strip_block(existing_text: str) -> tuple[str, bool]:
    """Remove the Revelio marker block cleanly. Returns (new_text, changed)."""
    if BEGIN_MARKER not in existing_text:
        return existing_text, False
    stripped = _BLOCK_RE.sub("\n\n", existing_text).strip()
    new_text = (stripped + "\n") if stripped else ""
    return new_text, True


def discover_agent_files(
    scan_roots: list[Path],
    target_filenames: tuple[str, ...] = DEFAULT_TARGET_FILENAMES,
    max_depth: int = 8,
) -> list[Path]:
    """Recursively find AGENTS.md / CLAUDE.md / GEMINI.md files under scan_roots."""
    target_set = set(target_filenames)
    found: list[Path] = []
    seen: set[Path] = set()

    for root in scan_roots:
        resolved_root = root.expanduser().resolve()
        if not resolved_root.exists() or not resolved_root.is_dir():
            continue
        base_depth = len(resolved_root.parts)
        for current, dirnames, filenames in os.walk(resolved_root):
            curr_path = Path(current)
            depth = len(curr_path.parts) - base_depth
            if depth >= max_depth:
                dirnames[:] = []
            else:
                dirnames[:] = sorted(
                    d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".git")
                )
            for fname in filenames:
                if fname in target_set:
                    fpath = (curr_path / fname).resolve()
                    if fpath not in seen:
                        seen.add(fpath)
                        found.append(fpath)

    return sorted(found)


def _write_owned_file(
    path: Path,
    content: str,
    kind: str,
    report: InstallReport,
    dry_run: bool,
) -> None:
    if path.exists():
        if path.read_text(encoding="utf-8") == content:
            report.add(path, kind, "unchanged")
            return
        if dry_run:
            report.add(path, kind, "would_update")
            return
        path.write_text(content, encoding="utf-8")
        report.add(path, kind, "updated")
    else:
        if dry_run:
            report.add(path, kind, "would_create")
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        report.add(path, kind, "created")


def _upsert_agents_file(
    path: Path,
    block_text: str,
    report: InstallReport,
    dry_run: bool,
    create_if_missing: bool = False,
) -> bool:
    """Inject or update the managed Revelio block in an instruction file."""
    if not path.exists():
        if not create_if_missing:
            return False
        content = block_text.strip() + "\n"
        if dry_run:
            report.add(path, "agents_block", "would_create")
            return True
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        report.add(path, "agents_block", "created")
        return True

    existing = path.read_text(encoding="utf-8")
    updated, status = _inject_block(existing, block_text)
    if status == "unchanged":
        report.add(path, "agents_block", "unchanged")
        return True
    if dry_run:
        report.add(path, "agents_block", "would_update")
        return True
    path.write_text(updated, encoding="utf-8")
    report.add(path, "agents_block", "updated")
    return True


def _load_manifest(config: RevelioConfig) -> dict[str, list[str]]:
    if not config.installed_manifest_path.exists():
        return {"owned_files": [], "managed_blocks": []}
    try:
        data = json.loads(config.installed_manifest_path.read_text(encoding="utf-8"))
        return {
            "owned_files": list(data.get("owned_files") or []),
            "managed_blocks": list(data.get("managed_blocks") or []),
        }
    except Exception:
        return {"owned_files": [], "managed_blocks": []}


def _save_manifest(config: RevelioConfig, owned_files: set[str], managed_blocks: set[str]) -> None:
    config.home_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "owned_files": sorted(owned_files),
        "managed_blocks": sorted(managed_blocks),
    }
    config.installed_manifest_path.write_text(
        json.dumps(payload, indent=2),
        encoding="utf-8",
    )


def normalize_agent_names(agents: list[str] | None) -> set[str]:
    """Normalize agent CLI names and aliases (e.g. 'droid' -> 'factory')."""
    if not agents:
        return set()
    resolved: set[str] = set()
    for raw in agents:
        for piece in raw.split(","):
            key = piece.strip().lower()
            if not key:
                continue
            if key not in _AGENT_ALIASES:
                valid = ", ".join(SUPPORTED_AGENTS)
                raise ValueError(f"Unknown agent '{piece}'. Supported agents: {valid}")
            resolved.add(_AGENT_ALIASES[key])
    return resolved


def install_revelio(
    config: RevelioConfig,
    *,
    user_home: Path | None = None,
    scan_roots: list[Path] | None = None,
    target_filenames: tuple[str, ...] = DEFAULT_TARGET_FILENAMES,
    agents: list[str] | None = None,
    all_agents: bool = False,
    dry_run: bool = False,
    detect_binaries: bool = True,
) -> InstallReport:
    """Install Revelio SKILL.md, global rules, and managed AGENTS.md blocks."""
    home = (user_home or Path.home()).expanduser().resolve()
    report = InstallReport(dry_run=dry_run)
    explicit_agents = normalize_agent_names(agents)

    def _wants(agent_key: str, config_dir: Path, binary_name: str | None = None) -> bool:
        if all_agents or agent_key in explicit_agents:
            return True
        if explicit_agents:
            return False
        if config_dir.exists():
            return True
        if detect_binaries and binary_name and shutil.which(binary_name):
            return True
        return False

    skill_md = _load_template("SKILL.md")
    agents_block = _load_template("agents_block.md")
    antigravity_rule = _load_template("antigravity_rule.md")

    manifest = _load_manifest(config)
    owned_files = set(manifest["owned_files"])
    managed_blocks = set(manifest["managed_blocks"])

    # 1. Universal .agents skill (always installed — read by Antigravity, Factory Droid, etc.)
    universal_skill = home / ".agents" / "skills" / "revelio" / "SKILL.md"
    _write_owned_file(universal_skill, skill_md, "skill", report, dry_run)
    owned_files.add(str(universal_skill))

    # 2. Factory Droid CLI (~/.factory/skills/revelio/SKILL.md + ~/.factory/AGENTS.md)
    factory_dir = home / ".factory"
    if _wants("factory", factory_dir, "droid"):
        factory_skill = factory_dir / "skills" / "revelio" / "SKILL.md"
        _write_owned_file(factory_skill, skill_md, "skill", report, dry_run)
        owned_files.add(str(factory_skill))

        factory_agents = factory_dir / "AGENTS.md"
        if _upsert_agents_file(
            factory_agents,
            agents_block,
            report,
            dry_run,
            create_if_missing=True,
        ):
            managed_blocks.add(str(factory_agents))

    # 3. Claude Code (~/.claude/skills/revelio/SKILL.md + ~/.claude/CLAUDE.md)
    claude_dir = home / ".claude"
    if _wants("claude", claude_dir, "claude"):
        claude_skill = claude_dir / "skills" / "revelio" / "SKILL.md"
        _write_owned_file(claude_skill, skill_md, "skill", report, dry_run)
        owned_files.add(str(claude_skill))

        claude_md = claude_dir / "CLAUDE.md"
        if _upsert_agents_file(
            claude_md,
            agents_block,
            report,
            dry_run,
            create_if_missing=True,
        ):
            managed_blocks.add(str(claude_md))

    # 4. Gemini / Antigravity global rule & instruction files
    gemini_dir = home / ".gemini"
    if _wants("gemini", gemini_dir, None):
        ag_rule = gemini_dir / "config" / "rules" / "revelio.md"
        _write_owned_file(ag_rule, antigravity_rule, "rule", report, dry_run)
        owned_files.add(str(ag_rule))

        gemini_agents = gemini_dir / "AGENTS.md"
        gemini_md = gemini_dir / "GEMINI.md"
        if gemini_md.exists():
            if _upsert_agents_file(gemini_md, agents_block, report, dry_run):
                managed_blocks.add(str(gemini_md))
        if _upsert_agents_file(
            gemini_agents,
            agents_block,
            report,
            dry_run,
            create_if_missing=not gemini_md.exists(),
        ):
            managed_blocks.add(str(gemini_agents))

    # 5. Codex global AGENTS.md
    codex_dir = home / ".codex"
    if _wants("codex", codex_dir, "codex"):
        codex_agents = codex_dir / "AGENTS.md"
        if _upsert_agents_file(
            codex_agents,
            agents_block,
            report,
            dry_run,
            create_if_missing=True,
        ):
            managed_blocks.add(str(codex_agents))

    # 6. Scan configured project roots for existing AGENTS.md / CLAUDE.md / GEMINI.md
    roots = scan_roots if scan_roots is not None else [Path(r) for r in config.scan_roots]
    discovered = discover_agent_files(roots, target_filenames=target_filenames)
    for fpath in discovered:
        if str(fpath) in managed_blocks and any(a.path == str(fpath) for a in report.actions):
            continue
        if _upsert_agents_file(fpath, agents_block, report, dry_run, create_if_missing=False):
            managed_blocks.add(str(fpath))

    if not dry_run:
        _save_manifest(config, owned_files, managed_blocks)
        if scan_roots is not None:
            config.scan_roots = [str(p.expanduser().resolve()) for p in scan_roots]
            config.save()

    return report


def uninstall_revelio(
    config: RevelioConfig,
    *,
    user_home: Path | None = None,
    extra_scan_roots: list[Path] | None = None,
    dry_run: bool = False,
) -> InstallReport:
    """Cleanly remove Revelio-owned skill/rule files and strip managed blocks."""
    home = (user_home or Path.home()).expanduser().resolve()
    report = InstallReport(dry_run=dry_run)
    manifest = _load_manifest(config)

    owned_candidates = {Path(p) for p in manifest["owned_files"]} | {
        home / ".agents" / "skills" / "revelio" / "SKILL.md",
        home / ".factory" / "skills" / "revelio" / "SKILL.md",
        home / ".claude" / "skills" / "revelio" / "SKILL.md",
        home / ".gemini" / "config" / "rules" / "revelio.md",
    }

    for path in sorted(owned_candidates):
        if not path.exists():
            continue
        if dry_run:
            report.add(path, "skill", "would_remove")
            continue
        path.unlink()
        report.add(path, "skill", "removed")
        # Clean empty revelio skill dir if empty
        if path.parent.name == "revelio":
            try:
                path.parent.rmdir()
            except OSError:
                pass

    block_candidates = {Path(p) for p in manifest["managed_blocks"]} | {
        home / ".factory" / "AGENTS.md",
        home / ".claude" / "CLAUDE.md",
        home / ".gemini" / "AGENTS.md",
        home / ".gemini" / "GEMINI.md",
        home / ".codex" / "AGENTS.md",
    }
    if extra_scan_roots:
        block_candidates.update(discover_agent_files(extra_scan_roots))

    for path in sorted(block_candidates):
        if not path.exists():
            continue
        existing = path.read_text(encoding="utf-8")
        cleaned, changed = _strip_block(existing)
        if not changed:
            continue
        if dry_run:
            report.add(path, "agents_block", "would_remove")
            continue
        path.write_text(cleaned, encoding="utf-8")
        report.add(path, "agents_block", "removed")

    if not dry_run and config.installed_manifest_path.exists():
        config.installed_manifest_path.unlink()

    return report
