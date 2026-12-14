"""Embedded terminal sessions: one real PTY per browser tab, optionally backed by tmux.

The backend owns every PTY. A browser tab attaches over a WebSocket and may
detach (tab closed, page reloaded) without stopping the shell. When tmux is
installed the shell runs inside a named tmux session, so it also survives
backend restarts. Without tmux the shell lives as long as the backend.

Output is fanned out to attached clients and to registered output listeners.
Listeners are how the app reads terminal results; none take actions yet.
"""
from __future__ import annotations

import asyncio
import collections
import fcntl
import logging
import os
import pwd
import re
import shutil
import shlex
import signal
import struct
import termios
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Protocol

logger = logging.getLogger(__name__)

SESSION_ID = re.compile(r'^[A-Za-z0-9_-]{8,64}$')
TMUX_PREFIX = 'orch-'
REPLAY_BYTES = 512 * 1024
TEXT_LINES = 5000
MAX_SESSIONS = 48
CLIENT_QUEUE = 2048
PANE_TITLE = '#{?#{||:#{==:#{pane_title},#{host}},#{==:#{pane_title},#{host_short}}},,#{pane_title}}'
ANSI = re.compile(rb'\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[PX^_][^\x1b]*\x1b\\|\x1b[()*+][0-9A-Za-z]|\x1b[@-Z\\-_=>78]')


class OutputListener(Protocol):
    """Receives raw PTY output for every session. Must not block."""
    def __call__(self, session: 'TerminalSession', chunk: bytes) -> None: ...


class TerminalError(ValueError):
    pass


@dataclass(eq=False)
class TerminalClient:
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(CLIENT_QUEUE))

    def offer(self, message) -> bool:
        try:
            self.queue.put_nowait(message)
            return True
        except asyncio.QueueFull:
            return False


@dataclass(eq=False)
class TerminalSession:
    session_id: str
    workspace_id: str
    path: str
    title: str
    pid: int
    fd: int
    tty: str
    tmux: str | None
    created_at: float = field(default_factory=time.time)
    last_output_at: float | None = None
    clients: set[TerminalClient] = field(default_factory=set)
    replay: bytearray = field(default_factory=bytearray)
    lines: collections.deque = field(default_factory=lambda: collections.deque(maxlen=TEXT_LINES))
    partial: bytes = b''
    exit_code: int | None = None
    size: tuple[int, int] = (24, 80)

    @property
    def alive(self) -> bool:
        return self.exit_code is None

    def public(self) -> dict:
        return {'session_id': self.session_id, 'workspace_id': self.workspace_id, 'path': self.path,
                'title': self.title, 'persistent': bool(self.tmux), 'attached': len(self.clients),
                'alive': self.alive, 'created_at': self.created_at, 'last_output_at': self.last_output_at}

    def record(self, chunk: bytes):
        self.last_output_at = time.time()
        self.replay += chunk
        if len(self.replay) > REPLAY_BYTES:
            del self.replay[:len(self.replay) - REPLAY_BYTES]
        text = self.partial + ANSI.sub(b'', chunk)
        *complete, self.partial = re.split(rb'\r?\n', text)
        for line in complete:
            # A carriage return redraws the line; keep what was last drawn.
            self.lines.append(line.rsplit(b'\r', 1)[-1].decode('utf-8', 'replace'))
        if len(self.partial) > 8192:
            self.partial = self.partial[-8192:]

    def text(self, count: int) -> str:
        tail = list(self.lines)[-count:]
        if self.partial:
            tail.append(self.partial.rsplit(b'\r', 1)[-1].decode('utf-8', 'replace'))
        return '\n'.join(tail)


def tmux_binary() -> str | None:
    if os.environ.get('ORCH_TERMINAL_TMUX', '1') == '0':
        return None
    return shutil.which('tmux')


def login_shell() -> str:
    shell = os.environ.get('SHELL') or pwd.getpwuid(os.getuid()).pw_shell or '/bin/sh'
    return shell if os.path.isfile(shell) and os.access(shell, os.X_OK) else '/bin/sh'


