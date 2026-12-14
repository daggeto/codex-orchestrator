"""Assistant panel endpoints: read-only Investigate and the workspace chat."""

from __future__ import annotations

from aiohttp import web

from orchestrator import workspace_assistant
from orchestrator.investigate_assistant import AssistantError, chat


async def _body(request):
    try:
        body = await request.json()
    except ValueError:
        return web.json_response({"error": "Expected a JSON body"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "Expected a JSON object"}, status=400)
    return body


async def _answer(handler, request):
    body = await _body(request)
    if isinstance(body, web.Response):
        return body
    try:
        return web.json_response(await handler(request.app["orch"], body))
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    except LookupError as exc:
        return web.json_response({"error": str(exc)}, status=404)
    except workspace_assistant.WorkspaceBusy as exc:
        return web.json_response({"error": str(exc)}, status=409)
    except AssistantError as exc:
        return web.json_response({"error": str(exc)}, status=502)


async def assistant(request):
    return await _answer(chat, request)


async def workspace_chat(request):
    return await _answer(workspace_assistant.chat, request)


def register(app):
    app.router.add_post("/api/assistant/investigate", assistant)
    app.router.add_post("/api/assistant/workspace", workspace_chat)
