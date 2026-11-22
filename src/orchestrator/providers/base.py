"""Provider contract shared by every model backend.

A provider turns a provider-neutral agent profile (``RoleConfig``) into a running
``Agent``. Every provider must emit the normalized ``StreamEvent`` vocabulary in
``orchestrator.protocol.events`` so workflows, transcripts and the web UI never
depend on a specific backend.
"""

from __future__ import annotations

import shutil
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Callable

from orchestrator.roles.loader import RoleConfig

if TYPE_CHECKING:
    from orchestrator.agents.base import Agent

SANDBOX_MODES = ("read-only", "workspace-write", "danger-full-access")
APPROVAL_MODES = ("auto-approve", "on-failure", "on-request", "never")


@dataclass(frozen=True)
class ProviderCapabilities:
    resume_threads: bool = False
    fork_threads: bool = False
    images: bool = False
    reasoning_effort_levels: tuple[str, ...] = ()
    sandbox_modes: tuple[str, ...] = SANDBOX_MODES
    approval_modes: tuple[str, ...] = APPROVAL_MODES
    needs_port: bool = False


@dataclass
class ProviderContext:
    """Registry services a provider may need while constructing an agent."""
    allocate_port: Callable[[str], int] | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class Provider(ABC):
    id: str = ""
    display_name: str = ""
    binary: str | None = None
    capabilities: ProviderCapabilities = ProviderCapabilities()

    def available(self) -> bool:
        return not self.binary or shutil.which(self.binary) is not None

    def list_models(self) -> list[dict[str, str]]:
        """Suggested models. Profiles may still name any model the backend accepts."""
        return []

    def settings_schema(self) -> dict[str, Any]:
        """JSON Schema for ``RoleConfig.provider_options``, rendered by the web editor."""
        return {"type": "object", "properties": {}}

    def validate(self, role: RoleConfig) -> None:
        caps = self.capabilities
        if role.effort and role.effort not in caps.reasoning_effort_levels:
            raise ValueError(f"{self.display_name} does not support effort '{role.effort}'")
        if role.sandbox and role.sandbox not in caps.sandbox_modes:
            raise ValueError(f"{self.display_name} does not support sandbox '{role.sandbox}'")
        if role.approval_policy and role.approval_policy not in caps.approval_modes:
            raise ValueError(f"{self.display_name} does not support approval '{role.approval_policy}'")

    @abstractmethod
    def create_agent(self, agent_id: str, role: RoleConfig, ctx: ProviderContext) -> Agent:
        """Construct (but do not start) an agent for this profile."""

    def describe(self) -> dict[str, Any]:
        caps = asdict(self.capabilities)
        return {
            "id": self.id,
            "display_name": self.display_name,
            "available": self.available(),
            "capabilities": {k: list(v) if isinstance(v, tuple) else v for k, v in caps.items()},
            "models": self.list_models(),
            "settings_schema": self.settings_schema(),
        }
