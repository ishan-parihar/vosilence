# State

Current snapshot only (no history: that is the worklog). The first `## ` block is
what `genome wake` shows.

## State — 2026-11-25 (operationalization tested)

**Status:** working, verified end to end on the real artefact with Resolve up.

**What was tested:** a driver that reads only `next.commands[].argv` from
`--json` and runs it, against the live 72-minute sample (4343.7s, 211 clips, 210
markers). It completed detect -> plan -> cut -> b-roll with exit 0 throughout.
That is the operationalization claim, proven rather than asserted.

**openscript, measured today** (107 tools, 9 crates, at
`~/Documents/github/my-projects/agentic-utility/content-creation/openscript`):

| capability | openscript | vosilence |
|---|---|---|
| transcribe to word SRT | `transcribe` (HinglishGgml) | **blocked** -- no local model emits words |
| silence detection | none (not its job) | `detect` (ffmpeg) |
| filler detection | `segment.analyze` + b-roll keywords | `filler.detect_filler_words` |
| filler cuts | no direct equivalent | `--filler-transcript` |
| timeline build/validate | `timeline.build`/`.validate` | `cut` + `verify` |
| b-roll | 9 `broll.*` tools | `broll` (single track, verified) |
| render | `render`, `timeline.render` | `render` (ffmpeg) |
| verification | `verify.{audio,captions,render,production}` | `verify` + `doctor` |
| agent UX | `system.doctor`, `system.capabilities` | `doctor`, `check` |

The one capability vosilence has that openscript does not: **the in-place edit on
the active timeline, verified by reading it back.** openscript builds new
timelines; vosilence edits the one the operator is looking at.

**Test state:** <!-- derived:tests -->417<!-- --> collected, 413 pass, 4 skip.
ruff clean. 19 modules, 10 subcommands.

**Blocked, unchanged:** word timings (C-1). Environment decision, not code.

**Resume here:** run `vosilence doctor` first. The one input still missing is
which speech categories are cuts vs protected; `--filler-transcript` is opt-in
and off by default until that is answered.
