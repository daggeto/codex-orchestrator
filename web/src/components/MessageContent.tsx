import { memo, useEffect, useState } from 'react';
import Markdown from 'react-markdown';
import type { Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import type { BundledLanguage, ThemedToken } from 'shiki';
import { Button } from './ui/Button';

function Code({ text, language }: { text: string; language: string }) {
  const [tokens, setTokens] = useState<ThemedToken[][]>();
  useEffect(() => {
    let active = true;
    setTokens(undefined);
    // Shiki's shorthand loads only the requested grammar and theme on demand.
    void import('shiki').then(({ codeToTokens, bundledLanguages }) => codeToTokens(text, { lang: language in bundledLanguages ? language as BundledLanguage : 'text', theme: 'github-dark' }))
      .then(result => { if (active) setTokens(result.tokens); }).catch(() => { /* Unknown grammars use plain text. */ });
    return () => { active = false; };
  }, [text, language]);
  return <code>{tokens ? tokens.map((line, i) => <span key={i}>{line.map((token, j) => <span key={j} style={{ color: token.color }}>{token.content}</span>)}{'\n'}</span>) : text}</code>;
}

// Stable component identities preserve code DOM and text selection across updates.
const markdownComponents: Components = {
  // Agents often link local file paths; those are not app URLs, so show them as text.
  a: ({ children, href }) => href ? <a href={href} rel="noreferrer noopener">{children}</a> : <span className="message-local-link">{children}</span>,
  img: ({ alt }) => <span>{alt}</span>,
  code: ({ children, className }) => {
    const language = /language-([\w+-]+)/.exec(className || '')?.[1];
    return language ? <Code text={String(children).replace(/\n$/, '')} language={language} /> : <code>{children}</code>;
  },
};

// Review summaries sit below the reader's h3; keep their Markdown nested there.
const summaryMarkdownComponents: Components = {
  ...markdownComponents,
  h1: ({ children }) => <h4>{children}</h4>,
  h2: ({ children }) => <h4>{children}</h4>,
  h3: ({ children }) => <h5>{children}</h5>,
  h4: ({ children }) => <h6>{children}</h6>,
  h5: ({ children }) => <h6>{children}</h6>,
  h6: ({ children }) => <h6>{children}</h6>,
};

// Supporting summaries are nested one heading below the main summary reader.
const supportingMarkdownComponents: Components = {
  ...summaryMarkdownComponents,
  h1: ({ children }) => <h5>{children}</h5>,
  h2: ({ children }) => <h5>{children}</h5>,
  h3: ({ children }) => <h6>{children}</h6>,
};

interface ResultEnvelope { status: string; summary: string; outputs?: Record<string, string>; findings?: { id?: string; severity?: string; text: string; file?: string | null; line?: number | string | null; cause?: string | null; origin?: string | null; fix?: string | null }[]; artifacts?: { commit?: string | null; files?: string[]; commands?: string[] }; questions?: string[] }
const RESULT_BLOCK = /```[ \t]*orchestrator-result[ \t]*\n([\s\S]*?)\n[ \t]*```\s*$/;
export function splitResult(text: string): { body: string; result: ResultEnvelope | null } {
  const match = RESULT_BLOCK.exec(text);
  if (!match) return { body: text, result: null };
  try {
    const value: unknown = JSON.parse(match[1]);
    if (typeof value !== 'object' || value === null || typeof (value as ResultEnvelope).status !== 'string' || typeof (value as ResultEnvelope).summary !== 'string') return { body: text, result: null };
    return { body: text.slice(0, match.index).trimEnd(), result: value as ResultEnvelope };
  } catch { return { body: text, result: null }; }
}
const statusLabels: Record<string, string> = { done: 'Done', approved: 'Approved', changes_requested: 'Changes requested', blocked: 'Blocked', needs_input: 'Needs input', escalate: 'Escalated' };
function ResultCard({ result }: { result: ResultEnvelope }) {
  const files = result.artifacts?.files || [];
  const commands = result.artifacts?.commands || [];
  return <section className={`result-card result-${result.status}`} aria-label="Agent result">
    <header><strong>{statusLabels[result.status] || result.status}</strong>{result.artifacts?.commit && <code>{result.artifacts.commit.slice(0, 12)}</code>}</header>
    <p>{result.summary}</p>
    {!!result.findings?.length && <><h4>Findings</h4><ul>{result.findings.map((item, index) => <li key={item.id || index}><span className="result-severity">{item.severity || 'note'}</span> {item.text}{item.file && <> · <code>{item.file}{item.line ? `:${item.line}` : ''}</code></>}{item.origin && <> · {item.origin === 'pre-existing' ? 'already on the base commit' : 'caused by this task'}</>}
      {(item.cause || item.fix) && <dl className="finding-analysis">{item.cause && <><dt>Cause</dt><dd>{item.cause}</dd></>}{item.fix && <><dt>Fix</dt><dd>{item.fix}</dd></>}</dl>}</li>)}</ul></>}
    {!!result.questions?.length && <><h4>Questions</h4><ol>{result.questions.map((item, index) => <li key={index}>{item}</li>)}</ol></>}
    {Object.entries(result.outputs || {}).map(([key, value]) => <details key={key}><summary>{key}</summary><div className="result-output">{value}</div></details>)}
    {(files.length > 0 || commands.length > 0) && <details><summary>{files.length} files · {commands.length} commands</summary><ul>{files.map(file => <li key={file}><code>{file}</code></li>)}{commands.map((command, index) => <li key={`c${index}`}><code>{command}</code></li>)}</ul></details>}
  </section>;
}

// Markdown parsing is expensive; polling parents re-render often with identical text.
export const MessageContent = memo(MessageContentView);
function MessageContentView({ text: raw, headingBase }: { text: string; headingBase?: 4 | 5 }) {
  const { body: text, result } = splitResult(raw);
  const [formattedSource, setFormattedSource] = useState<string | null>(null);
  const canFormat = !text.includes('\n') && (text.match(/\\n\\n/g)?.length || 0) >= 2;
  const formatted = canFormat && formattedSource === text;
  // Explicit opt-in keeps legitimate code escapes intact by default and leaves
  // persisted messages unchanged. Users can always return to the original.
  const markdown = formatted ? text.replace(/\\r\\n|\\n/g, '\n') : text;
  return <div className="message-content"><Markdown remarkPlugins={[remarkGfm]} skipHtml urlTransform={url => /^(https?:\/\/|mailto:|#|\/api\/)/.test(url) ? url : ''}
    components={headingBase === 5 ? supportingMarkdownComponents : headingBase === 4 ? summaryMarkdownComponents : markdownComponents}>{markdown}</Markdown>
    {result && <ResultCard result={result} />}
    {canFormat && <Button aria-pressed={formatted} onClick={() => setFormattedSource(formatted ? null : text)}>{formatted ? 'Show original text' : 'Format escaped line breaks'}</Button>}
  </div>;
}
