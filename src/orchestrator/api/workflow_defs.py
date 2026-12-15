"""Endpoints for the web workflow builder."""

from __future__ import annotations

from aiohttp import web

from orchestrator.workflow_defs import Conflict
from orchestrator.workflows.graph import GraphError
from orchestrator.protocol.envelope import STATUSES


def _error(exc: Exception) -> web.Response:
    if isinstance(exc, GraphError):
        return web.json_response({"error": "The workflow has problems to fix", "errors": exc.errors}, status=422)
    status = 404 if isinstance(exc, LookupError) else 409 if isinstance(exc, Conflict) else 400
    return web.json_response({"error": str(exc)}, status=status)


async def _body(request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        raise ValueError("Expected a JSON body") from None
    if not isinstance(body, dict):
        raise ValueError("Expected a JSON object")
    return body


def _service(request):
    return request.app["orch"].workflow_defs


async def listing(request):
    return web.json_response(await _service(request).list())


async def meta(request):
    from orchestrator.workflows.step_types import STEP_TYPES
    return web.json_response({
        "step_types": [{"id": key, "label": value.label, "description": value.description} for key, value in STEP_TYPES.items()],
        "statuses": list(STATUSES),
        "relations": [
            {"id": "handoff", "label": "Hands off to", "description": "The next agent continues from this result."},
            {"id": "review", "label": "Is reviewed by", "description": "The reviewer approves, or sends changes back."},
            {"id": "consult", "label": "Consults", "description": "The advisor gives read-only advice before this agent works."},
        ],
        "template_variables": ["{{task}}", "{{cwd}}", "{{<node>.summary}}", "{{<node>.outputs.<key>}}", "{{<node>.status}}"],
    })


async def detail(request):
    try:
        return web.json_response({"workflow": await _service(request).get(request.match_info["name"])})
    except LookupError as exc:
        return _error(exc)


async def create(request):
    try:
        body = await _body(request)
        return web.json_response({"workflow": await _service(request).create(body.get("definition"))}, status=201)
    except (ValueError, LookupError, Conflict) as exc:
        return _error(exc)


async def update(request):
    try:
        body = await _body(request)
        version = body.get("version")
        if version is not None and type(version) is not int:
            raise ValueError("version must be an integer")
        workflow = await _service(request).update(request.match_info["name"], body.get("definition"), version)
        return web.json_response({"workflow": workflow})
    except (ValueError, LookupError, Conflict) as exc:
        return _error(exc)


async def delete(request):
    try:
        await _service(request).delete(request.match_info["name"])
        return web.json_response({"deleted": True})
    except LookupError as exc:
        return _error(exc)


async def revisions(request):
    return web.json_response({"revisions": await _service(request).revisions(request.match_info["name"])})


async def validate(request):
    try:
        body = await _body(request)
        name = body.get("name") if isinstance(body.get("name"), str) else None
        definition = body.get('definition')
        fixed = False
        if name:
            try:
                stored = await _service(request).get(name)
                fixed = any(n.get('kind') == 'step' for n in stored['definition'].get('nodes', []))
                if fixed:
                    definition = _service(request).merge_fixed(stored['definition'], definition)
            except LookupError:
                pass
        _, errors = _service(request).check(definition, name=name, allow_fixed=fixed)
        return web.json_response({"valid": not errors, "errors": errors})
    except GraphError as exc:
        return web.json_response({"valid": False, "errors": exc.errors})
    except ValueError as exc:
        return _error(exc)


async def preview(request):
    try:
        body = await _body(request)
        task = body.get("task") if isinstance(body.get("task"), str) and body["task"].strip() else "Example task"
        return web.json_response({"previews": _service(request).preview(body.get("definition"), task)})
    except ValueError as exc:
        return _error(exc)


def register(app):
    app.router.add_get("/api/workflow-defs", listing)
    app.router.add_post("/api/workflow-defs", create)
    app.router.add_get("/api/workflow-defs/meta", meta)
    app.router.add_post("/api/workflow-defs/validate", validate)
    app.router.add_post("/api/workflow-defs/preview", preview)
    app.router.add_get("/api/workflow-defs/{name}", detail)
    app.router.add_put("/api/workflow-defs/{name}", update)
    app.router.add_delete("/api/workflow-defs/{name}", delete)
    app.router.add_get("/api/workflow-defs/{name}/revisions", revisions)
