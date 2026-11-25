# State

Current snapshot only (no history: that is the worklog). The first `## ` block is
what `genome wake` shows.

## State — 2026-11-25

**Status:** working, verified end to end on the real artefact.

**What it does now:** `vosilence` detects silence in a long recording, then cuts
it on the DaVinci Resolve timeline the operator is looking at -- in place. The
cut is not a suggestion: it is verified. After placing, the timeline is re-read
and the span, per-track clip counts and gaps between clips are all asserted
against the plan. A disagreement is a loud failure, never a success message.

**Committed this session:** `133e99a` audit remediation, `b59b34a` two live
defect fixes (markers emitted in source time on a just-cut timeline; one marker
per cut instead of one per join), `d082e86` + `0106692` plan + audit,
`7bb278c` C2 filler detection + C3 cuts, `25a2056` C4 b-roll + V-1 verifier,
`a3754fc` worklog, `bb179c8` red-team fix on the b-roll read-back.

**Verified against:** Resolve Studio 21.0.4.5.5, 211 clips / 117116 frames /
210 markers on `Timeline 1`, and `verify_timeline(...)` returns `verified=True`
with 0 gaps against those numbers.

**Measured findings that shaped the code:**

| Finding | Consequence |
|---|---|
| A video track that does not exist needs `AddTrack` | `AppendToTimeline` silently places nothing. `ensure_video_track` creates it. |
| `AppendToTimeline` can answer with `[None]` | A silent no-op. `place_broll` turns it into a loud failure. |
| `DeleteTrack` hangs | Cleanup wedges the script bridge. Left the empty track; do not build track deletion. |
| handy deletes the disfluency | Forced alignment on handy's transcript cannot find "um". |

**Test state:** 229 tests pass, 1 skipped, ruff clean. The skip is the live
Resolve guard; on this host Resolve is up so it runs.

**Blocked:** word-level timings (C-1). No installed handy model emits them;
handy removes the filler word itself; no `.srt` sidecar. The only measured
source is openscript's HinglishGgml path, and the handy source tree is no longer
on this host. Unblocking it is an environment decision, not a code change:
either verify HinglishGgml on a fresh clone, or install `openai-whisper` +
`onnxruntime` for `whisper_align.py`.

**Resume here:** filler detection and filler cuts work on the silencedetect
interval, not on words (see `filler.py`). To get real word timings, unblock
C-1 as above -- do not build a custom STT harness. See AD-001..007 in
`docs/adr/` and the red-team notes in `docs/kb/WORKLOG.md`.
