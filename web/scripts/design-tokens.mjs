#!/usr/bin/env node
// Design token tooling. No dependencies, so it runs before npm install.
//   generate  Write design-system/css/tokens.css from design-system/project/tokens.json.
//   check     Fail when that file is stale, when web/src/styles/tokens.css disagrees with
//             tokens.json, or when app CSS uses a raw color instead of a token.
import { readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const SOURCE = join(ROOT, 'design-system/project/tokens.json');
const GENERATED = join(ROOT, 'design-system/css/tokens.css');
const APP_TOKENS = join(ROOT, 'web/src/styles/tokens.css');
const APP_CSS = join(ROOT, 'web/src');
// Only token files may define colors. Every other stylesheet must use var(--token).
const COLOR_FILES = new Set([APP_TOKENS]);

const tokens = JSON.parse(readFileSync(SOURCE, 'utf8'));
const themes = tokens.color.themes.map(theme => theme.id);

export function generate() {
  const themed = [...tokens.color.tokens, ...tokens.shadow.tokens];
  const block = (selector, theme) => [
    `${selector} {`, `  color-scheme: ${theme};`,
    ...themed.map(token => `  --${token.name}: ${token.value[theme]};`), '}',
  ];
  const plain = [...tokens.spacing.tokens, ...tokens.radius.tokens, ...tokens.size.tokens].map(token => `  --${token.name}: ${token.value};`);
  const families = Object.entries(tokens.type.families).map(([name, value]) => `  --font-${name}: ${value};`);
  const styles = tokens.type.groups.flatMap(group => group.styles.map(style =>
    `.${style.name} { font: ${style.fontWeight} ${style.fontSize}/${style.lineHeight} var(--font-${group.family}); ${style.letterSpacing ? `letter-spacing: ${style.letterSpacing}; ` : ''}}`.replace(' }', ' }')));
  return [
    '/* Codex Orchestrator tokens, generated from design-system/project/tokens.json. Do not edit by hand. */',
    ...block(`:root, [data-theme="${themes[0]}"]`, themes[0]),
    ...themes.slice(1).flatMap(theme => block(`[data-theme="${theme}"]`, theme)),
    ':root {', ...plain, ...families, '}',
    ...styles, '',
  ].join('\n');
}

/** Custom properties declared directly inside the first rule whose selector matches. */
function declarations(css, selector) {
  const start = css.search(selector);
  if (start < 0) return new Map();
  const body = css.slice(css.indexOf('{', start) + 1, css.indexOf('}', start));
  return new Map([...body.matchAll(/--([\w-]+):\s*([^;]+);/g)].map(match => [match[1], match[2].trim()]));
}

function cssFiles(dir) {
  return readdirSync(dir).flatMap(name => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return cssFiles(path);
    return path.endsWith('.css') ? [path] : [];
  });
}

// Hex, functional and common named colors. color-mix() of tokens, relative colors from a token
// (oklch(from var(--primary) ...)) and keywords like currentColor stay allowed.
const RAW_COLOR = /#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|oklch|oklab|lab|lch|hwb)\((?!from[\s_]var\()|(?<![\w-])(?:white|black|red|green|blue|gray|grey|orange|yellow|purple|pink)(?![\w-])/gi;

export function check() {
  const problems = [];
  const rel = path => relative(ROOT, path);

  if (readFileSync(GENERATED, 'utf8') !== generate()) problems.push(`${rel(GENERATED)} is stale. Run: make tokens`);

  const app = readFileSync(APP_TOKENS, 'utf8');
  const scopes = { [themes[0]]: declarations(app, /:root\s*\{/), [themes[1]]: declarations(app, /:root\[data-theme=light\]\s*\{/) };
  for (const token of [...tokens.color.tokens, ...tokens.shadow.tokens]) for (const theme of themes) {
    const actual = scopes[theme]?.get(token.name);
    if (actual !== token.value[theme]) problems.push(`${rel(APP_TOKENS)}: --${token.name} (${theme}) is ${actual ?? 'missing'}, tokens.json says ${token.value[theme]}`);
  }
  const base = scopes[themes[0]];
  for (const token of [...tokens.spacing.tokens, ...tokens.radius.tokens, ...tokens.size.tokens]) {
    const actual = base.get(token.name);
    if (actual !== token.value) problems.push(`${rel(APP_TOKENS)}: --${token.name} is ${actual ?? 'missing'}, tokens.json says ${token.value}`);
  }

  for (const [name, value] of Object.entries(tokens.type.families)) {
    const actual = base.get(`font-${name}`)?.replaceAll("'", '"');
    if (actual !== value) problems.push(`${rel(APP_TOKENS)}: --font-${name} is ${actual ?? 'missing'}, tokens.json says ${value}`);
  }

  for (const file of cssFiles(APP_CSS)) {
    if (COLOR_FILES.has(file)) continue;
    readFileSync(file, 'utf8').split('\n').forEach((line, index) => {
      const code = line.replace(/\/\*.*?\*\//g, '').replace(/url\([^)]*\)/g, '');
      for (const match of code.matchAll(RAW_COLOR)) problems.push(`${rel(file)}:${index + 1}: raw color ${match[0]}; use a token from web/src/styles/tokens.css`);
    });
  }
  return problems;
}

const mode = process.argv[2];
if (mode === 'generate') {
  writeFileSync(GENERATED, generate());
  console.log(`Wrote ${relative(ROOT, GENERATED)}`);
} else if (mode === 'check') {
  const problems = check();
  for (const problem of problems) console.error(problem);
  if (problems.length) { console.error(`\n${problems.length} design token ${problems.length === 1 ? 'problem' : 'problems'}.`); process.exit(1); }
  console.log('Design tokens are in sync and app CSS uses only tokens.');
} else {
  console.error('Usage: design-tokens.mjs generate | check');
  process.exit(2);
}
