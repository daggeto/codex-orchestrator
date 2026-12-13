"""Repository design systems: discovery, loading and the interviewer's context.

A design system is a folder of files in the repository, by default the Claude
Design export layout this repository uses::

    design-system/
      README.md                    index
      project/design-system.json   manifest (v3, layout "files")
      project/README.md            rules: principles, content, visual foundations
      project/patterns.md, changes.md, ...
      project/inventory.md         planned components without a guideline yet
      project/tokens.json          color (per theme), type, spacing, radius, shadow, size
      project/components/<Name>/README.md
      css/tokens.css               generated from tokens.json

Hand-written systems work too: any ``design-system/`` folder with a README.md
or tokens.json. Everything here is read-only; the ``design-system`` workflow
creates and edits the files through normal tasks.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from orchestrator.design_system_tools import parse_inventory

MANIFEST = "design-system.json"
FOLDER = "design-system"
WORKFLOW = "design-system"
MAX_FILE_BYTES = 200_000
MAX_COMPONENTS = 200
MAX_DEPTH = 3
CONTEXT_CHARS = 20_000
_SKIP = {".git", "node_modules", "dist", "build", ".venv", "venv", "__pycache__", ".next", "target"}


def _inside(path: Path, root: Path) -> bool:
    try:
        return path.resolve().is_relative_to(root.resolve())
    except OSError:
        return False


def _read(path: Path, root: Path) -> str | None:
    if not _inside(path, root) or not path.is_file():
        return None
    with path.open("rb") as handle:
        data = handle.read(MAX_FILE_BYTES + 1)
    text = data[:MAX_FILE_BYTES].decode("utf-8", errors="replace")
    return text + "\n\n…(truncated)" if len(data) > MAX_FILE_BYTES else text


def find_design_system(checkout: str | Path) -> Path | None:
    """The design system's manifest, or its folder for hand-written systems."""
    root = Path(checkout)
    if not root.is_dir():
        return None
    for candidate in (root / FOLDER / "project" / MANIFEST, root / FOLDER / MANIFEST):
        if candidate.is_file() and _inside(candidate, root):
            return candidate
    for current, dirs, files in os.walk(root):
        depth = len(Path(current).relative_to(root).parts)
        dirs[:] = sorted(d for d in dirs if d not in _SKIP and not d.startswith(".")) if depth < MAX_DEPTH else []
        if MANIFEST in files:
            found = Path(current) / MANIFEST
            if _inside(found, root):
                return found
    folder = root / FOLDER
    if folder.is_dir() and _inside(folder, root) and ((folder / "README.md").is_file() or (folder / "tokens.json").is_file()):
        return folder
    return None


def _resolve(relative: str, bases: list[Path], root: Path) -> Path | None:
    for base in bases:
        path = base / relative
        if path.exists() and _inside(path, root):
            return path
    return None


def _title_of(markdown: str, fallback: str) -> str:
    match = re.search(r"^#\s+(.+)$", markdown, re.M)
    return match.group(1).strip() if match else fallback


def summarize(readme: str) -> dict[str, Any]:
    """First prose paragraph and first numbered list (the principles) of a README."""
    paragraph, principles = "", []
    for block in re.split(r"\n\s*\n", readme or ""):
        lines = [line.strip() for line in block.strip().splitlines() if line.strip()]
        if not lines:
            continue
        if not paragraph and not lines[0].startswith(("#", "-", "*", "|", "```", ">")) and not re.match(r"\d+\.", lines[0]):
            paragraph = " ".join(lines)
        if not principles and all(re.match(r"\d+\.\s", line) for line in lines):
            principles = [re.sub(r"^\d+\.\s+", "", line) for line in lines]
        if paragraph and principles:
            break
    return {"text": paragraph, "principles": principles}


def _token_list(group: Any) -> list[dict[str, Any]]:
    tokens = group.get("tokens") if isinstance(group, dict) else group
    return [t for t in tokens if isinstance(t, dict) and t.get("name")] if isinstance(tokens, list) else []


