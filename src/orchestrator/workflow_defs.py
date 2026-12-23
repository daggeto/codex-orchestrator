"""User-built graph workflows stored in SQLite and compiled into ``orch.workflows``.

Running tasks keep their compiled definition. Continuation resolves saved step ids;
the recorded signature is evidence, not a continuation guard.
"""

from __future__ import annotations

from copy import deepcopy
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
_NO_VISUAL_QA_MARKER = "workflow_remove_visual_qa_2026_12"
_APPROVED_BRIEF_MARKER = "workflow_approved_brief_skip"
_BASELINE_CHECKS_MARKER = "workflow_baseline_checks"
_CHECKS_SETUP_MARKER = "workflow_checks_prepare_dependencies"
_LANES_MARKER = "workflow_lane_conditions"
_ONE_FIX_MARKER = "workflow_small_change_one_fix_2026_12"
_RETIRE_MARKER = "workflow_retire_unused_2026_12"
_OLD_CHECKS_TEXT = "Do not edit source, install dependencies or perform browser acceptance."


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

    def check(self, definition: Any, *, name: str | None = None, allow_fixed=False):
        graph, errors = parse_graph(definition)
        if not allow_fixed and isinstance(definition, dict):
            for i, node in enumerate(definition.get('nodes') or []):
                if isinstance(node, dict) and node.get('kind') == 'step':
                    errors.append({'path': f'nodes[{i}].kind', 'message': "Fixed steps come only from the app's default workflows"})
            if 'settings' in definition:
                errors.append({'path': 'nodes[0].kind', 'message': "Fixed settings come only from the app's default workflows"})
        if graph is not None and name is not None:
            graph.name = name
        if graph is not None and not errors:
            reserved = self.reserved - ({graph.name} if graph.name in self._compiled else set())
            errors = validate_graph(graph, self.orch.roles, reserved)
        return graph, errors

    async def seed_defaults(self) -> None:
        """Insert once, including tombstones; missing profiles still leave visible rows."""
        from orchestrator.workflows.feature_graph import FEATURE_GRAPH
        from orchestrator.workflows.feature_lite import FEATURE_LITE_GRAPH
        from orchestrator.workflows.design_system import DESIGN_SYSTEM_GRAPH
        from orchestrator.workflows.feedback import FEEDBACK_GRAPH
        from orchestrator.workflows.feature_designed import FEATURE_DESIGNED_GRAPH
        from orchestrator.workflows.builtins import builtin_graph_seeds
        for default in [FEEDBACK_GRAPH, FEATURE_GRAPH, FEATURE_LITE_GRAPH, FEATURE_DESIGNED_GRAPH, DESIGN_SYSTEM_GRAPH, *builtin_graph_seeds()]:
            graph, errors = parse_graph(default)
            if errors or graph is None:
                raise GraphError(errors)
            data, stamp = graph.to_dict(), now()
            async with self.store.transaction() as db:
                cursor = await db.execute(
                    "INSERT OR IGNORE INTO workflow_defs (name,definition_json,version,created_at,updated_at) VALUES (?,?,1,?,?)",
                    (graph.name, json.dumps(data), stamp, stamp))
                if cursor.rowcount == 1:
                    await db.execute(
                        "INSERT INTO workflow_def_revisions (name,version,definition_json,created_at) VALUES (?,1,?,?)",
                        (graph.name, json.dumps(data), stamp))

    async def adopt_builtin_graphs(self):
        """Adopt previously reserved shadow names once, retaining their history."""
        from orchestrator.workflows.builtins import builtin_graph_seeds
        marker = 'workflow_builtin_graphs_v1'
        async with self.store.transaction() as db:
            cursor = await db.execute('SELECT value FROM meta WHERE key=?', (marker,))
            if await cursor.fetchone():
                return
            for seed in builtin_graph_seeds():
                cursor = await db.execute('SELECT * FROM workflow_defs WHERE name=?', (seed['name'],))
                row = await cursor.fetchone()
                if not row or json.loads(row['definition_json']).get('settings', {}).get('template') == seed['name']:
                    continue
                version, stamp = row['version'] + 1, now()
                await db.execute('UPDATE workflow_defs SET definition_json=?,version=?,updated_at=?,deleted_at=NULL WHERE name=?',
                                 (json.dumps(seed), version, stamp, seed['name']))
                await db.execute('INSERT INTO workflow_def_revisions (name,version,definition_json,created_at) VALUES (?,?,?,?)',
                                 (seed['name'], version, json.dumps(seed), stamp))
            await db.execute('INSERT INTO meta VALUES (?,?)', (marker, now()))

    async def retire_unused(self) -> None:
        """Once, delete the workflows and agent profiles retired by the usage audit.

        Rows are tombstoned like a manual delete: revisions stay, and seeding never
        recreates a tombstoned name. A retired profile that a remaining workflow
        still uses is kept."""
        from orchestrator.workflow_audit import profiles_in
        from orchestrator.workflows.builtins import RETIRED_PROFILES, RETIRED_WORKFLOWS
        if await self.store.one("SELECT value FROM meta WHERE key=?", (_RETIRE_MARKER,)):
            return
        for name in sorted(RETIRED_WORKFLOWS):
            if await self.store.write("UPDATE workflow_defs SET deleted_at=?,updated_at=? WHERE name=? AND deleted_at IS NULL",
                                      (now(), now(), name)):
                logger.info("Workflow %s retired", name)
        used: set[str] = set()
        for row in await self.store.rows("SELECT definition_json FROM workflow_defs WHERE deleted_at IS NULL"):
            profiles_in(row["definition"], used)
        retired_profiles = False
        for name in sorted(RETIRED_PROFILES - used):
            if await self.store.write("UPDATE agent_profiles SET deleted_at=?,updated_at=? WHERE name=? AND deleted_at IS NULL",
                                      (now(), now(), name)):
                logger.info("Agent profile %s retired", name)
                retired_profiles = True
        await self.store.write("INSERT OR REPLACE INTO meta VALUES (?, ?)", (_RETIRE_MARKER, now()))
        profiles = getattr(self.orch, "profiles", None)
        if retired_profiles and profiles is not None:
            await profiles.reload()
        await self.reload()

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

    async def remove_visual_qa(self) -> None:
        """Once, drop screenshot capture and the visual UX review from stored graphs.

        The developer checks screens by hand. Inputs of a removed node are joined
        to its successors (workflows/capture.py remove_visual_qa); the previous
        version stays in the revision history and running tasks keep theirs."""
        from orchestrator.workflows.capture import VISUAL_QA_GRAPHS, remove_visual_qa
        await self._adopt_once(_NO_VISUAL_QA_MARKER, VISUAL_QA_GRAPHS, remove_visual_qa,
                               "no longer takes screenshots or runs a visual UX review")
        await self.reload()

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

    async def adopt_lanes(self) -> None:
        """Once, let stored UX, screenshot and escalation steps be skipped by a task's lanes."""
        from orchestrator.workflows.lanes import LANE_NODES, adopt
        await self._adopt_once(_LANES_MARKER, LANE_NODES, adopt, "now skips steps the task's lanes rule out")

    async def adopt_one_fix_review(self) -> None:
        """Once, update the stored small-change review text to the one-fix rule.

        Only the wording this app wrote changes; the previous version stays in the
        revision history. The limit itself is code (workflows/small_change.py)."""
        if await self.store.one("SELECT value FROM meta WHERE key=?", (_ONE_FIX_MARKER,)):
            return
        from orchestrator.workflows.builtins import small_change_workflow
        row = await self.store.one("SELECT * FROM workflow_defs WHERE name='small-change' AND deleted_at IS NULL")
        if row:
            old = json.dumps(row["definition"])
            new = (old.replace("{source_revision_count} of 10 (0 is", "{source_revision_count} (0 is")
                   .replace("On round 10, if you cannot approve", "From round 1 on, if you cannot approve"))
            data = json.loads(new)
            if "up to 10 revisions" in str(data.get("description")):
                data["description"] = small_change_workflow().description
            if data != row["definition"]:
                errors = self.check(data, name="small-change", allow_fixed=True)[1]
                if errors:
                    logger.warning("Workflow small-change was left unchanged: %s", errors)
                else:
                    version = row["version"] + 1
                    await self.store.write("UPDATE workflow_defs SET definition_json=?,version=?,updated_at=? WHERE name='small-change'",
                                           (json.dumps(data), version, now()))
                    await self._revision("small-change", version, data)
        await self.store.write("INSERT OR REPLACE INTO meta VALUES (?, ?)", (_ONE_FIX_MARKER, now()))
        await self.reload()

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
    async def adopt_checks_setup(self) -> None:
        """Once, let the stored feature graphs' checks steps prepare their checkout.

        The earlier seed forbade installing dependencies, so a fresh worktree
        without .venv or node_modules always ended blocked. Only a checks node
        that still carries that exact seeded text gets the current instructions.
        The previous definition stays in the revision history."""
        if await self.store.one("SELECT value FROM meta WHERE key=?", (_CHECKS_SETUP_MARKER,)):
            return
        from orchestrator.workflows.feature_graph import FEATURE_GRAPH
        from orchestrator.workflows.feature_designed import FEATURE_DESIGNED_GRAPH
        source = next(node for node in FEATURE_GRAPH["nodes"] if node["id"] == "checks")
        for seed in (FEATURE_GRAPH, FEATURE_DESIGNED_GRAPH):
            row = await self.store.one("SELECT * FROM workflow_defs WHERE name=? AND deleted_at IS NULL", (seed["name"],))
            if not row:
                continue
            data = row["definition"]
            changed = False
            for node in data.get("nodes", []):
                if node.get("id") == "checks" and _OLD_CHECKS_TEXT in (node.get("instructions") or ""):
                    node["instructions"] = source["instructions"]
                    changed = True
            if changed and not self.check(data)[1]:
                version = row["version"] + 1
                await self.store.write(
                    "UPDATE workflow_defs SET definition_json=?,version=?,updated_at=? WHERE name=?",
                    (json.dumps(data), version, now(), row["name"]))
                await self._revision(row["name"], version, data)
                logger.info("Workflow %s checks now prepare checkout dependencies", row["name"])
        await self.store.write("INSERT OR REPLACE INTO meta VALUES (?, ?)", (_CHECKS_SETUP_MARKER, now()))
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
                self.orch.workflows[row["name"]] = compile_graph(graph, self.orch.roles, reserved, capture_check=True,
                                                                 preamble=_preamble(row["name"]))
                self._compiled.add(row["name"])
            except GraphError as exc:
                self.errors[row["name"]] = exc.errors
                logger.warning("Workflow %s is not runnable: %s", row["name"], exc)

    def _view(self, row) -> dict[str, Any]:
        settings = row['definition'].get('settings', {})
        types = {n.get('step') for n in row['definition'].get('nodes', [])}
        fixed_settings = []
        if settings:
            fixed_settings.append('Publication: ' + settings.get('publication_policy', 'none'))
            if settings.get('internal'):
                fixed_settings.append('Hidden from task composer')
            if 'final-validation' in types:
                fixed_settings.append('Final automated checks by QA')
            if 'small-change-revision-gate' in types:
                fixed_settings.append('Skips review of small, low-risk changes; one fix after a review, then asks you')
            if any(r.get('sandbox') == 'read-only' for r in settings.get('role_overrides', {}).values()):
                fixed_settings.append('Read-only planner')
        return {"internal": settings.get('internal', False), 'fixed_settings': fixed_settings,
                'used_by': {'scope-options': 'Scope recovery', 'feedback-analysis': 'Feedback analysis', 'small-change': 'The CLI default'}.get(row['name']),
                "name": row["name"], "definition": row["definition"], "version": row["version"],
                "updated_at": row["updated_at"], "created_at": row["created_at"],
                "runnable": row["name"] in self._compiled, "errors": self.errors.get(row["name"], [])}

    async def list(self) -> dict[str, Any]:
        rows = await self.store.rows("SELECT * FROM workflow_defs WHERE deleted_at IS NULL ORDER BY name")
        system = [{"name": name, "description": wf.description, "required_roles": wf.required_roles}
                  for name, wf in sorted(self.orch.workflows.items())
                  if name not in self._compiled and name not in getattr(self.orch, 'temp_workflows', ())]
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

    @staticmethod
    def merge_fixed(current, incoming):
        if not isinstance(incoming, dict) or not isinstance(incoming.get('nodes'), list):
            raise GraphError([{'path': 'nodes', 'message': 'this workflow has fixed steps'}])
        nodes = incoming['nodes']
        if any(not isinstance(n, dict) or not isinstance(n.get('id'), str) or n.get('kind') != 'step' for n in nodes):
            raise GraphError([{'path': 'nodes', 'message': "this workflow's steps are fixed; build new agents in a new workflow"}])
        ids = [n['id'] for n in nodes]
        expected = {n['id'] for n in current['nodes']}
        missing = expected - set(ids)
        if missing or set(ids) != expected or len(ids) != len(expected):
            message = f"fixed step '{sorted(missing)[0]}' cannot be removed" if missing else "this workflow's steps are fixed; build new agents in a new workflow"
            raise GraphError([{'path': 'nodes', 'message': message}])
        data = deepcopy(current)
        for key in ('description', 'max_iterations'):
            if key in incoming:
                data[key] = incoming[key]
        positions = {n['id']: n.get('position', {}) for n in nodes}
        for node in data['nodes']:
            node['position'] = positions[node['id']]
        return data

    async def update(self, name: str, definition: Any, expected_version: int | None) -> dict[str, Any]:
        current = await self.get(name)
        fixed = any(n.get('kind') == 'step' for n in current['definition'].get('nodes', []))
        if fixed:
            definition = self.merge_fixed(current['definition'], definition)
        graph, errors = self.check(definition, name=name, allow_fixed=fixed)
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
