import type { DevSetupCardPayload } from '../assistant/types';
function fileStatus(file: { exists?: boolean; changed?: boolean }) {
  return !file.exists ? 'New' : file.changed ? 'Changed' : 'Unchanged';
}
export function DevSetupProposal(proposal: DevSetupCardPayload) {
  return <section className="dev-setup-proposal" aria-label="Proposed Docker files">
    <ul className="dev-setup-file-list">
      {proposal.files.map(file => <li key={file.path}><details>
        <summary><code>{file.path}</code><span className={`dev-setup-file-status is-${fileStatus(file).toLowerCase()}`}>{fileStatus(file)}</span></summary>
        <pre>{file.content}</pre>
      </details></li>)}
    </ul>
    {!!proposal.problems?.length && <ul className="dev-setup-problems" role="alert">{proposal.problems.map((problem, i) => <li key={i}>{problem.path && <code>{problem.path}</code>} {problem.message}</li>)}</ul>}
    {!!proposal.warnings?.length && <ul className="dev-setup-warnings">{proposal.warnings.map((warning, i) => <li key={i}>{warning}</li>)}</ul>}
  </section>;
}
