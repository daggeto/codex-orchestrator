"""Agent profiles: provider-neutral role configuration stored in SQLite.

``roles/*.toml`` files seed the table. A seed row follows its file until a user
edits it; edited rows are never overwritten and report when the file changed.
Running tasks are unaffected by edits because they snapshot role config.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import asdict, fields
from typing import Any

from orchestrator.fallback import check_fallback
from orchestrator.providers import get_provider
from orchestrator.roles.loader import RoleConfig
from orchestrator.state.models import now

logger = logging.getLogger(__name__)
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_FIELDS = {f.name for f in fields(RoleConfig)}


class Conflict(Exception):
    pass


def config_hash(role: RoleConfig) -> str:
    return hashlib.sha256(json.dumps(asdict(role), sort_keys=True).encode()).hexdigest()


def role_from_config(config: dict[str, Any], new: bool = False) -> RoleConfig:
    """Validate an API/DB config (``asdict`` layout) into a RoleConfig.

    ``new`` enforces the slug naming rule; seeded files may use older names."""
    if not isinstance(config, dict):
        raise ValueError("Profile config must be an object")
    data = {k: v for k, v in config.items() if k in _FIELDS}
    if "provider" in config and "backend" not in config:
        data["backend"] = config["provider"]
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or (new and not NAME.match(name)):
        raise ValueError("Profile name must be lowercase letters, digits and dashes")
    for key in ("description", "system_prompt", "sandbox", "approval_policy", "backend"):
        if key in data and not isinstance(data[key], str):
            raise ValueError(f"{key} must be a string")
    for key in ("model", "effort", "mcp_config"):
        if data.get(key) == "":
            data[key] = None
        if data.get(key) is not None and not isinstance(data[key], str):
            raise ValueError(f"{key} must be a string")
    for key in ("features", "config_overrides", "provider_options"):
        if not isinstance(data.get(key, {}), dict):
            raise ValueError(f"{key} must be an object")
    for key in ("tags", "claude_flags"):
        value = data.get(key, [])
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ValueError(f"{key} must be a list of strings")
    for key in ("max_threads", "max_turn_seconds"):
        if key in data and (not isinstance(data[key], int) or data[key] < 0):
            raise ValueError(f"{key} must be a non-negative integer")
    fb = data.get("fallback")
    if fb is not None and not isinstance(fb, dict):
        raise ValueError("fallback must be an object or null")
    if isinstance(fb, dict):
        data["fallback"] = fb = {k: v for k, v in fb.items() if v not in (None, "")}
    role = RoleConfig(**data)
    get_provider(role.backend).validate(role)
    if fb is not None and fb.get("enabled") is not False:
        try:
            check_fallback(role, fb, get_provider)
        except (KeyError, ValueError) as exc:
            raise ValueError(f"Fallback: {exc}") from None
    return role


def _normalized(config: dict[str, Any]) -> dict[str, Any]:
    """Fill fields added after a config was stored so comparisons stay fair."""
    return asdict(RoleConfig(**{k: v for k, v in config.items() if k in _FIELDS}))


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{json.dumps(k)} = {_toml_value(v)}" for k, v in value.items() if v is not None) + " }"
    raise ValueError(f"Cannot export value {value!r}")


def role_to_toml(role: RoleConfig) -> str:
    """Write the same layout ``RoleConfig.from_toml`` reads."""
    data = asdict(role)
    tables = {"features": data.pop("features"), "config": data.pop("config_overrides")}
    lines = ["[role]"]
    for key, value in data.items():
        if value is None or value == {} or value == []:
            continue
        lines.append(f"{key} = {_toml_value(value)}")
    for table, values in tables.items():
        lines += ["", f"[role.{table}]"]
        lines += [f"{json.dumps(k)} = {_toml_value(v)}" for k, v in values.items()]
    return "\n".join(lines) + "\n"


class ProfileService:
    def __init__(self, orch):
        self.orch = orch
        self.store = orch.store

    def _view(self, row: dict) -> dict:
        seed = row.get("seed_config")
        return {
            "name": row["name"], "provider": row["provider"], "config": row["config"],
            "source": row["source"], "version": row["version"],
            "updated_at": row["updated_at"], "created_at": row["created_at"],
            "has_seed": seed is not None,
            "diverged": row["source"] == "user" and seed is not None and _normalized(seed) != _normalized(row["config"]),
        }

    async def sync_seeds(self, seeds: dict[str, RoleConfig]) -> None:
        """Insert new seeds and follow unedited seeds; never overwrite user edits."""
        for name, role in seeds.items():
            config = asdict(role)
            digest = config_hash(role)
            row = await self.store.one("SELECT * FROM agent_profiles WHERE name=?", (name,))
            stamp = now()
            if row is None:
                await self.store.write(
                    "INSERT INTO agent_profiles (name,provider,config_json,source,seed_config_json,seed_hash,version,created_at,updated_at) "
                    "VALUES (?,?,?,?,?,?,1,?,?)",
                    (name, role.backend, json.dumps(config), "seed", json.dumps(config), digest, stamp, stamp))
                await self._revision(name, 1, config, "seed")
            elif row["seed_hash"] != digest:
                if row["source"] == "seed" and not row["deleted_at"]:
                    version = row["version"] + 1
                    await self.store.write(
                        "UPDATE agent_profiles SET provider=?,config_json=?,seed_config_json=?,seed_hash=?,version=?,updated_at=? WHERE name=?",
                        (role.backend, json.dumps(config), json.dumps(config), digest, version, stamp, name))
                    await self._revision(name, version, config, "seed")
                else:
                    await self.store.write(
                        "UPDATE agent_profiles SET seed_config_json=?,seed_hash=? WHERE name=?",
                        (json.dumps(config), digest, name))
        await self.reload()

    async def reload(self) -> None:
        """Replace orch.roles in place so existing references see the change."""
        rows = await self.store.rows(
            "SELECT * FROM agent_profiles WHERE deleted_at IS NULL ORDER BY name")
        roles = {}
        for row in rows:
            try:
                roles[row["name"]] = role_from_config(row["config"])
            except (TypeError, ValueError) as exc:
                # A provider may be uninstalled; keep the row but do not offer it.
                logger.warning("Skipping agent profile %s: %s", row["name"], exc)
                continue
        self.orch.roles.clear()
        self.orch.roles.update(roles)
        # Profile changes can make graph workflows runnable or unrunnable.
        defs = getattr(self.orch, "workflow_defs", None)
        if defs is not None and getattr(self.orch, "_running", False):
            await defs.reload()

    async def _revision(self, name, version, config, source):
        await self.store.write(
            "INSERT OR REPLACE INTO agent_profile_revisions (name,version,config_json,source,created_at) VALUES (?,?,?,?,?)",
            (name, version, json.dumps(config), source, now()))

    async def list(self) -> list[dict]:
        rows = await self.store.rows(
            "SELECT * FROM agent_profiles WHERE deleted_at IS NULL ORDER BY name")
        return [self._view(r) for r in rows]

    async def get(self, name: str) -> dict:
        row = await self.store.one(
            "SELECT * FROM agent_profiles WHERE name=? AND deleted_at IS NULL", (name,))
        if not row:
            raise LookupError("Profile not found")
        return self._view(row)

    async def create(self, config: dict) -> dict:
        role = role_from_config(config, new=True)
        stamp = now()
        row = await self.store.one("SELECT * FROM agent_profiles WHERE name=?", (role.name,))
        if row and not row["deleted_at"]:
            raise Conflict("A profile with this name already exists")
        version = row["version"] + 1 if row else 1
        data = asdict(role)
        if row:
            await self.store.write(
                "UPDATE agent_profiles SET provider=?,config_json=?,source='user',version=?,updated_at=?,deleted_at=NULL WHERE name=?",
                (role.backend, json.dumps(data), version, stamp, role.name))
        else:
            await self.store.write(
                "INSERT INTO agent_profiles (name,provider,config_json,source,version,created_at,updated_at) VALUES (?,?,?,'user',1,?,?)",
                (role.name, role.backend, json.dumps(data), stamp, stamp))
        await self._revision(role.name, version, data, "user")
        await self.reload()
        return await self.get(role.name)

    async def update(self, name: str, config: dict, expected_version: int | None) -> dict:
        role = role_from_config({**config, "name": name})
        return await self._replace(name, asdict(role), expected_version, "user")

    async def _replace(self, name, data, expected_version, source):
        current = await self.get(name)
        if expected_version is not None and current["version"] != expected_version:
            raise Conflict("Profile changed since it was loaded; reload and reapply your edits")
        version = current["version"] + 1
        rowcount = await self.store.write(
            "UPDATE agent_profiles SET provider=?,config_json=?,source=?,version=?,updated_at=? "
            "WHERE name=? AND version=? AND deleted_at IS NULL",
            (data["backend"], json.dumps(data), source, version, now(), name, current["version"]))
        if rowcount != 1:
            raise Conflict("Profile changed concurrently; reload and retry")
        await self._revision(name, version, data, source)
        await self.reload()
        return await self.get(name)

    async def reset_to_seed(self, name: str) -> dict:
        row = await self.store.one("SELECT * FROM agent_profiles WHERE name=?", (name,))
        if not row or row["seed_config"] is None:
            raise LookupError("No seed file exists for this profile")
        if row["deleted_at"]:
            await self.store.write("UPDATE agent_profiles SET deleted_at=NULL WHERE name=?", (name,))
        return await self._replace(name, row["seed_config"], None, "seed")

    async def delete(self, name: str) -> None:
        await self.get(name)
        await self.store.write(
            "UPDATE agent_profiles SET deleted_at=?,updated_at=? WHERE name=?", (now(), now(), name))
        await self.reload()

    async def revisions(self, name: str) -> list[dict]:
        return await self.store.rows(
            "SELECT version,source,created_at,config_json FROM agent_profile_revisions WHERE name=? ORDER BY version DESC",
            (name,))

    async def import_toml(self, text: str, replace: bool = False) -> dict:
        import tomllib
        try:
            role = RoleConfig.from_toml_text(text)
        except (tomllib.TOMLDecodeError, TypeError) as exc:
            raise ValueError(f"Invalid role TOML: {exc}") from None
        exists = await self.store.one(
            "SELECT version FROM agent_profiles WHERE name=? AND deleted_at IS NULL", (role.name,))
        if exists:
            if not replace:
                raise Conflict("A profile with this name already exists")
            return await self.update(role.name, asdict(role), None)
        return await self.create(asdict(role))

    async def export_toml(self, name: str) -> str:
        return role_to_toml(role_from_config((await self.get(name))["config"]))
