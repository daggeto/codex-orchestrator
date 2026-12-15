"""User-built graph workflows stored in SQLite and compiled into ``orch.workflows``.

Built-in Python workflows stay read-only ("system"). Running tasks keep the
compiled workflow they started with; checkpoints detect later definition changes
through ``Workflow.signature``.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from orchestrator.fallback import default_fallback
from orchestrator.state.models import now
from orchestrator.workflows.graph import GraphError, compile_graph, parse_graph, preview_graph, validate_graph

logger = logging.getLogger(__name__)
_INHERIT_MARKER = "workflow_fallbacks_inherit"
_DESIGN_FILE_MARKER = "workflow_design_file_inputs"
# Seeded nodes whose prompts and outputs changed when design file mode was added.
_DESIGN_FILE_NODES = ("ux", "plan", "implement", "ux-review")
_DESIGN_FOLDER_MARKER = "workflow_design_folder_inputs"
_DESIGN_SYSTEM_SPLIT_MARKER = "workflow_design_system_split_build"
_QA_CHECKS_MARKER = "workflow_fresh_qa_checks"
_HOW_TO_RUN_MARKER = "workflow_how_to_run_handoff"
_CAPTURE_MARKER = "workflow_capture_nodes"
_APPROVED_BRIEF_MARKER = "workflow_approved_brief_skip"
_BASELINE_CHECKS_MARKER = "workflow_baseline_checks"


class Conflict(Exception):
    pass


def _preamble(name: str):
    from orchestrator.workflows.feedback import FEEDBACK_WORKFLOW, feedback_preamble
    return feedback_preamble() if name == FEEDBACK_WORKFLOW else None


class WorkflowDefService:
    def __init__(self, orch):
        self.orch = orch
        self.store = orch.store
        self.errors: dict[str, list[dict[str, str]]] = {}
        self._compiled: set[str] = set()

    @property
    def reserved(self) -> set[str]:
        return {name for name in self.orch.workflows if name not in self._compiled}

    def check(self, definition: Any, *, name: str | None = None):
        graph, errors = parse_graph(definition)
        if graph is not None and name is not None:
            graph.name = name
        if graph is not None and not errors:
            reserved = self.reserved - ({graph.name} if graph.name in self._compiled else set())
            errors = validate_graph(graph, self.orch.roles, reserved)
        return graph, errors

    async def seed_defaults(self) -> None:
        """Create each default graph once. A user edit or deletion is never overwritten."""
        from orchestrator.workflows.feature_graph import FEATURE_GRAPH
        from orchestrator.workflows.feature_lite import FEATURE_LITE_GRAPH
        from orchestrator.workflows.design_system import DESIGN_SYSTEM_GRAPH
        from orchestrator.workflows.feedback import FEEDBACK_GRAPH
        from orchestrator.workflows.feature_designed import FEATURE_DESIGNED_GRAPH
        for default in (FEEDBACK_GRAPH, FEATURE_GRAPH, FEATURE_LITE_GRAPH, FEATURE_DESIGNED_GRAPH, DESIGN_SYSTEM_GRAPH):
            name = default['name']
            if await self.store.one("SELECT name FROM workflow_defs WHERE name=?", (name,)):
                continue
            graph, errors = self.check(default)
            if errors:
                logger.warning("Default workflow %s was not seeded: %s", name, errors)
                continue
            stamp, data = now(), graph.to_dict()
            await self.store.write("INSERT INTO workflow_defs (name,definition_json,version,created_at,updated_at) VALUES (?,?,1,?,?)",
                                   (name, json.dumps(data), stamp, stamp))
            await self._revision(name, 1, data)

    async def inherit_profile_fallbacks(self) -> None:
        """Once, drop node fallbacks that startup filled with the built-in default.

        Those nodes then follow their agent profile's fallback. Explicit null
        opt-outs and fallbacks that differ from the default are kept."""
        if await self.store.one("SELECT value FROM meta WHERE key=?", (_INHERIT_MARKER,)):
            return await self.reload()
        rows = await self.store.rows("SELECT * FROM workflow_defs WHERE deleted_at IS NULL")
        for row in rows:
            data = row["definition"]
            changed = False
            for node in data.get("nodes", []):
                role = self.orch.roles.get(node.get("profile"))
                if role is None or not isinstance(node.get("fallback"), dict):
                    continue
                if node["fallback"] == default_fallback(role):
                    del node["fallback"]
                    changed = True
            if changed:
                version = row["version"] + 1
                await self.store.write(
                    "UPDATE workflow_defs SET definition_json=?,version=?,updated_at=? WHERE name=?",
                    (json.dumps(data), version, now(), row["name"]))
                await self._revision(row["name"], version, data)
        await self.store.write("INSERT OR REPLACE INTO meta VALUES (?, ?)", (_INHERIT_MARKER, now()))
        await self.reload()

    async def adopt_design_file_inputs(self) -> None:
        """Once, give stored feature graphs the seeded design file prompts.

        Graphs seeded before design file mode never see new seeds. Each affected
        node gets the current seed's instructions and outputs unless it already
        reads {{design_file}}. The previous definition stays in the revision history."""
        if await self.store.one("SELECT value FROM meta WHERE key=?", (_DESIGN_FILE_MARKER,)):
            return
        from orchestrator.design_files import DESIGN_FILE_PLACEHOLDER
        from orchestrator.workflows.feature_graph import FEATURE_GRAPH
        from orchestrator.workflows.feature_lite import FEATURE_LITE_GRAPH
        for seed in (FEATURE_GRAPH, FEATURE_LITE_GRAPH):
            row = await self.store.one("SELECT * FROM workflow_defs WHERE name=? AND deleted_at IS NULL", (seed["name"],))
            if not row:
                continue
            data = row["definition"]
            if any(DESIGN_FILE_PLACEHOLDER in (node.get("instructions") or "") for node in data.get("nodes", [])):
                continue
            seeded = {node["id"]: node for node in seed["nodes"]}
            changed = False
            for node in data.get("nodes", []):
                source = seeded.get(node.get("id"))
                if node.get("id") in _DESIGN_FILE_NODES and source and node.get("profile") == source["profile"]:
                    node["instructions"], node["outputs"] = source["instructions"], list(source["outputs"])
                    changed = True
            if changed and not self.check(data)[1]:
                version = row["version"] + 1
                await self.store.write(
                    "UPDATE workflow_defs SET definition_json=?,version=?,updated_at=? WHERE name=?",
                    (json.dumps(data), version, now(), row["name"]))
                await self._revision(row["name"], version, data)
                logger.info("Workflow %s now reads an optional design input", row["name"])
        await self.store.write("INSERT OR REPLACE INTO meta VALUES (?, ?)", (_DESIGN_FILE_MARKER, now()))
        await self.reload()

    async def adopt_design_folder_inputs(self) -> None:
        """Once, move stored feature graphs from Pencil files to design folders.

        Only graphs that still carry the Pencil prompts change: their design nodes
        get the current seed's instructions and outputs, where the node still uses
        the seeded profile. Graphs without Pencil prompts are left alone. The
        previous definition stays in the revision history."""
        if await self.store.one("SELECT value FROM meta WHERE key=?", (_DESIGN_FOLDER_MARKER,)):
            return
        from orchestrator.workflows.feature_graph import FEATURE_GRAPH
        from orchestrator.workflows.feature_lite import FEATURE_LITE_GRAPH
        for seed in (FEATURE_GRAPH, FEATURE_LITE_GRAPH):
            row = await self.store.one("SELECT * FROM workflow_defs WHERE name=? AND deleted_at IS NULL", (seed["name"],))
            if not row:
                continue
            data = row["definition"]
            if not any("pencil" in (node.get("instructions") or "").lower() for node in data.get("nodes", [])):
                continue
            seeded = {node["id"]: node for node in seed["nodes"]}
            changed = False
            for node in data.get("nodes", []):
                source = seeded.get(node.get("id"))
                if node.get("id") in _DESIGN_FILE_NODES and source and node.get("profile") == source["profile"]:
                    node["instructions"], node["outputs"] = source["instructions"], list(source["outputs"])
                    changed = True
            if changed and not self.check(data)[1]:
                version = row["version"] + 1
                await self.store.write(
                    "UPDATE workflow_defs SET definition_json=?,version=?,updated_at=? WHERE name=?",
                    (json.dumps(data), version, now(), row["name"]))
                await self._revision(row["name"], version, data)
                logger.info("Workflow %s now reads design folders instead of Pencil files", row["name"])
        await self.store.write("INSERT OR REPLACE INTO meta VALUES (?, ?)", (_DESIGN_FOLDER_MARKER, now()))
        await self.reload()

    async def adopt_fresh_qa_checks(self) -> None:
        """Once, isolate seeded checks conversations without replacing edited nodes."""
        if await self.store.one("SELECT value FROM meta WHERE key=?", (_QA_CHECKS_MARKER,)):
            return
        from orchestrator.workflows.feature_graph import FEATURE_GRAPH
        from orchestrator.workflows.feature_designed import FEATURE_DESIGNED_GRAPH
        for seed in (FEATURE_GRAPH, FEATURE_DESIGNED_GRAPH):
            row = await self.store.one("SELECT * FROM workflow_defs WHERE name=? AND deleted_at IS NULL", (seed['name'],))
            if not row:
                continue
            data = row['definition']
            source = next(node for node in seed['nodes'] if node['id'] == 'checks')
            # Compare normalized nodes: stored definitions include parser defaults.
            def shape(node):
                graph, errors = parse_graph({'nodes': [node]})
                if errors:
                    return None
                return {key: value for key, value in graph.to_dict()['nodes'][0].items()
                        if key not in {'fresh_thread', 'position'}}
            expected = shape(source)
            changed = False
            for node in data.get('nodes', []):
                if (node.get('id') == 'checks' and node.get('fresh_thread') is not True
                        and shape(node) == expected):
                    node['fresh_thread'] = True
                    changed = True
            if changed and not self.check(data)[1]:
                version = row['version'] + 1
                await self.store.write(
                    "UPDATE workflow_defs SET definition_json=?,version=?,updated_at=? WHERE name=?",
                    (json.dumps(data), version, now(), row['name']))
                await self._revision(row['name'], version, data)
        await self.store.write("INSERT OR REPLACE INTO meta VALUES (?, ?)", (_QA_CHECKS_MARKER, now()))
        await self.reload()

    async def adopt_split_design_system_build(self) -> None:
        """Once, replace an unedited stored design-system graph with the split-build seed.

        The seed now builds the foundation with the architect and the remaining
        components with a faster writer. Only a graph that still has the single
        ``build`` node and was never edited (version 1) is replaced; edited graphs
        are left alone. The previous definition stays in the revision history and
        running tasks keep the workflow they started with."""
        if await self.store.one("SELECT value FROM meta WHERE key=?", (_DESIGN_SYSTEM_SPLIT_MARKER,)):
            return
        from orchestrator.workflows.design_system import DESIGN_SYSTEM_GRAPH
        name = DESIGN_SYSTEM_GRAPH["name"]
        row = await self.store.one("SELECT * FROM workflow_defs WHERE name=? AND deleted_at IS NULL", (name,))
        ids = {node.get("id") for node in (row["definition"].get("nodes", []) if row else [])}
        if row and "build" in ids and "build-foundation" not in ids:
            if row["version"] != 1:
                logger.info("Workflow %s was edited, so it keeps its single build step", name)
            else:
                graph, errors = self.check(DESIGN_SYSTEM_GRAPH)
                if errors:
                    # Retry on the next start, for example once the writer profile loads.
                    logger.warning("Workflow %s kept its single build step: %s", name, errors)
                    return
                else:
                    data, version = graph.to_dict(), row["version"] + 1
                    await self.store.write(
                        "UPDATE workflow_defs SET definition_json=?,version=?,updated_at=? WHERE name=?",
                        (json.dumps(data), version, now(), name))
                    await self._revision(name, version, data)
                    logger.info("Workflow %s now builds the foundation and components in separate steps", name)
        await self.store.write("INSERT OR REPLACE INTO meta VALUES (?, ?)", (_DESIGN_SYSTEM_SPLIT_MARKER, now()))
        await self.reload()

    async def adopt_how_to_run(self) -> None:
        """Once, give stored implementation graphs the "how to run it" handoff.

        Implement nodes gain the required how_to_run output and its prompt paragraph,
        and the acceptance node shows it first. Edited wording is kept: the handoff is
        added, never substituted."""
        from orchestrator.workflows.handoff import ACCEPTANCE_NODES, adopt
        await self._adopt_once(_HOW_TO_RUN_MARKER, ACCEPTANCE_NODES, adopt,
                               "now reports how to run the work at acceptance")

    async def adopt_capture_nodes(self) -> None:
        """Once, add the screenshot capture step to stored implementation graphs.

        It goes where the seeds put it (workflows/capture.py CAPTURE_POINTS), only
        when the two neighbouring nodes are still connected as seeded."""
        from orchestrator.workflows.capture import CAPTURE_POINTS, adopt
        await self._adopt_once(_CAPTURE_MARKER, CAPTURE_POINTS, adopt, "now takes screenshots for review")

    async def adopt_approved_brief_skip(self) -> None:
        """Once, let stored feature-designed plan approval pass on an approved, unchanged design."""
        from orchestrator.workflows.approved_brief import SKIPPABLE_APPROVALS, adopt
        await self._adopt_once(_APPROVED_BRIEF_MARKER, SKIPPABLE_APPROVALS, adopt,
                               "now skips plan approval when the approved design is unchanged")

    async def adopt_baseline_checks(self) -> None:
        """Once, let stored checks nodes compare failures with the task's base commit."""
        from orchestrator.workflows.baseline import CHECK_NODES, adopt
        await self._adopt_once(_BASELINE_CHECKS_MARKER, CHECK_NODES, adopt,
                               "now reports failures that already exist on the base commit as pre-existing")

    async def _adopt_once(self, marker: str, names, adopt, done: str) -> None:
        """Apply ``adopt(name, definition)`` once to each named stored graph.

        A changed definition is saved as a new version; the previous one stays in
        the revision history and running tasks keep the workflow they started with."""
        if await self.store.one("SELECT value FROM meta WHERE key=?", (marker,)):
            return
        for name in names:
            row = await self.store.one("SELECT * FROM workflow_defs WHERE name=? AND deleted_at IS NULL", (name,))
            if not row:
                continue
            data = row["definition"]
            if not adopt(name, data):
                continue
            errors = self.check(data, name=name)[1]
            if errors:
                logger.warning("Workflow %s was left unchanged: %s", name, errors)
                continue
            version = row["version"] + 1
            await self.store.write(
                "UPDATE workflow_defs SET definition_json=?,version=?,updated_at=? WHERE name=?",
                (json.dumps(data), version, now(), name))
            await self._revision(name, version, data)
            logger.info("Workflow %s %s", name, done)
        await self.store.write("INSERT OR REPLACE INTO meta VALUES (?, ?)", (marker, now()))
        await self.reload()

    async def reload(self) -> None:
        rows = await self.store.rows("SELECT * FROM workflow_defs WHERE deleted_at IS NULL")
        for name in self._compiled:
            self.orch.workflows.pop(name, None)
        self._compiled.clear()
        self.errors.clear()
        reserved = set(self.orch.workflows)
        for row in rows:
            graph, errors = parse_graph(row["definition"])
            if graph is None or errors:
                self.errors[row["name"]] = errors
                continue
            graph.name = row["name"]
            try:
                self.orch.workflows[row["name"]] = compile_graph(graph, self.orch.roles, reserved,
                                                                 preamble=_preamble(row["name"]))
                self._compiled.add(row["name"])
            except GraphError as exc:
                self.errors[row["name"]] = exc.errors
                logger.warning("Workflow %s is not runnable: %s", row["name"], exc)

    def _view(self, row) -> dict[str, Any]:
        return {"name": row["name"], "definition": row["definition"], "version": row["version"],
                "updated_at": row["updated_at"], "created_at": row["created_at"],
                "runnable": row["name"] in self._compiled, "errors": self.errors.get(row["name"], [])}

    async def list(self) -> dict[str, Any]:
        rows = await self.store.rows("SELECT * FROM workflow_defs WHERE deleted_at IS NULL ORDER BY name")
        system = [{"name": name, "description": wf.description, "required_roles": wf.required_roles}
                  for name, wf in sorted(self.orch.workflows.items()) if name not in self._compiled]
        return {"workflows": [self._view(r) for r in rows], "system": system}

    async def get(self, name: str) -> dict[str, Any]:
        row = await self.store.one("SELECT * FROM workflow_defs WHERE name=? AND deleted_at IS NULL", (name,))
        if not row:
            raise LookupError("Workflow not found")
        return self._view(row)

    async def create(self, definition: Any) -> dict[str, Any]:
        graph, errors = self.check(definition)
        if errors:
            raise GraphError(errors)
        row = await self.store.one("SELECT * FROM workflow_defs WHERE name=?", (graph.name,))
        if row and not row["deleted_at"]:
            raise Conflict("A workflow with this name already exists")
        data, stamp = graph.to_dict(), now()
        version = row["version"] + 1 if row else 1
        if row:
            await self.store.write("UPDATE workflow_defs SET definition_json=?,version=?,updated_at=?,deleted_at=NULL WHERE name=?",
                                   (json.dumps(data), version, stamp, graph.name))
        else:
            await self.store.write("INSERT INTO workflow_defs (name,definition_json,version,created_at,updated_at) VALUES (?,?,1,?,?)",
                                   (graph.name, json.dumps(data), stamp, stamp))
        await self._revision(graph.name, version, data)
        await self.reload()
        return await self.get(graph.name)

    async def update(self, name: str, definition: Any, expected_version: int | None) -> dict[str, Any]:
        current = await self.get(name)
        graph, errors = self.check(definition, name=name)
        if errors:
            raise GraphError(errors)
        if expected_version is not None and expected_version != current["version"]:
            raise Conflict("Workflow changed since it was loaded; reload and reapply your edits")
        version, data = current["version"] + 1, graph.to_dict()
        count = await self.store.write(
            "UPDATE workflow_defs SET definition_json=?,version=?,updated_at=? WHERE name=? AND version=? AND deleted_at IS NULL",
            (json.dumps(data), version, now(), name, current["version"]))
        if count != 1:
            raise Conflict("Workflow changed concurrently; reload and retry")
        await self._revision(name, version, data)
        await self.reload()
        return await self.get(name)

    async def delete(self, name: str) -> None:
        await self.get(name)
        await self.store.write("UPDATE workflow_defs SET deleted_at=?,updated_at=? WHERE name=?", (now(), now(), name))
        await self.reload()

    async def revisions(self, name: str) -> list[dict[str, Any]]:
        return await self.store.rows(
            "SELECT version,created_at,definition_json FROM workflow_def_revisions WHERE name=? ORDER BY version DESC", (name,))

    async def _revision(self, name, version, data):
        await self.store.write(
            "INSERT OR REPLACE INTO workflow_def_revisions (name,version,definition_json,created_at) VALUES (?,?,?,?)",
            (name, version, json.dumps(data), now()))

    def preview(self, definition: Any, sample_task: str) -> list[dict[str, Any]]:
        graph, errors = parse_graph(definition)
        if graph is None or errors:
            raise GraphError(errors)
        return preview_graph(graph, self.orch.roles, sample_task)
