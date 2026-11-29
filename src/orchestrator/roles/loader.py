"""Role configuration loading from TOML files."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def _configured_string(value: Any) -> str | None:
    """Unwrap TOML literals passed verbatim to backend -c without changing them."""
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    if value.startswith(('"', "'")):
        try:
            decoded = tomllib.loads(f"value = {value}")["value"]
            if isinstance(decoded, str):
                return decoded
        except tomllib.TOMLDecodeError:
            pass
    return value


@dataclass
class RoleConfig:
    name: str
    backend: str = "codex"  # provider id, see orchestrator.providers
    description: str = ""
    system_prompt: str = ""
    model: str | None = None
    effort: str | None = None  # provider-neutral reasoning effort
    sandbox: str = "workspace-write"
    approval_policy: str = "on-failure"
    max_threads: int = 5
    features: dict[str, bool] = field(default_factory=dict)
    config_overrides: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    # Provider-specific options described by Provider.settings_schema()
    provider_options: dict[str, Any] = field(default_factory=dict)
    # Claude-specific (legacy location; also accepted in provider_options)
    claude_flags: list[str] = field(default_factory=list)
    mcp_config: str | None = None
    # Resource limits
    max_turn_seconds: int = 0  # Zero disables the elapsed-time limit.
    max_tokens_per_turn: int | None = None
    # Provider-limit fallback: None = built-in default, {"enabled": False} = off,
    # or {"provider", "model", "effort"}. See orchestrator.fallback.
    fallback: dict[str, Any] | None = None

    @property
    def provider(self) -> str:
        return self.backend

    @property
    def configured_model(self) -> str | None:
        value = self.model or self.config_overrides.get("model")
        return _configured_string(value)

    @property
    def reasoning_effort(self) -> str | None:
        if self.effort:
            return self.effort
        value = self.config_overrides.get("model_reasoning_effort")
        return _configured_string(value)

    @classmethod
    def from_toml(cls, path: Path) -> RoleConfig:
        with open(path, "rb") as f:
            data = tomllib.load(f)
        return cls.from_dict(data)

    @classmethod
    def from_toml_text(cls, text: str) -> RoleConfig:
        return cls.from_dict(tomllib.loads(text))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RoleConfig:
        """Build from the TOML layout (``[role]`` table, ``config`` sub-table)."""
        role_data = dict(data.get("role", data))

        features = role_data.pop("features", {})
        config_overrides = role_data.pop("config", {})
        claude_flags = role_data.pop("claude_flags", [])
        tags = role_data.pop("tags", [])
        provider_options = role_data.pop("provider_options", {})
        if "provider" in role_data:
            role_data["backend"] = role_data.pop("provider")

        known_fields = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in role_data.items() if k in known_fields}

        return cls(
            **filtered,
            features=features,
            config_overrides=config_overrides,
            claude_flags=claude_flags,
            tags=tags,
            provider_options=provider_options,
        )


def load_role(path: Path) -> RoleConfig:
    return RoleConfig.from_toml(path)


def load_all_roles(roles_dir: Path) -> dict[str, RoleConfig]:
    roles = {}
    if not roles_dir.exists():
        return roles
    for p in sorted(roles_dir.glob("*.toml")):
        role = RoleConfig.from_toml(p)
        roles[role.name] = role
    return roles
