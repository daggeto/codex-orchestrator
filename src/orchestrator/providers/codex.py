"""OpenAI Codex provider (``codex app-server`` over WebSocket)."""

from __future__ import annotations

from orchestrator.agents.codex import CodexAgent
from orchestrator.providers.base import Provider, ProviderCapabilities, ProviderContext
from orchestrator.roles.loader import RoleConfig


class CodexProvider(Provider):
    id = "codex"
    display_name = "OpenAI Codex"
    binary = "codex"
    capabilities = ProviderCapabilities(
        resume_threads=True,
        fork_threads=True,
        images=True,
        reasoning_effort_levels=("minimal", "low", "medium", "high", "xhigh", "max"),
        needs_port=True,
    )

    def list_models(self):
        return [{"id": m, "label": m} for m in ("gpt-6.1-sol", "gpt-6-luna", "gpt-5.4")]

    def settings_schema(self):
        return {
            "type": "object",
            "properties": {
                "features": {
                    "type": "object", "title": "Feature flags",
                    "description": "Passed as --enable/--disable to codex app-server.",
                    "additionalProperties": {"type": "boolean"},
                },
                "config": {
                    "type": "object", "title": "Config overrides",
                    "description": "Passed as -c key=value. Values are TOML literals.",
                    "additionalProperties": {"type": "string"},
                },
            },
        }

    def create_agent(self, agent_id: str, role: RoleConfig, ctx: ProviderContext):
        if ctx.allocate_port is None:
            raise RuntimeError("Codex agents require a port allocator")
        return CodexAgent(agent_id=agent_id, role=role, port=ctx.allocate_port(agent_id))
