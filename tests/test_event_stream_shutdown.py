"""An open dashboard keeps an event stream open. It must not hold up stopping the backend."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import aiohttp
from aiohttp import web

from orchestrator.api import server


class EventStreamShutdownTests(unittest.IsolatedAsyncioTestCase):
    async def test_open_streams_end_when_the_server_stops(self):
        app = web.Application()
        app["orch"] = SimpleNamespace(bus=SimpleNamespace(subscribe=AsyncMock(return_value="sub"), unsubscribe=AsyncMock()))
        app["event_streams"] = set()
        app["change_feed"] = object()
        app.on_shutdown.append(server._end_event_streams)
        app.router.add_get("/api/events", server.event_stream)
        # Longer than the test allows, so only ending the streams can pass.
        runner = web.AppRunner(app, shutdown_timeout=60)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        async with aiohttp.ClientSession() as session:
            async with session.get(f"http://127.0.0.1:{port}/api/events?pattern=data.changed") as response:
                self.assertIn(b"stream.ready", await response.content.readline())
                await asyncio.wait_for(runner.cleanup(), 5)
        self.assertEqual(set(), app["event_streams"])
        app["orch"].bus.unsubscribe.assert_awaited_once_with("sub")


if __name__ == "__main__":
    unittest.main()
