---
ID: "AD-006"
Title: "Use upstream video repos as subprocesses, never vendor them; take real ASR word timings over derived ones"
Status: "Active"
Date: "2026-11-25"
Description: "Survey of hyperframes, remotion and OpenMontage: integrate none, port two ideas, and replace derived word timings with measured ones from local faster-whisper"
---

# AD-006: Use upstream video repos as subprocesses, never vendor them; take real ASR word timings over derived ones

Immutable once numbered: a correction is a new record that supersedes this one.

## Context

vosilence cuts a DaVinci Resolve timeline in place. The question was whether
hyperframes, remotion or OpenMontage could supply agent-facing surface area that
upgrades the pipeline, and whether to use them directly (so upstream updates
flow) or port from them.

All three were cloned into `external-repos/` (gitignored, not vendored) and
surveyed by three parallel agents against source, with every claim cited.

## Findings

| Repo | License | Agent surface | In-place NLE edit | Verdict |
|---|---|---|---|---|
| hyperframes | Apache-2.0 | `measure`/`probe`/`render` subcommands, JSON stdout; MCP is hosted-only | No, HTML compositions | PORT |
| remotion | Remotion License (not MIT) | Markdown skills, no `--json` | No, React render | SKIP |
| OpenMontage | AGPL-3.0 | Python classes, no CLI; 54MB of skill markdown; mandatory human approval gate | No | PORT (ideas only) |

Two constraints decide most of it. Remotion's license forbids copying or
relicensing a derivative, so code from it cannot be ported at all, only invoked.
OpenMontage is AGPL-3.0, so copying a file makes vosilence a derivative work with
a network-release obligation. Both are therefore read-only references.

Neither INTEGRATE was chosen because none of the three edits a Resolve timeline:
hyperframes renders HTML, remotion renders React, OpenMontage re-encodes segments
and concatenates. Adopting any of them would add a runtime for a capability
vosilence already has natively.

## Decision

1. **Do not vendor any of the three.** `external-repos/` stays a clone.
2. **Replace derived word timings with measured ones.** All three surveys
   independently named this as the highest-value gap, and it is real: AD-006's
   predecessor derived timings by proportional split, which drifted 117s on the
   72-minute test recording. Local `faster-whisper` with `word_timestamps=True`
   returns measured `{word, start, end, probability}` and ran 300s of audio in 57s
   on this host. `wordtime.py` stays as the fallback for when no ASR is available.
3. **Port the clip-selection rubric as procedure, not code** (from OpenMontage's
   `script-director.md`): score on hook, coherence, value, energy, platform fit.
   This is the "reel" half of the goal and costs nothing to adopt.
4. **Revisit hyperframes `measure cuts`** for visual shot boundaries, which
   vosilence lacks entirely, but only as a subprocess and only after the CLI
   builds cleanly. `npx hyperframes` is currently broken (a bad
   `puppeteer-core` pin) and the repo needs a `bun run build` first.

## Consequences

`external-repos/` is 4.3G and gitignored. The agent surface stays one JSON
contract rather than three. The ASR dependency is optional: without it, derived
timings still work and the JSON says which mode produced them.
