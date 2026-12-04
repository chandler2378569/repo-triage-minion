"""OpenMinion 0.1.25 runtime & ActionPolicy configuration helper.

Supports:
- Cortensor decentralized inference (`LLM_PROVIDER=cortensor`)
- Google Gemini via OpenAI-compatible endpoint (`LLM_PROVIDER=gemini`, default)
- OpenAI (`LLM_PROVIDER=openai`)
- OpenRouter (`LLM_PROVIDER=openrouter`)
"""

from __future__ import annotations

import os
from pathlib import Path

from openminion import APIRuntime, OpenMinionConfig
from openminion.base.config.core import (
    ActionPolicyConfig,
    ActionPolicyMatchConfig,
    ActionPolicyRuleConfig,
    AgentProfileConfig,
)

SAFE_READ_TOOLS = (
    "scan_repo_tree",
    "audit_dependencies",
    "scan_secret_patterns",
)


def build_openminion_config(
    *,
    state_root: Path,
    workspace_root: Path,
    provider_mode: str | None = None,
    model_override: str | None = None,
) -> tuple[OpenMinionConfig, str]:
    """Construct a valid post-CSC OpenMinionConfig with explicit ActionPolicy rules."""
    mode = (provider_mode or os.getenv("LLM_PROVIDER", "gemini")).strip().lower()
    cfg = OpenMinionConfig()

    # Workaround for OpenMinion 0.1.25 post-CSC validation:
    # OpenMinionConfig() leaves `agents` empty by default, which raises ConfigValidationError.
    provider_key = "openai"
    if mode == "cortensor":
        provider_key = "cortensor"
        model_name = model_override or os.getenv("CORTENSOR_MODEL", "gpt-oss-20b")
        cfg.providers.cortensor.base_url = os.getenv(
            "CORTENSOR_BASE_URL", "http://127.0.0.1:8080/api/v2/completions"
        )
        cfg.providers.cortensor.model = model_name
        cfg.providers.cortensor.api_key_env = "CORTENSOR_API_KEY"
    elif mode == "openrouter":
        provider_key = "openrouter"
        model_name = model_override or os.getenv("OPENROUTER_MODEL", "openai/gpt-4.1-mini")
        cfg.providers.openrouter.model = model_name
        cfg.providers.openrouter.api_key_env = "OPENROUTER_API_KEY"
    elif mode == "openai":
        provider_key = "openai"
        model_name = model_override or os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
        cfg.providers.openai.model = model_name
        cfg.providers.openai.api_key_env = "OPENAI_API_KEY"
    else:
        # Gemini via Google's official OpenAI-compatible endpoint
        # (OpenMinion 0.1.25 does not yet ship a native `gemini` provider entry.)
        provider_key = "openai"
        model_name = model_override or os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
        cfg.providers.openai.base_url = "https://generativelanguage.googleapis.com/v1beta/openai"
        cfg.providers.openai.api_key_env = "GEMINI_API_KEY"
        cfg.providers.openai.model = model_name
        cfg.providers.openai.temperature = 1.0

    # Explicit ActionPolicy: valid rule modes in OpenMinion 0.1.25 are ("auto", "ask", "block").
    # Auto-allow verified read-only @tool functions, while enforcing confirmation on destructive tools.
    policy = ActionPolicyConfig(
        mode="auto",
        default_action="require_confirm",
        allow_read_only_without_prompt=True,
        rules=[
            *[
                ActionPolicyRuleConfig(
                    match=ActionPolicyMatchConfig(tool_name=tname),
                    mode="auto",
                )
                for tname in SAFE_READ_TOOLS
            ],
            ActionPolicyRuleConfig(
                match=ActionPolicyMatchConfig(tool_name="purge_untracked_cache"),
                mode="ask",
            ),
        ],
    )
    cfg.action_policy = policy

    cfg.agents = {
        "triage-lead": AgentProfileConfig(
            name="triage-lead",
            role="Lead Repository Triage & Release Readiness Auditor",
            provider=provider_key,
            action_policy=policy,
        ),
        "security-auditor": AgentProfileConfig(
            name="security-auditor",
            role="Focused Security & Secret Hygiene Subagent",
            provider=provider_key,
            action_policy=policy,
        ),
    }
    cfg.default_agent = "triage-lead"

    cfg.runtime.process_mode = "inprocess"
    cfg.runtime.daemon_auto_start = False
    cfg.runtime.memory_enabled = True
    cfg.runtime.memory_root_path = str(state_root / "memory")
    cfg.runtime.tool_workspace_root = str(workspace_root)
    cfg.runtime.debug_enabled = True

    return cfg, model_name


def create_runtime(
    *,
    state_root: Path,
    workspace_root: Path,
    provider_mode: str | None = None,
    model_override: str | None = None,
) -> tuple[APIRuntime, str]:
    state_root.mkdir(parents=True, exist_ok=True)
    cfg, model_name = build_openminion_config(
        state_root=state_root,
        workspace_root=workspace_root,
        provider_mode=provider_mode,
        model_override=model_override,
    )
    rt = APIRuntime.from_config(
        config=cfg,
        home_root=state_root / "home",
        data_root=state_root / "data",
    )
    return rt, model_name
