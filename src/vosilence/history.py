"""Append-only record of what each run did, so a run can be investigated later.

A `cut` leaves the operator with a timeline, some markers and a stderr line.
Nothing says which plan produced it, when, or what the timeline held before. Half
an hour later "which plan made this" is unanswerable, and the diagnostics the
cut already knows -- the pre-clear snapshot, the warnings about skipped guards
and destroyed markers -- have nowhere to go except the terminal.

This is not undo. The Resolve API has `MediaPool.DeleteTimelines` and nothing
that duplicates one, so a true backup timeline is not available through this
bridge. It is the investigation that makes a failure recoverable: one JSON line
per run, appended, so the record survives the process that wrote it.

Append-only and never read by the running tool. A command that failed because of
the history is a bug, so writing it is best-effort and its own errors are
swallowed rather than turning a successful cut into a failed one.
"""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

HISTORY_NAME = "history.jsonl"
MAX_COMMAND = 200


@dataclass
class RunRecord:
    """One run, in the fields that answer "what happened to my timeline".

    `expected_frames` is carried next to `span_frames` because the pair is what
    a later investigation needs: a span that matched the plan says the cut
    landed, and a mismatch is the first thing to look for.
    """

    command: str
    plan_path: str = ""
    timeline: str = ""
    verified: bool | None = None
    span_frames: int | None = None
    expected_frames: int | None = None
    warnings: list[str] = field(default_factory=list)
    # What the timeline held before the run cleared it. Only a failed run has
    # any use for it, and a failed run is exactly the one whose operator is
    # looking an hour later, so it is carried on success too rather than
    # conditionally -- a record that omits it on failure is the record that is
    # wanted.
    previous_contents: list[str] = field(default_factory=list)
    when: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "when": round(self.when, 3),
            "iso": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.when)),
            "command": self.command[:MAX_COMMAND],
            "plan_path": self.plan_path,
            "timeline": self.timeline,
            "verified": self.verified,
            "span_frames": self.span_frames,
            "expected_frames": self.expected_frames,
            "warnings": list(self.warnings),
            "previous_contents": list(self.previous_contents),
        }


def history_path() -> Path:
    """`~/.vosilence/history.jsonl`, created on first write.

    A single well-known location rather than per-project, because a cut is made
    against the Resolve session the operator has open, not against a repo.
    """
    home = os.environ.get("HOME") or os.path.expanduser("~")
    return Path(home) / ".vosilence" / HISTORY_NAME


def append(record: RunRecord, *, path: Path | None = None) -> bool:
    """Write one record. Best effort: returns whether it landed.

    A history that cannot be written must not fail the cut that produced it, so
    every error here is swallowed after being reported to stderr. Silent failure
    would be worse than a message: the operator should know the record is not
    there when they go looking for it.
    """
    target = path or history_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record.to_dict()) + "\n")
        return True
    except OSError as e:
        print(
            f"Warning: could not record this run in {target}: {e}",
            file=sys.stderr,
        )
        return False


def read(path: Path | None = None) -> list[dict]:
    """Every record, oldest first. Missing file is an empty history, not an error.

    Unreadable lines are skipped rather than failing the whole read: a truncated
    last line is what a killed process leaves, and it is the record most likely
    to be wanted.
    """
    target = path or history_path()
    if not target.exists():
        return []
    out: list[dict] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out
