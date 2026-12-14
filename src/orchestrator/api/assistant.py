"""Read-only investigation of saved task evidence."""

from __future__ import annotations

from aiohttp import web

from orchestrator.investigate_assistant import AssistantError, chat


async def assistant(request):
    try:
        body = await request.json()
    except ValueError:
        return web.json_response({"error": "Expected a JSON body"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "Expected a JSON object"}, status=400)
    try:
        return web.json_response(await chat(request.app["orch"], body))
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    except LookupError as exc:
        return web.json_response({"error": str(exc)}, status=404)
    except AssistantError as exc:
        return web.json_response({"error": str(exc)}, status=502)


def register(app):
    app.router.add_post("/api/assistant/investigate", assistant)
