"""Anthropic Claude Code provider (``claude --print`` with stream-json)."""

from __future__ import annotations

from orchestrator.agents.claude import ClaudeAgent
from orchestrator.providers.base import Provider, ProviderCapabilities, ProviderContext
from orchestrator.roles.loader import RoleConfig


class ClaudeProvider(Provider):
    id = "claude"
    display_name = "Anthropic Claude Code"
    binary = "claude"
    capabilities = ProviderCapabilities(
        # Sessions resume only while the owning process remembers them.
        resume_threads=False,
        images=True,
        reasoning_effort_levels=("low", "medium", "high", "xhigh", "max"),
    )

    def list_models(self):
        return [
            {"id": "claude-opus-5-5", "label": "Claude Opus 5.5"},
            {"id": "claude-sonnet-5-5", "label": "Claude Sonnet 5.5"},
            {"id": "claude-haiku-5-5", "label": "Claude Haiku 5.5"},
            {"id": "claude-fable-5-2", "label": "Claude Fable 5.2"},
        ]

    def settings_schema(self):
        return {
            "type": "object",
            "properties": {
                "claude_flags": {
                    "type": "array", "title": "Extra CLI flags",
                    "description": "Appended to every claude invocation.",
                    "items": {"type": "string"},
                },
                "mcp_config": {"type": "string", "title": "MCP config path"},
            },
        }

    def create_agent(self, agent_id: str, role: RoleConfig, ctx: ProviderContext):
        return ClaudeAgent(agent_id=agent_id, role=role)
