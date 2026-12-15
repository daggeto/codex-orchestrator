import { useState } from 'react';
import { Notice } from './ui/Notice';
import type { ScreenshotsOption } from '../types';

/** The screenshots options a capture step attaches to the next human review. */
export function screenshotOptions(options: unknown[]): ScreenshotsOption[] {
  return options.filter((value): value is ScreenshotsOption => !!value && typeof value === 'object'
    && (value as ScreenshotsOption).type === 'screenshots' && Array.isArray((value as ScreenshotsOption).items));
}

function caption(item: ScreenshotsOption['items'][number]) {
  return [item.screen || item.file, item.state, item.viewport || (item.width ? `${item.width}px` : null), item.theme]
    .filter(Boolean).join(' · ');
}

/** Screenshots of the changed UI, or why there are none. */
export function Screenshots({ option, taskId }: { option: ScreenshotsOption; taskId?: string }) {
  const [open, setOpen] = useState<string | null>(null);
  if (option.status !== 'captured') {
    return <Notice tone="info" title={option.status === 'playwright_missing' ? 'Screenshots need Playwright.' : 'No screenshots this time.'}>
      {option.reason || 'The app could not be captured. Check the screens yourself.'}
    </Notice>;
  }
  const src = (path: string) => taskId ? `/api/tasks/${encodeURIComponent(taskId)}/captures/${path.split('/').map(encodeURIComponent).join('/')}` : '';
  return <section className="screenshots" aria-label="Screenshots">
    <h3>Screenshots</h3>
    <p className="muted">{option.items.length} of commit <code>{(option.commit || '').slice(0, 12)}</code>{option.url ? <> from {option.url}</> : null}. Rendered output only: check interaction and keyboard use yourself.</p>
    {taskId ? <ul className="screenshot-grid">
      {option.items.map(item => <li key={item.path}>
        <button type="button" className="screenshot-thumb" aria-expanded={open === item.path} onClick={() => setOpen(open === item.path ? null : item.path)}>
          <img src={src(item.path)} alt={caption(item)} loading="lazy" />
        </button>
        <span className="muted">{caption(item)} · <a href={src(item.path)} target="_blank" rel="noreferrer">Full size</a></span>
      </li>)}
    </ul> : <p className="muted">Open the task page to see the screenshots.</p>}
    {open && taskId && <img className="screenshot-large" src={src(open)} alt={caption(option.items.find(item => item.path === open)!)} />}
  </section>;
}
