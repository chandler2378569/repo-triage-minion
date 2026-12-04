"""Deterministic unit tests & OpenMinion 0.1.25 SDK friction reproducers."""

from __future__ import annotations

from pathlib import Path

import pytest
from openminion import APIRuntime, OpenMinionConfig
from openminion.base.config.core import ConfigValidationError

from repo_tools import (
    audit_dependencies,
    purge_untracked_cache,
    scan_repo_tree,
    scan_secret_patterns,
)
from runtime_config import build_openminion_config, create_runtime
from triage_workflow import collect_runtime_diagnostics


def test_repo_tools_on_sample_repo(tmp_path: Path):
    (tmp_path / "README.md").write_text("# Demo\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".env\n.venv/\n", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=should_be_ignored\n", encoding="utf-8")
    (tmp_path / "requirements.txt").write_text(
        "openminion>=0.1.25\npytest==9.2.0\n", encoding="utf-8"
    )
    (tmp_path / "app.py").write_text("print('hello')\n", encoding="utf-8")

    tree = scan_repo_tree(str(tmp_path))
    assert tree["total_files"] >= 4
    assert tree["has_readme"] is True
    assert tree["has_gitignore"] is True
    assert "requirements.txt" in tree["manifests"]

    deps = audit_dependencies(str(tmp_path))
    assert deps["total_requirements"] == 2
    assert deps["unpinned_count"] == 1

    sec = scan_secret_patterns(str(tmp_path))
    assert sec["env_file_present"] is True
    assert sec["env_in_gitignore"] is True
    assert sec["hardcoded_secret_hits"] == 0

    purge = purge_untracked_cache(str(tmp_path))
    assert purge["deleted_items"] == 0


def test_sdk_finding_1_empty_default_config_raises(tmp_path: Path):
    """Reproduces Finding #1: OpenMinionConfig() alone fails APIRuntime.from_config()."""
    cfg = OpenMinionConfig()
    with pytest.raises(ConfigValidationError, match="OpenMinionConfig.agents is empty"):
        APIRuntime.from_config(
            config=cfg,
            home_root=tmp_path / "home",
            data_root=tmp_path / "data",
        )


def test_sdk_finding_2_runtime_bootstrap_and_diagnostics(tmp_path: Path):
    """Verifies our post-CSC config builder boots cleanly and exposes diagnostics."""
    cfg, model = build_openminion_config(
        state_root=tmp_path / "state",
        workspace_root=tmp_path,
        provider_mode="gemini",
    )
    assert "triage-lead" in cfg.agents
    assert "security-auditor" in cfg.agents
    assert model == "gemini-3.5-flash"

    rt, _ = create_runtime(
        state_root=tmp_path / "state",
        workspace_root=tmp_path,
        provider_mode="gemini",
    )
    try:
        diag = collect_runtime_diagnostics(rt)
        assert diag["capability_report"]["status"] == "ok"
        assert diag["runtime_posture"]["status"] == "ok"
        assert diag["tool_inventory_report"]["status"] == "ok"
        assert "triage-lead" in diag["list_registered_agents"]["data"]
    finally:
        rt.close()