def _tty_aliases(tty: str) -> set[str]:
    name = tty.removeprefix('/dev/')
    return {name, name.removeprefix('tty')}


async def _capture(*args: str, timeout: float = 10) -> tuple[int, str]:
    process = await asyncio.create_subprocess_exec(
        *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except TimeoutError:
        process.kill()
        await process.wait()
        return 124, ''
    return process.returncode or 0, stdout.decode('utf-8', 'replace') if process.returncode == 0 else stderr.decode('utf-8', 'replace')


async def processes_on_ttys(ttys: set[str]) -> list[int]:
    if not ttys:
        return []
    code, output = await _capture('ps', '-A', '-o', 'pid=,tty=')
    if code:
        return []
    wanted = set().union(*(_tty_aliases(tty) for tty in ttys))
    pids = []
    for line in output.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1] in wanted and parts[0].isdigit() and int(parts[0]) != os.getpid():
            pids.append(int(parts[0]))
    return pids


async def kill_pids(pids: list[int], grace: float = 2.0):
    """Hang up, then terminate, then kill anything that is left."""
    for sig in (signal.SIGHUP, signal.SIGTERM):
        for pid in pids:
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
            except PermissionError:
                logger.warning('Cannot signal terminal process %s', pid)
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        pids = [pid for pid in pids if _exists(pid)]
        if not pids:
            return
        await asyncio.sleep(0.1)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def _exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        # Reap our own children so they do not linger as zombies.
        done, _ = os.waitpid(pid, os.WNOHANG)
        return done == 0
    except ChildProcessError:
        return True


def _reap(pid: int) -> int | None:
    try:
        done, status = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        return 0
    return os.waitstatus_to_exitcode(status) if done else None


def _reap_later(loop, pid: int, attempts: int = 120):
    if attempts and _reap(pid) is None:
        loop.call_later(0.5, _reap_later, loop, pid, attempts - 1)


