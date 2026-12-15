"""Screenshots taken by a task's capture steps, for the acceptance gallery."""
from __future__ import annotations

import re

from aiohttp import web

from orchestrator.workflows.ux_evidence import EVIDENCE_DIR

_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


async def screenshot(request):
    task_id = request.match_info["task_id"]
    run_id, folder, name = (request.match_info[key] for key in ("run_id", "folder", "file"))
    if not all(_PART.match(part) for part in (run_id, folder, name)) or not name.lower().endswith(".png"):
        raise web.HTTPNotFound()
    orch = request.app["orch"]
    # Only runs of this task: a task page never reads another task's evidence.
    row = await orch.store.one("SELECT task_id FROM workflow_runs WHERE run_id=?", (run_id,))
    if not row or row["task_id"] != task_id:
        raise web.HTTPNotFound()
    root = (orch.config.data_dir / EVIDENCE_DIR).resolve()
    path = (root / run_id / folder / name).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(path, headers={
        "Content-Type": "image/png", "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
        "Content-Security-Policy": "default-src 'none'; sandbox"})


def register(app):
    app.router.add_get("/api/tasks/{task_id}/captures/{run_id}/{folder}/{file}", screenshot)
