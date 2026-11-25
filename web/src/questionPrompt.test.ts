import { describe, expect, it } from 'vitest';
import { questionPrompt } from './questionPrompt';

describe('questionPrompt', () => {
  it('turns inline numbered steps and commands into a list with code blocks', () => {
    const result = questionPrompt('**Implementer needs input**\n\nCan you check this? (1) Restart, then run: sqlite3 db "select 1". Report versions. (2) Report whether it matched.');
    expect(result.asker).toBe('Implementer');
    expect(result.parts).toBe(2);
    expect(result.markdown).toBe('Can you check this?\n\n1. Restart, then run:\n\n   ```bash\n   sqlite3 db "select 1"\n   ```\n\n   Report versions.\n\n2. Report whether it matched.');
  });

  it('leaves authored Markdown structure unchanged', () => {
    const body = '### Question 1\n\nWhich option (1) or (2)?';
    expect(questionPrompt(`**Reviewer needs input**\n\n${body}`)).toEqual({ asker: 'Reviewer', markdown: body, parts: 0 });
  });
});
