import { useEffect, useState } from 'react';
import { get } from './api';
import type { PullRequest, PullRequestList } from './types';
import { pullRequestPath } from './components/PullRequestList';
import { pullRequestTone } from './pullRequestStatus';

/** Open PRs for several repositories, polled slowly; the server caches gh results. */
export function usePullRequestIndex(repositoryIds: string[], interval = 60000) {
  const [index, setIndex] = useState<Record<string, PullRequest[]>>({});
  const key = [...repositoryIds].sort().join(',');
  useEffect(() => {
    if (!key) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      const entries = await Promise.all(key.split(',').map(async id => {
        try {
          const result = await get<PullRequestList>(pullRequestPath(id), controller.signal);
          return [id, result.available ? result.pull_requests : []] as const;
        } catch { return [id, undefined] as const; }
      }));
      if (controller.signal.aborted) return;
      // Keep the last known list for a repository whose request failed.
      setIndex(previous => Object.fromEntries(entries.map(([id, pulls]) => [id, pulls ?? previous[id] ?? []])));
      timer = setTimeout(load, interval);
    }
    void load();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [key, interval]);
  return index;
}

/** Dot class for a pull request's overall state; see pullRequestTone. */
export function pullStateClass(pull: PullRequest) {
  return pullRequestTone(pull);
}
