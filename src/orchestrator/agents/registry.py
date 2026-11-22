"""Agent registry — lifecycle management, health monitoring, port allocation."""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from dataclasses import asdict
from copy import deepcopy
from typing import Any

from orchestrator.agents.base import Agent, AgentStatus, HealthStatus
from orchestrator.providers import ProviderContext, get_provider
from orchestrator.config import OrchestratorConfig
from orchestrator.events.bus import EventBus
from orchestrator.processes import owner_alive, process_identity
from orchestrator.ports import PortReservations
from orchestrator.roles.loader import RoleConfig
from orchestrator.state.store import AgentRecord, StateStore

logger = logging.getLogger(__name__)


def _uses_port(agent: Agent) -> bool:
    return get_provider(agent.role.backend).capabilities.needs_port and getattr(agent, "port", None) is not None


class AgentRegistry:
    """Manages agent lifecycle, health monitoring, and discovery."""

    def __init__(self, config: OrchestratorConfig, store: StateStore, bus: EventBus):
        self._config = config
        self._store = store
        self._bus = bus
        self._agents: dict[str, Agent] = {}
        self._allocated_ports: dict[int, str] = {}
        self._port_reservations = PortReservations()
        self._health_task: asyncio.Task | None = None
        self._shutdown = asyncio.Event()
        self._observations: asyncio.Queue = asyncio.Queue(maxsize=256)
        self._observation_task: asyncio.Task | None = None

    def _observe(self, topic: str, payload: dict[str, Any]):
        """Drop excess observations; never put event-bus latency on a turn."""
        try:
            self._observations.put_nowait((topic, payload))
        except asyncio.QueueFull:
            return
        if self._observation_task is None or self._observation_task.done():
            self._observation_task = asyncio.create_task(self._forward_observations())

    async def _forward_observations(self):
        while True:
            topic, payload = await self._observations.get()
            try:
                await asyncio.wait_for(
                    self._bus.publish(topic, payload, source="registry"), timeout=0.25,
                )
            except Exception:
                logger.debug("Observation forwarding failed", exc_info=True)
            finally:
                self._observations.task_done()

    @property
    def agents(self) -> dict[str, Agent]:
        return dict(self._agents)

    def _allocate_port(self, agent_id: str) -> int:
        for port in range(self._config.base_port, self._config.base_port + 1001):
            if port not in self._allocated_ports and self._port_reservations.reserve(port):
                self._allocated_ports[port] = agent_id
                return port
        raise RuntimeError("No available ports in range")

    def _release_port(self, port: int, agent_id: str):
        if self._allocated_ports.get(port) == agent_id:
            self._allocated_ports.pop(port)
            self._port_reservations.release(port)

    async def create_agent(
        self,
        role: RoleConfig,
        agent_id: str | None = None,
        task_id: str | None = None,
        persist: bool = True,
    ) -> Agent:
        aid = agent_id or uuid.uuid4().hex[:16]

        if self.live_count >= self._config.max_agents:
            raise RuntimeError(f"Maximum agents ({self._config.max_agents}) reached")

        provider = get_provider(role.backend)
        provider.validate(role)
        agent = provider.create_agent(aid, role, ProviderContext(allocate_port=self._allocate_port))

        agent.task_id = task_id
        api_host = self._config.api_host
        if api_host in {'0.0.0.0', '::'}:
            api_host = '127.0.0.1'
        if ':' in api_host:
            api_host = f'[{api_host}]'
        agent.project_context = (
            f'Orchestrator API address (when enabled): http://{api_host}:{self._config.api_port}\n'
            f'Orchestrator SQLite store (read-only inspection only): {self._config.db_path}\n'
            'These addresses describe the Orchestrator service, not the target application.'
        )
        agent.store = self._store
        agent.attachment_resolver = getattr(self, 'attachment_resolver', None)
        agent.input_handler = getattr(self, 'input_handler', None)
        agent.set_observer(self._observations)
        if self._observation_task is None or self._observation_task.done():
            self._observation_task = asyncio.create_task(self._forward_observations())
        self._agents[aid] = agent

        record = AgentRecord(
            agent_id=aid,
            role=role.name,
            backend=role.backend,
            port=getattr(agent, "port", None),
            status="stopped",
            config=asdict(deepcopy(role)),
        )
        if persist:
            await self._store.save_agent(record)
            await self._store.write('UPDATE agents SET task_id=? WHERE agent_id=?', (task_id, aid))
            await self._store.participate(task_id, aid)


        await self._bus.publish("agent.created", {
            "agent_id": aid, "role": role.name, "backend": role.backend,
        }, source="registry")

        logger.info("Created agent %s (role=%s, backend=%s)", aid[:12], role.name, role.backend)
        return agent

    async def start_agent(self, agent_id: str) -> None:
        agent = self._agents.get(agent_id)
        if not agent:
            raise KeyError(f"Agent {agent_id} not found")
        if agent.status == AgentStatus.RUNNING:
            return

        if self.live_count >= self._config.max_agents:
            raise RuntimeError(f"Maximum agents ({self._config.max_agents}) reached")
        if _uses_port(agent) and self._allocated_ports.get(agent.port) != agent_id:
            port = self._allocate_port(agent_id)
            rebind = getattr(agent, "rebind_port", None)
            if rebind:
                rebind(port)
            else:
                agent.port = port
        try:
            await self._store.write('UPDATE agents SET owner_pid=?,owner_started=? WHERE agent_id=?',
                                    (os.getpid(), process_identity(os.getpid()), agent_id))
            await agent.start()
            if task_id := getattr(agent, 'task_id', None):
                await agent.prepare_input('Validate task attachment delivery before work starts')
            if _uses_port(agent):
                await self._store.write('UPDATE agents SET port=? WHERE agent_id=?', (agent.port, agent_id))
            await self._store.update_agent_status(
                agent_id, "running",
                pid=getattr(agent, "pid", None),
                ws_url=getattr(agent, "ws_url", None),
            )
            await self._bus.publish("agent.started", {
                "agent_id": agent_id, "role": agent.role.name,
            }, source="registry")
        except Exception as e:
            agent.status = AgentStatus.ERROR
            await self._store.update_agent_status(agent_id, "error")
            await self._bus.publish("agent.error", {
                "agent_id": agent_id, "error": str(e),
            }, source="registry")
            raise

    async def stop_agent(self, agent_id: str) -> None:
        agent = self._agents.get(agent_id)
        if not agent:
            raise KeyError(f"Agent {agent_id} not found")

        turns = {task for task in agent._turn_tasks.values() if task is not asyncio.current_task()}
        for task in turns:
            task.cancel()
        await asyncio.gather(*turns, return_exceptions=True)
        try:
            await agent.stop()
        except BaseException:
            await self._store.update_agent_status(agent_id, 'error')
            raise
        if _uses_port(agent):
            self._release_port(agent.port, agent_id)
        await self._store.update_agent_status(agent_id, 'stopped', pid=None, ws_url=None)
        await self._store.write('UPDATE agents SET owner_pid=NULL,owner_started=NULL WHERE agent_id=?', (agent_id,))
        await self._bus.publish('agent.stopped', {'agent_id': agent_id, 'role': agent.role.name}, source='registry')

    async def destroy_agent(self, agent_id: str) -> None:
        if agent_id in self._agents:
            agent = self._agents[agent_id]
            if agent.status != AgentStatus.STOPPED:
                await self.stop_agent(agent_id)
            if _uses_port(agent):
                self._release_port(agent.port, agent_id)
            del self._agents[agent_id]
        await self._store.delete_agent(agent_id)
        await self._bus.publish("agent.destroyed", {"agent_id": agent_id}, source="registry")

    def get_agent(self, agent_id: str) -> Agent | None:
        return self._agents.get(agent_id)

    def get_agents_by_role(self, role_name: str, task_id: str | None = None) -> list[Agent]:
        return [a for a in self._agents.values() if a.role.name == role_name and getattr(a, "task_id", None) == task_id]

    def get_running_agents(self) -> list[Agent]:
        return [a for a in self._agents.values() if a.status == AgentStatus.RUNNING]

    # ── Health Monitoring ───────────────────────────────────────────────

    async def start_health_monitor(self):
        self._shutdown.clear()
        self._health_task = asyncio.create_task(self._health_loop())

    async def stop_health_monitor(self):
        self._shutdown.set()
        if self._health_task:
            self._health_task.cancel()
            try:
                await self._health_task
            except asyncio.CancelledError:
                pass

    async def _health_loop(self):
        while not self._shutdown.is_set():
            try:
                await asyncio.sleep(self._config.health_check_interval)
                await self._check_all_health()
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Health check loop error")

    async def _check_all_health(self):
        running = self.get_running_agents()
        if not running:
            return

        results = await asyncio.gather(
            *[a.health_check() for a in running],
            return_exceptions=True,
        )

        for agent, result in zip(running, results):
            if isinstance(result, Exception):
                health = HealthStatus(healthy=False, message=str(result))
            else:
                health = result

            if not health.healthy and agent.status == AgentStatus.RUNNING:
                agent.status = AgentStatus.DEGRADED
                await self._store.update_agent_status(agent.agent_id, "degraded")
                await self._bus.publish("agent.degraded", {
                    "agent_id": agent.agent_id,
                    "message": health.message,
                }, source="registry")
                logger.warning("Agent %s degraded: %s", agent.name, health.message)
            elif health.healthy and agent.status == AgentStatus.DEGRADED:
                agent.status = AgentStatus.RUNNING
                await self._store.update_agent_status(agent.agent_id, "running")
                logger.info("Agent %s recovered", agent.name)

    # ── Restore from persisted state ────────────────────────────────────

    async def restore(self, roles: dict[str, RoleConfig]) -> int:
        """Restore agents from database on startup. Returns count of restored agents."""
        # Sessions resume explicitly. Preserve process identity of sessions
        # which may still belong to another running service.
        return 0

    @property
    def live_count(self):
        return sum(a.status in {AgentStatus.STARTING, AgentStatus.RUNNING, AgentStatus.DEGRADED, AgentStatus.STOPPING} for a in self._agents.values())

    async def materialize(self, agent_id):
        if agent_id in self._agents:
            return self._agents[agent_id]
        record = await self._store.one('SELECT * FROM agents WHERE agent_id=?', (agent_id,))
        if not record or record['retired_at']:
            raise ValueError('Agent is retired or unavailable')
        if (record['owner_pid'] and owner_alive(record['owner_pid'], record['owner_started'])) or (record['pid'] and process_identity(record['pid']) is not None):
            raise RuntimeError('Agent belongs to a live service; send through that service')
        config = dict(record['config'])
        config.setdefault('name', record['role'])
        config.setdefault('backend', record['backend'])
        return await self.create_agent(RoleConfig(**config), agent_id, record['task_id'], persist=False)

    # ── Cleanup ─────────────────────────────────────────────────────────

    async def shutdown(self):
        """Stop all agents and remove their persisted lifecycle records."""
        await self.stop_health_monitor()
        for agent_id in list(self._agents):
            try:
                await self.stop_agent(agent_id)
            except Exception:
                logger.exception("Error cleaning up agent %s", agent_id)
        self._agents.clear()
        if self._observation_task:
            self._observation_task.cancel()
            await asyncio.gather(self._observation_task, return_exceptions=True)
        while not self._observations.empty():
            self._observations.get_nowait()
