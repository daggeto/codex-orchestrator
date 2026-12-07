import { useResource } from '../useResource';
import type { PullRequest, TaskPreset, WorkspaceRecord } from '../types';
import { TaskComposer } from './TaskComposer';
import { Notice } from './ui/Notice';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from './ui/primitives/sheet';

interface BriefSource { number: number; title: string; body: string; url: string; head: string; files: string[] }

/** Planning prompt for a brief PR: its markdown files when present, else its description. */
export function briefPrompt(brief: BriefSource) {
  const source = brief.files.length
    ? `The brief is in ${brief.files.map(file => `\`${file}\``).join(', ')} on this branch.`
    : 'The brief is the pull request description, included below.';
  return `${brief.title}\n\nPlan this feature from the brief in PR #${brief.number}. ${source} Ask about anything the brief leaves open before implementing.`;
}

export function BriefStartSheet({ pull, main, onClose, onStarted }: {
  pull: PullRequest; main: WorkspaceRecord; onClose: () => void; onStarted: () => void;
}) {
  const brief = useResource<{ brief: BriefSource }>(`/api/repositories/${encodeURIComponent(main.repository_id)}/pull-requests/${pull.number}/brief`, 0);
  const source = brief.data?.brief;
  const preset: TaskPreset | undefined = source && {
    prompt: briefPrompt(source), workflow: 'feature', branch: source.head, checkout: 'existing', publish: true,
    githubPr: { number: source.number, brief: true }, draftKey: `brief:${main.repository_id}:${source.number}`,
  };
  return <Sheet open onOpenChange={open => { if (!open) onClose(); }}>
    <SheetContent side="right" className="brief-sheet">
      <SheetHeader>
        <SheetTitle>Start planning #{pull.number}</SheetTitle>
        <SheetDescription title={pull.title}>{pull.title}</SheetDescription>
      </SheetHeader>
      <div className="brief-sheet-body">
        {brief.error && <Notice tone="danger" title="Couldn't read the brief.">{brief.error}</Notice>}
        {!source && !brief.error && <p role="status" className="muted">Reading the brief…</p>}
        {source && <Notice tone="info" title={<>Work continues on <code>{source.head}</code> and is pushed to this pull request.</>}>Starting removes the <code>brief</code> label.</Notice>}
        {source && <div className="brief-files"><span className="muted">{source.files.length ? 'Brief files' : 'No markdown file found, so the PR description is the brief.'}</span>{source.files.map(file => <code key={file}>{file}</code>)}</div>}
        {preset && <TaskComposer workspace={main} preset={preset} onSubmitted={onStarted} />}
      </div>
    </SheetContent>
  </Sheet>;
}
