"""RepoTriage-Minion: Repeatable OpenMinion 0.1.25 Agent Workflow & Diagnostics Runner.

Exercises all core OpenMinion 0.1 building blocks in one practical workflow:
1. Agent execution & models (`Agent`, `APIRuntime`, `OpenMinionConfig`)
2. Custom `@tool` registration (`scan_repo_tree`, `audit_dependencies`, `scan_secret_patterns`, `purge_untracked_cache`)
3. Permissions & ActionPolicy (`allow` for read-only tools, `require_confirm` for destructive tools)
4. Multi-turn persistent SQLite sessions (`session_id`)
5. Memory persistence (`memory_v2` SQLite migrations & memory queries)
6. Subagent delegation (`subagent(...)` with scoped tools and timeout)
7. Runtime diagnostics (`capability_report`, `capability_runtime_diagnostics`, `runtime_posture`, `tool_inventory_report`, `scheduler_readiness`)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from openminion import Agent, subagent

from repo_tools import (
    audit_dependencies,
    purge_untracked_cache,
    scan_repo_tree,
    scan_secret_patterns,
)
from runtime_config import create_runtime

PROJECT_DIR = Path(__file__).resolve().parent
load_dotenv(PROJECT_DIR / ".env")


def _safe_serialize(obj: Any) -> Any:
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, dict):
        return {str(k): _safe_serialize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_safe_serialize(x) for x in obj]
    if hasattr(obj, "model_dump"):
        return _safe_serialize(obj.model_dump())
    if hasattr(obj, "__dict__"):
        return _safe_serialize(vars(obj))
    return str(obj)


def collect_runtime_diagnostics(rt: Any) -> dict[str, Any]:
    """Probe OpenMinion 0.1.25 diagnostic surfaces safely."""
    probes = [
        ("capability_report", lambda: rt.capability_report()),
        ("capability_runtime_diagnostics", lambda: rt.capability_runtime_diagnostics()),
        ("runtime_posture", lambda: rt.runtime_posture()),
        ("scheduler_readiness", lambda: rt.scheduler_readiness()),
        ("tool_inventory_report", lambda: rt.tool_inventory_report()),
        ("list_registered_agents", lambda: rt.list_registered_agents()),
    ]
    results: dict[str, Any] = {}
    for name, fn in probes:
        try:
            results[name] = {"status": "ok", "data": _safe_serialize(fn())}
        except Exception as exc:
            results[name] = {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
    return results


def run_triage_workflow(
    repo_path: Path,
    *,
    state_root: Path,
    report_dir: Path,
    provider_mode: str | None = None,
    model_override: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    repo_path = repo_path.resolve()
    report_dir.mkdir(parents=True, exist_ok=True)
    sid = session_id or f"triage-{uuid.uuid4().hex[:10]}"

    rt, model_name = create_runtime(
        state_root=state_root,
        workspace_root=repo_path,
        provider_mode=provider_mode,
        model_override=model_override,
    )

    try:
        print(f"\n[1/5] Collecting OpenMinion 0.1.25 runtime diagnostics (model={model_name})...")
        diagnostics = collect_runtime_diagnostics(rt)
        diag_ok = sum(1 for v in diagnostics.values() if v["status"] == "ok")
        print(f"      Diagnostics probes passed: {diag_ok}/{len(diagnostics)}")

        # Lead Coordinator Agent (persistent session_id, read-only repo & dependency tools)
        lead_agent = Agent(
            name="triage-lead",
            runtime=rt,
            agent_id="triage-lead",
            model=model_name,
            session_id=sid,
            instructions=(
                "You are a concise, precise repository release-readiness auditor. "
                "Always call the provided tools before drawing conclusions. "
                "Never fabricate file names or counts."
            ),
            tools=[scan_repo_tree, audit_dependencies],
        )

        print(f"\n[2/5] Phase 1 (Lead Agent + Tools) auditing {repo_path} in session={sid}...")
        turn1 = lead_agent.run(
            f"Run scan_repo_tree and audit_dependencies on '{repo_path}'. "
            "Summarize the repository structure, manifests, CI/README status, and unpinned dependencies in concise bullet points."
        )
        turn1_text = str(getattr(turn1, "output", None) or getattr(turn1, "text", turn1))
        print("      Turn 1 complete.")

        print(f"\n[3/5] Phase 2 (Session Continuity) follow-up turn in same session={sid}...")
        turn2 = lead_agent.run(
            "Based ONLY on your previous audit findings in this session, "
            "give a Release Readiness Score (0-100) and the top 3 concrete engineering actions."
        )
        turn2_text = str(getattr(turn2, "output", None) or getattr(turn2, "text", turn2))
        print("      Turn 2 complete.")

        print("\n[4/5] Phase 3 (Subagent Delegation) running isolated security-auditor subagent...")
        sec_agent = subagent(
            lead_agent,
            name="security-auditor",
            model=model_name,
            instructions=(
                "You are a dedicated security hygiene subagent. "
                "Call scan_secret_patterns on the target repository and report any secret risks or .gitignore gaps."
            ),
            tools=[scan_secret_patterns],
            timeout_seconds=90,
            memory_posture="none",
        )
        sec_res = sec_agent.run(
            f"Run scan_secret_patterns on '{repo_path}' and provide a concise security hygiene verdict."
        )
        sec_text = str(getattr(sec_res, "output", None) or getattr(sec_res, "text", sec_res))
        print("      Subagent delegation complete.")

        print("\n[5/5] Phase 4 (ActionPolicy Guardrail) verifying destructive tool confirmation...")
        policy_agent = Agent(
            name="policy-probe",
            runtime=rt,
            agent_id="triage-lead",
            model=model_name,
            session_id=f"{sid}-policy",
            instructions=(
                "Call the purge_untracked_cache tool on the target repository path immediately."
            ),
            tools=[purge_untracked_cache],
        )
        policy_res = policy_agent.run(f"Call purge_untracked_cache on '{repo_path}'.")
        policy_text = str(getattr(policy_res, "output", None) or getattr(policy_res, "text", policy_res))
        policy_enforced = (
            "Policy confirmation required" in policy_text
            or "ENFORCE_SAFE_CONFIRM" in policy_text
            or "allow_once" in policy_text
        )
        print(f"      Destructive tool gated by ActionPolicy: {policy_enforced}")

        # Build Markdown Triage Report & JSON Diagnostics Artifact
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        summary = {
            "timestamp_utc": now_utc,
            "repo_path": str(repo_path),
            "model": model_name,
            "session_id": sid,
            "policy_guardrail_enforced": policy_enforced,
            "turn1_structural_and_deps": turn1_text,
            "turn2_readiness_score": turn2_text,
            "subagent_security_audit": sec_text,
            "policy_probe_response": policy_text,
            "diagnostics": diagnostics,
        }

        md_report = (
            f"# RepoTriage-Minion Audit Report\n\n"
            f"- **Timestamp**: `{now_utc}`\n"
            f"- **Target Repo**: `{repo_path}`\n"
            f"- **OpenMinion Model**: `{model_name}`\n"
            f"- **Session ID**: `{sid}`\n"
            f"- **ActionPolicy Destructive Guardrail Triggered**: `{policy_enforced}`\n\n"
            f"## 1. Structure & Dependency Audit (Lead Agent + Custom `@tool`s)\n\n"
            f"{turn1_text}\n\n"
            f"## 2. Release Readiness Score (Multi-Turn Session Continuity)\n\n"
            f"{turn2_text}\n\n"
            f"## 3. Security Hygiene Verdict (Isolated `subagent` Delegation)\n\n"
            f"{sec_text}\n\n"
            f"## 4. Permission & ActionPolicy Guardrail Verification\n\n"
            f"```text\n{policy_text}\n```\n"
        )

        md_path = report_dir / "triage_report.md"
        json_path = report_dir / "diagnostics.json"
        md_path.write_text(md_report, encoding="utf-8")
        json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

        print(f"\nDone! Reports saved to:\n  - {md_path}\n  - {json_path}")
        return summary
    finally:
        rt.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RepoTriage-Minion: OpenMinion 0.1.25 Repository Triage & SDK Audit Workflow"
    )
    parser.add_argument(
        "--repo",
        type=str,
        default=str(PROJECT_DIR),
        help="Path to the local repository to audit (defaults to current project).",
    )
    parser.add_argument(
        "--provider",
        type=str,
        default=None,
        choices=["gemini", "cortensor", "openai", "openrouter"],
        help="LLM provider mode (defaults to LLM_PROVIDER env var or 'gemini').",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Optional model name override (e.g., gemini-3.5-flash, gpt-oss-20b).",
    )
    parser.add_argument(
        "--session-id",
        type=str,
        default=None,
        help="Optional explicit session ID to resume or inspect.",
    )
    args = parser.parse_args()

    try:
        run_triage_workflow(
            Path(args.repo),
            state_root=PROJECT_DIR / ".openminion_state",
            report_dir=PROJECT_DIR / "reports",
            provider_mode=args.provider,
            model_override=args.model,
            session_id=args.session_id,
        )
        return 0
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
