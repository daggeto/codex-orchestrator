"""Design brief interview, design systems and sandboxed preview files."""

from __future__ import annotations

import asyncio
from pathlib import Path, PurePosixPath

from aiohttp import web

from orchestrator.builder_assistant import AssistantError
from orchestrator.design_interview import chat, rewrap
from orchestrator.design_system import WORKFLOW, design_system_folder, load_design_system
from orchestrator.tasks import Conflict


NO_STORE = {"Cache-Control": "no-store"}
ALLOWED = {
    ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg", ".webp": "image/webp", ".woff": "font/woff",
    ".woff2": "font/woff2", ".json": "application/json",
}


def _preview_file(checkout: str, raw: str) -> Path | None:
    try:
        folder = design_system_folder(checkout)
        if folder is None or "\x00" in raw or raw.startswith(("/", "\\")) or ".." in PurePosixPath(raw).parts:
            return None
        target = (folder / raw).resolve()
        return target if target.is_relative_to(folder) and target.is_file() else None
    except (OSError, ValueError):
        return None


async def design_system_file(request):
    store = request.app["orch"].store
    workspace = await store.workspace_record(request.match_info["workspace_id"])
    if not workspace or workspace["repository_id"] != request.match_info["repository_id"]:
        raise web.HTTPNotFound(text="Preview file not found.", headers=NO_STORE)
    target = await asyncio.to_thread(_preview_file, workspace["path"], request.match_info["path"])
    media = ALLOWED.get(target.suffix.lower()) if target else None
    if media is None:
        raise web.HTTPNotFound(text="Preview file not found.", headers=NO_STORE)
    return web.FileResponse(target, headers={
        "Content-Type": media, "Content-Security-Policy": "sandbox allow-scripts",
        "X-Content-Type-Options": "nosniff", **NO_STORE,
    })


async def _body(request):
    try:
        body = await request.json()
    except ValueError:
        raise ValueError("Expected a JSON body") from None
    if not isinstance(body, dict):
        raise ValueError("Expected a JSON object")
    return body


async def interview(request):
    try:
        body = await _body(request)
        return web.json_response(await chat(request.app["orch"], request.match_info["workspace_id"], body))
    except LookupError as exc:
        return web.json_response({"error": str(exc)}, status=404)
    except Conflict as exc:
        return web.json_response({"error": str(exc)}, status=409)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    except AssistantError as exc:
        return web.json_response({"error": str(exc)}, status=502)


async def brief(request):
    try:
        body = await _body(request)
        return web.json_response(await rewrap(request.app["orch"], request.match_info["workspace_id"], body))
    except LookupError as exc:
        return web.json_response({"error": str(exc)}, status=404)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)


async def design_system(request):
    """The repository's design system, from the main checkout or a task worktree preview."""
    store = request.app["orch"].store
    repository_id = request.match_info["repository_id"]
    repository = await store.one("SELECT * FROM repositories WHERE repository_id=?", (repository_id,))
    if not repository:
        return web.json_response({"error": "Repository not found"}, status=404)
    checkout, preview = repository["main_path"], None
    workspace_id = request.query.get("workspace_id")
    if workspace_id:
        workspace = await store.workspace_record(workspace_id)
        if not workspace or workspace["repository_id"] != repository_id:
            return web.json_response({"error": "Workspace not found in this repository"}, status=404)
        checkout = workspace["path"]
        preview = {"workspace_id": workspace_id, "branch": workspace.get("branch"), "path": checkout}
    system = await asyncio.to_thread(load_design_system, checkout) if Path(checkout).is_dir() else None
    files_available = await asyncio.to_thread(design_system_folder, checkout) is not None
    tasks = await store.rows(
        "SELECT t.task_id,t.title,t.status,t.phase,t.workspace_id,t.created_at FROM tasks t JOIN workspaces w USING(workspace_id) "
        "WHERE w.repository_id=? AND t.kind='workflow' AND json_extract(t.settings_json,'$.workflow')=? "
        "AND t.status NOT IN ('completed','failed','cancelled') AND t.archived_at IS NULL ORDER BY t.created_at DESC LIMIT 10",
        (repository_id, WORKFLOW))
    return web.json_response({"design_system": system, "tasks": tasks, "preview": preview,
                              "available": Path(checkout).is_dir(), "files_available": files_available})


def register(app):
    app.router.add_get("/api/repositories/{repository_id}/design-system", design_system)
    app.router.add_get("/api/repositories/{repository_id}/design-system/workspaces/{workspace_id}/files/{path:.+}", design_system_file)
    app.router.add_post("/api/workspaces/{workspace_id}/design-interview", interview)
    app.router.add_post("/api/workspaces/{workspace_id}/design-brief", brief)
