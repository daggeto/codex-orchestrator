"""Agent profile and provider endpoints for the web configuration pages."""

from __future__ import annotations

from aiohttp import web

from orchestrator.profiles import Conflict


def _error(exc: Exception) -> web.Response:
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


async def providers(request):
    from orchestrator.fallback import DEFAULT_FALLBACK
    from orchestrator.providers import all_providers
    return web.json_response({"providers": [
        {**p.describe(), "default_fallback": DEFAULT_FALLBACK.get(p.id)} for p in all_providers()]})


async def listing(request):
    return web.json_response({"profiles": await request.app["orch"].profiles.list()})


async def detail(request):
    try:
        return web.json_response({"profile": await request.app["orch"].profiles.get(request.match_info["name"])})
    except LookupError as exc:
        return _error(exc)


async def create(request):
    try:
        body = await _body(request)
        profile = await request.app["orch"].profiles.create(body.get("config"))
        return web.json_response({"profile": profile}, status=201)
    except (ValueError, LookupError, Conflict) as exc:
        return _error(exc)


async def update(request):
    try:
        body = await _body(request)
        version = body.get("version")
        if version is not None and type(version) is not int:
            raise ValueError("version must be an integer")
        profile = await request.app["orch"].profiles.update(
            request.match_info["name"], body.get("config"), version)
        return web.json_response({"profile": profile})
    except (ValueError, LookupError, Conflict) as exc:
        return _error(exc)


async def delete(request):
    try:
        await request.app["orch"].profiles.delete(request.match_info["name"])
        return web.json_response({"deleted": True})
    except LookupError as exc:
        return _error(exc)


async def reset(request):
    try:
        return web.json_response({"profile": await request.app["orch"].profiles.reset_to_seed(request.match_info["name"])})
    except (ValueError, LookupError, Conflict) as exc:
        return _error(exc)


async def revisions(request):
    return web.json_response({"revisions": await request.app["orch"].profiles.revisions(request.match_info["name"])})


async def import_toml(request):
    try:
        body = await _body(request)
        if not isinstance(body.get("toml"), str):
            raise ValueError("Expected toml text")
        profile = await request.app["orch"].profiles.import_toml(body["toml"], bool(body.get("replace")))
        return web.json_response({"profile": profile}, status=201)
    except (ValueError, LookupError, Conflict) as exc:
        return _error(exc)


async def export_toml(request):
    try:
        name = request.match_info["name"]
        text = await request.app["orch"].profiles.export_toml(name)
        return web.Response(text=text, content_type="application/toml",
                            headers={"Content-Disposition": f'attachment; filename="{name}.toml"'})
    except (ValueError, LookupError) as exc:
        return _error(exc)


def register(app):
    app.router.add_get("/api/providers", providers)
    app.router.add_get("/api/profiles", listing)
    app.router.add_post("/api/profiles", create)
    app.router.add_post("/api/profiles/import", import_toml)
    app.router.add_get("/api/profiles/{name}", detail)
    app.router.add_put("/api/profiles/{name}", update)
    app.router.add_delete("/api/profiles/{name}", delete)
    app.router.add_post("/api/profiles/{name}/reset", reset)
    app.router.add_get("/api/profiles/{name}/revisions", revisions)
    app.router.add_get("/api/profiles/{name}/export", export_toml)
