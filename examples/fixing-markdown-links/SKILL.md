---
name: fixing-markdown-links
description: Finds and fixes broken relative links and missing images in Markdown files such as READMEs, docs folders and blog drafts. Use when the user says links or images are broken, a docs build complains about missing files, files were moved or renamed, or before publishing a README, even if they don't say "links". Not for checking web URLs.
---

# Fixing Markdown links

Goal: every relative link and image in the user's Markdown points at a file that exists, with the exact same upper and lower case. Web URLs are out of scope.

## Steps

1. Run the checker on the file or folder the user named:
   `python scripts/find_broken_links.py <path>`
   It prints one line per problem (`file:line  target  reason`) and a count at the end.
2. For each problem, choose the fix with [references/fix-rules.md](references/fix-rules.md).
3. Edit the Markdown, then run the checker again. Stop when it prints `0 broken links`.
4. Tell the user what you changed, one line per link.

## Gotchas

- A link can work on Windows or macOS and break on Linux or in CI, because those check case. The checker reports a `case mismatch` for this; fix the link's case, not the file name.
- Never move, rename or delete the user's files to make a link work. Change the link, or ask.
- Links inside code blocks are examples, not links. The checker skips them; you should too.
