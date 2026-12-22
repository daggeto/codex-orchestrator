"""Codex app-server agent backed by a persistent WebSocket connection."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import time
from pathlib import Path
from typing import Any, AsyncIterator

import websockets
import websockets.client

from orchestrator.agents.base import (
    agent_environment,
    Agent,
    AgentStatus,
    HealthStatus,
    ThreadInfo,
    TurnResult,
    observed_stream,
)
from orchestrator.protocol.events import StreamEvent, EventType
from orchestrator.protocol.jsonrpc import (
    JSONRPCRequest,
    JSONRPCResponse,
    JSONRPCNotification,
    make_request,
    parse_message,
)
from orchestrator.processes import process_owns_listener, stop_process_group
from orchestrator.roles.loader import RoleConfig

logger = logging.getLogger(__name__)


def codex_request_usage(usage: dict) -> dict[str, int]:
    """Tokens of the one model request a ``tokenUsage`` update describes.

    ``last`` is the latest request. ``total`` covers the whole thread, so it
    is never added per turn. Reasoning tokens are part of ``outputTokens``.
    """
    last = usage.get("last") or {}
    if not last:
        return {}
    return {
        "input_tokens": int(last.get("inputTokens") or 0),
        "output_tokens": int(last.get("outputTokens") or 0),
        "cached_tokens": int(last.get("cachedInputTokens") or 0),
        "total_tokens": int(last.get("totalTokens") or 0),
    }


class CodexAgent(Agent):
    """
    Agent backed by a `codex app-server --listen ws://...` process.

    Manages the server process lifecycle and communicates over WebSocket.
    Supports persistent threads, streaming, approvals, and reconnection.
    """

    def __init__(
        self,
        agent_id: str,
        role: RoleConfig,
        port: int,
        host: str = "127.0.0.1",
        codex_bin: str | None = None,
    ):
        super().__init__(agent_id, role)
        self.host = host
        self.port = port
        self._ws_url = f"ws://{host}:{port}"
        self._codex_bin = codex_bin or shutil.which("codex") or "codex"

        self._proc: asyncio.subprocess.Process | None = None
        self._output_tasks: list[asyncio.Task] = []
        self._ws: websockets.client.ClientConnection | None = None
        self._reader_task: asyncio.Task | None = None
        self._server_requests: set[asyncio.Task] = set()
        # Threads whose turn is blocked on a human answer; the stall watchdog
        # stays quiet for them because the task page already shows the prompt.
        self._awaiting_human: dict[str, int] = {}
        # A turn silent for this long gets a notice on the task page that
        # explains likely causes and what to do.
        self.STALL_NOTICE_SECONDS = 300
        self._reconnect_task: asyncio.Task | None = None

        self._pending: dict[int | str, asyncio.Future[JSONRPCResponse]] = {}
        self._active_turn_ids = {}
        self._event_queues: dict[str, asyncio.Queue[StreamEvent]] = {}
        self._global_events: asyncio.Queue[StreamEvent] = asyncio.Queue(maxsize=10000)
        self._id_counter = 0
        self._initialized = False
        self._reconnect_lock = asyncio.Lock()
        self._shutdown = asyncio.Event()

    def rebind_port(self, port: int) -> None:
        self.port = port
        self._ws_url = f"ws://{self.host}:{port}"

    @property
    def ws_url(self) -> str:
        return self._ws_url

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc else None

    def _next_id(self) -> int:
        self._id_counter += 1
        return self._id_counter

    # ── Lifecycle ───────────────────────────────────────────────────────

    async def start(self) -> None:
        self.status = AgentStatus.STARTING
        try:
            await self._start_server_process()
            await self._connect_ws()
            await self._initialize()
        except BaseException:
            await self.stop()
            raise
        self.status = AgentStatus.RUNNING
        logger.info("Codex agent %s running on %s (pid=%s)", self.name, self._ws_url, self.pid)

    async def _start_server_process(self):
        cmd = [self._codex_bin, "app-server", "--listen", f"ws://{self.host}:{self.port}"]

        for key, value in self.role.config_overrides.items():
            cmd.extend(["-c", f"{key}={json.dumps(value)}" if not isinstance(value, str) else f"{key}={value}"])

        if self.role.model:
            cmd.extend(["-c", f'model="{self.role.model}"'])

        # Provider-neutral effort wins over legacy config_overrides.
        if self.role.effort:
            cmd.extend(["-c", f"model_reasoning_effort={json.dumps(self.role.effort)}"])

        options = self.role.provider_options or {}
        for key, value in (options.get("config") or {}).items():
            cmd.extend(["-c", f"{key}={value}"])

        features = {**self.role.features, **(options.get("features") or {})}
        for feat, enabled in features.items():
            cmd.extend(["--enable" if enabled else "--disable", feat])

        logger.info("Starting codex app-server: %s", " ".join(cmd))

        self._proc = await asyncio.create_subprocess_exec(
            *cmd,
            start_new_session=True,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=agent_environment(),
        )
        # WebSocket mode still writes process/MCP diagnostics to these pipes.
        # Drain both continuously so a full pipe cannot stall the app-server.
        self._output_tasks = [
            asyncio.create_task(self._drain_output(self._proc.stdout, 'stdout')),
            asyncio.create_task(self._drain_output(self._proc.stderr, 'stderr')),
        ]

        # A reachable port alone can belong to another service. Only accept
        # the listener when the OS attributes it to our still-running launcher
        # or a verified descendant in the same managed process group.
        for _ in range(50):
            await asyncio.sleep(0.1)
            if await self._owns_listener():
                return
        raise TimeoutError(f"Codex app-server did not acquire port {self.port}")

    async def _drain_output(self, stream, source):
        while chunk := await stream.read(4096):
            logger.info('Codex %s %s: %s', self.name, source,
                        chunk.decode('utf-8', errors='replace').rstrip())

    async def _owns_listener(self):
        if not self._proc or self._proc.returncode is not None:
            code = self._proc.returncode if self._proc else 'not started'
            raise RuntimeError(f'Codex app-server exited before listener verification (code={code})')
        owned = await process_owns_listener(self._proc.pid, self.port)
        if self._proc.returncode is not None:
            raise RuntimeError('Codex app-server exited during listener verification')
        return owned

    async def _connect_ws(self):
        if not await self._owns_listener():
            raise RuntimeError('Codex app-server does not own its listener')
        ws = await websockets.client.connect(
            self._ws_url,
            max_size=50 * 1024 * 1024,  # 50MB max message
            ping_interval=30,
            ping_timeout=10,
            close_timeout=5,
        )
        try:
            if not await self._owns_listener():
                raise RuntimeError('Codex listener ownership changed during connection')
        except BaseException:
            await ws.close()
            raise
        self._ws = ws
        self._shutdown.clear()
        self._reader_task = asyncio.create_task(self._read_loop(), name=f"reader-{self.agent_id[:8]}")

    async def _initialize(self):
        result = await self._request("initialize", {
            "clientInfo": {"name": "codex-orchestrator", "version": "0.1.0"},
        })
        await self._notify("initialized")
        self._initialized = True
        logger.info(
            "Agent %s initialized (server=%s)",
            self.name,
            result.get("serverInfo", {}).get("version", "?"),
        )

    async def stop(self) -> None:
        self.status = AgentStatus.STOPPING
        self._shutdown.set()
        if self._reconnect_task:
            self._reconnect_task.cancel()
            await asyncio.gather(self._reconnect_task, return_exceptions=True)
            self._reconnect_task = None
        if self._reader_task:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass

        # The reader is stopped first, so it cannot create more input handlers.
        requests = list(self._server_requests)
        for task in requests:
            task.cancel()
        await asyncio.gather(*requests, return_exceptions=True)

        if self._ws:
            await self._ws.close()
            self._ws = None

        if self._proc:
            await stop_process_group(self._proc)
            self._proc = None
        for task in self._output_tasks:
            task.cancel()
        await asyncio.gather(*self._output_tasks, return_exceptions=True)
        self._output_tasks.clear()

        # Resolve any pending requests
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(RuntimeError("Agent stopped"))
        self._pending.clear()

        self.status = AgentStatus.STOPPED
        self._initialized = False
        logger.info("Agent %s stopped", self.name)

    async def health_check(self) -> HealthStatus:
        try:
            import aiohttp
            t0 = time.monotonic()
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"http://{self.host}:{self.port}/healthz", timeout=aiohttp.ClientTimeout(total=5)
                ) as resp:
                    latency = (time.monotonic() - t0) * 1000
                    if resp.status == 200:
                        return HealthStatus(healthy=True, latency_ms=latency)
                    return HealthStatus(healthy=False, message=f"HTTP {resp.status}", latency_ms=latency)
        except Exception as e:
            return HealthStatus(healthy=False, message=str(e))

    # ── WebSocket I/O ───────────────────────────────────────────────────

    async def _read_loop(self):
        try:
            async for raw in self._ws:
                if self._shutdown.is_set():
                    break
                try:
                    msg = parse_message(raw)
                except Exception:
                    logger.warning("Unparseable message from %s: %.200s", self.name, raw)
                    continue

                if isinstance(msg, JSONRPCResponse):
                    fut = self._pending.get(msg.id)
                    if fut and not fut.done():
                        fut.set_result(msg)

                elif isinstance(msg, JSONRPCRequest):
                    # Server request (approval) — handle based on policy
                    task = asyncio.create_task(self._handle_server_request(msg))
                    self._server_requests.add(task)
                    task.add_done_callback(self._server_requests.discard)

                elif isinstance(msg, JSONRPCNotification):
                    event = StreamEvent(
                        method=msg.method,
                        params=msg.params,
                    )
                    # Route to thread-specific queue if possible
                    thread_id = event.thread_id
                    if thread_id and thread_id in self._event_queues:
                        try:
                            self._event_queues[thread_id].put_nowait(event)
                        except asyncio.QueueFull:
                            logger.warning("Event queue full for thread %s", thread_id)
                    # Always put on global queue
                    try:
                        self._global_events.put_nowait(event)
                    except asyncio.QueueFull:
                        pass

        except websockets.exceptions.ConnectionClosed:
            if not self._shutdown.is_set():
                logger.warning("WebSocket connection lost for %s, attempting reconnect", self.name)
                self.status = AgentStatus.DEGRADED
                self._reconnect_task = asyncio.create_task(self._reconnect())
        except asyncio.CancelledError:
            pass

    async def _reconnect(self):
        async with self._reconnect_lock:
            if self._shutdown.is_set() or self.status == AgentStatus.RUNNING:
                return
            for attempt in range(10):
                try:
                    await asyncio.sleep(min(2 ** attempt, 30))
                    await self._connect_ws()
                    await self._initialize()
                    self.status = AgentStatus.RUNNING
                    logger.info("Reconnected agent %s", self.name)
                    return
                except Exception as e:
                    logger.warning("Reconnect attempt %d failed for %s: %s", attempt + 1, self.name, e)
            self.status = AgentStatus.ERROR
            logger.error("Failed to reconnect agent %s after 10 attempts", self.name)

    async def _handle_server_request(self, req: JSONRPCRequest):
        """Handle approval requests from the server."""
        is_approval = req.method in (
            "item/commandExecution/requestApproval",
            "item/fileChange/requestApproval",
            "execCommandApproval",
            "applyPatchApproval",
            "item/toolRequestUserInput",
        )

        if req.method == "item/toolRequestUserInput" and getattr(self, 'input_handler', None):
            try:
                answer = await self.input_handler(getattr(self, 'task_id', None),
                    json.dumps(req.params.get('questions', [])), kind='backend_input', agent_id=self.agent_id,
                    options=req.params.get('questions', []))
                if not isinstance(answer, dict):
                    answer = {'answers': {q['id']: {'answers': [str(answer)]} for q in req.params.get('questions', [])}}
                # toolRequestUserInput accepts answers only. Queue the current
                # resource context through native turn/steer before unblocking it.
                context = await self.prepare_input('Files supplied with the human response are available below.')
                if context.attachments:
                    thread_id = req.params.get('threadId')
                    turn_id = req.params.get('turnId') or self._active_turn_ids.get(thread_id)
                    if not thread_id or not turn_id:
                        raise ValueError('Backend did not identify the waiting turn; retry with a current Codex app-server')
                    await self._request('turn/steer', {'threadId': thread_id, 'expectedTurnId': turn_id,
                                                     'input': self.attachment_input(context)})
                await self._send_raw({'id': req.id, 'result': answer})
            except asyncio.CancelledError:
                raise
            except (ValueError, RuntimeError) as exc:
                await self._send_raw({'id': req.id, 'error': {'code': -32000, 'message': str(exc)}})
                queue = self._event_queues.get(req.params.get('threadId'))
                if queue is not None:
                    await queue.put(StreamEvent(method='error', params={'message': 'Attachment delivery failed: ' + str(exc)}))
            except TimeoutError:
                await self._send_raw({'id': req.id, 'error': {'code': -32000, 'message': 'Input expired'}})
            return

        if is_approval:
            decision = self._resolve_approval(req)
            event = StreamEvent(
                method=req.method,
                params={**req.params, "_decision": decision},
                request_id=req.id,
            )
            if req.method == "item/commandExecution/requestApproval":
                # The observed thread stream owns task-event persistence. Queue
                # the request and decision before unblocking the command, so its
                # completion cannot overtake the approval evidence.
                queue = self._event_queues.get(event.thread_id)
                if queue is not None:
                    await queue.put(event)
            response = {"id": req.id, "result": {"decision": decision}}
            await self._send_raw(response)
            try:
                self._global_events.put_nowait(event)
            except asyncio.QueueFull:
                pass
        elif req.method == "mcpServer/elicitation/request":
            await self._handle_elicitation(req)
        else:
            # Every server request must get a reply, or Codex waits indefinitely.
            logger.warning("Unhandled server request: %s", req.method)
            await self._send_raw({"id": req.id, "error": {
                "code": -32601, "message": f"Unsupported by orchestrator: {req.method}"}})
            self._notify(req.params.get("threadId"),
                f"**The agent asked for something the orchestrator can't handle yet** (`{req.method}`).\n\n"
                "The orchestrator replied with an error so the turn doesn't hang. The agent will usually "
                "try another way. If it keeps failing, cancel the task and use **Start over as a new task** with a note "
                "telling the agent to avoid the tool it was using.")

    async def _handle_elicitation(self, req: JSONRPCRequest) -> None:
        """Show an MCP server's prompt (for example computer-use asking to
        control an app) on the task page instead of leaving it unanswered."""
        params = req.params or {}
        inner = params.get("request") if isinstance(params.get("request"), dict) else params
        server = params.get("serverName") or "an MCP server"
        message = str(inner.get("message") or "No details were provided.")
        url = inner.get("url")
        thread_id = params.get("threadId")
        logger.warning("MCP elicitation from %s: %s", server, message[:200])
        prompt = (
            f"**The agent is blocked on a permission prompt from `{server}`.**\n\n"
            f"> {message}\n\n" + (f"Link: {url}\n\n" if url else "") +
            "The agent can't continue until this is answered.\n\n"
            "- **Approve** to let the tool go ahead. For computer-use this means the agent will control "
            "the named app on your screen, and macOS may also ask for Accessibility or Screen Recording access.\n"
            "- **Reject** to refuse. The tool call fails and the agent continues another way, so you may need "
            "to do that step by hand when it asks.\n\n"
            "If you don't answer within 30 minutes, the request is rejected automatically.")
        decision = "rejected"
        handler = getattr(self, "input_handler", None)
        if handler and thread_id:
            self._awaiting_human[thread_id] = self._awaiting_human.get(thread_id, 0) + 1
            try:
                decision = await handler(getattr(self, "task_id", None), prompt, kind="approval",
                                         agent_id=self.agent_id, timeout=1800)
            except (TimeoutError, ValueError, RuntimeError):
                decision = "rejected"
            finally:
                self._awaiting_human[thread_id] -= 1
                if not self._awaiting_human[thread_id]:
                    self._awaiting_human.pop(thread_id, None)
        else:
            self._notify(thread_id, f"**`{server}` asked for permission and was refused automatically**, "
                         f"because this agent has no task page to show it on.\n\n> {message}")
        result = ({"action": "accept", "content": {}} if decision == "approved"
                  else {"action": "decline"})
        await self._send_raw({"id": req.id, "result": result})

    def _notify(self, thread_id: str | None, message: str) -> None:
        """Add an orchestrator notice to the agent's conversation on the task page."""
        queue = self._event_queues.get(thread_id) if thread_id else None
        if queue is None:
            return
        try:
            queue.put_nowait(StreamEvent(method="orchestrator/error",
                                         params={"threadId": thread_id, "message": message}))
        except asyncio.QueueFull:
            logger.warning("Could not queue orchestrator notice for thread %s", thread_id)

    @staticmethod
    def _describe_activity(event: StreamEvent) -> str | None:
        item = event.params.get("item")
        if not isinstance(item, dict) or event.method != "item/started":
            return None
        kind = item.get("type")
        if kind == "commandExecution":
            return f"running the command `{str(item.get('command') or '')[:160]}`"
        if kind == "mcpToolCall":
            return f"calling the `{item.get('tool')}` tool on `{item.get('server')}`"
        if kind == "fileChange":
            return "editing files"
        if kind == "reasoning":
            return "thinking or calling a tool that doesn't report progress"
        return f"working on a `{kind}` step" if kind else None

    def _stall_notice(self, minutes: int, last: str | None) -> str:
        doing = last or "waiting for the model"
        return (
            f"**No activity from this agent for {minutes} minutes.** Its last recorded action was {doing}.\n\n"
            "Common causes:\n"
            "- A tool is waiting for something that isn't shown here, like a macOS permission dialog, "
            "a desktop app, or a login prompt. Check your screen for dialogs.\n"
            "- A command or server is hanging, for example one waiting on network or user input.\n"
            "- The model is slow to respond. Long reasoning can take a few minutes.\n\n"
            "What you can do: wait a few more minutes if it's a heavy step. If nothing changes, cancel the task "
            "and use **Start over as a new task**, with a note telling the agent to avoid the step that hung or to ask you to "
            "do it by hand.")

    def _resolve_approval(self, req: JSONRPCRequest) -> str:
        """Determine approval decision based on policy."""
        from orchestrator.agents.base import ApprovalPolicy

        if self._approval_policy == ApprovalPolicy.AUTO_APPROVE:
            return "approve"
        if self._approval_policy == ApprovalPolicy.NEVER:
            return "deny"
        # on-failure and on-request: auto-approve for now
        # TODO: route to orchestrator for human-in-the-loop
        return "approve"

    async def _send_raw(self, msg: dict):
        if self._ws:
            await self._ws.send(json.dumps(msg))

    async def _request(self, method: str, params: dict[str, Any], timeout: float = 30) -> dict:
        req_id = self._next_id()
        fut: asyncio.Future[JSONRPCResponse] = asyncio.get_event_loop().create_future()
        self._pending[req_id] = fut

        try:
            await self._send_raw({
                "jsonrpc": "2.0", "id": req_id,
                "method": method, "params": params,
            })
            response = await asyncio.wait_for(fut, timeout=timeout)
            if response.error:
                raise RuntimeError(
                    f"RPC error {response.error.code}: {response.error.message}"
                )
            return response.result or {}
        finally:
            self._pending.pop(req_id, None)

    async def _notify(self, method: str, params: dict[str, Any] | None = None):
        await self._send_raw({
            "jsonrpc": "2.0", "method": method, "params": params or {},
        })

    # ── Thread Management ───────────────────────────────────────────────

    async def start_thread(
        self,
        cwd: str | None = None,
        model: str | None = None,
        thread_id: str | None = None,
        config: dict[str, Any] | None = None,
    ) -> ThreadInfo:
        params: dict[str, Any] = {}
        if cwd:
            params["cwd"] = cwd
        if config:
            params["config"] = config
        if model or self.role.model:
            params["model"] = model or self.role.model
        params["approvalPolicy"] = (
            "on-request" if self.role.approval_policy == "on-failure" else self.role.approval_policy
        )

        params["sandbox"] = self.role.sandbox

        # Build strict system prompt using the prompt builder
        from orchestrator.prompts import build_system_prompt
        developer_instructions = build_system_prompt(
            role=self.role.name,
            custom_instructions=self.role.system_prompt,
            project_context=getattr(self, 'project_context', ''),
        )
        params["developerInstructions"] = developer_instructions

        result = await self._request("thread/start", params)

        # Server returns the thread with its ID
        thread_data = result.get("thread", {})
        tid = thread_data.get("id") or thread_data.get("threadId") or result.get("threadId", "")
        effective_model = result.get("model", model or self.role.model)

        self._event_queues[tid] = asyncio.Queue(maxsize=50000)
        info = ThreadInfo(thread_id=tid, agent_id=self.agent_id, cwd=cwd, model=effective_model)
        self._register_thread(info)
        logger.info("Started thread %s on agent %s", tid[:12], self.name)
        return info

    async def resume_thread(self, thread_id: str) -> ThreadInfo:
        self._event_queues.setdefault(thread_id, asyncio.Queue(maxsize=50000))
        saved = await self.store.get_thread(thread_id) if getattr(self, 'store', None) else None
        await self._request("thread/resume", {"threadId": thread_id})
        self._event_queues[thread_id] = asyncio.Queue(maxsize=50000)
        info = ThreadInfo(thread_id=thread_id, agent_id=self.agent_id, cwd=saved.cwd if saved else None)
        self._register_thread(info)
        return info

    async def fork_thread(self, thread_id: str) -> ThreadInfo:
        import uuid as _uuid
        new_id = _uuid.uuid4().hex
        result = await self._request("thread/fork", {
            "threadId": thread_id, "newThreadId": new_id,
        })
        info = ThreadInfo(thread_id=new_id, agent_id=self.agent_id)
        self._event_queues[new_id] = asyncio.Queue(maxsize=50000)
        self._register_thread(info)
        return info

    async def archive_thread(self, thread_id: str) -> None:
        await self._request("thread/archive", {"threadId": thread_id})
        self._threads.pop(thread_id, None)
        self._event_queues.pop(thread_id, None)

    async def list_threads(self) -> list[ThreadInfo]:
        result = await self._request("thread/list", {})
        threads = []
        for t in result.get("threads", []):
            info = ThreadInfo(
                thread_id=t["threadId"],
                agent_id=self.agent_id,
                status=t.get("status", "active"),
            )
            threads.append(info)
        return threads

    # ── Turn Management ─────────────────────────────────────────────────

    async def send_message(
        self, thread_id: str, message: str, model: str | None = None
    ) -> TurnResult:
        full_text_parts: list[str] = []
        events: list[StreamEvent] = []
        files_changed: list[str] = []
        commands_run: list[str] = []
        token_usage: dict[str, int] = {}
        usage_events = 0
        error: str | None = None
        completed = False
        final_text: str | None = None
        t0 = time.monotonic()

        async for event in self.stream_message(thread_id, message, model):
            events.append(event)
            if event.text_delta:
                full_text_parts.append(event.text_delta)
            item = event.params.get("item", {})
            if (event.method == "item/completed" and item.get("type") == "agentMessage"
                    and item.get("phase") == "final_answer"):
                final_text = item.get("text", "")
            if event.event_type == EventType.FILE_CHANGE_OUTPUT:
                path = event.params.get("filePath")
                if path and path not in files_changed:
                    files_changed.append(path)
            if event.event_type == EventType.COMMAND_EXEC_OUTPUT:
                cmd = event.params.get("command")
                if cmd:
                    commands_run.append(cmd if isinstance(cmd, str) else " ".join(cmd))
            if event.event_type == EventType.ERROR:
                detail = event.params.get("error", event.params)
                message = detail.get("message", "Unknown error") if isinstance(detail, dict) else str(detail)
                if event.params.get("willRetry"):
                    # Codex retries by itself (e.g. "Reconnecting... 2/5"); the turn
                    # fails only if turn/completed later reports it.
                    logger.info("Codex will retry on thread %s: %s", thread_id, message)
                else:
                    error = message
            # Each thread/tokenUsage/updated event reports one model request in
            # "last"; a turn makes many requests, so sum them.
            if event.method in ("thread/tokenUsage/updated", EventType.THREAD_TOKEN_USAGE):
                request = codex_request_usage(event.params.get("tokenUsage", {}))
                if request:
                    usage_events += 1
                    for key, value in request.items():
                        token_usage[key] = token_usage.get(key, 0) + value
            # Also capture from turn/completed
            if event.is_turn_completed:
                completed = True
                turn_data = event.params.get("turn", {})
                if turn_data.get("status") in {"failed", "interrupted"}:
                    detail = turn_data.get("error") or {}
                    error = detail.get("message") or f"Turn {turn_data['status']}"
                if "tokenUsage" in turn_data and not usage_events:
                    tu = turn_data["tokenUsage"].get("last") or turn_data["tokenUsage"].get("total", {})
                    if tu:
                        token_usage = {
                            "input_tokens": tu.get("inputTokens", 0),
                            "output_tokens": tu.get("outputTokens", 0),
                            "cached_tokens": tu.get("cachedInputTokens", 0),
                            "total_tokens": tu.get("totalTokens", 0),
                        }

        duration_ms = int((time.monotonic() - t0) * 1000)
        if not completed and not error:
            error = "Turn ended without completion; implementation is not ready for review"

        return TurnResult(
            thread_id=thread_id,
            full_text=final_text if final_text is not None else "".join(full_text_parts),
            events=events,
            token_usage={**token_usage, "duration_ms": duration_ms},
            files_changed=files_changed,
            commands_run=commands_run,
            error=error,
        )

    @staticmethod
    def attachment_input(message):
        text = message.with_manifest() if hasattr(message, 'with_manifest') else str(message)
        return [{'type': 'text', 'text': text}] + [
            {'type': 'localImage', 'path': a['path']} for a in getattr(message, 'attachments', []) if a['width']]

    async def validate_attachment_input(self, message):
        if not any(a['width'] for a in message.attachments):
            return
        models = await self.list_models()
        selected = next((m for m in models if m.get('model') == self.role.model or m.get('id') == self.role.model), None)
        if selected is None and not self.role.model:
            selected = next((m for m in models if m.get('isDefault')), None)
        if not selected or 'image' not in selected.get('inputModalities', []):
            raise ValueError(f'Codex model {self.role.model or "default"} does not advertise image input. Select an image-capable model or remove the images.')

    @observed_stream
    async def stream_message(
        self, thread_id: str, message: str, model: str | None = None
    ) -> AsyncIterator[StreamEvent]:
        queue = self._event_queues.get(thread_id)
        if not queue:
            queue = asyncio.Queue(maxsize=50000)
            self._event_queues[thread_id] = queue

        # Drain any stale events
        while not queue.empty():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                break

        params: dict[str, Any] = {
            "threadId": thread_id,
            "input": self.attachment_input(message),
        }
        if model:
            params["model"] = model
        if getattr(message, "effort", None):
            params["effort"] = message.effort

        started = await self._request("turn/start", params, timeout=10)
        self._active_turn_ids[thread_id] = started.get("turn", {}).get("id")

        deadline = (asyncio.get_event_loop().time() + self.role.max_turn_seconds
                    if self.role.max_turn_seconds > 0 else None)
        loop = asyncio.get_event_loop()
        last_activity = loop.time()
        last_description: str | None = None
        stall_reported = False
        while deadline is None or loop.time() < deadline:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=2.0)
                if not event.method.startswith("orchestrator/"):
                    last_activity = loop.time()
                    stall_reported = False
                    last_description = self._describe_activity(event) or last_description
                yield event
                if event.is_turn_completed:
                    return
            except TimeoutError:
                idle = loop.time() - last_activity
                if (not stall_reported and idle >= self.STALL_NOTICE_SECONDS
                        and not self._awaiting_human.get(thread_id)):
                    stall_reported = True
                    logger.warning("Thread %s has been silent for %ds", thread_id, int(idle))
                    yield StreamEvent(method="orchestrator/error", params={
                        "threadId": thread_id, "message": self._stall_notice(int(idle // 60), last_description)})
                continue

        logger.warning("Turn timed out on thread %s after %ds", thread_id, self.role.max_turn_seconds)
        try:
            # Interrupt acknowledgement does not mean the turn's tools have
            # stopped. Recovery must not inspect a checkout still being edited.
            async with asyncio.timeout(30):
                await self.interrupt(thread_id)
                while True:
                    event = await queue.get()
                    yield event
                    if event.is_turn_completed:
                        break
        except asyncio.CancelledError:
            await self.stop()
            raise
        except Exception as exc:
            logger.warning("Timed-out turn %s did not confirm shutdown; stopping agent: %s", thread_id, exc)
            await self.stop()
        yield StreamEvent(method="error", params={
            "message": f"Turn timed out after {self.role.max_turn_seconds}s; resume implementation before review",
        })

    async def interrupt(self, thread_id: str) -> None:
        params = {"threadId": thread_id}
        turn_id = self._active_turn_ids.get(thread_id)
        if turn_id:
            params["turnId"] = turn_id
        await self._request("turn/interrupt", params)

    # ── Utility ─────────────────────────────────────────────────────────

    async def list_models(self) -> list[dict[str, Any]]:
        models = []
        params: dict[str, Any] = {"includeHidden": True}
        seen_cursors = set()
        while True:
            result = await self._request("model/list", params)
            page = result.get("data")
            if not isinstance(page, list):
                raise ValueError("Codex model discovery returned no model data. Update the Codex CLI and retry.")
            models.extend(page)
            cursor = result.get("nextCursor")
            if cursor is None:
                return models
            if not isinstance(cursor, str) or cursor in seen_cursors:
                raise ValueError("Codex model discovery returned an invalid pagination cursor. Restart Codex and retry.")
            seen_cursors.add(cursor)
            params = {"includeHidden": True, "cursor": cursor}

    async def read_config(self, cwd: str | None = None) -> dict:
        return await self._request("config/read", {"cwd": cwd, "includeLayers": False})

    async def get_global_events(self, timeout: float = 0.1) -> list[StreamEvent]:
        events = []
        while True:
            try:
                event = self._global_events.get_nowait()
                events.append(event)
            except asyncio.QueueEmpty:
                break
        return events


def capture_thread_config() -> dict[str, Any]:
    """Thread config for a browser capture turn: shell only, local sockets allowed.

    Codex's workspace-write sandbox denies every socket, so `vite --host 127.0.0.1` fails
    with listen EPERM and the runner cannot reach the browser. A per-turn sandboxPolicy is
    ignored by codex 0.179, so network access is set when the thread starts."""
    return {**without_mcp_servers(), "sandbox_workspace_write.network_access": True}


DESKTOP_FEATURES = ("computer_use", "browser_use", "browser_use_external", "in_app_browser", "js_repl")


def without_mcp_servers() -> dict[str, Any]:
    """Thread config that turns off the user's MCP servers, plugins and desktop tools.

    Desktop integrations such as node_repl, cua_repl and computer use are inherited by
    orchestrator threads. A capture turn picked a JavaScript REPL without require() instead
    of the shell, so turns that must use the shell start without them."""
    import tomllib
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        user = tomllib.loads((home / "config.toml").read_text())
    except (OSError, ValueError):
        user = {}
    config: dict[str, Any] = {f"features.{name}": False for name in DESKTOP_FEATURES}
    config.update({f"mcp_servers.{name}.enabled": False for name in user.get("mcp_servers") or {}})
    # Dotted override keys cannot address names that contain dots.
    config.update({f"plugins.{name}.enabled": False for name in user.get("plugins") or {} if "." not in name})
    return config
