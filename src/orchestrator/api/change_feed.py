"""Publish scoped `data.changed` events so browsers refetch only what changed.

Database triggers (schema migration 19) append a row to `change_log` for every
write, from any connection or process. This watcher batches new rows, adds
in-memory agent activity changes, and publishes one event per tick.
"""
from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger(__name__)

TOPIC = 'data.changed'
TICK_SECONDS = 0.25
PRUNE_EVERY_TICKS = 240  # About once a minute.
KEEP_ROWS = 5000


class ChangeFeed:
    def __init__(self, store, bus):
        self._store = store
        self._bus = bus
        self._seq = 0
        self._agents: set[str] = set()
        self._task_of: dict[str, str | None] = {}
        self._subscription = None
        self._runner: asyncio.Task | None = None

    async def start(self):
        row = await self._store.one('SELECT COALESCE(MAX(seq), 0) AS seq FROM change_log')
        self._seq = row['seq'] if row else 0
        # Agent activity lives in memory, so it never reaches the database triggers.
        self._subscription = await self._bus.subscribe('agent.*', self._on_agent_event)
        self._runner = asyncio.create_task(self._run())

    async def stop(self):
        if self._subscription is not None:
            await self._bus.unsubscribe(self._subscription)
        if self._runner:
            self._runner.cancel()
            await asyncio.gather(self._runner, return_exceptions=True)

    async def _on_agent_event(self, event):
        agent_id = event.payload.get('agent_id') if isinstance(event.payload, dict) else None
        if isinstance(agent_id, str):
            self._agents.add(agent_id)

    async def _run(self):
        ticks = 0
        while True:
            await asyncio.sleep(TICK_SECONDS)
            try:
                await self.flush()
                ticks += 1
                if ticks % PRUNE_EVERY_TICKS == 0:
                    await self._store.write('DELETE FROM change_log WHERE seq <= ?', (self._seq - KEEP_ROWS,))
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.debug('Change feed tick failed', exc_info=True)

    async def _task_for(self, agent_id):
        if agent_id not in self._task_of:
            row = await self._store.one('SELECT task_id FROM agents WHERE agent_id=?', (agent_id,))
            self._task_of[agent_id] = row['task_id'] if row else None
        return self._task_of[agent_id]

    async def flush(self):
        rows = await self._store.rows(
            'SELECT seq, tbl, task_id, workspace_id, agent_id FROM change_log WHERE seq > ? ORDER BY seq LIMIT 5000',
            (self._seq,))
        # Agents whose state changed affect their task's page; transcript events
        # (task_events) only affect that agent's conversation.
        active, self._agents = self._agents, set()
        if not rows and not active:
            return None
        tables, tasks, workspaces, transcripts = set(), set(), set(), set()
        for row in rows:
            tables.add(row['tbl'])
            if row['agent_id'] and row['task_id']:
                self._task_of[row['agent_id']] = row['task_id']
            if row['tbl'] == 'task_events':
                if row['agent_id']:
                    transcripts.add(row['agent_id'])
                continue
            if row['task_id']:
                tasks.add(row['task_id'])
            if row['workspace_id']:
                workspaces.add(row['workspace_id'])
            if row['agent_id']:
                active.add(row['agent_id'])
        for agent_id in active:
            task_id = await self._task_for(agent_id)
            if task_id:
                tasks.add(task_id)
        if rows:
            self._seq = rows[-1]['seq']
        payload = {'seq': self._seq, 'tables': sorted(tables), 'tasks': sorted(tasks),
                   'workspaces': sorted(workspaces), 'agents': sorted(active | transcripts)}
        await self._bus.publish(TOPIC, payload, source='change-feed')
        return payload


async def start_change_feed(app):
    orch = app['orch']
    feed = ChangeFeed(orch.store, orch.bus)
    try:
        await feed.start()
    except Exception:
        # A store without the change log (old schema in tests) keeps polling clients working.
        logger.warning('Change feed unavailable; browsers fall back to polling', exc_info=True)
        return
    app['change_feed'] = feed


async def stop_change_feed(app):
    feed = app.get('change_feed')
    if feed:
        await feed.stop()
