# RepoTriage-Minion — OpenMinion 0.1.25 Repository Auditor & SDK Stress-Test

Submission for **Cortensor Hackathon #5 (Mainnet Full Alpha Builder Round)**.

**RepoTriage-Minion** is a local-first, repeatable AI agent workflow built directly on the **OpenMinion 0.1.25 Python SDK**. It audits any local Git/Python repository for structural completeness, unpinned dependencies, release readiness, and accidental secret exposure—while exercising OpenMinion's core runtime surfaces end-to-end and documenting real Alpha SDK findings.

---

## Architecture & OpenMinion 0.1 Building Blocks Covered

```text
APIRuntime (inprocess, SQLite SessionStore + memory_v2 + ActionPolicy)
 ├── Diagnostics Probe Suite (capability_report, runtime_posture, tool_inventory_report, ...)
 ├── Lead Agent (`triage-lead`, persistent `session_id`)
 │    ├── Turn 1: Calls custom `@tool`s `scan_repo_tree` + `audit_dependencies` (Policy: `auto`)
 │    └── Turn 2: Follow-up Release Readiness Score using SQLite session continuity
 ├── Delegated Subagent (`subagent(..., name="security-auditor", memory_posture="none")`)
 │    └── Calls custom `@tool` `scan_secret_patterns` (isolated tool & timeout scope)
 └── ActionPolicy Guardrail Probe (`purge_untracked_cache`, `dangerous=True`, Policy: `ask`)
      └── Verifies OpenMinion halts destructive execution with `Policy confirmation required`
```

| Hackathon #5 Target Building Block | Implementation |
| :--- | :--- |
| Agent Execution & Models | `Agent`, `APIRuntime`, `OpenMinionConfig` (`runtime_config.py`, `triage_workflow.py`) |
| Custom Tools (`@tool`) | 4 local-first tools in `repo_tools.py` (`idempotent=True` read tools + `dangerous=True` tool) |
| Permissions & ActionPolicy | Per-tool `ActionPolicyConfig` rules (`auto` vs `ask`) verified in Phase 4 |
| Sessions & Memory | Multi-turn SQLite `session_id` continuity + `memory_v2` SQLite migrations |
| Subagent Delegation | `subagent(...)` isolated security auditor with scoped tools & timeout |
| Diagnostics & Stress Testing | 6 runtime diagnostic probes + deterministic `pytest` suite (`tests/test_sdk_audit.py`) |
| SDK Feedback & Bug Audit | 6 source-verified findings with reproducers in [`SDK_AUDIT_REPORT.md`](./SDK_AUDIT_REPORT.md) |

---

## Quickstart (Reproduce in 2 Minutes)

### 1. Install
```bash
python -m venv .venv
# Windows: .\.venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Run Deterministic Unit Tests & SDK Finding Reproducers (No API Key Required)
```bash
python -m pytest -v
```

### 3. Configure Model Provider (`.env`)
Copy your preferred provider credentials into `.env`:
- **Cortensor Local Router / Mainnet Alpha**:
  ```env
  LLM_PROVIDER=cortensor
  CORTENSOR_BASE_URL=http://127.0.0.1:8080/api/v2/completions
  CORTENSOR_MODEL=gpt-oss-20b
  CORTENSOR_API_KEY=your_key_if_required
  ```
- **Google Gemini (OpenAI-compatible endpoint, works on free tier)**:
  ```env
  LLM_PROVIDER=gemini
  GEMINI_MODEL=gemini-3.5-flash
  GEMINI_API_KEY=your_gemini_api_key
  ```
- **OpenAI / OpenRouter**: set `LLM_PROVIDER=openai` (`OPENAI_API_KEY`) or `LLM_PROVIDER=openrouter` (`OPENROUTER_API_KEY`).

### 4. Run the Full Repeatable Workflow
```bash
python triage_workflow.py --repo .
```

Outputs generated automatically:
- `reports/triage_report.md` — Structured human-readable audit report covering all 4 phases
- `reports/diagnostics.json` — Full runtime diagnostics snapshot and run trace

---

## SDK Audit Findings Summary
See [`SDK_AUDIT_REPORT.md`](./SDK_AUDIT_REPORT.md) for full details, exact file/line references inside `openminion 0.1.25`, workarounds, and fix recommendations:
1. `OpenMinionConfig()` default constructor produces an invalid post-CSC config (`agents` is empty).
2. `ActionPolicyRuleConfig.mode` accepts unvalidated strings (`"allow"`, `"require_confirm"`) and fails lazily at tool-execution time (`KeyError` in `action_policy.py:51`).
3. Provider-prefixed model names (`openai/<model>`) are forwarded verbatim to OpenAI-compatible endpoints.
4. Custom `@tool(idempotent=True, dangerous=False)` functions default to `Risk: write` (`ENFORCE_SAFE_CONFIRM`).
5. `APIRuntime.scheduler_readiness()` raises `ConfigManagerError` on in-memory `APIRuntime.from_config()` runtimes.
6. No first-class `gemini` provider entry in `ProvidersConfig`.
