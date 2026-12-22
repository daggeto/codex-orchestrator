import { useEffect, useState } from 'react';
import { get } from '../api';
import { Notice } from './ui/Notice';

type Health = { code?: { stale?: boolean; message?: string } };

/** Warns on every page when the backend runs older code than its repository, so tasks aren't started on it. */
export function StaleBackendNotice() {
  const [message, setMessage] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    const check = () => {
      if (document.visibilityState === 'hidden') return;
      get<Health>('/health', controller.signal)
        .then(health => setMessage(health.code?.stale ? health.code.message || 'The backend is running older code.' : ''))
        .catch(() => undefined);
    };
    check();
    const timer = setInterval(check, 30_000);
    return () => { controller.abort(); clearInterval(timer); };
  }, []);
  if (!message) return null;
  return <Notice tone="waiting" title="Restart the backend" className="stale-backend-notice">{message}</Notice>;
}
