#!/usr/bin/env python3
"""new_skill.py: copy the template into a new skill folder with the right name.

Usage:
    python new_skill.py NAME [--into DIR]

Examples:
    python new_skill.py summarizing-meetings --into ~/.claude/skills   (personal skill)
    python new_skill.py summarizing-meetings --into .claude/skills     (project skill)

It never overwrites an existing folder. Standard library only.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from skill_lint import NAME_MAX, NAME_RE, RESERVED_WORDS

TEMPLATE_DIR = Path(__file__).resolve().parent / "template"
NAME_PLACEHOLDER = "TODO-skill-name"
TITLE_PLACEHOLDER = "# TODO Skill title"


def make_skill(name: str, into: Path, template: Path = TEMPLATE_DIR) -> Path:
    """Create INTO/NAME from the template and return its path. Raises ValueError or FileExistsError."""
    if not NAME_RE.match(name) or len(name) > NAME_MAX:
        raise ValueError(
            f"{name!r} isn't a valid skill name: use lowercase letters, numbers and single hyphens, "
            f"at most {NAME_MAX} characters (for example 'summarizing-meetings')"
        )
    if name == "synced":
        raise ValueError("'synced' is reserved for skills downloaded from claude.ai")
    dest = Path(into).expanduser() / name
    if dest.exists():
        raise FileExistsError(f"{dest} already exists; not overwriting it")
    shutil.copytree(template, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    skill_md = dest / "SKILL.md"
    text = skill_md.read_text(encoding="utf-8")
    title = "# " + name.replace("-", " ").capitalize()
    text = text.replace(NAME_PLACEHOLDER, name, 1).replace(TITLE_PLACEHOLDER, title, 1)
    skill_md.write_text(text, encoding="utf-8", newline="\n")
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="new_skill.py", description="Start a new skill from the template.")
    parser.add_argument("name", help="skill name: lowercase letters, numbers and hyphens")
    parser.add_argument("--into", default=".", help="folder to create the skill in (default: here)")
    args = parser.parse_args(argv)

    try:
        dest = make_skill(args.name, Path(args.into))
    except (ValueError, FileExistsError) as exc:
        print(f"new_skill: {exc}", file=sys.stderr)
        return 1

    for word in RESERVED_WORDS:
        if word in args.name:
            print(f"note: names containing '{word}' work in Claude Code but claude.ai and API uploads reject them")
    print(f"Created {dest}")
    print("Next:")
    print("  1. Write the description: what it does, then 'Use when ...' in your users' words.")
    print("  2. Replace every TODO in SKILL.md, references/ and evals/.")
    print(f"  3. Check it: python skill_lint.py {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
