# OpenMinion 0.1.25 Alpha SDK Audit & Friction Report

**Submitted for:** Cortensor Hackathon #5 (Mainnet Full Alpha Builder Round)  
**SDK Version Tested:** `openminion==0.1.25` (Python 3.12.10, Windows 11)  
**Workflow Under Test:** `RepoTriage-Minion` (`triage_workflow.py` + `tests/test_sdk_audit.py`)

---

## Building Blocks Exercised

| OpenMinion 0.1 Building Block | Tested Surface | Result |
| :--- | :--- | :--- |
| **Agent Execution** | `Agent(..., runtime=rt, session_id=...)` & `.run()` | Works cleanly once post-CSC config & policy modes are set |
| **Models & Providers** | `OpenAIProviderConfig` (custom `base_url` + `api_key_env`), `CortensorProviderConfig` | Works via OpenAI-compatible endpoints; see Findings #2 & #3 |
| **Custom Tools** | `@tool(name=..., idempotent=True/False, dangerous=True/False, min_scope=...)` | Tool discovery & invocation work; see Finding #4 |
| **Permissions & ActionPolicy** | `ActionPolicyConfig`, `ActionPolicyRuleConfig`, `ActionPolicyMatchConfig` | Works with `"auto"` / `"ask"` / `"block"`; see Finding #5 |
| **Sessions** | Multi-turn persistent SQLite `SessionStore` via shared `session_id` | Context persists reliably across turns |
| **Memory** | `memory_v2` SQLite store (`v1_baseline` → `v10_capture_bundle_receipts` migrations) | Automatic migrations succeed cleanly on Windows |
| **Delegation / Subagents** | `subagent(lead_agent, name="security-auditor", tools=[...], timeout_seconds=90, memory_posture="none")` | Scoped tool execution & isolation work well |
| **Diagnostics** | `capability_report`, `capability_runtime_diagnostics`, `runtime_posture`, `tool_inventory_report`, `list_registered_agents`, `scheduler_readiness` | 5/6 probes succeed in-memory; see Finding #6 |

---

## Concrete Findings, Bugs & Actionable Recommendations

### Finding #1 (High — DX / Onboarding): `OpenMinionConfig()` default constructor produces an invalid config
- **Observed Behavior:** Constructing `cfg = OpenMinionConfig()` and passing it to `APIRuntime.from_config(config=cfg, ...)` immediately raises:
  ```text
  openminion.base.config.core.ConfigValidationError: OpenMinionConfig.agents is empty;
  no default agent is available. Post-CSC configs must populate the 'agents' catalog.
  See docs/reference/config-shape-migration-2026.md.
  ```
- **Source Location:** `openminion/base/config/core.py:345` (`resolve_default_agent_id`)
- **Reproducer:** `tests/test_sdk_audit.py::test_sdk_finding_1_empty_default_config_raises`
- **Workaround:** Explicitly populate `cfg.agents = {"triage-lead": AgentProfileConfig(name="triage-lead", provider=...)}` and `cfg.default_agent = "triage-lead"`.
- **Recommendation:** Provide a `OpenMinionConfig.minimal(provider=..., model=...)` factory or populate a default `"main"` `AgentProfileConfig` in `OpenMinionConfig()` so zero-boilerplate Python SDK scripts work out of the box.

---

### Finding #2 (High — Silent Runtime Crash): `ActionPolicyRuleConfig.mode` accepts invalid strings and crashes at tool-execution time
- **Observed Behavior:** `ActionPolicyRuleConfig(match=..., mode="allow")` or `mode="require_confirm"` passes config construction and `APIRuntime.from_config()` with zero error, then fails during live agent turns with:
  ```text
  triage-lead: Policy evaluation failed: 'allow'
  ```
- **Root Cause:** `openminion/modules/policy/models.py:202` defines `PolicyRule.mode` as `Literal["block", "ask", "auto"]`, while `ActionPolicyRuleConfig.mode` accepts any `str` without validation. At runtime, `openminion/modules/policy/runtime/action_policy.py:51` indexes `priority[rule.mode]`, raising an unhandled `KeyError` that aborts tool execution.
- **Workaround:** Use `"auto"` (allow), `"ask"` (require confirmation), or `"block"` (deny) in `ActionPolicyRuleConfig.mode`.
- **Recommendation:** Validate `ActionPolicyRuleConfig.mode` eagerly in `__post_init__` (or map common aliases like `"allow"` → `"auto"`, `"deny"` → `"block"`, `"require_confirm"` → `"ask"` with a deprecation warning).

