# State

Current snapshot only (no history: that is the worklog). The first `## ` block is
what `genome wake` shows.

## State — 2026-11-25 (later)

**Status:** working, verified end to end on the real artefact.

**What it does now:** detect silence, cut it on the DaVinci Resolve timeline the
operator is looking at, cut filler words from a transcript, overlay b-roll above
the cut, and verify all of it by reading the timeline back. Every command
reports the next runnable step in `--json`, and `doctor` reports the whole
environment in one pass.

**The CLI is now the whole product.** 8 subcommands: `detect`, `plan`, `cut`,
`resolve`, `render`, `broll`, `doctor`, `check`. Anything the library can do, a
command can do.

**Verified on this host today** (Resolve was down for most of it, so live checks
are marked):

| claim | how |
|---|---|
| filler cuts reach the plan | live: generated 4s file, 1 cut becomes 3, reasons distinct |
| a filler inside a pause merges | live: one cut, labelled filler |
| b-roll maps source to output time | live: source 5.0s with a 2s cut is frame 90 |
| every `--json` carries `next` | live: parsed back from stdout |
| `doctor` names every failure | live: resolve FAIL with remedy, exit 1 |
| doc counts cannot go stale | `scripts/doc_counts.py --check`, tested |

**Test state:** <!-- derived:tests -->276<!-- --> collected, 259 pass, 13 skip
(Resolve down). ruff clean. 16 modules.

**Blocked, unchanged:** word-level timings (C-1). No installed STT model emits
them, handy deletes the disfluency, HinglishGgml unverifiable. Environment
decision, not code. Filler detection needs an SRT and works without it.

**Resume here:** run `vosilence doctor` first. If Resolve is down, detection,
planning and rendering still work. The one input still missing is which speech
categories are cuts vs protected -- `--filler-transcript` is opt-in and off by
default until that is answered.
