import { useState } from 'react';
import type { ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { Menu } from '@base-ui/react/menu';
import { Check, ChevronDown, CircleAlert, CircleCheck, CircleMinus, CircleQuestionMark, LoaderCircle, SquareTerminal } from 'lucide-react';
import type { BriefStep, FailureBrief } from '../failureBrief';
import type { WorkflowRun } from '../types';
import { useAssistant } from '../assistant/AssistantProvider';
import { useTerminalTabs } from '../terminal/terminalTabs';
import { useContinueRun } from './WorkflowRecovery';
import type { BadgeStatus } from './ui/Badge';
import { Button } from './ui/Button';

const icons = { danger: CircleAlert, waiting: CircleQuestionMark, done: CircleCheck, running: LoaderCircle, idle: CircleMinus };

/** The one panel that says what is happening now and holds the actions for it. */
export function StatePanel({ tone, title, note, children, footer, id }: { tone: BadgeStatus; title: ReactNode; note?: ReactNode; children?: ReactNode; footer?: ReactNode; id?: string }) {
  const Icon = icons[tone];
  return <section className={`state-panel is-${tone}`} aria-labelledby="state-panel-title">
    <header><Icon aria-hidden="true" /><div><h2 id="state-panel-title" tabIndex={-1}>{title}</h2>{note && <p>{note}</p>}</div></header>
    {children && <div className="state-panel-body" id={id} tabIndex={id ? -1 : undefined}>{children}</div>}
    {footer && <footer>{footer}</footer>}
  </section>;
}

export function StopReasons({ brief, onReport }: { brief: FailureBrief; onReport?: () => void }) {
  return <div className="state-block"><h3>Why it stopped</h3>
    {brief.causes.length ? <ul className="state-causes">{brief.causes.map((cause, index) => <li key={index}><strong>{cause.title}</strong>{cause.detail && <p>{cause.detail}</p>}</li>)}</ul>
      : <p>No specific reason was recorded.</p>}
    {onReport && brief.hasReport && <button type="button" className="link-button" onClick={onReport}>See the full report</button>}
  </div>;
}

/** Each step carries the button that does it. */
export function NextSteps({ steps, taskId, workspaceId, title, unavailable, children }: { steps: BriefStep[]; taskId: string; workspaceId: string; title: string; unavailable: boolean; children?: ReactNode }) {
  const assistant = useAssistant();
  const terminals = useTerminalTabs();
  const chat = `chat:task:${taskId}`;
  function ask(step: BriefStep) {
    const prompt = `This task stopped. Please do this step so it can continue: ${step.title}${step.detail ? ` ${step.detail}` : ''}`;
    const session = assistant.open(chat, { prompt });
    // Opening only sends the prompt into an empty chat.
    if (session?.messages.length) void assistant.send(chat, prompt);
  }
  return <div className="state-block"><h3>Your next steps</h3><ol className="state-steps">
    {steps.map((step, index) => <li key={index}><div><strong>{step.title}</strong>{step.detail && <p>{step.detail}</p>}</div>
      {step.action === 'terminal' && <Button disabled={unavailable} onClick={() => terminals.openFor(workspaceId, title)}><SquareTerminal aria-hidden="true" /> Open terminal</Button>}
      {step.action === 'assistant' && <Button disabled={unavailable || assistant.busy.includes(chat)} onClick={() => ask(step)}>Ask the assistant</Button>}
    </li>)}
    {children}
  </ol></div>;
}

/** The last step: continue in place, from the saved step or any other one. */
export function ContinueStep({ run, disabled, suggestedStep, actionSlot }: { run: Pick<WorkflowRun, 'run_id' | 'status' | 'updated_at'>; disabled: boolean; suggestedStep?: string | null; actionSlot?: HTMLElement | null }) {
  const c = useContinueRun({ run, disabled, suggestedStep });
  const [menu, setMenu] = useState(false);
  const target = c.stepLabel(c.fromStep || c.savedStep || c.checkpoint?.step);
  const label = c.busy ? 'Submitting…' : c.operation.unresolved ? 'Check saved continuation'
    : c.checkpoint?.requires_extension ? 'Allow 20 more steps and continue' : target ? `Continue from ${target}` : 'Continue';
  const locked = c.busy || c.operation.unresolved;
  const button = <div className="split-button">
    <Button variant="primary" disabled={c.blocked} onClick={() => void c.continueRun()}>{label}</Button>
    {c.steps.length > 1 && <Menu.Root open={menu} onOpenChange={setMenu}>
      <Menu.Trigger render={<Button variant="primary" aria-label="Choose the step to continue from" disabled={disabled || locked} />}><ChevronDown aria-hidden="true" /></Menu.Trigger>
      <Menu.Portal><Menu.Positioner align="end" sideOffset={6} className="shell-menu-positioner"><Menu.Popup className="shell-menu-popup">
        <Menu.RadioGroup value={c.fromStep || c.savedStep || ''} onValueChange={value => { c.setFromStep(value === c.savedStep ? '' : String(value)); setMenu(false); }}>
          <Menu.GroupLabel className="shell-menu-label">Start again from</Menu.GroupLabel>
          {c.steps.map(step => <Menu.RadioItem key={step.step_id} value={step.step_id} className="shell-menu-item split-button-item">
            <span>{step.label}{step.step_id === c.savedStep && <small> where it stopped</small>}</span><Menu.RadioItemIndicator><Check aria-hidden="true" /></Menu.RadioItemIndicator></Menu.RadioItem>)}
        </Menu.RadioGroup>
      </Menu.Popup></Menu.Positioner></Menu.Portal>
    </Menu.Root>}
  </div>;
  return <li id="continue-run" tabIndex={-1} className="state-step-final"><div>
    <strong>Continue the workflow</strong>
    {c.accepted ? <p role="status">Accepted. This page updates as the run progresses.</p>
      : c.checkpoint && !c.checkpoint.available ? <p>{c.checkpoint.reason || 'Continuing is not possible for this run. Start over as a new task instead.'}</p>
      : c.checkpoint?.requires_extension ? <p>The {c.checkpoint.iteration_limit}-step budget is used up. The new limit will be {c.checkpoint.next_iteration_limit}.</p>
      : <p>{c.fromStep ? `Runs ${target} and every step after it again. Commits and files are kept.` : 'Runs the stopped step again. Finished steps and files are kept.'}
        {c.checkpoint?.review_refresh_required && ' Review rules changed, so finished work is reviewed again.'}
        {c.checkpoint?.step === 'validate' && ' Final checks run again, with up to three repair rounds.'}</p>}
    {c.error && !c.accepted && <p className="error" role="alert">{c.error}</p>}
    {c.operation.unresolved && c.operation.current?.warning && <p role="alert" className="error">{c.operation.current.warning}. Acceptance is unconfirmed. Check the saved continuation.</p>}
    {!c.operation.durable && <p role="alert">Request identity is held only in memory. Keep this page open.</p>}
  </div>{!c.accepted && (actionSlot ? createPortal(button, actionSlot) : button)}</li>;
}
