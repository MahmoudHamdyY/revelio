"""Tests for Revelio's idempotent skill & AGENTS.md installer."""

from __future__ import annotations

from pathlib import Path

from revelio.config import RevelioConfig
from revelio.installer.agent_installer import (
    BEGIN_MARKER,
    END_MARKER,
    install_revelio,
    uninstall_revelio,
)


def test_install_dry_run_idempotency_and_clean_uninstall(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    (fake_home / ".gemini").mkdir(parents=True)
    workspace = fake_home / "workspace"
    proj_a = workspace / "project-a"
    proj_a.mkdir(parents=True)
    ignored = workspace / "project-a" / "node_modules" / "some-pkg"
    ignored.mkdir(parents=True)

    agents_md = proj_a / "AGENTS.md"
    original_content = "# Project A Rules\n\nAlways run pytest before committing.\n"
    agents_md.write_text(original_content, encoding="utf-8")

    ignored_agents = ignored / "AGENTS.md"
    ignored_agents.write_text("# Should never be touched\n", encoding="utf-8")

    cfg = RevelioConfig(home_dir=fake_home / ".revelio")

    # 1. Dry run must not modify disk
    dry_report = install_revelio(cfg, user_home=fake_home, scan_roots=[workspace], dry_run=True)
    assert any(a.action.startswith("would_") for a in dry_report.actions)
    assert agents_md.read_text(encoding="utf-8") == original_content
    assert not (fake_home / ".agents" / "skills" / "revelio" / "SKILL.md").exists()

    # 2. Real install
    report = install_revelio(cfg, user_home=fake_home, scan_roots=[workspace], dry_run=False)
    assert any(a.action in {"created", "updated"} for a in report.actions)
    assert (fake_home / ".agents" / "skills" / "revelio" / "SKILL.md").exists()
    assert (fake_home / ".gemini" / "config" / "rules" / "revelio.md").exists()

    updated = agents_md.read_text(encoding="utf-8")
    assert original_content.strip() in updated
    assert BEGIN_MARKER in updated
    assert END_MARKER in updated
    assert "Should never be touched" in ignored_agents.read_text(encoding="utf-8")
    assert BEGIN_MARKER not in ignored_agents.read_text(encoding="utf-8")

    # 3. Re-running install must be strictly idempotent
    second = install_revelio(cfg, user_home=fake_home, scan_roots=[workspace], dry_run=False)
    assert all(a.action == "unchanged" for a in second.actions)
    assert agents_md.read_text(encoding="utf-8") == updated

    # 4. Uninstall cleanly strips marker block and preserves user content
    un_report = uninstall_revelio(cfg, user_home=fake_home, dry_run=False)
    assert any(a.action == "removed" for a in un_report.actions)
    assert not (fake_home / ".agents" / "skills" / "revelio" / "SKILL.md").exists()
    assert not (fake_home / ".gemini" / "config" / "rules" / "revelio.md").exists()

    restored = agents_md.read_text(encoding="utf-8")
    assert BEGIN_MARKER not in restored
    assert END_MARKER not in restored
    assert restored.strip() == original_content.strip()
