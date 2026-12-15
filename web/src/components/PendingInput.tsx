import { Disclosure } from './ui/Disclosure';
import { PlanReader } from './PlanReader';
import { planSummaries, reviewState } from '../planSections';
import { ReviewContent } from './ReviewContent';
import { useOperation } from '../useOperation';
import type { AttachmentSubmission } from '../types';
import { RadioGroup, RadioGroupItem } from './ui/primitives/radio-group';
import { NativeSelect } from './ui/primitives/native-select';
import { Textarea } from './ui/primitives/textarea';
import { Input } from './ui/primitives/input';
import { FieldSet } from './ui/primitives/field';
import { useEffect, useRef, useState } from 'react';
import { ApiError, post } from '../api';
import type { InputRequest, TaskMessage } from '../types';
import { useAttachments } from '../useAttachments';
import type { AttachmentContext } from '../useAttachments';
import { AttachmentPicker } from './AttachmentPicker';
import { Button } from './ui/Button';
import { ApprovalPanel } from './ui/ApprovalPanel';
import { Notice } from './ui/Notice';
import { MessageContent } from './MessageContent';
import { questionPrompt } from '../questionPrompt';
import { componentChoiceOption, defaultChoices, formatChoices } from '../componentChoices';
import type { ComponentChoices } from '../componentChoices';
import { ComponentChoicePicker } from './ComponentChoicePicker';
import { DesignReview, designReviewOption } from './ClaudeDesign';
import { Screenshots, screenshotOptions } from './Screenshots';
type Question = { id: string; question?: string; header?: string; options?: { label: string; description?: string }[] };
function questions(input: InputRequest): Question[] {
  return input.kind === 'backend_input' ? input.options.filter((value): value is Question => !!value && typeof value === 'object' && typeof (value as Question).id === 'string') : [];
}
export function PendingInput({ input, messages = [], attachmentContext, inactive = false, disabled = false, onDismiss, onResolved, onRefresh, headingId, approvalHint, position }: { position?: { index: number; total: number }; headingId?: string; approvalHint?: string; input: InputRequest; messages?: TaskMessage[]; attachmentContext?: AttachmentContext; inactive?: boolean; disabled?: boolean; onDismiss?: () => void; onResolved?: () => void; onRefresh?: () => void }) {
  const state = reviewState(input.options);
  const draftKey = state ? `review:${state.id}` : `input-response:${input.request_id}`;
  const operation = useOperation<AttachmentSubmission & { response: unknown }>(`question:${input.request_id}`, 'question');
  const attachments = useAttachments(`${draftKey}:attachments`, attachmentContext, operation.unresolved);
  const [draft] = useState<{ response?: string; answers?: Record<string, string>; choices?: ComponentChoices; identity?: string }>(() => { try { return JSON.parse(sessionStorage.getItem(draftKey) || '{}'); } catch { return {}; } });
  const draftIdentity = useRef(draft?.identity || crypto.randomUUID());
  function edited() { draftIdentity.current = crypto.randomUUID(); }
  const [response, setResponse] = useState(draft?.response || '');
  const [answers, setAnswers] = useState<Record<string, string>>(draft?.answers || {});
  const choiceOption = input.kind === 'review' ? componentChoiceOption(input.options) : undefined;
  const [choices, setChoices] = useState<ComponentChoices>(() => choiceOption ? { ...defaultChoices(choiceOption), ...(draft?.choices || {}) } : {});
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [resolved, setResolved] = useState(false);
  const lock = useRef(false);
  const accepted = resolved || operation.current?.status === 'accepted';
  const [durable, setDurable] = useState(true);
  useEffect(() => { try { if (!resolved) sessionStorage.setItem(draftKey, JSON.stringify({ response, answers, choices, identity: draftIdentity.current })); } catch { setDurable(false); } }, [draftKey, response, answers, choices, resolved]);
  useEffect(() => {
    const attempt = operation.current;
    if (!attempt?.request || !operation.unresolved) return;
    const matching = messages.some(raw => {
      const message = raw as TaskMessage & { input_request_id?: string; response?: unknown };
      return message.input_request_id === input.request_id && JSON.stringify(message.response) === JSON.stringify(attempt.request?.response) && JSON.stringify(message.attachment_ids) === JSON.stringify(attempt.request?.attachment_ids);
    });
    if (matching) operation.settle(attempt, 'accepted');
  }, [messages, operation.current, input.request_id]);
  const items = questions(input);
  const ready = items.length ? items.every(q => answers[q.id]?.trim()) : !!response.trim();
  const review = input.kind === 'review';
  const summaries = planSummaries(input.options);
  const design = review ? designReviewOption(input.options) : undefined;
  const screenshots = screenshotOptions(input.options || []);
  const question = review ? null : questionPrompt(input.prompt);
  const answerHint = question && question.parts > 1 ? `Answer each part, for example:\n${Array.from({ length: question.parts }, (_, i) => `${i + 1}. …`).join('\n')}` : undefined;
  async function send(replay = false, decision?: string) {
    if (lock.current || accepted || disabled || state?.status === 'replying' || (!replay && (inactive || operation.unresolved || !(ready || decision) || !attachments.ready))) return;
    if (state && !replay && decision === 'changes_requested' && !response.trim()) return;
    lock.current = true; setPending(true); setError('');
    const reply = decision ?? response;
    // Keep component decisions in the legacy response while structured reviews carry revision and discussion state.
    const responseValue = state ? { decision: decision || 'changes_requested', message: response, answers: state.questions.map(q => ({ id: q.id, answer: answers[q.id] ?? state.answers[q.id] ?? '' })), revision: state.revision, approval_id: state.id } : items.length ? { answers: Object.fromEntries(items.map(q => [q.id, { answers: [answers[q.id]] }])) } : choiceOption ? `${reply.trim()}\n\n${formatChoices(choiceOption, choices)}` : reply;
    let attempt;
    try {
      attempt = replay ? operation.current : operation.prepare({ response: responseValue, ...attachments.payload }, 0, undefined, draftIdentity.current);
      if (!attempt?.request) return;
      // The request-specific response endpoint deduplicates this exact content.
      await post(`/api/input-requests/${encodeURIComponent(input.request_id)}/resolve`, attempt.request);
      const receipt = operation.settle(attempt, 'accepted');
      if (!operation.isCurrent(attempt) || receipt.status !== 'accepted') return;
      attachments.clear(attempt.request.draft_id);
      if (attempt.origin !== draftIdentity.current) return;
      setResolved(true);
      try { sessionStorage.removeItem(draftKey); } catch { setDurable(false); }
      onResolved?.();
    } catch (reason) {
      const warning = reason instanceof ApiError && reason.status === 409 ? 'This request expired or was answered elsewhere. Your response is retained. Check the saved response before dismissing it.' : `${String(reason)}. Acceptance is unconfirmed; your exact response is saved.`;
      if (attempt) { operation.settle(attempt, 'uncertain', undefined, warning); return; }
      setError(warning);
    } finally { lock.current = false; setPending(false); }
  }
  if (state) return <ApprovalPanel className="pending-input structured-review" aria-busy={pending || state.status === 'replying'} headingId={headingId} position={position} resolved={accepted}
    title={`Review: ${state.step.label}`} meta={`Revision ${state.revision} · ${state.author.role} · ${state.status === 'replying' ? 'Replying' : 'Waiting for you'}`}>
    {disabled && <Notice tone="info" title="Task state is stale.">Refresh the task before sending. Your response stays editable.</Notice>}
    {inactive && <Notice tone="info" title="This request is no longer active.">It expired or was answered elsewhere. Your response is kept for reference.</Notice>}
    <ReviewContent state={state} requestId={input.request_id} answers={answers} setAnswer={(id, value) => { edited(); setAnswers(previous => ({ ...previous, [id]: value })); }} disabled={disabled || inactive || accepted || pending || operation.unresolved} refresh={onRefresh} />
    <form onSubmit={event => { event.preventDefault(); void send(false, 'changes_requested'); }}>
      <FieldSet disabled={pending || accepted || inactive || disabled || state.status === 'replying' || operation.unresolved}>
        <label>Changes you want (optional)<Textarea value={response} onChange={event => { edited(); setResponse(event.target.value); }} /></label>
        {choiceOption && <ComponentChoicePicker option={choiceOption} choices={choices} disabled={pending || accepted || inactive} onChange={(name, choice) => { edited(); setChoices(previous => ({ ...previous, [name]: choice })); }} />}
        {attachmentContext && <AttachmentPicker controller={attachments} disabled={pending || accepted || inactive || operation.unresolved} />}
        <div className="approval-panel-actions"><Button type="button" variant="primary" disabled={!attachments.ready} onClick={() => void send(false, 'approved')}>Approve revision {state.revision}</Button><Button type="submit" variant="secondary" disabled={!response.trim() || !attachments.ready}>Request changes</Button></div>
        {approvalHint && <p className="muted">{approvalHint}</p>}
      </FieldSet>
    </form>
    {operation.unresolved && <Button disabled={pending || disabled} onClick={() => void send(true)}>Check saved response</Button>}
    {(!durable || !operation.durable) && <Notice tone="waiting" title="Storage is unavailable.">Your response is kept only while this page stays open.</Notice>}
    {inactive && <Button onClick={onDismiss}>Dismiss saved response</Button>}
    {operation.unresolved && operation.current?.warning && <Notice tone="danger">{operation.current.warning}</Notice>}
    {error && !accepted && <Notice tone="waiting">{error}</Notice>}
  </ApprovalPanel>;
  return <ApprovalPanel className="pending-input" aria-busy={pending} headingId={headingId} position={position} resolved={accepted}
    asker={question?.asker ? `${question.asker} is asking` : undefined}
    title={design ? 'Review design' : review ? 'Review plan' : input.kind === 'approval' ? 'Approval needed' : question?.asker ? `${question.asker} needs your input` : 'Questions'}
    onSubmit={event => { event.preventDefault(); void send(); }}>
    {disabled && <Notice tone="info" title="Task state is stale.">Refresh the task before sending. Your response stays editable.</Notice>}
    {inactive && <Notice tone="info" title="This request is no longer active.">It expired or was answered elsewhere. Your response is kept for reference.</Notice>}
    <FieldSet disabled={pending || accepted || inactive}>{items.length && input.prompt && !input.prompt.trim().startsWith('[') ? <div className="pending-prompt"><MessageContent text={input.prompt} /></div> : null}{items.length ? items.map(q => <FieldSet key={q.id}><legend>{q.header}{q.header && ': '}{q.question || 'Your response'}</legend>
      <RadioGroup aria-label={q.question || q.header || 'Your response'} name={`${input.request_id}:${q.id}`} value={answers[q.id] || ''} onValueChange={value => { edited(); setAnswers(previous => ({ ...previous, [q.id]: String(value) })); }}>{Array.isArray(q.options) && q.options.map((option, index) => <label className="input-option" key={index}><RadioGroupItem value={option.label} /><span>{option.label}{option.description && <small>{option.description}</small>}</span></label>)}</RadioGroup>
      <label>Write a response<Input type="text" value={answers[q.id] || ''} onChange={event => { edited(); setAnswers(previous => ({ ...previous, [q.id]: event.target.value })); }} /></label>
    </FieldSet>) : <>{screenshots.map(option => <Screenshots key={option.node} option={option} taskId={attachmentContext?.taskId} />)}{design ? <DesignReview option={design} taskId={attachmentContext?.taskId} /> : review ? <div className="review-reader">
      {summaries.length ? summaries.map(summary => <section key={summary.node} aria-label="Plain-language summary"><h3>{summaries.length === 1 ? 'Summary' : `Summary from ${summary.label}`}</h3><MessageContent text={summary.summary} headingBase={4} /></section>) : <p className="muted">No plain-language summary was recorded for this plan.</p>}
      <Disclosure title="Full technical plan" defaultOpen={!summaries.length}><PlanReader markdown={input.prompt} /></Disclosure>
    </div> : null}{choiceOption && <ComponentChoicePicker option={choiceOption} choices={choices} disabled={pending || accepted || inactive}
      onChange={(name, choice) => { edited(); setChoices(previous => ({ ...previous, [name]: choice })); }} />}{review ? null : <div className="pending-prompt"><MessageContent text={question?.markdown ?? input.prompt} /></div>}{input.kind === 'approval' ? <label>Decision<NativeSelect required value={response} onChange={event => { edited(); setResponse(event.target.value); }}><option value="">Choose…</option><option value="approved">Approve</option><option value="rejected">Reject</option></NativeSelect></label> : <label>{design ? 'Changes for Claude Design (sent into its session)' : review ? 'Changes you want (optional)' : 'Your response'}<Textarea required={!review} placeholder={answerHint} rows={answerHint ? Math.min(8, (question?.parts || 0) + 2) : undefined} value={response} onChange={event => { edited(); setResponse(event.target.value); }} /></label>}</>}
    {attachmentContext && <AttachmentPicker controller={attachments} disabled={pending || accepted || inactive || operation.unresolved} />}
    {review ? <div className="review-actions approval-panel-actions"><Button type="button" variant="primary" disabled={pending || accepted || inactive || disabled || operation.unresolved || !attachments.ready} onClick={() => void send(false, 'approve')}>{accepted ? 'Answered' : pending ? 'Sending…' : choiceOption ? 'Approve and build' : design ? 'Approve design' : 'Approve plan'}</Button><Button type="submit" disabled={pending || accepted || inactive || disabled || operation.unresolved || !ready || !attachments.ready}>Request changes</Button>{approvalHint && <p className="muted">{approvalHint}</p>}</div>
    : <div className="approval-panel-actions"><Button type="submit" variant="primary" disabled={pending || accepted || inactive || disabled || operation.unresolved || !ready || !attachments.ready}>{accepted ? 'Answered' : pending ? 'Sending…' : 'Send response'}</Button></div>}</FieldSet>{operation.unresolved && <Button disabled={pending || disabled} onClick={() => void send(true)}>Check saved response</Button>}{(!durable || !operation.durable) && <Notice tone="waiting" title="Storage is unavailable.">Your response is kept only while this page stays open.</Notice>}{inactive && <Button onClick={onDismiss}>Dismiss saved response</Button>}{operation.unresolved && operation.current?.warning && <Notice tone="danger">{operation.current.warning}</Notice>}{error && !accepted && <Notice tone="danger">{error}</Notice>}
  </ApprovalPanel>;
}
