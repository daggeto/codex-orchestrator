"""A shared Playwright install that capture nodes use when a repository has none.

Capture used to stop with setup instructions when the target repository did not
declare Playwright. Now the orchestrator prepares the test browser itself, once
per data folder, in ``<data_dir>/tools/playwright``: it installs the npm package
there and downloads Chromium into Playwright's default browser cache. Nothing is
added to the target repository. QA then loads Playwright from that folder by its
absolute path.

Chromium cannot start inside the Codex macOS sandbox, so QA never launches it.
``browser_server`` starts Chromium outside the sandbox for the length of one
capture turn. QA never writes Playwright code either: it writes a JSON list of
shots and runs ``RUNNER_SCRIPT`` from the shell, which connects to that browser.

Preparation is deterministic code, not an agent turn. It runs at most once at a
time, and a ready install is reused without touching the network.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
from pathlib import Path

from orchestrator.processes import stop_process_group

TOOLS_DIR = Path("tools") / "playwright"
READY_MARKER = ".chromium-ready"
INSTALL_SECONDS = 900
_lock = asyncio.Lock()


def tool_dir(data_dir: Path) -> Path:
    return Path(data_dir) / TOOLS_DIR


def module_path(data_dir: Path) -> Path:
    """Absolute path QA passes to require() to load the shared Playwright."""
    return tool_dir(data_dir) / "node_modules" / "playwright"


def ready(data_dir: Path) -> bool:
    folder = tool_dir(data_dir)
    return (folder / READY_MARKER).is_file() and (module_path(data_dir) / "package.json").is_file()


async def _command(cwd: Path, *args: str) -> None:
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=str(cwd), env={**os.environ, "npm_config_fund": "false", "npm_config_audit": "false"},
        start_new_session=True, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=INSTALL_SECONDS)
    except TimeoutError as exc:
        await stop_process_group(proc)
        raise RuntimeError(f"{Path(args[0]).name} timed out after {INSTALL_SECONDS} seconds") from exc
    except asyncio.CancelledError:
        await stop_process_group(proc)
        raise
    if proc.returncode:
        tail = out.decode(errors="replace").strip()[-600:]
        raise RuntimeError(f"{Path(args[0]).name} {' '.join(args[1:3])} failed: {tail or 'no output'}")


async def prepare(data_dir: Path) -> tuple[Path | None, str]:
    """Make sure the shared Playwright and its Chromium are installed.

    Returns (module path, "") when ready, or (None, reason) when it cannot be prepared."""
    if ready(data_dir):
        return module_path(data_dir), ""
    npm = shutil.which("npm")
    if not npm:
        return None, "npm is not on the orchestrator's PATH, so it cannot install Playwright for screenshots."
    async with _lock:
        if ready(data_dir):
            return module_path(data_dir), ""
        folder = tool_dir(data_dir)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            manifest = folder / "package.json"
            if not manifest.is_file():
                manifest.write_text(json.dumps({"name": "orch-playwright-tools", "private": True}) + "\n")
            await _command(folder, npm, "install", "playwright")
            await _command(folder, str(folder / "node_modules" / ".bin" / "playwright"), "install", "chromium")
            (folder / READY_MARKER).write_text("ok\n")
        except (OSError, RuntimeError) as exc:
            return None, f"The orchestrator could not install Playwright in {folder}: {exc}"
    return module_path(data_dir), ""


# Prints the endpoint, then keeps Chromium up until the orchestrator closes stdin.
SERVER_SCRIPT = (
    "const { chromium } = require(process.argv[1]);"
    "(async () => { const server = await chromium.launchServer({ host: '127.0.0.1', port: 0 });"
    "console.log(server.wsEndpoint());"
    "const stop = async () => { await server.close().catch(() => {}); process.exit(0); };"
    "process.stdin.on('end', stop); process.stdin.on('close', stop); process.stdin.resume(); })()"
    ".catch(e => { console.log('ERROR ' + String(e && e.message || e).split('\\n')[0]); process.exit(1); });"
)
SERVER_START_SECONDS = 60


@contextlib.asynccontextmanager
async def browser_server(module: Path | None):
    """Run a Chromium server outside the agent sandbox and yield its ws endpoint.

    Yields (endpoint, "") or (None, reason). The browser stops when the block exits."""
    node = shutil.which("node")
    if not module or not (Path(module) / "package.json").is_file() or not node:
        yield None, "the shared Playwright or node is unavailable"
        return
    proc = await asyncio.create_subprocess_exec(
        node, "-e", SERVER_SCRIPT, str(module), start_new_session=True,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        try:
            line = (await asyncio.wait_for(proc.stdout.readline(), SERVER_START_SECONDS)).decode().strip()
        except TimeoutError:
            line = f"ERROR Chromium did not start within {SERVER_START_SECONDS} seconds"
        if line.startswith("ws://"):
            yield line, ""
        else:
            yield None, line.removeprefix("ERROR ").strip() or "Chromium exited without starting"
    finally:
        with contextlib.suppress(OSError, RuntimeError):
            proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), 10)
        except TimeoutError:
            pass
        await stop_process_group(proc)


# usage: node capture-runner.cjs <spec.json> [ws endpoint]. The module path is filled in.
RUNNER_SCRIPT = r"""
const fs = require('fs'), path = require('path');
const { chromium } = require(__PLAYWRIGHT__);
const spec = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const endpoint = process.argv[3] || spec.endpoint;
const outDir = spec.out_dir || path.dirname(path.resolve(process.argv[2]));
const first = e => String(e && e.message || e).split('\n')[0];
const { spawn } = require('child_process');
const http = require('http');
const sleep = ms => new Promise(r => setTimeout(r, ms));
const logFile = path.join(outDir, 'server.log');
const logTail = () => { try { return fs.readFileSync(logFile, 'utf8').slice(-1500); } catch { return ''; } };
let server = null;
const stopServer = () => {
  if (!server || server.exitCode !== null) return;
  try { process.kill(-server.pid, 'SIGTERM'); } catch { try { server.kill('SIGTERM'); } catch {} }
};
process.on('exit', stopServer);
const answers = url => new Promise(resolve => {
  const req = http.get(url, res => { res.resume(); resolve(true); });
  req.on('error', () => resolve(false));
  req.setTimeout(3000, () => { req.destroy(); resolve(false); });
});
// The runner owns the app server: a server started by an earlier shell call is killed when
// that call returns, so the app is started here and stopped when the shots are done.
async function startServer(config) {
  const log = fs.openSync(logFile, 'w');
  server = spawn(config.command, { cwd: path.resolve(config.cwd || '.'), shell: true, detached: true,
                                   stdio: ['ignore', log, log], env: { ...process.env, ...(config.env || {}) } });
  const url = config.url;
  for (let waited = 0; waited < (config.timeout_ms || 120000); waited += 1000) {
    if (server.exitCode !== null) throw new Error('the app server exited with code ' + server.exitCode);
    if (await answers(url)) return;
    await sleep(1000);
  }
  throw new Error('the app server did not answer at ' + url + ' within ' + ((config.timeout_ms || 120000) / 1000) + ' seconds');
}
(async () => {
  if (spec.server) {
    try { await startServer(spec.server); }
    catch (e) {
      console.log(JSON.stringify({ error: first(e), server_log: logTail() }, null, 1));
      stopServer(); process.exit(3);
    }
  }
  const browser = endpoint ? await chromium.connect(endpoint) : await chromium.launch();
  const results = [];
  for (const shot of spec.shots || []) {
    const context = await browser.newContext({
      viewport: { width: shot.width || 1280, height: shot.height || 900 },
      colorScheme: shot.theme === 'dark' ? 'dark' : 'light' });
    // CAPTURE_READ_ONLY: the app talks to the developer's live backend, so nothing it sends may write.
    const blocked = [];
    if (process.env.CAPTURE_READ_ONLY) await context.route('**/*', route => {
      const method = route.request().method();
      if (method === 'GET' || method === 'HEAD' || method === 'OPTIONS') return route.continue();
      blocked.push(method + ' ' + route.request().url().slice(0, 160));
      return route.abort('blockedbyclient');
    });
    const page = await context.newPage();
    const errors = [];
    page.on('console', m => { if (m.type() === 'error') errors.push(m.text().slice(0, 200)); });
    page.on('pageerror', e => errors.push(first(e).slice(0, 200)));
    const file = path.basename(String(shot.file || 'shot.png'));
    try {
      // A dev server just started in the background may need a few seconds to answer.
      for (let waited = 0; ; waited += 1000) {
        try { await page.goto(shot.url, { waitUntil: 'load', timeout: 30000 }); break; }
        catch (e) {
          if (waited >= 60000 || !/ERR_CONNECTION_REFUSED|ERR_EMPTY_RESPONSE|ECONNREFUSED/.test(first(e))) throw e;
          await page.waitForTimeout(1000);
        }
      }
      // Data the page loads after 'load' (an API call, a decoded file) must be there before the shot.
      await page.waitForLoadState('networkidle', { timeout: 10000 }).catch(() => {});
      await page.waitForTimeout(shot.settle_ms ?? 800);
      // Values returned by evaluate steps come back with the shot, so measurements reach the report.
      const values = [];
      for (const step of shot.steps || []) {
        if (step.click) await page.click(step.click, { timeout: 10000 });
        else if (step.focus) await page.focus(step.focus, { timeout: 10000 });
        else if (step.fill) await page.fill(step.fill[0], String(step.fill[1]), { timeout: 10000 });
        else if (step.press) await page.keyboard.press(step.press);
        else if (step.wait_for) await page.waitForSelector(step.wait_for, { timeout: 15000 });
        else if (step.wait) await page.waitForTimeout(Math.min(Number(step.wait) || 0, 10000));
        else if (step.wait_for_idle) await page.waitForLoadState('networkidle', { timeout: 15000 }).catch(() => {});
        else if (step.scroll_into_view) await page.locator(step.scroll_into_view).first().scrollIntoViewIfNeeded({ timeout: 10000 });
        else if (step.drag) {
          // A mouse drag from the centre of one element to the centre of another (or the same one).
          const [from, to] = Array.isArray(step.drag) ? step.drag : [step.drag, step.drag];
          const a = await page.locator(from).first().boundingBox(), b = await page.locator(to).first().boundingBox();
          if (!a || !b) throw new Error('drag target not visible: ' + (a ? to : from));
          const startX = a.x + Math.min(20, a.width / 4), endX = to === from ? b.x + b.width * 0.75 : b.x + b.width / 2;
          await page.mouse.move(startX, a.y + a.height / 2);
          await page.mouse.down();
          await page.mouse.move(endX, b.y + b.height / 2, { steps: 12 });
          await page.mouse.up();
        }
        else if (step.evaluate) {
          const value = await page.evaluate(step.evaluate);
          if (value !== undefined) values.push(JSON.stringify(value).slice(0, 4000));
        }
        else throw new Error('unknown step ' + JSON.stringify(step));
      }
      // "selector" screenshots one element. Playwright scrolls inner scroll boxes to it, which a
      // full-page shot never does. "expect" lists elements that must be wholly visible in the shot.
      const target = shot.selector ? page.locator(shot.selector).first() : null;
      if (target) await target.scrollIntoViewIfNeeded({ timeout: 10000 });
      const clipped = await page.evaluate(sels => sels.filter(sel => {
        const el = document.querySelector(sel);
        if (!el) return true;
        const r = el.getBoundingClientRect();
        if (!r.width || !r.height) return true;
        for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
          const s = getComputedStyle(p);
          if (!/(auto|scroll|hidden|clip)/.test(s.overflowX + s.overflowY)) continue;
          const b = p.getBoundingClientRect();
          if (r.top < b.top - 1 || r.bottom > b.bottom + 1 || r.left < b.left - 1 || r.right > b.right + 1) return true;
        }
        return false;
      }), [].concat(shot.expect || []));
      if (target) await target.screenshot({ path: path.join(outDir, file) });
      else await page.screenshot({ path: path.join(outDir, file), fullPage: shot.full_page !== false });
      results.push({ file, ok: true, console_errors: errors, ...(values.length ? { values } : {}),
                     ...(clipped.length ? { clipped } : {}), ...(blocked.length ? { blocked_writes: blocked } : {}) });
    } catch (e) {
      results.push({ file, ok: false, error: first(e), console_errors: errors, ...(blocked.length ? { blocked_writes: blocked } : {}) });
    }
    await context.close();
  }
  await browser.close();
  stopServer();
  // The orchestrator reads this file itself, so values and cut-off checks reach the reviewer
  // even when the agent's report leaves them out.
  try { fs.writeFileSync(path.join(outDir, 'results.json'), JSON.stringify(results)); } catch {}
  const failed = results.some(r => !r.ok);
  console.log(JSON.stringify({ results, ...(failed && spec.server ? { server_log: logTail() } : {}) }, null, 1));
  process.exit(results.length && results.every(r => r.ok) ? 0 : 1);
})().catch(e => { stopServer(); console.log(JSON.stringify({ error: first(e), server_log: logTail() })); process.exit(2); });
"""


def write_runner(folder: Path, module: Path) -> Path:
    """Write the capture runner for this Playwright into folder and return its path."""
    target = Path(folder) / "capture-runner.cjs"
    target.write_text(RUNNER_SCRIPT.replace("__PLAYWRIGHT__", json.dumps(str(module))))
    return target
