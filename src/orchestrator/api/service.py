"""Service drain: let running agent turns finish before a restart.

``POST /api/service/drain`` stops new work: runs pause before their next step,
and new tasks, messages and continuations are refused. ``GET`` reports what is
still running, and ``DELETE`` ends the drain without a restart. Steps that only
wait for a person never block a drain, because startup reopens them.
"""

from __future__ import annotations

from aiohttp import web

from orchestrator.workflows.graph import WAITING_FOR_HUMAN


async def drain_status(orch) -> dict:
    engine, store = orch.engine, orch.store
    active, waiting = [], []
    seen = set()

    async def describe(task_id, step=None, workflow=None, started_at=None):
        task = (await store.task(task_id) if task_id else None) or {}
        lines = (task.get("title") or "").strip().splitlines()
        if step is None:
            step = "chat turn" if task.get("kind") == "agent" else "between steps"
        return {"task_id": task_id, "title": lines[0][:80] if lines else "",
                "workflow": workflow or task.get("kind"), "step": step, "started_at": started_at}

    async def asks_person(task_id):
        return bool(task_id and await store.one(
            "SELECT 1 FROM input_requests WHERE task_id=? AND status='pending'", (task_id,)))

    for info in list(engine.running_steps.values()):
        task_id = info.get("task_id")
        seen.add(task_id)
        record = await store.get_workflow_run(info["run_id"])
        entry = await describe(task_id, info["step_id"], info["workflow"], info["started_at"])
        if (record and record.state.get(WAITING_FOR_HUMAN)) or await asks_person(task_id):
            waiting.append(entry)
        else:
            active.append(entry)
    # Chat turns, and workflow tasks between steps (saving, recovery), run
    # outside a tracked step.
    for task_id in list(orch.tasks.running):
        if task_id in seen:
            continue
        entry = await describe(task_id)
        (waiting if await asks_person(task_id) else active).append(entry)
    for turn in await orch.interviews.running():
        workspace = await store.workspace_record(turn["workspace_id"]) or {}
        active.append({"task_id": None, "title": f"Interviewer chat ({workspace.get('branch') or 'checkout'})",
                       "workflow": "interviewer", "step": "chat turn", "started_at": turn["turn_started_at"]})
    return {"draining": engine.draining, "active": active, "waiting_for_you": waiting}


async def start_drain(request):
    orch = request.app["orch"]
    orch.engine.draining = True
    return web.json_response(await drain_status(orch))


async def get_drain(request):
    return web.json_response(await drain_status(request.app["orch"]))


async def end_drain(request):
    orch = request.app["orch"]
    orch.engine.draining = False
    return web.json_response(await drain_status(orch))


def register(app):
    app.router.add_post("/api/service/drain", start_drain)
    app.router.add_get("/api/service/drain", get_drain)
    app.router.add_delete("/api/service/drain", end_drain)
