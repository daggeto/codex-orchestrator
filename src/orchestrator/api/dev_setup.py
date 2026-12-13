"""Active worktree setup file editor and proposal-only infrastructure chat."""
from aiohttp import web

from orchestrator import dev_setup as setup
from orchestrator.builder_assistant import AssistantError
from orchestrator.dev_setup_chat import chat


async def body(request):
    if request.content_length and request.content_length > setup.MAX_TOTAL_BYTES:
        raise ValueError('Request exceeds 1000000 bytes.')
    raw = bytearray()
    async for chunk in request.content.iter_chunked(65536):
        raw.extend(chunk)
        if len(raw) > setup.MAX_TOTAL_BYTES:
            raise ValueError('Request exceeds 1000000 bytes.')
    import json
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError('Expected a JSON object.')
    return value


async def handle(request):
    try:
        wid = request.match_info['workspace_id']
        root = await setup.active_worktree(request.app['orch'], wid)
        instances = request.app['test_instances']
        if request.method == 'POST':
            return web.json_response(await chat(request.app['orch'], instances, wid, await body(request)))
        path = request.match_info.get('path')
        if request.method == 'GET':
            if path is not None:
                return web.json_response({'path': path, 'content': setup.read_file(root, path)})
            return web.json_response({'root': str(root / setup.DEV_DIR), 'files': setup.list_files(root), 'setup': instances.setup.get(root)})
        value = await body(request)
        files = [{'path': path, 'content': value.get('content')}] if path is not None else value.get('files')
        setup.validate_files(root, files)
        for row in files:
            setup.write_file(root, row['path'], row['content'])
        validation = await setup.compose_config(root) if setup.resolve_in(root, setup.COMPOSE).is_file() else None
        instances.setup.get(root, refresh=True)
        result = {'files': files, 'validation': validation, 'saved': True}
        if path is not None:
            result['path'] = path
        return web.json_response(result)
    except FileNotFoundError:
        return web.json_response({'error': 'Setup file not found.'}, status=404)
    except LookupError as exc:
        return web.json_response({'error': str(exc)}, status=404)
    except setup.InstanceError as exc:
        return web.json_response({'error': str(exc), 'kind': exc.kind}, status=exc.status)
    except (ValueError, OSError) as exc:
        return web.json_response({'error': ('Not saved. ' if request.method == 'PUT' else '') + str(exc)}, status=400)
    except AssistantError as exc:
        return web.json_response({'error': str(exc)}, status=502)


def register(app):
    base = '/api/workspaces/{workspace_id}/dev-setup'
    app.router.add_get(base, handle)
    app.router.add_put(base, handle)
    app.router.add_get(base + '/files/{path:.+}', handle)
    app.router.add_put(base + '/files/{path:.+}', handle)
    app.router.add_post(base + '/chat', handle)
