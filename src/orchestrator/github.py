"""Read-mostly GitHub pull request state for repositories, through the gh CLI."""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import time
from pathlib import PurePosixPath

from orchestrator.workflows.merge_request import _run

BRIEF_LABEL = 'brief'
CACHE_SECONDS = 30
FETCH_SECONDS = 60
PR_FIELDS = ('number,title,url,headRefName,baseRefName,isDraft,labels,reviewDecision,'
             'statusCheckRollup,author,updatedAt,mergeable,headRefOid,isCrossRepository')
_GITHUB_REMOTE = re.compile(r'(?:@|://)(?:[^@/]+@)?github\.com[:/]+([^/]+)/([^/]+?)(?:\.git)?/?$')

_cache: dict[str, tuple[float, dict]] = {}
_fetched: dict[str, float] = {}
_previews: dict[str, str | None] = {}
_preview_jobs: dict[str, asyncio.Task] = {}
_fetch_jobs: dict[str, asyncio.Task] = {}


class Unavailable(RuntimeError):
    """GitHub state cannot be read for this repository."""


async def run_cli(cwd: str, *args: str) -> str:
    return await _run(cwd, *args)


async def github_slug(repo_path: str) -> str:
    """Return owner/name for a github.com origin, or raise Unavailable."""
    if not shutil.which('gh'):
        raise Unavailable('Install the GitHub CLI (gh) and run gh auth login')
    try:
        remote = await run_cli(repo_path, 'git', 'remote', 'get-url', 'origin')
    except RuntimeError as exc:
        raise Unavailable('Repository has no origin remote') from exc
    slug = remote_slug(remote)
    if not slug:
        raise Unavailable('Origin is not a github.com repository')
    return slug


def remote_slug(remote: str) -> str | None:
    """Return owner/name for a github.com remote URL, or None for other hosts."""
    match = _GITHUB_REMOTE.search(remote.strip())
    return f'{match.group(1)}/{match.group(2)}' if match else None


def _checks(rollup) -> dict:
    passed = failed = pending = 0
    for entry in rollup or []:
        # CheckRun reports status/conclusion; StatusContext reports state.
        conclusion = (entry.get('conclusion') or entry.get('state') or '').upper()
        status = (entry.get('status') or '').upper()
        if status and status != 'COMPLETED' or conclusion in {'PENDING', 'EXPECTED', ''}:
            pending += 1
        elif conclusion in {'SUCCESS', 'NEUTRAL', 'SKIPPED'}:
            passed += 1
        else:
            failed += 1
    state = 'failure' if failed else 'pending' if pending else 'success' if passed else 'none'
    return {'state': state, 'passed': passed, 'failed': failed, 'pending': pending}


def _vercel(rollup) -> dict | None:
    for entry in rollup or []:
        name = f"{entry.get('context') or ''} {entry.get('name') or ''}".lower()
        if 'vercel' in name:
            state = (entry.get('conclusion') or entry.get('state') or entry.get('status') or '').lower()
            return {'inspect_url': entry.get('targetUrl') or entry.get('detailsUrl') or None,
                    'preview_url': None, 'state': state or None}
    return None


def normalize(row: dict) -> dict:
    labels = [label.get('name', '') for label in row.get('labels') or []]
    review = (row.get('reviewDecision') or '').lower() or None
    mergeable = (row.get('mergeable') or '').lower() or None
    return {
        'number': row['number'], 'title': row.get('title') or '', 'url': row.get('url') or '',
        'head': row.get('headRefName') or '', 'base': row.get('baseRefName') or '',
        'head_sha': row.get('headRefOid') or '', 'draft': bool(row.get('isDraft')),
        'labels': labels, 'brief': BRIEF_LABEL in {label.lower() for label in labels},
        'checks': _checks(row.get('statusCheckRollup')), 'review': review,
        'mergeable': mergeable, 'author': (row.get('author') or {}).get('login'),
        'updated_at': row.get('updatedAt'), 'vercel': _vercel(row.get('statusCheckRollup')),
        'cross_repository': bool(row.get('isCrossRepository')),
    }


async def preview_deployment(repo_path: str, slug: str, sha: str) -> tuple[bool, str | None]:
    """Return whether the commit has GitHub deployments, and the first preview URL among them.

    Vercel publishes GitHub deployments whose latest status carries the preview URL.
    Errors from gh propagate."""
    deployments = json.loads(await run_cli(
        repo_path, 'gh', 'api', f'repos/{slug}/deployments?sha={sha}&per_page=5'))
    for deployment in deployments:
        statuses = json.loads(await run_cli(
            repo_path, 'gh', 'api', f"repos/{slug}/deployments/{deployment['id']}/statuses?per_page=1"))
        if statuses and statuses[0].get('environment_url'):
            return True, statuses[0]['environment_url']
    return bool(deployments), None


async def _preview_url(repo_path: str, slug: str, sha: str) -> str | None:
    try:
        return (await preview_deployment(repo_path, slug, sha))[1]
    except (RuntimeError, ValueError, KeyError, TypeError):
        return None


