# skill-starter

A template and a zero-dependency linter for Claude Code skills that load when they should.

![How a skill loads, on black: the label (about 100 tokens, always), the card (under 500 lines, on a match), the shelf (0 tokens until used)](docs/images/hero.jpg)

A skill is a folder with a `SKILL.md`. Claude reads only its `name` and `description` until a request matches, then loads the rest. So the description decides whether the skill ever runs, and small mistakes (a stray colon, a TODO, a missing file) fail quietly. This repo gives you a template that starts you on the right foot and `skill_lint.py`, which catches those mistakes before Claude does.

## Quick start

Python 3.10 or newer. Nothing to install. Works on Windows, macOS and Linux.

```bash
git clone https://github.com/Souradip121/skill-starter
cd skill-starter

python skill_lint.py examples                          # a clean, working example skill
python new_skill.py my-first-skill --into my-skills    # copy the template with your name
python skill_lint.py my-skills                         # fails until you replace the TODOs
```

The last command exits with errors on purpose: the new skill still says TODO where its description should be. Fill it in and run it again.

Check the skills you already have:

```bash
python skill_lint.py ~/.claude/skills      # your personal skills
python skill_lint.py .claude/skills        # a project's skills
python skill_lint.py path/to/one-skill     # a single skill
```

Start a real skill where Claude Code will find it:

```bash
python new_skill.py summarizing-meetings --into ~/.claude/skills
```

## What's inside

```text
skill-starter/
├── skill_lint.py            the linter (standard library only)
├── new_skill.py             copies template/ and fills in the name
├── template/                a skill skeleton: short SKILL.md, details elsewhere
│   ├── SKILL.md             frontmatter + Goal, Steps, Gotchas, Files
│   ├── references/          detail Claude reads only when SKILL.md sends it there
│   ├── scripts/             code Claude runs instead of reading (check_output.py)
│   └── evals/               trigger_queries.json: prompts to test the description
├── examples/
│   └── fixing-markdown-links/   a complete skill that passes the linter
└── tests/                   python -m unittest discover -s tests
```

The example skill is useful on its own: copy it into `~/.claude/skills` and ask Claude to "check the links in this README". Its script works without Claude too (point it at any file or folder):

```bash
python examples/fixing-markdown-links/scripts/find_broken_links.py examples
```

## What skill_lint.py checks

Errors (the skill is broken, or will be somewhere):

- `SKILL.md` missing, misnamed (`skill.md`), or without frontmatter starting on line 1
- frontmatter that doesn't close, uses tabs, or isn't `key: value`
- no `description`, or a description still saying TODO
- `description` + `when_to_use` over 1,536 characters (Claude Code cuts it in the skill listing)
- a `name` or folder with characters Claude Code refuses (`<`, `>`, control or invisible characters)
- a Markdown link to a file that doesn't exist in the skill
- anything that looks like a secret (API keys, tokens, private keys, passwords in URLs) in any file; the value is masked in the output
- `compatibility` over 500 characters

Warnings (it works in Claude Code, but it's fragile or won't travel):

- an unquoted `: ` or ` #` inside a value (strict YAML parsers reject the first and drop text after the second)
- `name` missing, over 64 characters, not lowercase-and-hyphens, not matching the folder, or containing `claude` or `anthropic` (claude.ai and API uploads reject those words)
- `description` over 1,024 characters, very short, written as "I" or "you", containing XML-style tags, or never saying when to use the skill
- unknown frontmatter fields (Claude Code ignores them without telling you; the linter suggests the field you meant, such as `allowed-tools` for `allowed_tools`)
- `disable-model-invocation: true` together with `user-invocable: false` (nothing can run it)
- a `SKILL.md` body over 500 lines, an empty body, or TODO text left in it
- a mentioned `scripts/...` or `references/...` path that doesn't exist, backslash paths, links that leave the skill folder
- reference files that link on to more reference files (keep them one level deep), or run past 100 lines without a contents list

Exit code 0 means no errors. Use `--strict` to fail on warnings too (useful before uploading to claude.ai or the API). Put `skill-lint: ignore` on a line to skip the secret check for a deliberately fake value.

When you check a folder of skills, it also prints the total size of your descriptions. Claude Code keeps the skill listing within a budget (about 1% of the context window) and drops descriptions of your least-used skills first when it overflows. `/doctor` in Claude Code shows the real cost.

## Writing the description

Claude picks skills by matching your request against descriptions, so write it for that match:

1. What the skill does, in one sentence, third person.
2. `Use when ...` followed by the words a user would actually type, including casual ones.
3. `even if they don't name the skill`, so it fires on the need, not just the name.
4. `Not for ...` the nearest job it should leave to something else.

```yaml
# Before: never triggers
description: Helps with meetings.

# After
description: Turns a folder of meeting notes into a one-page weekly summary with decisions and owners. Use when the user asks for a weekly recap, a status update or "what happened this week", even if they don't say summary. Not for writing the meeting agenda.
```

Then test it. Put about 20 realistic prompts in `evals/trigger_queries.json`, half that should load the skill and half near-misses that shouldn't. Try each in a fresh session and see whether Claude loads the skill. Anthropic's `skill-creator` plugin automates this loop (`/plugin install skill-creator@claude-plugins-official` inside Claude Code).

## What it doesn't do

- It doesn't run your skill or judge its output. Test that with real tasks.
- It doesn't measure how often a skill triggers. Use the eval prompts above or `skill-creator`.
- Its YAML parser covers what skill frontmatter uses (scalars, quotes, `>` and `|` blocks, simple lists and maps). For exotic YAML, Claude Code's own `claude plugin validate ~/.claude/skills` (v2.1.233+) finds frontmatter that doesn't parse.
- The secret scan is pattern-based. It catches the common shapes, not everything.
- It isn't a security audit. A skill can run code with your permissions; read any skill you didn't write before you install it.

## Run the tests

```bash
python -m unittest discover -s tests -v
```

## Where the rules come from

- Claude Code skills docs: https://code.claude.com/docs/en/skills
- Skill authoring best practices: https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices
- Agent Skills overview (progressive disclosure, field limits, security): https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview
- The Agent Skills specification: https://agentskills.io/specification
- Optimizing skill descriptions (trigger testing): https://agentskills.io/skill-creation/optimizing-descriptions
- Anthropic's example skills and template: https://github.com/anthropics/skills

Read the story on Medium: https://medium.com/@souradip1000

Made by Souradip Pal (@Souradip3000)

MIT License.
