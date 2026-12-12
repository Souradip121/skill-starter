#!/usr/bin/env python3
"""Check that an output file exists, isn't empty and has no leftover TODO text.

Usage: python scripts/check_output.py FILE [FILE ...]
Prints OK or one line per problem. Exit code 0 = all good, 1 = problems found.

Change the checks to fit your skill. Keep the messages specific: Claude reads
them and fixes exactly what they say.
"""

import sys
from pathlib import Path


def problems(path: Path) -> list[str]:
    if not path.exists():
        return [f"{path}: missing. Create it before checking."]
    if path.is_dir():
        return [f"{path}: is a folder, expected a file."]
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        return [f"{path}: is empty."]
    return [f"{path}:{n}: still says TODO." for n, line in enumerate(text.splitlines(), 1) if "TODO" in line]


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__.strip().splitlines()[2])
        return 2
    found = [p for arg in argv for p in problems(Path(arg))]
    for line in found:
        print(line)
    if not found:
        print("OK")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
