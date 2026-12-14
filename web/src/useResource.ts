import { useQuery } from '@tanstack/react-query';
import { ApiError, get } from './api';
import { LIVE_FALLBACK_MS, queryClient, topicsFor, useLiveFeed } from './liveData';

/**
 * Cached GET resource. Identical responses keep their object identity, so an
 * unchanged refresh does not re-render. Database-backed paths refresh from
 * server change events (with a slow fallback); others poll at `interval`.
 * Polling pauses while the tab is hidden. `interval = 0` loads once per mount.
 */
export function useResource<T>(path: string | null, interval = 3000) {
  const live = useLiveFeed();
  const topics = path ? topicsFor(path) : null;
  const refetchInterval = !interval ? false : topics && live ? Math.max(interval, LIVE_FALLBACK_MS) : interval;
  const query = useQuery({
    queryKey: ['resource', path],
    queryFn: ({ signal }) => get<T>(path!, signal),
    enabled: !!path,
    refetchInterval,
    // One-shot resources (form sources, listings) must not change under an open form.
    refetchOnWindowFocus: !!interval,
    meta: topics ? { topics } : undefined,
  }, queryClient);
  const error = query.error ? String(query.error) : '';
  const httpStatus = query.error instanceof ApiError ? query.error.status : query.data !== undefined ? 200 : undefined;
  const lastSuccess = query.dataUpdatedAt || undefined;
  return {
    path, data: query.data, error, refreshing: query.isFetching, httpStatus, lastSuccess,
    loading: !!path && query.data === undefined && !error,
    stale: !!error, missing: httpStatus === 404, fresh: !!lastSuccess && !error,
    refresh: () => { void query.refetch(); },
  };
}
