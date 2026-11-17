import { useEffect, useState } from 'react';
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
  a: ({ children, href }) => <a href={href} rel="noreferrer noopener">{children}</a>,
  img: ({ alt }) => <span>{alt}</span>,
  code: ({ children, className }) => {
    const language = /language-([\w+-]+)/.exec(className || '')?.[1];
    return language ? <Code text={String(children).replace(/\n$/, '')} language={language} /> : <code>{children}</code>;
  },
};

export function MessageContent({ text }: { text: string }) {
  const [formattedSource, setFormattedSource] = useState<string | null>(null);
  const canFormat = !text.includes('\n') && (text.match(/\\n\\n/g)?.length || 0) >= 2;
  const formatted = canFormat && formattedSource === text;
  // Explicit opt-in keeps legitimate code escapes intact by default and leaves
  // persisted messages unchanged. Users can always return to the original.
  const markdown = formatted ? text.replace(/\\r\\n|\\n/g, '\n') : text;
  return <div className="message-content"><Markdown remarkPlugins={[remarkGfm]} skipHtml urlTransform={url => /^(https?:\/\/|mailto:|#|\/[^/])/.test(url) ? url : ''}
    components={markdownComponents}>{markdown}</Markdown>
    {canFormat && <Button aria-pressed={formatted} onClick={() => setFormattedSource(formatted ? null : text)}>{formatted ? 'Show original text' : 'Format escaped line breaks'}</Button>}
  </div>;
}
