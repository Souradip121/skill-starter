#!/usr/bin/env python3
"""Find broken relative links and images in Markdown files.

Usage: python find_broken_links.py PATH [PATH ...]
PATH is a Markdown file or a folder (searched recursively for .md and .markdown).
Prints one line per problem: file:line  target  reason. Exit code 0 = none, 1 = some.
Web URLs, mailto: links and #anchors are skipped. Standard library only.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from urllib.parse import unquote

INLINE = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+[\"'][^)]*[\"'])?\s*\)")
REFDEF = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*<?(\S+?)>?(?:\s+[\"'(].*)?$")
CODE_SPAN = re.compile(r"`+[^`]*`+")
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}


def markdown_files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        found += [Path(dirpath) / f for f in sorted(filenames) if f.lower().endswith((".md", ".markdown"))]
    return found


def local_target(raw: str) -> str | None:
    if raw.startswith(("#", "mailto:", "/")) or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", raw):
        return None
    target = unquote(raw.split("#", 1)[0].split("?", 1)[0])
    return target or None


def normalized(path: Path) -> Path:
    return Path(os.path.normpath(path.absolute()))


def real_case(path: Path) -> Path | None:
    """Return the path as it is really spelled on disk, or None if it doesn't exist.

    Windows and macOS find 'Hero.png' when you ask for 'hero.png'; Linux and most CI don't.
    Comparing against the real spelling catches links that only work on your machine.
    """
    path = normalized(path)
    if not path.exists():
        return None
    parts = []
    current = path
    while current != current.parent:
        try:
            names = os.listdir(current.parent)
        except OSError:
            return path
        if current.name in names:
            parts.append(current.name)
        else:
            parts.append(next((n for n in names if n.lower() == current.name.lower()), current.name))
        current = current.parent
    return Path(current, *reversed(parts))


def check_file(md: Path, root: Path) -> list[tuple[str, int, str, str]]:
    problems = []
    in_fence = False
    project = root if root.is_dir() else root.parent
    for lineno, line in enumerate(md.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        text = CODE_SPAN.sub("", line)
        targets = [m.group(1) for m in INLINE.finditer(text)]
        ref = REFDEF.match(text)
        if ref:
            targets.append(ref.group(1))
        for raw in targets:
            target = local_target(raw)
            if target is None:
                continue
            path = md.parent / target
            shown = md.relative_to(project).as_posix() if md.is_relative_to(project) else md.as_posix()
            if not path.resolve().is_relative_to(project.resolve()):
                problems.append((shown, lineno, target, "points outside the project"))
                continue
            actual = real_case(path)
            if actual is None:
                problems.append((shown, lineno, target, "missing"))
            elif str(actual) != str(normalized(path)):
                spelled = actual.relative_to(normalized(md.parent)).as_posix() \
                    if actual.is_relative_to(normalized(md.parent)) else actual.name
                problems.append((shown, lineno, target, f"case mismatch (on disk: {spelled})"))
    return problems


def main(argv: list[str]) -> int:
    if not argv:
        print("Usage: python find_broken_links.py PATH [PATH ...]")
        return 2
    problems = []
    files = 0
    for arg in argv:
        root = Path(arg)
        if not root.exists():
            print(f"{arg}: no such file or folder")
            return 2
        for md in markdown_files(root):
            files += 1
            problems += check_file(md, root)
    for shown, lineno, target, reason in problems:
        print(f"{shown}:{lineno}  {target}  {reason}")
    print(f"{len(problems)} broken link{'s' * (len(problems) != 1)} in {files} Markdown file{'s' * (files != 1)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
