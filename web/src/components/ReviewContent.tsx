import { useId, useRef } from 'react';
import type { ReviewState } from '../types';
import { useApprovalAction, RevisionHistory } from './approvalActions';
import { Chat } from './Chat';
import { MessageContent } from './MessageContent';
import { PlanReader } from './PlanReader';
import { Disclosure } from './ui/Disclosure';
import { Notice } from './ui/Notice';
import { Button } from './ui/Button';
import { FieldSet } from './ui/primitives/field';
import { Textarea } from './ui/primitives/textarea';

export function ReviewContent({ state, requestId, answers, setAnswer, disabled, refresh }: {
  state: ReviewState; requestId: string; answers: Record<string, string>;
  setAnswer: (id: string, value: string) => void; disabled: boolean; refresh?: () => void;
}) {
  const id = useId();
  const chatHeading = useRef<HTMLHeadingElement>(null);
  const action = useApprovalAction(`review:${state.id}:actions`, `/api/input-requests/${encodeURIComponent(requestId)}/actions`, state.actions);
  const blocked = disabled || action.busy || state.status === 'replying';
  const author = `${state.author.label} (${state.author.role})`;
  const latest = state.revisions[state.revisions.length - 1];
  async function send(payload: Record<string, unknown>, replay = false) {
    try {
      const result = await action.send({ ...payload, approval_id: state.id, revision: state.revision }, replay);
      if (!result.accepted) throw new Error('Acceptance is unconfirmed. Your draft is kept.');
    } finally { refresh?.(); }
  }
  return <>
    {state.context && <p className="muted">From the workflow: {state.context}</p>}
    {state.instructions && <Disclosure title="Show step instructions"><MessageContent text={state.instructions} /></Disclosure>}
    <section className="review-section" aria-labelledby={`${id}-summary`}><h3 id={`${id}-summary`}>Summary · {author}</h3>
      <MessageContent text={state.summary || 'No plain-language summary was recorded.'} headingBase={4} />
    </section>
    {state.questions.length > 0 && <section className="review-section" aria-labelledby={`${id}-questions`}><h3 id={`${id}-questions`}>Questions from {author}</h3>
      <form onSubmit={async event => { event.preventDefault(); try { await send({ action: 'answers', answers: state.questions.map(q => ({ id: q.id, answer: answers[q.id] ?? state.answers[q.id] ?? '' })) }); chatHeading.current?.focus(); } catch { /* The action notice retains the error. */ } }}>
        <FieldSet disabled={blocked || action.operation.unresolved}>
          {state.questions.map((q, index) => <FieldSet key={q.id}><legend>Question {index + 1} of {state.questions.length}: {q.text}</legend>
            <label htmlFor={`${id}-${q.id}`}>Your answer</label><Textarea id={`${id}-${q.id}`} value={answers[q.id] ?? state.answers[q.id] ?? ''} onChange={event => setAnswer(q.id, event.target.value)} />
          </FieldSet>)}
          <Button type="submit" variant="secondary" disabled={!state.questions.some(q => (answers[q.id] ?? state.answers[q.id] ?? '').trim())}>Send answers to {state.author.role}</Button>
        </FieldSet>
      </form>
    </section>}
    <section className="review-section" aria-labelledby={`${id}-chat`}><h3 ref={chatHeading} tabIndex={-1} id={`${id}-chat`}>Chat with {author}</h3>
      {state.status === 'replying' && <p role="status">{state.author.role} is replying… The approval stays open.</p>}
      {state.error && <Notice tone="danger" action={<Button disabled={blocked || action.operation.unresolved} onClick={() => {
        const last = [...state.messages].reverse().find(item => item.role === 'developer');
        if (last) void send({ action: 'chat', message: last.text }).catch(() => undefined);
      }}>Try again</Button>}>{state.author.role} couldn't reply: {state.error}. Your message is saved and the approval is still waiting.</Notice>}
      {!state.messages.length && <p className="muted">Ask a question or suggest a change. The approval stays open while you talk.</p>}
      <Chat messages={state.messages.map((item, index) => ({ id: `${state.id}:${index}`, role: item.role === 'developer' ? 'user' : 'assistant', content: `${item.revision ? `Revision ${item.revision} · ${state.author.role}\n\n` : ''}${item.text}` }))}
        assistantLabel={state.author.role} label={`Message ${state.author.role}`} submitLabel={`Send to ${state.author.role}`}
        submitVariant="secondary" disabled={blocked || action.operation.unresolved} focusAfterSubmit
        draftKey={`review:${state.id}:chat`} onSubmit={message => send({ action: 'chat', message })} />
    </section>
    {action.operation.unresolved && <Notice tone="waiting" action={<Button disabled={action.busy || disabled} onClick={() => void send({}, true).catch(() => undefined)}>Check saved chat action</Button>}>A chat action needs reconciliation. Your draft is kept.</Notice>}
    {action.operation.current?.warning && action.operation.current.status !== 'accepted' && <Notice tone="waiting">{action.operation.current.warning} Your draft is kept.</Notice>}
    {action.error && <Notice tone="danger">{action.error}</Notice>}
    {!action.operation.durable && <Notice tone="waiting">Storage is unavailable. Keep this page open to keep your request identity.</Notice>}
    <section className="review-section" aria-labelledby={`${id}-result`}><h3 id={`${id}-result`}>Full result · {state.author.label}</h3>
      <Disclosure title={`Revision ${state.revision} · ${state.author.role}`} defaultOpen={!state.summary}>
        <PlanReader markdown={latest.markdown} />
      </Disclosure>
      {state.revisions.length > 1 && <RevisionHistory revisions={state.revisions.slice(0, -1)} title={`Earlier revisions (${state.revisions.length - 1})`} />}
      {(state.supporting.length > 0 || state.other_summaries.some(item => item.summary)) && <Disclosure title="Other results used by this step">
        {state.other_summaries.filter(item => item.summary).map(item => <section key={`summary:${item.id}`} aria-labelledby={`${id}-summary-${item.id}`}><h4 id={`${id}-summary-${item.id}`}>Summary · {item.label} ({item.role})</h4><MessageContent text={item.summary} headingBase={5} /></section>)}
        {state.supporting.map(item => <section key={item.id} aria-labelledby={`${id}-support-${item.id}`}><h4 id={`${id}-support-${item.id}`}>{item.label} ({item.role})</h4><PlanReader markdown={item.markdown} /></section>)}
      </Disclosure>}
    </section>
  </>;
}