async def list_pull_requests(repo_path: str, refresh: bool = False) -> dict:
    cached = _cache.get(repo_path)
    if cached and not refresh and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    try:
        slug = await github_slug(repo_path)
        rows = json.loads(await run_cli(repo_path, 'gh', 'pr', 'list', '--repo', slug, '--state', 'open',
                                        '--limit', '100', '--json', PR_FIELDS))
    except Unavailable as exc:
        return {'available': False, 'reason': str(exc), 'pull_requests': []}
    except (RuntimeError, ValueError) as exc:
        return {'available': False, 'reason': f'gh could not list pull requests: {exc}', 'pull_requests': []}
    pulls = [normalize(row) for row in rows]
    # Preview URLs need extra API calls; serve what is known and fill the rest in
    # the background so the list stays within the UI request timeout.
    missing = []
    for pull in pulls:
        if pull['vercel'] and pull['head_sha']:
            if pull['head_sha'] in _previews:
                pull['vercel']['preview_url'] = _previews[pull['head_sha']]
            else:
                missing.append(pull['head_sha'])
    if missing and repo_path not in _preview_jobs:
        _preview_jobs[repo_path] = asyncio.create_task(_fill_previews(repo_path, slug, missing))
    result = {'available': True, 'repository': slug, 'pull_requests': pulls}
    _cache[repo_path] = (time.monotonic(), result)
    return result


async def _fill_previews(repo_path: str, slug: str, shas: list[str]) -> None:
    try:
        limit = asyncio.Semaphore(4)

        async def one(sha):
            async with limit:
                _previews[sha] = await _preview_url(repo_path, slug, sha)
        await asyncio.gather(*(one(sha) for sha in shas))
        if len(_previews) > 2000:
            _previews.clear()
        invalidate(repo_path)
    finally:
        _preview_jobs.pop(repo_path, None)


def invalidate(repo_path: str) -> None:
    _cache.pop(repo_path, None)


async def brief_sources(repo_path: str, number: int) -> dict:
    slug = await github_slug(repo_path)
    row = json.loads(await run_cli(repo_path, 'gh', 'pr', 'view', str(int(number)), '--repo', slug,
                                   '--json', 'number,title,body,url,headRefName,labels,files,isCrossRepository,state'))
    files = [item['path'] for item in row.get('files') or []
             if PurePosixPath(item.get('path', '')).suffix.lower() in {'.md', '.markdown'}
             and (item.get('deletions', 0) == 0 or item.get('additions', 0) > 0)]
    return {'number': row['number'], 'title': row.get('title') or '', 'body': row.get('body') or '',
            'url': row.get('url') or '', 'head': row.get('headRefName') or '',
            'state': (row.get('state') or '').lower(),
            'cross_repository': bool(row.get('isCrossRepository')),
            'brief': BRIEF_LABEL in {label.get('name', '').lower() for label in row.get('labels') or []},
            'files': files}


async def remove_label(repo_path: str, number: int, label: str = BRIEF_LABEL) -> None:
    slug = await github_slug(repo_path)
    try:
        await run_cli(repo_path, 'gh', 'pr', 'edit', str(int(number)), '--repo', slug, '--remove-label', label)
    finally:
        invalidate(repo_path)


async def _fetch(repo_path: str) -> None:
    try:
        await run_cli(repo_path, 'git', 'fetch', '--prune', '--quiet', 'origin')
    except RuntimeError:
        pass
    finally:
        _fetch_jobs.pop(repo_path, None)


async def list_branches(repo_path: str) -> dict:
    """Local and origin branches; origin is fetched at most once a minute."""
    if time.monotonic() - _fetched.get(repo_path, 0) > FETCH_SECONDS and repo_path not in _fetch_jobs:
        # Fetch in the background; the next listing includes new origin branches.
        _fetched[repo_path] = time.monotonic()
        _fetch_jobs[repo_path] = asyncio.create_task(_fetch(repo_path))
    current = ''
    try:
        current = await run_cli(repo_path, 'git', 'branch', '--show-current')
    except RuntimeError:
        pass
    output = await run_cli(repo_path, 'git', 'for-each-ref', '--sort=-committerdate',
                           '--format=%(refname)%09%(committerdate:iso-strict)', 'refs/heads', 'refs/remotes/origin')
    branches: dict[str, dict] = {}
    for line in output.splitlines():
        ref, _, updated = line.partition('\t')
        if ref.startswith('refs/heads/'):
            name, local = ref.removeprefix('refs/heads/'), True
        else:
            name, local = ref.removeprefix('refs/remotes/origin/'), False
            if name == 'HEAD':
                continue
        entry = branches.setdefault(name, {'name': name, 'local': False, 'remote': False, 'updated_at': updated})
        entry['local' if local else 'remote'] = True
    try:
        default = (await run_cli(repo_path, 'git', 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD')).removeprefix('origin/')
    except RuntimeError:
        default = 'main' if 'main' in branches else 'master' if 'master' in branches else current
    return {'current': current, 'default': default, 'branches': list(branches.values())}
