// Agents often send a question as one dense paragraph with inline "(1) (2)"
// steps and shell commands. This restructures that shape into readable
// Markdown without changing the words, and leaves already formatted text alone.
export interface QuestionPrompt { asker?: string; markdown: string; parts: number }

const ASKER = /^\*\*(.+?) needs input\*\*[ \t]*(?:\n+|$)/;
// "run: <command>" ends at the sentence that follows it, or at the end.
const COMMAND = /\b(run|execute|use)( this)?:\s+(?!`)([\s\S]+?)(?:(?<=\S)\.\s+(?=[A-Z])|\.?$)/i;

function markers(text: string): number[] {
  const found: number[] = [];
  for (let n = 1, from = 0; ; n++) {
    const at = text.indexOf(`(${n}) `, from);
    if (at < 0 || (at > 0 && !/\s/.test(text[at - 1]))) break;
    found.push(at);
    from = at + 1;
  }
  return found.length >= 2 ? found : [];
}

function withCommand(text: string, indent: string): string {
  const match = COMMAND.exec(text);
  if (!match || match[3].length < 12 || !/\s/.test(match[3])) return text;
  const before = text.slice(0, match.index + match[1].length + (match[2]?.length || 0)) + ':';
  const after = text.slice(match.index + match[0].length).trim();
  const block = ['```bash', match[3].trim(), '```'].map(line => indent + line).join('\n');
  return `${before}\n\n${block}${after ? `\n\n${indent}${withCommand(after, indent)}` : ''}`;
}

function paragraph(text: string): { markdown: string; parts: number } {
  const at = markers(text);
  if (!at.length) return { markdown: withCommand(text, ''), parts: 0 };
  const intro = text.slice(0, at[0]).trim();
  const items = at.map((start, i) => text.slice(start, at[i + 1]).replace(/^\(\d+\)\s+/, '').trim());
  const list = items.map((item, i) => `${i + 1}. ${withCommand(item, '   ')}`).join('\n\n');
  return { markdown: intro ? `${withCommand(intro, '')}\n\n${list}` : list, parts: items.length };
}

export function questionPrompt(prompt: string): QuestionPrompt {
  const asker = ASKER.exec(prompt);
  const body = asker ? prompt.slice(asker[0].length) : prompt;
  // Authored structure wins: never rewrite lists, headings, or code.
  if (/```|^\s*(?:[-*+]|\d+[.)]|#{1,6})\s/m.test(body)) return { asker: asker?.[1], markdown: body, parts: 0 };
  let parts = 0;
  const markdown = body.split(/\n{2,}/).map(block => {
    const result = paragraph(block.replace(/\s*\n\s*/g, ' ').trim());
    parts += result.parts;
    return result.markdown;
  }).join('\n\n');
  return { asker: asker?.[1], markdown, parts };
}
