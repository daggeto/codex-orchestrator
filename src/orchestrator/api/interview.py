"""Task interview: the "Interview me" chat that ends in a brief and a plan."""

from __future__ import annotations

from aiohttp import web

from orchestrator.builder_assistant import AssistantError
from orchestrator.task_interview import chat


async def interview(request):
    try:
        body = await request.json()
    except ValueError:
        return web.json_response({"error": "Expected a JSON body"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "Expected a JSON object"}, status=400)
    try:
        return web.json_response(await chat(request.app["orch"], request.match_info["workspace_id"], body))
    except LookupError as exc:
        return web.json_response({"error": str(exc)}, status=404)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    except AssistantError as exc:
        return web.json_response({"error": str(exc)}, status=502)


def register(app):
    app.router.add_post("/api/workspaces/{workspace_id}/task-interview", interview)