class TerminalManager:
    def __init__(self):
        self.sessions: dict[str, TerminalSession] = {}
        self.listeners: list[OutputListener] = []
        self.exit_listeners: list[Callable[[TerminalSession], Awaitable[None] | None]] = []
        self.tmux = tmux_binary()
        self.lock = asyncio.Lock()

    # ── Output taps ─────────────────────────────────────────────────────
    def add_listener(self, listener: OutputListener) -> Callable[[], None]:
        """Register a raw output tap. Returns a function that removes it."""
        self.listeners.append(listener)
        return lambda: self.listeners.remove(listener) if listener in self.listeners else None

    async def output(self, session_id: str, lines: int = 200) -> dict:
        """Recent plain-text output. tmux sessions read the pane, including scrollback."""
        if not SESSION_ID.fullmatch(session_id):
            raise TerminalError('Invalid terminal session id')
        lines = max(1, min(int(lines), TEXT_LINES))
        session = self.sessions.get(session_id)
        name = session.tmux if session else (TMUX_PREFIX + session_id if self.tmux else None)
        if name and self.tmux:
            code, text = await _capture(self.tmux, 'capture-pane', '-p', '-J', '-S', f'-{lines}', '-t', name)
            if code == 0:
                return {'session_id': session_id, 'source': 'tmux', 'text': '\n'.join(text.rstrip('\n').split('\n')[-lines:])}
        if not session:
            raise LookupError('Terminal session not found')
        return {'session_id': session_id, 'source': 'buffer', 'text': session.text(lines)}

    # ── Lifecycle ───────────────────────────────────────────────────────
    async def tmux_sessions(self) -> dict[str, dict]:
        if not self.tmux:
            return {}
        code, output = await _capture(self.tmux, 'list-sessions', '-F',
                                      '#{session_name}\t#{@orch_workspace}\t#{session_created}\t#{session_attached}')
        if code:
            return {}
        found = {}
        for line in output.splitlines():
            name, _, rest = line.partition('\t')
            if not name.startswith(TMUX_PREFIX):
                continue
            workspace, _, rest = rest.partition('\t')
            created, _, attached = rest.partition('\t')
            sid = name.removeprefix(TMUX_PREFIX)
            found[sid] = {'session_id': sid, 'workspace_id': workspace, 'persistent': True, 'alive': True,
                          'attached': 0, 'created_at': float(created or 0), 'last_output_at': None}
        return found

    async def list(self) -> list[dict]:
        sessions = await self.tmux_sessions()
        for sid, session in self.sessions.items():
            if session.alive:
                sessions[sid] = session.public()
        return sorted(sessions.values(), key=lambda item: item['created_at'])

    async def attach(self, session_id: str, workspace_id: str, path: str, title: str,
                     command: str | None = None) -> tuple[TerminalSession, bool]:
        """Return the live session for this id, starting (or re-attaching tmux) when needed.

        ``command`` runs in the login shell first; the shell stays open after it
        exits. It applies only when the session is new."""
        if not SESSION_ID.fullmatch(session_id):
            raise TerminalError('Invalid terminal session id')
        async with self.lock:
            session = self.sessions.get(session_id)
            if session and session.alive:
                if session.workspace_id != workspace_id:
                    raise TerminalError('Terminal session belongs to another workspace')
                return session, False
            existing = (await self.tmux_sessions()).get(session_id)
            if existing and existing['workspace_id'] and existing['workspace_id'] != workspace_id:
                raise TerminalError('Terminal session belongs to another workspace')
            if sum(1 for item in self.sessions.values() if item.alive) >= MAX_SESSIONS:
                raise TerminalError(f'Too many terminal sessions (limit {MAX_SESSIONS}). Kill some first.')
            session = self._spawn(session_id, workspace_id, path, title, None if existing else command)
            self.sessions[session_id] = session
            return session, not existing

    async def is_live(self, session_id: str) -> bool:
        """True while the session's shell runs, here or in tmux after a backend restart."""
        session = self.sessions.get(session_id)
        if session and session.alive:
            return True
        return session_id in await self.tmux_sessions()

    def _spawn(self, session_id: str, workspace_id: str, path: str, title: str, command: str | None = None) -> TerminalSession:
        shell = login_shell()
        # A command runs first in a login shell, which then stays for the user.
        program = [shell, '-lc', f'{command}; exec {shlex.quote(shell)} -l'] if command else [shell, '-l']
        env = {key: value for key, value in os.environ.items() if not key.startswith('TMUX')}
        env.update(TERM='xterm-256color', COLORTERM='truecolor', ORCH_WORKSPACE_ID=workspace_id,
                   ORCH_TERMINAL_SESSION=session_id, SHELL=shell)
        env.pop('VIRTUAL_ENV', None)
        if self.tmux:
            name = TMUX_PREFIX + session_id
            argv = [self.tmux, 'new-session', '-A', '-s', name, '-c', path, *program,
                    ';', 'set-option', '-t', name, 'status', 'off',
                    ';', 'set-option', '-t', name, 'mouse', 'on',
                    # Forward the pane title (set by programs such as Claude Code via OSC 0/2)
                    # to the browser, skipping tmux's default hostname title.
                    ';', 'set-option', '-t', name, 'set-titles', 'on',
                    ';', 'set-option', '-t', name, 'set-titles-string', PANE_TITLE,
                    ';', 'set-option', '-t', name, '@orch_workspace', workspace_id]
        else:
            name = None
            argv = program
        master, slave = os.openpty()
        tty = os.ttyname(slave)
        pid = os.fork()
        if pid == 0:  # Child: become session leader with the PTY as controlling terminal.
            try:
                os.close(master)
                os.login_tty(slave)
                os.chdir(path)
                os.execvpe(argv[0], argv, env)
            finally:
                os._exit(127)
        os.close(slave)
        os.set_blocking(master, False)
        session = TerminalSession(session_id, workspace_id, path, title, pid, master, tty, name)
        self._winsize(session, *session.size)
        asyncio.get_running_loop().add_reader(master, self._readable, session)
        logger.info('Terminal %s started in %s (pid %s, %s)', session_id, path, pid, 'tmux' if name else 'direct')
        return session

    def _readable(self, session: TerminalSession):
        try:
            chunk = os.read(session.fd, 65536)
        except BlockingIOError:
            return
        except OSError:
            chunk = b''
        if not chunk:
            self._finish(session)
            return
        session.record(chunk)
        for client in list(session.clients):
            if not client.offer(chunk):
                session.clients.discard(client)
                client.offer(None)  # Too slow; it will reconnect and replay.
        for listener in list(self.listeners):
            try:
                listener(session, chunk)
            except Exception:
                logger.exception('Terminal output listener failed')

    def _finish(self, session: TerminalSession):
        if session.exit_code is not None:
            return
        loop = asyncio.get_running_loop()
        loop.remove_reader(session.fd)
        try:
            os.close(session.fd)
        except OSError:
            pass
        session.exit_code = _reap(session.pid)
        if session.exit_code is None:
            session.exit_code = 0
            _reap_later(loop, session.pid)
        for client in list(session.clients):
            client.offer({'type': 'exit', 'code': session.exit_code})
            client.offer(None)
        session.clients.clear()
        if self.sessions.get(session.session_id) is session:
            del self.sessions[session.session_id]
        for listener in list(self.exit_listeners):
            try:
                result = listener(session)
                if asyncio.iscoroutine(result):
                    loop.create_task(result)
            except Exception:
                logger.exception('Terminal exit listener failed')
        logger.info('Terminal %s exited (%s)', session.session_id, session.exit_code)

    def _winsize(self, session: TerminalSession, rows: int, cols: int):
        fcntl.ioctl(session.fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))
        session.size = (rows, cols)

    def resize(self, session: TerminalSession, rows: int, cols: int, *, redraw: bool = False):
        if not session.alive:
            return
        rows, cols = max(2, min(int(rows), 1000)), max(2, min(int(cols), 1000))
        changed = (rows, cols) != session.size
        self._winsize(session, rows, cols)
        if redraw and not changed:
            # Same size means no SIGWINCH; nudge full-screen programs to redraw.
            try:
                os.killpg(os.tcgetpgrp(session.fd), signal.SIGWINCH)
            except OSError:
                pass
        if redraw and session.tmux and self.tmux:
            asyncio.get_running_loop().create_task(_capture(self.tmux, 'refresh-client', '-t', session.tty))

    def write(self, session: TerminalSession, data: bytes):
        if not session.alive or not data:
            return
        view = memoryview(data)
        deadline = time.monotonic() + 2
        while view and time.monotonic() < deadline:
            try:
                view = view[os.write(session.fd, view):]
            except BlockingIOError:
                time.sleep(0.005)
            except OSError:
                return

    async def detach_all(self):
        """Backend shutdown: tmux sessions keep running, direct shells are hung up."""
        for session in list(self.sessions.values()):
            if session.alive:
                if not session.tmux:
                    try:
                        os.killpg(session.pid, signal.SIGHUP)
                    except OSError:
                        pass
                self._finish(session)

    async def kill(self, session_id: str) -> bool:
        """Stop the session and every process attached to its terminals."""
        if not SESSION_ID.fullmatch(session_id):
            raise TerminalError('Invalid terminal session id')
        session = self.sessions.get(session_id)
        ttys: set[str] = set()
        found = False
        if self.tmux:
            name = TMUX_PREFIX + session_id
            code, panes = await _capture(self.tmux, 'list-panes', '-s', '-t', name, '-F', '#{pane_tty}')
            if code == 0:
                found = True
                ttys.update(line.strip() for line in panes.splitlines() if line.strip())
        if session and session.alive:
            found = True
            if not session.tmux:
                ttys.add(session.tty)
        pids = await processes_on_ttys(ttys)
        if self.tmux and found:
            await _capture(self.tmux, 'kill-session', '-t', TMUX_PREFIX + session_id)
        if session and session.alive:
            pids.append(session.pid)
        await kill_pids(sorted(set(pids)))
        if session and session.alive:
            self._finish(session)
        return found


def ensure_directory(path: str) -> str:
    resolved = Path(path).resolve()
    if not resolved.is_dir():
        raise TerminalError('The checkout no longer exists')
    return str(resolved)
