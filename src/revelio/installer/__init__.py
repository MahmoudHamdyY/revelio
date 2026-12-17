"""Automated installer for Revelio SKILL.md and AGENTS.md instruction blocks."""

from revelio.installer.agent_installer import (
    InstallAction,
    InstallReport,
    install_revelio,
    uninstall_revelio,
)

__all__ = ["InstallAction", "InstallReport", "install_revelio", "uninstall_revelio"]
