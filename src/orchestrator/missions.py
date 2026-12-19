"""Missions: the items of one interview plan, run as linked tasks with dependencies.

A mission stores the validated plan (``workflows/task_plan.py``) and one row per
item. Item status is one of:

- ``waiting``: something it depends on is not done yet. Starting it is refused.
- ``ready``: everything it depends on is done. Agent items get a Start button;
  human items wait for you.
- ``running``: its task exists and has not finished.
- ``done``: its task completed (a workflow completes after developer acceptance,
  a chat when you complete the session), or a human step was marked done. A
  design step names its ``design/<slug>/`` folder and is done when that folder
  is complete (``design_files.design_status``); until then the item shows that
  check as ``design_check``, pending or incomplete with what is missing. Steps
  saved before slugs existed fall back to any new or changed design folder.
- ``blocked``: its task failed or was cancelled.

Statuses are derived from the tasks and the checkout whenever a mission is read
or an item is started, so a finished task unlocks its dependants without a
separate listener. Items with no dependencies start when the mission starts;
later items wait for you to press Start.

Every agent item runs in its own worktree created from the main checkout. A
dependent item branches from its upstream item's branch, so it starts with that
work; independent items branch from the checkout the interview ran in.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from pathlib import Path
from typing import Any

from orchestrator.state.models import now
from orchestrator.tasks import Conflict

logger = logging.getLogger(__name__)

TASK_DONE = {'completed'}
TASK_BLOCKED = {'failed', 'cancelled'}


class PlanProblems(ValueError):
    def __init__(self, problems):
        super().__init__('The plan has problems; ask the interviewer to fix them')
        self.problems = problems


def topological(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Items in dependency order, keeping plan order among independent ones."""
    done: set[str] = set()
    ordered: list[dict[str, Any]] = []
    pending = list(items)
    while pending:
        ready = [item for item in pending if all(dep in done for dep in item['depends_on'])] or pending[:1]
        for item in ready:
            ordered.append(item)
            done.add(item['item_id'])
            pending.remove(item)
    return ordered


def _key(*parts: str) -> str:
    return 'mission-' + hashlib.sha256(':'.join(parts).encode()).hexdigest()[:40]