---

### Finding #3 (Medium — Model Routing): Provider-prefixed model strings (`openai/<model>`) are forwarded verbatim to OpenAI-compatible endpoints
- **Observed Behavior:** Passing `model="openai/gemini-3.5-flash"` to `Agent(...)` when using `OpenAIProviderConfig(base_url=...)` sends `"model": "openai/gemini-3.5-flash"` in the HTTP JSON body, resulting in `HTTP 404 Not Found` on OpenAI-compatible endpoints (like Google's `/v1beta/openai/chat/completions`), which expect `"gemini-3.5-flash"`.
- **Workaround:** Pass the bare model ID (`model="gemini-3.5-flash"`) and bind the provider via `AgentProfileConfig(provider="openai")`.
- **Recommendation:** Either strip the leading `<provider>/` prefix when `provider == prefix` on `OpenAIProviderConfig` requests, or document the exact model-ID convention in `Agent.__init__` docstrings.

---

### Finding #4 (Medium — Security Ergonomics): Custom `@tool(..., idempotent=True, dangerous=False)` defaults to `Risk: write`
- **Observed Behavior:** Even when a custom tool is decorated with `@tool(idempotent=True, dangerous=False)` and `ActionPolicyConfig.allow_read_only_without_prompt=True` is set, OpenMinion's default policy classifies custom `@tool` functions as `Risk: write` (`Reason: ENFORCE_SAFE_CONFIRM`), halting unattended programmatic runs until per-tool `ActionPolicyRuleConfig(..., mode="auto")` rules are added.
- **Recommendation:** Add an explicit `read_only=True` (or `risk_class="read"`) parameter to `@tool(...)` so read-only local inspection tools can be cleanly distinguished from mutating tools without boilerplate policy lists.

---

### Finding #5 (Medium — Diagnostics): `APIRuntime.scheduler_readiness()` crashes on in-memory `APIRuntime.from_config()` runtimes
- **Observed Behavior:** Calling `rt.scheduler_readiness()` on a runtime created via `APIRuntime.from_config(config=cfg, home_root=..., data_root=...)` (without a YAML config file on disk) raises:
  ```text
  ConfigManagerError: config file not found: <data_root>/config.yaml
  ```
  Meanwhile, the other 5 diagnostic methods (`capability_report`, `capability_runtime_diagnostics`, `runtime_posture`, `tool_inventory_report`, `list_registered_agents`) all succeed cleanly in-memory.
- **Recommendation:** Have `scheduler_readiness()` fall back to the active in-memory `self.config` when `config_path` does not exist on disk.

---

### Finding #6 (Low — Provider Coverage): No native `gemini` provider in `ProvidersConfig`
- **Observed Behavior:** `ProvidersConfig` ships first-class configs for `openai`, `anthropic`, `openrouter`, `cerebras`, `groq`, `ollama`, and `cortensor`, but no native `gemini` provider. Using Gemini requires routing through `OpenAIProviderConfig.base_url`.
- **Recommendation:** Add a native `GeminiProviderConfig` (with default `temperature=1.0` for Gemini 3+/4 models) alongside the existing providers.

---

### Finding #7 (High — Tool-Call Parsing & Subagent Attribution): Multi-turn `default_api:` tool-call JSON leak + parent name prefix on `subagent` responses
- **Observed Behavior (reproduced live in `reports/triage_report.md`):**
  1. On Turn 2 of a multi-turn `session_id` via Gemini's OpenAI-compatible endpoint under `tool_call_strategy="hybrid"`, the model emitted a JSON tool-call block with Gemini's `default_api:` prefix (`{"tool_calls":[{"name":"default_api:scan_repo_tree",...}]}`), which OpenMinion's hybrid parser did not intercept and instead surfaced verbatim as the assistant's final text output.
  2. Responses returned by `subagent(lead_agent, name="security-auditor", ...)` are prefixed with the parent agent's ID (`triage-lead: ...`) rather than the subagent's own name (`security-auditor: ...`).
- **Recommendation:**
  1. Normalize/strip optional `default_api:` prefixes in `openminion.modules.llm.providers.tool_calling` when matching registered tool names.
  2. Prefix `subagent(...)` output with the subagent's `name` (or expose `agent_name` cleanly on `AgentRunResult`) for clearer multi-agent observability.
