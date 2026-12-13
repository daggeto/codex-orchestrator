"""Token generation and validation for repository design systems.

Design system workflow agents run this in their worktree so they never write
css/tokens.css by hand and get the same deterministic checks the reviewer sees::

    python -m orchestrator.design_system_tools tokens [design-system]
    python -m orchestrator.design_system_tools check [design-system]

``tokens`` writes css/tokens.css from project/tokens.json. ``check`` reports
errors (exit 1) and warnings: required files, valid JSON, a usage line on every
token, stale css/tokens.css, unknown var(--x) references, component files, the
planned-component inventory, and the contrast of every color token that lists
the surfaces it sits ``on``.
Standard library only, so it runs before any install.
"""
from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path
from typing import Any

REQUIRED = ("README.md", "project/design-system.json", "project/README.md", "project/patterns.md",
            "project/changes.md", "project/tokens.json", "css/tokens.css", "project/components/bundle.css")
# Top-level tokens.json keys that are not token groups.
NOT_GROUPS = {"name", "version", "meta", "color", "type"}
TEXT_MIN, NON_TEXT_MIN = 4.5, 3.0
# Non-text tokens (borders, focus rings) need 3:1 against adjacent colors (WCAG 1.4.11).
NON_TEXT = re.compile(r"(^|-)(border|focus|ring|outline|divider)($|-)")
TEXT_LIKE = re.compile(r"(^|-)(fg|text|icon|on)($|-)")
VALUE_NAME = re.compile(r"(^|-)(\d{2,3}|gray|grey|red|blue|green|yellow|orange|purple|pink|white|black)($|-)")
RAW_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|oklch|oklab|lab|lch|hwb)\((?!from\s+var\()")
VAR_USE = re.compile(r"var\(\s*--([\w-]+)")
VAR_DEF = re.compile(r"--([\w-]+)\s*:")
INVENTORY = "project/inventory.md"
# One planned component per list item: "- Name: what it is" (bold or code names are fine).
INVENTORY_ITEM = re.compile(r"^\s*[-*]\s+(?:\*\*|`)?([A-Z][A-Za-z0-9]*)(?:\*\*|`)?\s*(?::|\s[-\u2013\u2014]\s)(?:\*\*|`)?\s*(.+?)\s*$")


COMPONENT_MARK = re.compile(r"^\s*(?:[-*]\s+)?`?([A-Z][A-Za-z0-9]*)`?\s*\|\s*(now|later)\s*\|\s*(.+?)\s*$", re.I)
# A direction approval that also carries the developer's component choices.
CHOICES_HEADING = "Component choices:"


def parse_component_marks(text: str) -> list[dict[str, str]]:
    """The direction step's "Name | now | what it is" lines, first entry per name."""
    seen: dict[str, dict[str, str]] = {}
    for line in (text or "").splitlines():
        match = COMPONENT_MARK.match(line)
        if match and match.group(1) not in seen:
            seen[match.group(1)] = {"name": match.group(1), "mark": match.group(2).lower(), "summary": match.group(3)}
    return list(seen.values())


def parse_inventory(text: str) -> list[dict[str, str]]:
    """Planned components from project/inventory.md, in file order, first entry per name."""
    seen: dict[str, dict[str, str]] = {}
    for line in text.splitlines():
        match = INVENTORY_ITEM.match(line)
        if match and match.group(1) not in seen:
            seen[match.group(1)] = {"name": match.group(1), "summary": match.group(2)}
    return list(seen.values())


def tool_command() -> str:
    """The shell command agents run, bound to the orchestrator's own interpreter."""
    return f"{shlex.quote(sys.executable)} -m orchestrator.design_system_tools"


def _groups(tokens: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    found = {}
    for key, group in tokens.items():
        if key not in NOT_GROUPS and isinstance(group, dict) and isinstance(group.get("tokens"), list):
            found[key] = [t for t in group["tokens"] if isinstance(t, dict)]
    return found


def _rgba(value: Any) -> tuple[float, float, float, float] | None:
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    match = re.fullmatch(r"#([0-9a-f]{3,8})", text)
    if match:
        digits = match.group(1)
        if len(digits) in (3, 4):
            digits = "".join(c * 2 for c in digits)
        if len(digits) not in (6, 8):
            return None
        parts = [int(digits[i:i + 2], 16) for i in range(0, len(digits), 2)]
        return parts[0], parts[1], parts[2], (parts[3] / 255 if len(parts) == 4 else 1.0)
    match = re.fullmatch(r"rgba?\(([^)]*)\)", text)
    if match:
        numbers = re.split(r"[\s,/]+", match.group(1).strip())
        try:
            channels = [float(n.rstrip("%")) * (2.55 if n.endswith("%") else 1) for n in numbers[:3]]
            alpha = numbers[3] if len(numbers) > 3 else "1"
            a = float(alpha.rstrip("%")) / (100 if alpha.endswith("%") else 1)
        except (ValueError, IndexError):
            return None
        if len(channels) == 3:
            return channels[0], channels[1], channels[2], a
    return None


def _luminance(rgb: tuple[float, float, float]) -> float:
    def linear(c: float) -> float:
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (linear(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(fg: str, bg: str) -> float | None:
    """WCAG contrast of fg over bg; a translucent fg is composited onto bg first."""
    front, back = _rgba(fg), _rgba(bg)
    if front is None or back is None:
        return None
    a = front[3]
    mixed = tuple(front[i] * a + back[i] * (1 - a) for i in range(3))
    l1, l2 = _luminance(mixed), _luminance(back[:3])
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def _scheme(theme: dict[str, Any], colors: list[dict[str, Any]]) -> str:
    if theme.get("scheme") in ("light", "dark"):
        return theme["scheme"]
    for token in colors:
        if re.match(r"(bg|background|canvas|surface)", str(token.get("name", ""))):
            rgba = _rgba((token.get("value") or {}).get(theme["id"]) if isinstance(token.get("value"), dict) else None)
            if rgba:
                return "dark" if _luminance(rgba[:3]) < 0.18 else "light"
    return "dark" if "dark" in theme["id"] else "light"


def generate(tokens: dict[str, Any], title: str = "Design system") -> str:
    """css/tokens.css: themed values per theme block, plain values on :root, type styles as classes."""
    color = tokens.get("color") or {}
    themes = [t for t in color.get("themes") or [] if isinstance(t, dict) and t.get("id")]
    colors = [t for t in color.get("tokens") or [] if isinstance(t, dict) and t.get("name")]
    groups = _groups(tokens)
    themed = list(colors) + [t for g in groups.values() for t in g if isinstance(t.get("value"), dict)]
    plain = [t for g in groups.values() for t in g if t.get("name") and not isinstance(t.get("value"), dict)]
    lines = [f"/* {title} tokens, generated from project/tokens.json. Do not edit by hand. */"]
    for index, theme in enumerate(themes):
        selector = f':root, [data-theme="{theme["id"]}"]' if index == 0 else f'[data-theme="{theme["id"]}"]'
        lines += [f"{selector} {{", f"  color-scheme: {_scheme(theme, colors)};"]
        lines += [f"  --{t['name']}: {t['value'][theme['id']]};" for t in themed
                  if isinstance(t.get("value"), dict) and theme["id"] in t["value"]]
        lines.append("}")
    type_ = tokens.get("type") or {}
    families = type_.get("families") if isinstance(type_.get("families"), dict) else {}
    lines += [":root {", *(f"  --{t['name']}: {t['value']};" for t in plain),
              *(f"  --font-{name}: {value};" for name, value in families.items()), "}"]
    for group in type_.get("groups") or []:
        for style in (group.get("styles") or []) if isinstance(group, dict) else []:
            if not isinstance(style, dict) or not style.get("name"):
                continue
            family = style.get("family") or group.get("family") or "sans"
            spacing = f" letter-spacing: {style['letterSpacing']};" if style.get("letterSpacing") else ""
            lines.append(f".{style['name']} {{ font: {style.get('fontWeight', 400)} {style.get('fontSize', '1rem')}/"
                         f"{style.get('lineHeight', 'normal')} var(--font-{family});{spacing} }}")
    return "\n".join(lines) + "\n"


def _load(path: Path, problems: list[tuple[str, str, str]]) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        problems.append(("error", str(path), f"not valid JSON: {exc}"))
        return None


def _title(folder: Path) -> str:
    try:
        manifest = json.loads((folder / "project" / "design-system.json").read_text(encoding="utf-8"))
        return manifest.get("title") or "Design system"
    except (OSError, ValueError, AttributeError):
        return "Design system"


def write_tokens(folder: Path) -> Path:
    tokens = json.loads((folder / "project" / "tokens.json").read_text(encoding="utf-8"))
    target = folder / "css" / "tokens.css"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(generate(tokens, _title(folder)), encoding="utf-8")
    return target


def _check_tokens(tokens: dict[str, Any], rel: str, problems: list) -> None:
    error = lambda msg: problems.append(("error", rel, msg))
    warn = lambda msg: problems.append(("warning", rel, msg))
    color = tokens.get("color") if isinstance(tokens.get("color"), dict) else {}
    themes = [t["id"] for t in color.get("themes") or [] if isinstance(t, dict) and t.get("id")]
    if not themes:
        error("color.themes is empty")
    colors = [t for t in color.get("tokens") or [] if isinstance(t, dict)]
    by_name = {t.get("name"): t for t in colors}
    seen: set[str] = set()
    for group, items in [("color", colors), *_groups(tokens).items()]:
        for token in items:
            name = token.get("name")
            if not name:
                error(f"{group}: a token has no name")
                continue
            if name in seen:
                error(f"--{name} is defined twice")
            seen.add(name)
            if not str(token.get("usage") or "").strip():
                error(f"--{name} has no usage line")
            if VALUE_NAME.search(name):
                warn(f"--{name} looks named after its value; name the role instead")
            value = token.get("value")
            if group == "color" and not isinstance(value, dict):
                error(f"--{name} needs a value per theme")
            if isinstance(value, dict):
                missing = [t for t in themes if t not in value]
                if missing:
                    error(f"--{name} has no value for theme {', '.join(missing)}")
    for group in ((tokens.get("type") or {}).get("groups") or []):
        for style in (group.get("styles") or []) if isinstance(group, dict) else []:
            label = style.get("name", "?") if isinstance(style, dict) else "?"
            if not isinstance(style, dict) or any(not style.get(k) for k in ("name", "fontSize", "lineHeight", "fontWeight")):
                error(f"type style {label} needs name, fontSize, lineHeight and fontWeight")
            elif not str(style.get("usage") or "").strip():
                error(f"type style {label} has no usage line")

    declared = [t for t in colors if t.get("on")]
    for token in colors:
        name = token.get("name", "")
        surfaces = token.get("on")
        if not surfaces:
            if TEXT_LIKE.search(name) or NON_TEXT.search(name):
                warn(f"--{name} has no \"on\" list, so its contrast is not checked")
            continue
        if not isinstance(surfaces, list):
            error(f"--{name}: \"on\" must be a list of color token names")
            continue
        minimum = float(token.get("minContrast") or (NON_TEXT_MIN if NON_TEXT.search(name) else TEXT_MIN))
        for surface in surfaces:
            back = by_name.get(surface)
            if back is None:
                error(f"--{name}: \"on\" names unknown token {surface}")
                continue
            for theme in themes:
                fg = (token.get("value") or {}).get(theme) if isinstance(token.get("value"), dict) else None
                bg = (back.get("value") or {}).get(theme) if isinstance(back.get("value"), dict) else None
                ratio = contrast(fg, bg)
                if ratio is None:
                    warn(f"--{name} on --{surface} ({theme}): cannot compute contrast for {fg} on {bg}")
                elif ratio < minimum:
                    error(f"--{name} on --{surface} ({theme}) is {ratio:.2f}:1, needs {minimum:g}:1")
    if colors and not declared:
        warn('no color token lists the surfaces it sits "on"; contrast was not checked')


def _vars_used(text: str, rel: str, defined: set[str], problems: list) -> None:
    for number, line in enumerate(text.splitlines(), 1):
        for name in VAR_USE.findall(line):
            if name not in defined:
                problems.append(("error", f"{rel}:{number}", f"var(--{name}) is not a token"))


def check(folder: Path) -> tuple[list[tuple[str, str, str]], int]:
    problems: list[tuple[str, str, str]] = []
    root = folder.parent
    rel = lambda path: str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
    for name in REQUIRED:
        if not (folder / name).is_file():
            problems.append(("error", rel(folder / name), "missing"))

    manifest = _load(folder / "project" / "design-system.json", problems)
    if isinstance(manifest, dict):
        for key in ("title", "namespace"):
            if not str(manifest.get(key) or "").strip():
                problems.append(("error", rel(folder / "project" / "design-system.json"), f"{key} is empty"))
        if manifest.get("v") != 3:
            problems.append(("error", rel(folder / "project" / "design-system.json"), "v must be 3"))
        if not isinstance(manifest.get("lastChange"), dict) or not manifest["lastChange"].get("at"):
            problems.append(("error", rel(folder / "project" / "design-system.json"), "lastChange.at is missing"))

    tokens_path = folder / "project" / "tokens.json"
    tokens = _load(tokens_path, problems)
    css_path = folder / "css" / "tokens.css"
    defined: set[str] = set()
    if isinstance(tokens, dict):
        _check_tokens(tokens, rel(tokens_path), problems)
        expected = generate(tokens, _title(folder))
        if css_path.is_file() and css_path.read_text(encoding="utf-8") != expected:
            problems.append(("error", rel(css_path), "stale or hand-edited; regenerate it with the tokens command"))
        defined |= set(VAR_DEF.findall(expected))
    if css_path.is_file():
        defined |= set(VAR_DEF.findall(css_path.read_text(encoding="utf-8")))

    components = folder / "project" / "components"
    bundle = components / "bundle.css"
    bundle_text = bundle.read_text(encoding="utf-8") if bundle.is_file() else ""
    defined |= set(VAR_DEF.findall(bundle_text))
    if bundle_text:
        _vars_used(bundle_text, rel(bundle), defined, problems)
        for number, line in enumerate(bundle_text.splitlines(), 1):
            code = re.sub(r"/\*.*?\*/", "", line)
            for match in RAW_COLOR.findall(code):
                problems.append(("warning", f"{rel(bundle)}:{number}", f"raw color {match}; use a token"))

    count = 0
    for directory in sorted(p for p in components.glob("*") if p.is_dir()) if components.is_dir() else []:
        count += 1
        readme, preview = directory / "README.md", directory / "preview.html"
        if not readme.is_file() or not readme.read_text(encoding="utf-8").strip():
            problems.append(("error", rel(readme), "missing or empty"))
        if not preview.is_file():
            problems.append(("error", rel(preview), "missing"))
            continue
        html = preview.read_text(encoding="utf-8")
        for needed in ("bundle.css", "tokens.css"):
            if needed not in html:
                problems.append(("error", rel(preview), f"does not link {needed}"))
        _vars_used(html, rel(preview), defined | set(VAR_DEF.findall(html)), problems)
    if count == 0:
        problems.append(("warning", rel(components), "no components yet"))

    inventory = folder / INVENTORY
    if inventory.is_file():
        written = {p.name for p in components.glob("*") if p.is_dir()} if components.is_dir() else set()
        planned = parse_inventory(inventory.read_text(encoding="utf-8"))
        if not planned:
            problems.append(("warning", rel(inventory), 'no entries; list each planned component as "- Name: what it is"'))
        for item in planned:
            if item["name"] in written:
                problems.append(("warning", rel(inventory), f"{item['name']} has a component folder; remove it from the inventory"))
    return problems, count


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in ("tokens", "check"):
        print("Usage: python -m orchestrator.design_system_tools tokens|check [design-system folder]", file=sys.stderr)
        return 2
    folder = Path(args[1] if len(args) > 1 else "design-system").resolve()
    if args[0] == "tokens":
        try:
            print(f"Wrote {write_tokens(folder)}")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"Cannot generate tokens: {exc}", file=sys.stderr)
            return 1
        return 0
    problems, count = check(folder)
    for level in ("error", "warning"):
        for kind, where, message in problems:
            if kind == level:
                print(f"{level.upper()} {where}: {message}")
    errors = sum(1 for kind, _, _ in problems if kind == "error")
    warnings = len(problems) - errors
    inventory = folder / INVENTORY
    planned = len(parse_inventory(inventory.read_text(encoding="utf-8"))) if inventory.is_file() else 0
    print(f"{errors} error(s), {warnings} warning(s), {count} component(s) checked, {planned} planned.")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