class MissionService:
    def __init__(self, orch):
        self.orch = orch
        self.store = orch.store
        self.lock = asyncio.Lock()

    # ── Checkout facts ──────────────────────────────────────────────────

    async def _main(self, workspace: dict[str, Any]) -> dict[str, Any]:
        main = await self.store.one("SELECT * FROM workspaces WHERE repository_id=? AND kind='main'", (workspace['repository_id'],))
        if not main or main['status'] != 'active':
            raise Conflict('The main checkout is merging, being archived, or unavailable')
        return main

    async def _design_roots(self, mission: dict[str, Any]) -> list[str]:
        """The interview checkout, then the main checkout: where Claude Desktop saves designs."""
        workspace = await self.store.workspace_record(mission['workspace_id'])
        roots = [workspace['path']] if workspace else []
        if workspace:
            main = await self.store.one("SELECT path FROM workspaces WHERE repository_id=? AND kind='main'", (workspace['repository_id'],))
            if main and main['path'] not in roots:
                roots.append(main['path'])
        return roots

    async def _design_folders(self, mission: dict[str, Any]) -> dict[str, str]:
        """Valid design folders in the design roots: {path: updated}. Only for steps saved without a slug."""
        from orchestrator.design_files import discover_design_files
        folders: dict[str, str] = {}
        for root in await self._design_roots(mission):
            if Path(root).is_dir():
                for entry in await asyncio.to_thread(discover_design_files, Path(root)):
                    if not entry.get('error'):
                        folders[entry['path']] = entry['updated']
        return folders

    async def _branch_exists(self, path: str, branch: str) -> bool:
        from orchestrator.workflows.merge_request import _run
        try:
            await _run(path, 'git', 'rev-parse', '--verify', '--quiet', f'refs/heads/{branch}')
            return True
        except RuntimeError:
            return False

    # ── Reading ─────────────────────────────────────────────────────────

    async def _items(self, mission_id: str) -> list[dict[str, Any]]:
        return await self.store.rows('SELECT * FROM mission_items WHERE mission_id=? ORDER BY position', (mission_id,))

    async def refresh(self, mission_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Derive item statuses from their tasks, design folders and dependencies, and save changes."""
        mission = await self.store.one('SELECT * FROM missions WHERE mission_id=?', (mission_id,))
        if not mission:
            raise LookupError('Mission not found')
        items = await self._items(mission_id)
        original = {item['item_id']: json.dumps(item['detail'], sort_keys=True) for item in items}
        folders = roots = None
        status: dict[str, str] = {}
        for item in items:
            detail = item['detail']
            if item['task_id']:
                task = await self.store.task(item['task_id'])
                state = task['status'] if task else 'cancelled'
                status[item['item_id']] = 'done' if state in TASK_DONE else 'blocked' if state in TASK_BLOCKED else 'running'
            elif item['kind'] == 'human':
                if not detail.get('done') and detail.get('design'):
                    from orchestrator.design_files import design_status
                    roots = roots if roots is not None else await self._design_roots(mission)
                    check = await asyncio.to_thread(design_status, roots, detail['design'])
                    if check['state'] == 'ready':
                        detail['done'] = {'by': 'design_folder', 'at': now()}
                        detail['design_folder'] = check['folder']
                        detail.pop('design_check', None)
                    else:
                        detail['design_check'] = check
                elif not detail.get('done') and detail.get('done_when') == 'design_folder':
                    folders = folders if folders is not None else await self._design_folders(mission)
                    baseline = detail.get('baseline') or {}
                    fresh = sorted(((updated, path) for path, updated in folders.items() if baseline.get(path) != updated), reverse=True)
                    if fresh:
                        detail['done'] = {'by': 'design_folder', 'at': now()}
                        detail['design_folder'] = fresh[0][1]
                if detail.get('done'):
                    status[item['item_id']] = 'done'
        for item in topological(items):
            if item['item_id'] not in status:
                ready = all(status.get(dep) == 'done' for dep in item['depends_on'])
                status[item['item_id']] = 'ready' if ready else 'waiting'
        changed = False
        for item in items:
            new = status[item['item_id']]
            if new != item['status'] or json.dumps(item['detail'], sort_keys=True) != original[item['item_id']]:
                item['status'] = new
                await self.store.write('UPDATE mission_items SET status=?,detail_json=?,updated_at=? WHERE mission_id=? AND item_id=?',
                                       (new, json.dumps(item['detail']), now(), mission_id, item['item_id']))
                changed = True
        overall = 'done' if all(s == 'done' for s in status.values()) else 'active'
        if overall != mission['status'] or changed:
            mission['status'] = overall
            await self.store.write('UPDATE missions SET status=?,updated_at=? WHERE mission_id=?', (overall, now(), mission_id))
        return mission, items

    async def get(self, mission_id: str) -> dict[str, Any]:
        """The mission with live item statuses, task links and the suggested merge order."""
        mission, items = await self.refresh(mission_id)
        titles = {item['item_id']: item['title'] for item in items}
        views = []
        for item in items:
            view = {'item_id': item['item_id'], 'kind': item['kind'], 'title': item['title'], 'status': item['status'],
                    'depends_on': item['depends_on'], 'task_id': item['task_id'],
                    'waits_for': [titles[dep] for dep in item['depends_on'] if dep in titles and
                                  next(i for i in items if i['item_id'] == dep)['status'] != 'done'],
                    **{key: item['detail'][key] for key in ('design', 'design_check', 'design_folder', 'base_branch', 'also_needs', 'error')
                       if item['detail'].get(key)}}
            if item['detail'].get('done'):
                view['done_by'] = item['detail']['done']['by']
            if item['task_id']:
                task = await self.store.task(item['task_id'])
                if task:
                    workspace = await self.store.workspace_record(task['workspace_id'])
                    view['task'] = {'task_id': task['task_id'], 'status': task['status'], 'phase': task['phase'], 'title': task['title'],
                                    'workspace_id': task['workspace_id'], 'branch': workspace['branch'] if workspace else None}
            views.append(view)
        merge_order = []
        for item in topological(items):
            view = next(v for v in views if v['item_id'] == item['item_id'])
            task = view.get('task')
            if item['kind'] == 'human' or not task or not task['branch']:
                continue
            merged = await self.store.one("SELECT 1 FROM workspace_merges WHERE source_workspace_id=? AND state IN ('merged','already_integrated')",
                                          (task['workspace_id'],))
            merge_order.append({'item_id': item['item_id'], 'title': item['title'], 'branch': task['branch'],
                                'workspace_id': task['workspace_id'], 'merged': bool(merged)})
        return {'mission_id': mission['mission_id'], 'workspace_id': mission['workspace_id'], 'title': mission['title'],
                'status': mission['status'], 'created_at': mission['created_at'], 'plan': mission['plan'],
                'items': views, 'merge_order': merge_order}

    async def list_active(self) -> list[dict[str, Any]]:
        """Unfinished missions, newest first, with item counts for the overview."""
        rows = await self.store.rows("SELECT mission_id FROM missions WHERE status='active' ORDER BY created_at DESC")
        summaries = []
        for row in rows:
            mission, items = await self.refresh(row['mission_id'])
            if mission['status'] != 'active':
                continue
            counts = {'done': 0, 'running': 0, 'needs_you': 0, 'blocked': 0}
            for item in items:
                waiting_input = False
                if item['status'] == 'running' and item['task_id']:
                    task = await self.store.task(item['task_id'])
                    waiting_input = bool(task and task['status'] == 'waiting_input')
                if item['status'] == 'done':
                    counts['done'] += 1
                elif item['status'] == 'blocked':
                    counts['blocked'] += 1
                elif waiting_input or (item['status'] == 'ready' and item['kind'] == 'human'):
                    counts['needs_you'] += 1
                elif item['status'] == 'running':
                    counts['running'] += 1
            summaries.append({'mission_id': mission['mission_id'], 'workspace_id': mission['workspace_id'],
                              'title': mission['title'], 'status': mission['status'], 'created_at': mission['created_at'],
                              'updated_at': mission['updated_at'], 'total': len(items), **counts})
        return summaries

    # ── Changing ────────────────────────────────────────────────────────

    async def create(self, workspace_id: str, raw_plan: Any, idempotency_key: str | None = None) -> dict[str, Any]:
        """Validate the plan, store the mission and start every agent item that waits for nothing."""
        from orchestrator.workflows.task_plan import validate_plan
        if idempotency_key is not None and (not isinstance(idempotency_key, str) or not 1 <= len(idempotency_key) <= 128):
            raise ValueError('Invalid idempotency key')
        plan, problems = await validate_plan(self.orch, raw_plan)
        if problems or plan is None:
            raise PlanProblems(problems)
        async with self.lock:
            if idempotency_key:
                previous = await self.store.one('SELECT mission_id FROM missions WHERE idempotency_key=?', (idempotency_key,))
                if previous:
                    return await self.get(previous['mission_id'])
            workspace = await self.store.workspace_record(workspace_id)
            if not workspace:
                raise LookupError('Workspace not found')
            if workspace['status'] != 'active':
                raise Conflict('Workspace is merging, being archived, or unavailable')
            await self._main(workspace)
            mission_id = uuid.uuid4().hex
            title = plan['brief']['title'] or 'Mission'
            stamp = now()
            async with self.store.transaction() as db:
                await db.execute('INSERT INTO missions (mission_id,workspace_id,title,brief_json,plan_json,status,idempotency_key,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)',
                                 (mission_id, workspace_id, title, json.dumps(plan['brief']), json.dumps(plan), 'active', idempotency_key, stamp, stamp))
                for position, item in enumerate(plan['items']):
                    detail: dict[str, Any] = {}
                    if item['kind'] == 'human':
                        detail['done_when'] = item.get('done_when') or 'manual'
                        if detail['done_when'] == 'design_folder':
                            detail['design'] = item['design']
                    await db.execute('INSERT INTO mission_items (mission_id,item_id,task_id,kind,title,depends_on_json,status,detail_json,position,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)',
                                     (mission_id, item['id'], None, item['kind'], item['title'] or item['id'], json.dumps(item['depends_on']),
                                      'waiting' if item['depends_on'] else 'ready', json.dumps(detail), position, stamp))
            _, items = await self.refresh(mission_id)
            for item in items:
                if item['kind'] != 'human' and item['status'] == 'ready':
                    try:
                        await self._start(mission_id, item['item_id'])
                    except (Conflict, ValueError, RuntimeError, LookupError) as exc:
                        logger.warning('Mission %s item %s did not start: %s', mission_id, item['item_id'], exc)
                        await self._note(mission_id, item['item_id'], error=str(exc))
        return await self.get(mission_id)

    async def _note(self, mission_id: str, item_id: str, **values) -> None:
        row = await self.store.one('SELECT detail_json FROM mission_items WHERE mission_id=? AND item_id=?', (mission_id, item_id))
        detail = {**row['detail'], **values}
        await self.store.write('UPDATE mission_items SET detail_json=?,updated_at=? WHERE mission_id=? AND item_id=?',
                               (json.dumps({k: v for k, v in detail.items() if v is not None}), now(), mission_id, item_id))

    async def start(self, mission_id: str, item_id: str) -> dict[str, Any]:
        async with self.lock:
            task = await self._start(mission_id, item_id)
        return task

    async def _start(self, mission_id: str, item_id: str) -> dict[str, Any]:
        from orchestrator.design_files import DESIGN_FILE_VARIABLE
        from orchestrator.workflows.task_plan import submission
        mission, items = await self.refresh(mission_id)
        by_id = {item['item_id']: item for item in items}
        item = by_id.get(item_id)
        if item is None:
            raise LookupError('The mission has no such item')
        if item['kind'] == 'human':
            raise ValueError('This step is yours to do; mark it done when it is')
        if item['task_id']:
            return await self.store.task(item['task_id'])
        if item['status'] == 'waiting':
            waits = ', '.join(by_id[dep]['title'] for dep in item['depends_on'] if by_id[dep]['status'] != 'done')
            raise Conflict(f'Waits for {waits}. Start it after that is done.')
        plan = mission['plan']
        plan_item = next(entry for entry in plan['items'] if entry['id'] == item_id)
        prompt, kind, settings = submission(plan, plan_item)
        settings['mission'] = {'id': mission_id, 'title': mission['title'], 'item': item_id}
        workspace = await self.store.workspace_record(mission['workspace_id'])
        if not workspace:
            raise LookupError('The mission checkout no longer exists')
        main = await self._main(workspace)
        # Build on the first upstream agent item whose branch still exists; a merged and
        # archived one is already in the main checkout.
        base, also = None, []
        for dep in item['depends_on']:
            upstream = by_id[dep]
            if not upstream['task_id']:
                continue
            task = await self.store.task(upstream['task_id'])
            source = await self.store.workspace_record(task['workspace_id']) if task else None
            if not source or source['kind'] != 'worktree' or not source['branch'] or source['status'] == 'archived':
                continue
            if not await self._branch_exists(main['path'], source['branch']):
                continue
            if base is None:
                base = source['branch']
            else:
                also.append(source['branch'])
        if base is None and workspace['kind'] == 'worktree' and workspace['branch']:
            base = workspace['branch']
        if base:
            settings['base_branch'] = base
        if kind == 'workflow' and settings.get('workflow'):
            folder = next((by_id[dep]['detail'].get('design_folder') for dep in item['depends_on']
                           if by_id[dep]['detail'].get('design_folder')), None)
            workflow = self.orch.workflows.get(settings['workflow'])
            if folder and workflow is not None and workflow.design_input and not workflow.design_stage:
                settings['variables'][DESIGN_FILE_VARIABLE] = folder
        task = await self.orch.tasks.submit(main['workspace_id'], prompt, kind, settings, isolation='always',
                                            idempotency_key=_key(mission_id, item_id))
        await self.store.write('UPDATE mission_items SET task_id=?,status=?,updated_at=? WHERE mission_id=? AND item_id=?',
                               (task['task_id'], 'running', now(), mission_id, item_id))
        await self._note(mission_id, item_id, base_branch=base, also_needs=also or None, error=None)
        return task

    async def mark_done(self, mission_id: str, item_id: str) -> dict[str, Any]:
        async with self.lock:
            _, items = await self.refresh(mission_id)
            by_id = {item['item_id']: item for item in items}
            item = by_id.get(item_id)
            if item is None:
                raise LookupError('The mission has no such item')
            if item['kind'] != 'human':
                raise ValueError('Only your own steps can be marked done; agent steps finish with their task')
            if item['status'] == 'waiting':
                waits = ', '.join(by_id[dep]['title'] for dep in item['depends_on'] if by_id[dep]['status'] != 'done')
                raise Conflict(f'Waits for {waits}. Mark it done after that is done.')
            if item['status'] != 'done':
                await self._note(mission_id, item_id, done={'by': 'person', 'at': now()})
        return await self.get(mission_id)
