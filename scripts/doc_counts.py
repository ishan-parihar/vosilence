#!/usr/bin/env python3
"""Rewrite the derived counts in the docs from a measured value.

A typed number is stale the moment a test is added, so no doc should hold one
by hand. This script measures and rewrites, and `genome lint` calls it to check.

The counts it owns:
    tests       -- `pytest --collect-only -q` total
    modules     -- files in src/vosilence/
    cli commands -- `add_parser(` in cli.py

Run with --check to exit 1 when a doc disagrees (what lint uses).
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# A count is written as `<!-- derived:key -->N<!-- -->`, or without the closing
# comment as `<!-- derived:key -->N`. Both forms appear in the docs.
#
# Two patterns rather than one optional group: with `(?P<close>-->)?` the engine
# prefers to skip the group, so the match ends before the closing marker and a
# rewrite would leave a stray `-->` behind. Trying the closed form first and
# falling back to the bare one is unambiguous.
COUNT_PATTERNS = (
    re.compile(
        r"(?P<open><!--\s*derived:(?P<key>[a-z-]+)\s*-->)(?P<count>\d+)"
        r"(?P<close>-->)"
    ),
    re.compile(
        r"(?P<open><!--\s*derived:(?P<key>[a-z-]+)\s*-->)(?P<count>\d+)"
    ),
)


def measure_tests() -> int:
    """Total tests pytest collects, regardless of skip."""
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "tests/"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    total = 0
    for line in out.stdout.splitlines():
        # Lines look like "==== 230 tests collected in 0.07s ====", with the
        # rule characters still attached.
        m = re.search(r"(\d+) tests? collected", line)
        if m:
            total = max(total, int(m.group(1)))
    return total


def measure_modules() -> int:
    return len(list((ROOT / "src" / "vosilence").glob("*.py")))


def measure_commands() -> int:
    text = (ROOT / "src" / "vosilence" / "cli.py").read_text(encoding="utf-8")
    return len(re.findall(r"add_parser\(", text))


def current_counts() -> dict[str, int]:
    return {
        "tests": measure_tests(),
        "modules": measure_modules(),
        "commands": measure_commands(),
    }


def _replace(text: str, counts: dict[str, int]) -> str:
    def sub(match: re.Match) -> str:
        key = match.group("key")
        close = match.groupdict().get("close") or ""
        return f"{match.group('open')}{counts.get(key, match.group('count'))}{close}"

    # Closed form first, so a bare pattern cannot consume half of a closed one.
    out = COUNT_PATTERNS[0].sub(sub, text)
    return COUNT_PATTERNS[1].sub(sub, out)


def rewrite(check_only: bool = False) -> int:
    """Sync every doc marker. Returns 0 clean, 1 when a doc disagreed."""
    counts = current_counts()
    doc_paths = sorted(ROOT.glob("docs/**/*.md")) + [ROOT / "README.md"]
    stale = []
    for path in doc_paths:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if not any(p.search(text) for p in COUNT_PATTERNS):
            continue
        updated = _replace(text, counts)
        if updated != text:
            stale.append(path)
            if not check_only:
                path.write_text(updated, encoding="utf-8")
    if stale:
        verb = "disagreed" if check_only else "rewritten"
        print(
            f"{len(stale)} doc(s) {verb}: " + ", ".join(str(p) for p in stale),
            file=sys.stderr,
        )
        return 0 if not check_only else 1
    print(f"derived counts current: {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(rewrite(check_only="--check" in sys.argv))
