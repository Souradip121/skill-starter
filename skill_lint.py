#!/usr/bin/env python3
"""skill_lint.py: check Claude Code skills before they quietly stop working.

Usage:
    python skill_lint.py PATH [PATH ...] [--strict] [--quiet]

PATH is one skill folder (it holds a SKILL.md) or a folder of skills, such as
~/.claude/skills or .claude/skills in a project.

Exit codes: 0 = no errors, 1 = errors (or warnings with --strict), 2 = bad usage.

Standard library only. Python 3.10+. Works on Windows, macOS and Linux.
The rules come from Anthropic's docs; see the README for the links.
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

__version__ = "1.0.0"

# --- Rules (sources in README.md) -------------------------------------------

NAME_MAX = 64                # Agent Skills spec and Claude API
DESCRIPTION_MAX = 1024       # Agent Skills spec and Claude API
LISTING_CAP = 1536           # Claude Code: description + when_to_use in the skill listing
COMPATIBILITY_MAX = 500      # Agent Skills spec and Claude Code
BODY_MAX_LINES = 500         # "Keep SKILL.md under 500 lines"
REFERENCE_TOC_LINES = 100    # reference files longer than this want a contents list
MIN_DESCRIPTION_WORDS = 8    # shorter than this is usually too vague to trigger on

# Every frontmatter field Claude Code documents. Anything else is ignored silently.
KNOWN_FIELDS = {
    "name", "description", "when_to_use", "argument-hint", "arguments",
    "disable-model-invocation", "user-invocable", "allowed-tools",
    "disallowed-tools", "model", "effort", "context", "agent", "background",
    "hooks", "paths", "shell", "metadata", "license", "compatibility",
}

NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
RESERVED_WORDS = ("anthropic", "claude")
# Characters Claude Code refuses in a skill or folder name.
REFUSED_NAME_CHARS = re.compile(
    "[<>\x00-\x1f\x7f ​-‏ -‮⁠-⁩﻿-]"
)

TRIGGER_RE = re.compile(
    r"\buse (?:this skill |this |it )?(?:when|whenever|for|if|to)\b"
    r"|\btrigger(?:s|ed)? (?:on|when)\b|\bwhen(?:ever)? the user\b|\bif the user\b",
    re.IGNORECASE,
)
PERSON_RE = re.compile(
    r"^\s*(?:i|i'm|i'll|we|we'll|you|you're|you'll)\b|\b(?:i can|i will|i'll help|you can use)\b",
    re.IGNORECASE,
)
XML_TAG_RE = re.compile(r"</?[A-Za-z][\w:-]*(?:\s[^<>]*)?/?>")
PLACEHOLDER_RE = re.compile(r"\bTODO\b")

LINK_RE = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+[\"'][^)]*[\"'])?\s*\)")
BARE_PATH_RE = re.compile(
    r"(?<![\w./\\-])((?:\./)?(?:scripts|references|reference|assets|templates|examples|evals)/[\w./-]*[\w-])"
)
BACKSLASH_PATH_RE = re.compile(
    r"(?<![\w./\\-])((?:scripts|references|reference|assets|templates|examples|evals)\\[\w.\\-]+)"
)

SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".mypy_cache"}
MAX_SCAN_BYTES = 1_000_000
IGNORE_MARK = "skill-lint: ignore"

SECRET_PATTERNS = [
    ("private key", re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----")),
    ("AWS access key ID", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}")),
    ("GitHub token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}")),
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("API key (sk-...)", re.compile(r"\bsk-(?!ant-)(?:proj-|svcacct-)?[A-Za-z0-9_-]{32,}")),
    ("Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}")),
    ("Stripe live key", re.compile(r"\b[rs]k_live_[0-9A-Za-z]{16,}")),
    ("password in a URL", re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/:@\"']+:([^\s/@\"']+)@[\w.-]+", re.IGNORECASE)),
    ("hard-coded credential", re.compile(
        r"(?i)\b(?:api[_-]?key|secret|token|passwd|password|client[_-]?secret|access[_-]?key)\b"
        r"[\"']?\s*[:=]\s*[\"']([^\"'\s]{12,})[\"']"
    )),
]
PLACEHOLDER_SECRET_HINTS = (
    "your", "example", "xxxx", "changeme", "placeholder", "dummy", "fake", "redacted",
    "<", "${", "{{", "todo", "...", "****", "env", "password", "secret", "token",
)


@dataclass
class Finding:
    level: str       # "error" or "warn"
    code: str        # short id, e.g. "description-missing"
    message: str
    file: str = "SKILL.md"
    line: int | None = None


# --- A small parser for the YAML that SKILL.md frontmatter uses ------------------

KEY_RE = re.compile(r"^([A-Za-z0-9_][\w.-]*)[ ]*:(.*)$")


def _fold(segments: list[str]) -> str:
    """Join lines the way YAML folds them: spaces between lines, blank line = newline."""
    out = ""
    for seg in segments:
        if seg == "":
            out += "\n"
        else:
            if out and not out.endswith("\n"):
                out += " "
            out += seg
    return out.strip("\n")


def _find_close(seg: str, quote: str) -> int | None:
    i = 0
    while i < len(seg):
        ch = seg[i]
        if quote == '"' and ch == "\\":
            i += 2
            continue
        if ch == quote:
            if quote == "'" and seg[i + 1:i + 2] == "'":
                i += 2
                continue
            return i
        i += 1
    return None


def _unescape(text: str, quote: str) -> str:
    if quote == "'":
        return text.replace("''", "'")
    escapes = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "/": "/"}
    return re.sub(r"\\(.)", lambda m: escapes.get(m.group(1), m.group(0)), text)


def _strip_quotes(text: str) -> str:
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        return _unescape(text[1:-1], text[0])
    return text


def parse_frontmatter(lines: list[str], first_lineno: int) -> tuple[dict, dict, list[Finding]]:
    """Parse frontmatter lines. Returns (data, line number of each key, findings)."""
    data: dict = {}
    key_line: dict = {}
    findings: list[Finding] = []

    def add(level: str, code: str, msg: str, lineno: int) -> None:
        findings.append(Finding(level, code, msg, "SKILL.md", lineno))

    i, n = 0, len(lines)
    while i < n:
        raw = lines[i]
        lineno = first_lineno + i
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        indent = raw[: len(raw) - len(raw.lstrip())]
        if "\t" in indent:
            add("error", "yaml-tab", "tab used for indentation; YAML only allows spaces", lineno)
            i += 1
            continue
        if indent:
            add("error", "yaml-indent", "indented line with no key above it", lineno)
            i += 1
            continue
        m = KEY_RE.match(raw)
        if not m:
            add("error", "yaml-syntax", f"expected 'key: value', got {stripped[:40]!r}", lineno)
            i += 1
            continue
        key, rest = m.group(1), m.group(2)
        if rest and rest[0] not in " \t":
            add("error", "yaml-syntax", f"put a space after '{key}:'", lineno)
            i += 1
            continue

        # The block that belongs to this key: following blank or indented lines.
        j = i + 1
        block: list[str] = []
        while j < n and (not lines[j].strip() or lines[j][:1] in (" ", "\t")):
            block.append(lines[j])
            j += 1
        while block and not block[-1].strip():
            block.pop()
            j -= 1
        for k, b in enumerate(block):
            lead = b[: len(b) - len(b.lstrip())]
            if "\t" in lead and b.strip():
                add("error", "yaml-tab", "tab used for indentation; YAML only allows spaces", lineno + k + 1)

        value = _parse_value(rest.strip(), block, lineno, add)
        if key in data:
            add("warn", "yaml-duplicate", f"'{key}' appears twice; the last one wins", lineno)
        data[key] = value
        key_line[key] = lineno
        i = j
    return data, key_line, findings


def _parse_value(text: str, block: list[str], lineno: int, add) -> object:
    if text.startswith(("|", ">")):
        m = re.match(r"^([|>])([+-]?)\d?([+-]?)\s*(?:#.*)?$", text)
        if not m:
            add("error", "yaml-syntax", f"bad block scalar header {text!r}", lineno)
            return ""
        if not block:
            return ""
        nonblank = [b for b in block if b.strip()]
        width = min(len(b) - len(b.lstrip(" ")) for b in nonblank)
        rows = [b[width:].rstrip() if b.strip() else "" for b in block]
        if m.group(1) == "|":
            return "\n".join(rows).strip("\n")
        return _fold(rows)

    if text.startswith(('"', "'")):
        quote = text[0]
        segs = [text[1:]] + [b.strip() for b in block]
        buf: list[str] = []
        for k, seg in enumerate(segs):
            idx = _find_close(seg, quote)
            if idx is None:
                buf.append(seg)
                continue
            buf.append(seg[:idx])
            after = seg[idx + 1:].strip()
            if after and not after.startswith("#"):
                add("error", "yaml-syntax", "text after the closing quote", lineno + k)
            if any(s.strip() for s in segs[k + 1:]):
                add("error", "yaml-syntax", "lines after the closing quote", lineno + k + 1)
            return _unescape(_fold(buf), quote)
        add("error", "yaml-syntax", "missing closing quote", lineno)
        return _unescape(_fold(buf), quote)

    if text.startswith("["):
        joined = " ".join([text] + [b.strip() for b in block]).strip()
        if not joined.endswith("]"):
            add("error", "yaml-syntax", "list opened with '[' is never closed", lineno)
            return joined
        return [_strip_quotes(x) for x in joined[1:-1].split(",") if x.strip()]

    if text.startswith("{"):
        return " ".join([text] + [b.strip() for b in block])

    if text.startswith("#") and not block:
        add("warn", "yaml-comment", "value starts with '#', which YAML reads as a comment; quote it", lineno)
        return None

    if text == "" or text.startswith("#"):
        nonblank = [b for b in block if b.strip()]
        if not nonblank:
            return None
        if nonblank[0].lstrip().startswith("-"):
            return [_strip_quotes(b.strip()[1:]) for b in nonblank
                    if b.strip().startswith("-") and len(b) - len(b.lstrip()) == len(nonblank[0]) - len(nonblank[0].lstrip())]
        width = min(len(b) - len(b.lstrip()) for b in nonblank)
        mapping = {}
        for b in nonblank:
            if len(b) - len(b.lstrip()) != width:
                continue
            mm = re.match(r"^\s+([^:#]+?)\s*:(?:\s+(.*))?$", b)
            if mm:
                mapping[mm.group(1)] = _strip_quotes(mm.group(2) or "")
        return mapping

    # A plain (unquoted) scalar, possibly over several lines.
    segs = [(text, lineno)] + [(b.strip(), lineno + k + 1) for k, b in enumerate(block)]
    out: list[str] = []
    if text[0] in "@`":
        add("error", "yaml-syntax", f"a value can't start with {text[0]!r} in YAML; quote it", lineno)
    elif text[0] in "*&!%":
        add("warn", "yaml-special", f"a value starting with {text[0]!r} means something else in YAML; quote it", lineno)
    for seg, ln in segs:
        if seg == "":
            out.append("")
            continue
        cut = seg.find(" #")
        if cut != -1:
            add("warn", "yaml-comment",
                "' #' starts a YAML comment, so the rest of this line is dropped; quote the value", ln)
            seg = seg[:cut].rstrip()
        if ": " in seg or seg.endswith(":"):
            add("warn", "yaml-colon",
                "unquoted ': ' inside the value; strict YAML parsers reject this line. "
                "Quote the value or use 'key: >' with the text on the next lines", ln)
        out.append(seg)
    return _fold(out)


def as_bool(value: object) -> bool | None:
    if isinstance(value, str):
        v = value.strip().lower()
        if v in {"true", "yes", "on", "1"}:
            return True
        if v in {"false", "no", "off", "0"}:
            return False
    return None


# --- Checks -----------------------------------------------------------------------

def find_skill_file(skill_dir: Path) -> Path | None:
    for child in sorted(skill_dir.iterdir()):
        if child.is_file() and child.name.lower() == "skill.md":
            return child
    return None


def check_name(name: object, folder: str, line: int | None) -> list[Finding]:
    out: list[Finding] = []
    if name is None or name == "":
        out.append(Finding("warn", "name-missing",
                           "no 'name'; Claude Code uses the folder name, but the open spec and "
                           "claude.ai/API uploads require it", line=line))
        return out
    if not isinstance(name, str):
        return [Finding("error", "name-type", "'name' must be a plain string", line=line)]
    if PLACEHOLDER_RE.search(name):
        out.append(Finding("error", "placeholder", "'name' still has TODO text", line=line))
    if REFUSED_NAME_CHARS.search(name) or "  " in name or name != name.strip():
        out.append(Finding("error", "name-refused",
                           "'name' has characters Claude Code refuses (angle brackets, control, "
                           "invisible or direction characters, odd spaces)", line=line))
    if len(name) > NAME_MAX:
        out.append(Finding("warn", "name-too-long", f"'name' is {len(name)} characters; the limit is {NAME_MAX}", line=line))
    if not NAME_RE.match(name):
        out.append(Finding("warn", "name-format",
                           "use lowercase letters, numbers and single hyphens only (no leading or "
                           "trailing hyphen)", line=line))
    if name != folder:
        out.append(Finding("warn", "name-folder-mismatch",
                           f"'name' is {name!r} but the folder is {folder!r}; the spec says they must match",
                           line=line))
    for word in RESERVED_WORDS:
        if word in name.lower():
            out.append(Finding("warn", "name-reserved",
                               f"'name' contains the reserved word {word!r}; fine in Claude Code, but "
                               "claude.ai and API uploads reject it", line=line))
    return out


def check_description(desc: object, when: object, line: int | None) -> list[Finding]:
    if desc is None or (isinstance(desc, str) and not desc.strip()):
        return [Finding("error", "description-missing",
                        "no 'description'; Claude reads it to decide when to load the skill", line=line)]
    if not isinstance(desc, str):
        return [Finding("error", "description-type", "'description' must be text", line=line)]
    out: list[Finding] = []
    when_text = when if isinstance(when, str) else ""
    if PLACEHOLDER_RE.search(desc):
        out.append(Finding("error", "placeholder", "'description' still has TODO text; write the real one", line=line))
    combined = len(desc) + len(when_text)
    if combined > LISTING_CAP:
        out.append(Finding("error", "description-truncated",
                           f"description + when_to_use is {combined} characters; Claude Code cuts it at "
                           f"{LISTING_CAP} in the skill listing, so put the main use case first and trim",
                           line=line))
    if len(desc) > DESCRIPTION_MAX:
        out.append(Finding("warn", "description-long",
                           f"'description' is {len(desc)} characters; the spec and API limit is "
                           f"{DESCRIPTION_MAX} (Claude Code itself allows more)", line=line))
    if XML_TAG_RE.search(desc):
        out.append(Finding("warn", "description-xml",
                           "'description' contains an XML-style tag; the spec forbids them. Use [brackets]",
                           line=line))
    if len(desc.split()) < MIN_DESCRIPTION_WORDS:
        out.append(Finding("warn", "description-vague",
                           "'description' is very short; say what the skill does and when to use it",
                           line=line))
    if not TRIGGER_RE.search(desc) and not when_text.strip():
        out.append(Finding("warn", "description-no-trigger",
                           "'description' never says when to use the skill; add 'Use when ...' with the "
                           "words a user would actually type", line=line))
    if PERSON_RE.search(desc):
        out.append(Finding("warn", "description-person",
                           "write the description in the third person ('Formats reports...'), not 'I' or 'you'",
                           line=line))
    return out


def _local_target(raw: str) -> str | None:
    target = raw.strip()
    if not target or target.startswith(("#", "/", "~", "mailto:")) or "://" in target:
        return None
    if any(ch in target for ch in "{}$*<"):
        return None
    target = unquote(target.split("#", 1)[0].split("?", 1)[0])
    return target or None


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _has_toc(lines: list[str]) -> bool:
    head = lines[:40]
    if any(re.match(r"^#{1,6}\s*(contents|table of contents|toc)\b", l.strip(), re.I) for l in head):
        return True
    return sum(1 for l in head if re.match(r"^\s*[-*]\s*\[[^\]]+\]\(#", l)) >= 3


def check_references(skill_dir: Path, body_lines: list[str], body_start: int) -> list[Finding]:
    out: list[Finding] = []
    seen: set[str] = set()
    linked_md: list[Path] = []

    for k, line in enumerate(body_lines):
        lineno = body_start + k
        for m in LINK_RE.finditer(line):
            target = _local_target(m.group(1))
            if not target or target in seen:
                continue
            seen.add(target)
            path = skill_dir / target
            if not _inside(path, skill_dir):
                out.append(Finding("warn", "reference-outside",
                                   f"'{target}' points outside the skill folder; it won't travel with the skill",
                                   line=lineno))
            elif not path.exists():
                out.append(Finding("error", "reference-missing", f"links to '{target}', which doesn't exist",
                                   line=lineno))
            elif path.is_file() and path.suffix.lower() == ".md":
                linked_md.append(path)
        for m in BARE_PATH_RE.finditer(line):
            target = m.group(1).rstrip(".")
            if target.startswith("./"):
                target = target[2:]
            if target in seen:
                continue
            seen.add(target)
            if not (skill_dir / target).exists():
                out.append(Finding("warn", "reference-missing",
                                   f"mentions '{target}', which doesn't exist in the skill folder", line=lineno))
        for m in BACKSLASH_PATH_RE.finditer(line):
            out.append(Finding("warn", "windows-path",
                               f"'{m.group(1)}' uses backslashes; use forward slashes so it works everywhere",
                               line=lineno))

    for md in linked_md:
        rel = md.relative_to(skill_dir).as_posix()
        text = md.read_text(encoding="utf-8", errors="replace").splitlines()
        nested = []
        for line in text:
            for m in LINK_RE.finditer(line):
                t = _local_target(m.group(1))
                if t and t.lower().endswith(".md") and (md.parent / t).resolve() != md.resolve():
                    nested.append(t)
        if nested:
            out.append(Finding("warn", "nested-reference",
                               f"links on to {nested[0]!r}; keep references one level deep from SKILL.md",
                               file=rel))
        if len(text) > REFERENCE_TOC_LINES and not _has_toc(text):
            out.append(Finding("warn", "reference-no-toc",
                               f"{len(text)} lines with no contents list at the top; add one so Claude "
                               "can see what's inside", file=rel))
    return out


def _looks_placeholder(value: str) -> bool:
    low = value.lower()
    return any(h in low for h in PLACEHOLDER_SECRET_HINTS) or len(set(value)) <= 3


def _mask(value: str) -> str:
    return f"{value[:4]}...({len(value)} chars)"


def scan_secrets(skill_dir: Path) -> list[Finding]:
    out: list[Finding] = []
    for path in sorted(skill_dir.rglob("*")):
        if not path.is_file() or any(part in SKIP_DIRS for part in path.relative_to(skill_dir).parts):
            continue
        try:
            if path.stat().st_size > MAX_SCAN_BYTES:
                continue
            data = path.read_bytes()
        except OSError:
            continue
        if b"\x00" in data[:8192]:
            continue
        rel = path.relative_to(skill_dir).as_posix()
        for lineno, line in enumerate(data.decode("utf-8", errors="ignore").splitlines(), start=1):
            if IGNORE_MARK in line:
                continue
            for label, pattern in SECRET_PATTERNS:
                m = pattern.search(line)
                if not m:
                    continue
                value = m.group(1) if m.groups() else m.group(0)
                if m.groups() and _looks_placeholder(value):
                    continue
                out.append(Finding("error", "secret",
                                   f"looks like a {label} ({_mask(value)}); move it to an environment "
                                   f"variable, or add '{IGNORE_MARK}' to the line if it's fake",
                                   file=rel, line=lineno))
                break
    return out


def lint_skill(skill_dir: Path) -> list[Finding]:
    """Check one skill folder and return everything worth fixing."""
    skill_dir = Path(skill_dir)
    folder = skill_dir.name
    findings: list[Finding] = []

    if REFUSED_NAME_CHARS.search(folder) or "  " in folder or folder != folder.strip():
        findings.append(Finding("error", "folder-refused",
                                "the folder name has characters Claude Code refuses, so the skill won't load",
                                file="."))
    if folder.lower() == "synced":
        findings.append(Finding("error", "folder-reserved",
                                "'synced' is reserved for skills downloaded from claude.ai; Claude Code "
                                "skips your own skill under that name", file="."))

    skill_file = find_skill_file(skill_dir)
    if skill_file is None:
        findings.append(Finding("error", "no-skill-md", "no SKILL.md in this folder", file="."))
        return findings
    if skill_file.name != "SKILL.md":
        findings.append(Finding("error", "skill-md-case",
                                f"rename '{skill_file.name}' to 'SKILL.md' (exact case); case-sensitive "
                                "systems won't find it", file=skill_file.name))

    text = skill_file.read_text(encoding="utf-8", errors="replace")
    if text.startswith("﻿"):
        findings.append(Finding("warn", "bom",
                                "file starts with a byte-order mark; save it as UTF-8 without BOM so the "
                                "first line is exactly '---'", line=1))
        text = text[1:]
    lines = text.splitlines()

    if not lines or lines[0].rstrip() != "---":
        findings.append(Finding("error", "no-frontmatter",
                                "line 1 must be '---'; without frontmatter Claude Code has no description "
                                "to match requests against", line=1))
        findings += check_references(skill_dir, lines, 1)
        findings += scan_secrets(skill_dir)
        return findings

    close = next((k for k in range(1, len(lines)) if lines[k].rstrip() == "---"), None)
    if close is None:
        findings.append(Finding("error", "frontmatter-unclosed", "frontmatter opens with '---' but never closes",
                                line=1))
        findings += scan_secrets(skill_dir)
        return findings

    data, key_line, parse_findings = parse_frontmatter(lines[1:close], first_lineno=2)
    findings += parse_findings

    findings += check_name(data.get("name"), folder, key_line.get("name", 1))
    findings += check_description(data.get("description"), data.get("when_to_use"),
                                  key_line.get("description", 1))

    for key in data:
        if key not in KNOWN_FIELDS:
            guess = difflib.get_close_matches(key.lower().replace("_", "-"), sorted(KNOWN_FIELDS), n=1, cutoff=0.7)
            hint = f"; did you mean '{guess[0]}'?" if guess else ""
            findings.append(Finding("warn", "unknown-field",
                                    f"'{key}' isn't a field Claude Code knows, so it's ignored silently{hint}",
                                    line=key_line[key]))

    comp = data.get("compatibility")
    if isinstance(comp, str) and len(comp) > COMPATIBILITY_MAX:
        findings.append(Finding("error", "compatibility-long",
                                f"'compatibility' is {len(comp)} characters; the limit is {COMPATIBILITY_MAX}",
                                line=key_line.get("compatibility")))

    for key in ("disable-model-invocation", "user-invocable", "background"):
        if key in data and as_bool(data[key]) is None:
            findings.append(Finding("warn", "not-boolean",
                                    f"'{key}' should be true or false (yes/no/on/off/1/0 also work)",
                                    line=key_line[key]))
    if as_bool(data.get("disable-model-invocation")) is True and as_bool(data.get("user-invocable")) is False:
        findings.append(Finding("warn", "never-invoked",
                                "disable-model-invocation: true plus user-invocable: false means nothing "
                                "can ever run this skill", line=key_line.get("user-invocable")))

    body = lines[close + 1:]
    body_start = close + 2
    while body and not body[-1].strip():
        body.pop()
    if not any(l.strip() for l in body):
        findings.append(Finding("warn", "body-empty", "SKILL.md has no instructions after the frontmatter",
                                line=body_start))
    if len(body) > BODY_MAX_LINES:
        findings.append(Finding("warn", "body-long",
                                f"SKILL.md body is {len(body)} lines; keep it under {BODY_MAX_LINES} and move "
                                "detail into references/", line=body_start))
    for k, line in enumerate(body):
        if PLACEHOLDER_RE.search(line):
            findings.append(Finding("warn", "placeholder-body", "TODO text left in the instructions",
                                    line=body_start + k))
            break

    findings += check_references(skill_dir, body, body_start)
    findings += scan_secrets(skill_dir)
    return findings


def description_length(skill_dir: Path) -> int:
    """Characters this skill adds to the skill listing (description + when_to_use)."""
    skill_file = find_skill_file(skill_dir)
    if skill_file is None:
        return 0
    lines = skill_file.read_text(encoding="utf-8", errors="replace").lstrip("﻿").splitlines()
    if not lines or lines[0].rstrip() != "---":
        return 0
    close = next((k for k in range(1, len(lines)) if lines[k].rstrip() == "---"), None)
    if close is None:
        return 0
    data, _, _ = parse_frontmatter(lines[1:close], 2)
    return sum(len(v) for v in (data.get("description"), data.get("when_to_use")) if isinstance(v, str))


def find_skills(path: Path) -> tuple[list[Path], list[str]]:
    """Return (skill folders, notes). PATH may be a skill, a SKILL.md, or a folder of skills."""
    path = Path(path).expanduser()
    if path.is_file():
        return ([path.parent], []) if path.name.lower() == "skill.md" else ([], [f"{path} is not a SKILL.md"])
    if not path.is_dir():
        return [], [f"{path} does not exist"]
    if find_skill_file(path):
        return [path], []
    skills, notes = [], []
    for child in sorted(p for p in path.iterdir() if p.is_dir()):
        if child.name.startswith("."):
            continue
        if child.name.lower() == "synced":
            notes.append(f"skipped {child.name}/ (skills synced from claude.ai; edit those on claude.ai)")
            continue
        if find_skill_file(child):
            skills.append(child)
        else:
            notes.append(f"skipped {child.name}/ (no SKILL.md)")
    return skills, notes


# --- Command line ------------------------------------------------------------------

def _format(f: Finding) -> str:
    where = f.file + (f":{f.line}" if f.line else "")
    return f"      {f.level:<5}  {where:<22} {f.message} [{f.code}]"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="skill_lint.py",
        description="Check Claude Code skill folders: frontmatter, descriptions, references and secrets.",
    )
    parser.add_argument("paths", nargs="+", help="a skill folder, a SKILL.md, or a folder of skills")
    parser.add_argument("--strict", action="store_true", help="fail on warnings too")
    parser.add_argument("--quiet", action="store_true", help="only print skills that have findings")
    parser.add_argument("--version", action="version", version=f"skill_lint {__version__}")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # odd folder names must not crash old consoles

    skills: list[Path] = []
    for raw in args.paths:
        found, notes = find_skills(Path(raw))
        if not found and not notes:
            notes = [f"no skills found in {raw}"]
        for note in notes:
            if "does not exist" in note or "is not a SKILL.md" in note:
                print(f"skill_lint: {note}", file=sys.stderr)
                return 2
            if not args.quiet:
                print(f"  note  {note}")
        skills += found

    if not skills:
        print("skill_lint: no skills found (a skill is a folder with a SKILL.md)", file=sys.stderr)
        return 2

    errors = warns = failing = 0
    for skill in skills:
        findings = lint_skill(skill)
        e = sum(f.level == "error" for f in findings)
        w = len(findings) - e
        errors, warns = errors + e, warns + w
        if e or (args.strict and w):
            failing += 1
        if not findings:
            if not args.quiet:
                print(f"  ok    {skill.name}")
            continue
        status = "FAIL" if (e or (args.strict and w)) else "warn"
        print(f"  {status:<5} {skill.name}  ({e} error{'s' * (e != 1)}, {w} warning{'s' * (w != 1)})")
        for f in sorted(findings, key=lambda f: (f.level != "error", f.file, f.line or 0)):
            print(_format(f))

    total_desc = sum(description_length(s) for s in skills)
    print()
    print(f"{len(skills)} skill{'s' * (len(skills) != 1)} checked: {errors} error{'s' * (errors != 1)}, "
          f"{warns} warning{'s' * (warns != 1)}. {failing} need{'s' * (failing == 1)} fixing.")
    if len(skills) > 1:
        print(f"Listing size: {total_desc:,} characters of descriptions. If Claude Code's listing runs out of "
              "room it drops descriptions of your least-used skills first; /doctor shows the cost.")
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