def _tokens(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    color = data.get("color") if isinstance(data.get("color"), dict) else {}
    type_ = data.get("type") if isinstance(data.get("type"), dict) else {}
    styles = []
    for group in type_.get("groups") or []:
        if isinstance(group, dict):
            for style in group.get("styles") or []:
                if isinstance(style, dict) and style.get("name"):
                    styles.append({**style, "family": style.get("family") or group.get("family"), "group": group.get("name")})
    return {
        "themes": [t for t in color.get("themes") or [] if isinstance(t, dict) and t.get("id")],
        "color": _token_list(color),
        "families": type_.get("families") if isinstance(type_.get("families"), dict) else {},
        "type": styles,
        **{key: _token_list(data.get(key)) for key in ("spacing", "radius", "shadow", "size")},
    }


def _layout(found: Path) -> tuple[Path, list[Path], Path]:
    if found.is_file():
        project = found.parent
        bases = [project, project.parent]
    else:
        project = found / "project" if (found / "project").is_dir() else found
        bases = [project, found]
    folder = project.parent if project.name == "project" else project
    return project, bases, folder


def design_system_folder(checkout: str | Path) -> Path | None:
    """The only folder that preview files may be served from, or None."""
    try:
        root = Path(checkout)
        found = find_design_system(root)
        if found is None:
            return None
        _, _, folder = _layout(found)
        resolved = folder.resolve()
        return resolved if _inside(folder, root) and resolved != root.resolve() else None
    except (OSError, ValueError):
        return None


def load_design_system(checkout: str | Path) -> dict[str, Any] | None:
    """Everything the page, the card and the interviewer need, or None."""
    root = Path(checkout)
    found = find_design_system(root)
    if found is None:
        return None
    error = None
    manifest: dict[str, Any] = {}
    if found.is_file():
        try:
            loaded = json.loads(_read(found, root) or "")
            manifest = loaded if isinstance(loaded, dict) else {}
            if not manifest:
                error = f"{found.name} is not a JSON object"
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            error = f"{found.name} is not valid JSON: {exc}"
    project, bases, folder = _layout(found)

    docs_meta = manifest.get("docs") if isinstance(manifest.get("docs"), dict) else {}
    readme_path = _resolve(docs_meta["readme"], bases, root) if isinstance(docs_meta.get("readme"), str) else None
    readme_path = readme_path or _resolve("README.md", [project], root)
    docs = []
    if readme_path:
        docs.append({"id": "rules", "title": "Rules", "path": str(readme_path.relative_to(root)), "markdown": _read(readme_path, root) or ""})
    # Change logs go last; they matter least when reading the rules.
    planned: list[dict[str, str]] = []
    for path in sorted(project.glob("*.md"), key=lambda item: (item.stem.lower() == "changes", item.name)):
        if readme_path and path.resolve() == readme_path.resolve():
            continue
        if path.name == "inventory.md":
            planned = parse_inventory(_read(path, root) or "")
            continue
        text = _read(path, root)
        if text is not None:
            docs.append({"id": path.stem.lower(), "title": _title_of(text, path.stem.replace("-", " ").capitalize()),
                         "path": str(path.relative_to(root)), "markdown": text})

    tokens: dict[str, Any] = {}
    tokens_path = _resolve("tokens.json", [project, folder], root)
    if tokens_path:
        try:
            tokens = _tokens(json.loads(_read(tokens_path, root) or ""))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            error = error or f"tokens.json is not valid JSON: {exc}"

    components = []
    preview_folder = design_system_folder(root)
    components_dir = _resolve("components", [project, folder], root)
    if components_dir and components_dir.is_dir():
        for path in sorted(components_dir.glob("*/README.md"))[:MAX_COMPONENTS]:
            text = _read(path, root)
            if text is not None:
                preview = path.parent / "preview.html"
                has_preview = preview_folder is not None and preview.is_file() and _inside(preview, preview_folder)
                components.append({"name": path.parent.name, "path": str(path.relative_to(root)), "markdown": text,
                                   "preview": has_preview,
                                   "preview_path": preview.relative_to(folder).as_posix() if has_preview else None})
    written = {component["name"] for component in components}
    planned = [item for item in planned if item["name"] not in written]

    readme = docs[0]["markdown"] if docs and docs[0]["id"] == "rules" else ""
    last = manifest.get("lastChange") if isinstance(manifest.get("lastChange"), dict) else None
    title = manifest.get("title") if isinstance(manifest.get("title"), str) and manifest["title"].strip() else None
    result: dict[str, Any] = {
        "title": title or _title_of(readme, "Design system"),
        "path": str(folder.relative_to(root)) if folder != root else ".",
        "manifest": str(found.relative_to(root)) if found.is_file() else None,
        "last_change": {k: last.get(k) for k in ("by", "at", "via", "note")} if last else None,
        "summary": summarize(readme),
        "docs": docs,
        "tokens": tokens,
        "components": components,
        "planned": planned,
        "counts": {"colors": len(tokens.get("color", [])), "type": len(tokens.get("type", [])),
                   "components": len(components), "planned": len(planned), "docs": len(docs)},
    }
    if error:
        result["error"] = error
    elif not docs and not tokens:
        result["error"] = "The design system has no README or tokens.json"
    return result


def _value(value: Any) -> str:
    if isinstance(value, dict):
        return ", ".join(f"{k} {v}" for k, v in value.items())
    return str(value)


def interviewer_context(system: dict[str, Any], limit: int = CONTEXT_CHARS) -> str:
    """Compact text of the design system for the design interviewer's prompt."""
    parts = [f"Title: {system['title']}\nFolder: {system['path']}"]
    for doc in system.get("docs", []):
        if doc["id"] in {"rules", "patterns"}:
            parts.append(f"### {doc['title']} ({doc['path']})\n{doc['markdown'].strip()}")
    tokens = system.get("tokens") or {}
    lines = []
    for token in tokens.get("color", []):
        lines.append(f"- color {token['name']}: {_value(token.get('value'))}. {token.get('usage', '')}".rstrip())
    for style in tokens.get("type", []):
        lines.append(f"- type {style['name']}: {style.get('fontSize', '')} / {style.get('fontWeight', '')} {style.get('family', '')}".rstrip())
    for key in ("spacing", "radius", "shadow", "size"):
        for token in tokens.get(key, []):
            lines.append(f"- {key} {token['name']}: {_value(token.get('value'))}. {token.get('usage', '')}".rstrip())
    if lines:
        parts.append("### Tokens\n" + "\n".join(lines))
    components = []
    for component in system.get("components", []):
        body = re.sub(r"^#.*$", "", component["markdown"], flags=re.M).strip()
        first = re.split(r"(?<=[.!?])\s", body, maxsplit=1)[0] if body else ""
        components.append(f"- {component['name']}: {first}")
    if components:
        parts.append("### Components\n" + "\n".join(components))
    planned = [f"- {item['name']}: {item['summary']}" for item in system.get("planned", [])]
    if planned:
        parts.append("### Planned components (no guideline yet; follow the tokens and rules)\n" + "\n".join(planned))
    text = "\n\n".join(parts)
    if len(text) > limit:
        text = text[:limit].rstrip() + "\n\n…(design system truncated; read the folder for the rest)"
    return text
