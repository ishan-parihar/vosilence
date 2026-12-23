---
verified: "ef7c9b93a6390d8067101e41c428cf95a4ea97f4"
covers: "src/**,scripts/**"
---

# Architecture

The current design model, not a claim that the code conforms to it. Where
implementation and this document disagree, the disagreement is a finding: amend this
document or the code, and say which in the worklog.

## Components

| Component | Owns | Never does |
|---|---|---|
| `vosilence.detect` | Silence detection via `ffmpeg silencedetect`, interval optimization (merge, stretch, combine) | Does not render video or touch Resolve |
| `vosilence.refine` | Session-type-aware refinement rules: speech profile, interview profile (reserved), segment protection | Does not detect silence; consumes `Intervals` from detect |
| `vosilence.export` | Output formats: JSON cut plan, human-readable table, marker derivation | Does not detect, refine, or touch Resolve |
| `vosilence.resolve` | DaVinci Resolve Python API bridge: connect, import media, place markers | Does not detect silence; consumes cut plans from export |
| `vosilence.plan` | The cut plan: the single authority for what gets cut and why | Does not read the timeline or the media |
| `vosilence.build` | Assembles a `CutPlan` from intervals (`build_plan`) or from explicit cut spans (`plan_from_reasons`, with `plan_from_cuts` as its one-reason form) | Does not touch Resolve or ffmpeg |
| `vosilence.incut` | The in-place edit: places kept segments on the active timeline, then verifies | Does not detect silence; consumes a plan |
| `vosilence.verify` | Reads the timeline back and asserts span, per-track counts and gaps | Does not decide what to cut |
| `vosilence.filler` | Filler-word detection over a transcript; a pure function | Does not decide policy -- which categories are cuts is the operator's call |
| `vosilence.wordtime` | Word timings derived from text plus measured phrase windows | Does not transcribe, and does not claim frame accuracy |
| `vosilence.broll` | Places b-roll on a higher video track, verified by re-reading the track | Does not touch track 1 or the cut itself |
| `vosilence.doctor` | Reports every environment check with a remedy per failure | Does not fix anything; it only reports |
| `vosilence.nextstep` | Emits the next runnable command as fields, not prose | Does not decide policy; it only names the next step |
| `vosilence.render` | Renders a plan to a file with ffmpeg, then proves the result decodes | The escape hatch, not the product (AD-005) |
| `vosilence.cli` | CLI entry point, argument parsing, config loading, profile selection | Does not implement core logic; delegates to modules |

## Invariants

1. **Detection is ffmpeg-only**: All *silence* detection uses `ffmpeg silencedetect`. No other
   audio analysis library is used for the core detection pass. Filler detection is
   transcript-driven and deliberately not audio analysis (see `vosilence.filler`).
2. **Cut plans are declarative**: The output of detect+refine is a list of `(start, end, is_silent)`
   tuples. Any consumer (JSON, Resolve, future formats) works from this list.
   A plan's spans may carry a `reason` (`SILENCE`, `FILLER`, `OBJECTIVE`) and a
   `source`; refinement must never shorten a span that has a reason (H9).
3. **Resolve integration is optional**: The tool must work without Resolve running. The
   `--resolve` flag is opt-in; JSON/table output works standalone.
   **[SUPERSEDED by AD-005]** The in-place edit on the active timeline is now the
   product. What is optional is the *file render*, not the Resolve integration.
4. **Audio/video sync**: Cut ranges apply to both audio and video equally. We never offset one
   without the other.
5. **Profile system is pluggable**: New session types (interview, meditation, Q&A) are added
   as config profiles, not code changes to the core detection logic.

## Failure domains

- **ffmpeg not found**: Detection fails immediately with a clear error message.
- **Resolve not running**: `--resolve` flag fails with a message to start Resolve first.
  JSON/table output is unaffected.
- **Resolve scripting API not found**: Clear error about missing `/opt/resolve/Developer/Scripting/`.
- **No silence detected**: The tool reports "no silence found" and exits cleanly. This is not an error.
- **entirely silent file**: Detection returns zero audible segments. The tool refuses to produce
  an empty cut plan (exit 1, per unsilence behavior).
- **Network audio with high noise floor**: Silence threshold must be tuned. The tool reports
  the detected mean volume so the user can calibrate.

## Verification map

| Claim | Invariant | Check | Evidence path |
|---|---|---|---|
| AC-1 | Detection is ffmpeg-only | `vosilence detect <file>` produces cut ranges matching `ffmpeg silencedetect` output | `tests/test_integration.py` |
| AC-2 | Cut plans are declarative | JSON output has `kept` and `silences` arrays with start/end floats | `tests/test_export.py` |
| AC-4 | Profile system is pluggable | Speech loads from config; interview is defined but inactive | `tests/test_config.py`, `tests/test_refine.py` |
| AC-5 | Works with the real recording | `vosilence detect <72-min .mov>` reports 105 regions, 8.9% cut | `tests/test_resolve.py` (live) |
| AC-6 | Interview profile protection | Protection rules apply to segment filtering | `tests/test_refine.py` |

(An earlier AC-2 said "Resolve integration is optional, `--resolve` is opt-in" and is not
repeated here: it is superseded by AD-005, which makes the in-place edit the product and
the file render the optional part. AC-3 was renumbered AC-2. Both stay in git history
rather than in the table a reader meets first.)

| Surface | Declaration | Proof |
|---|---|---|
| CLI | `detect` / `resolve` / `plan` / `cut` / `render` / `unsilence` / `broll` / `words` / `doctor` / `check` | `tests/test_cli.py`, `tests/test_broll_cli.py`, `tests/test_doctor.py`, `tests/test_wordtime.py` |
| Library | `from vosilence import detect, refine, export, plan, build, incut, verify, filler, broll` | `tests/test_config.py::test_the_documented_library_surface_imports` |
| Live invariant | every cut re-reads the timeline before reporting success | `tests/test_incut_guards.py`, `vosilence/verify.py` |
| Agent can chain unaided | every `--json` carries a `next` block of runnable `argv` | `tests/test_nextstep.py` |

## Command surface

The CLI exposes <!-- derived:commands -->10<!-- --> subcommands. (This section said "three"
until 2026-11-25; the doc had not been updated when `plan`, `render` and `cut`
landed.) 

- `vosilence detect <file>` — detect silence and print a cut plan (table or `--json`).
  With `--resolve` it also cuts the active timeline.
- `vosilence plan <file>` — write the cut plan to JSON and touch nothing else.
- `vosilence render <plan>` — render a plan to a media file with ffmpeg. This is
  the file-deliverable escape hatch, **not** the product: the in-place cut is.
- `vosilence unsilence <file>` — detect, plan and render in one command, no
  Resolve anywhere. The same file path as `plan` + `render`, for when the
  deliverable is a file rather than a timeline; works on audio-only input.
- `vosilence cut <plan>` — cut the active Resolve timeline in place from a plan.
- `vosilence resolve <file>` — detect, then cut the active timeline in one command.
- `vosilence check` — report whether Resolve is reachable, exit 0/1

- `vosilence broll <plan> --cues JSON` — overlay b-roll on a higher video track.
  Cue times are *source* seconds, mapped through the plan, because b-roll lands
  on the timeline the cut produced.
- `vosilence doctor [--plan P] [--transcript S]` — check ffmpeg, Resolve, the
  plan, the active timeline and the transcript, each with a remedy.

Shared flags on detect, resolve, plan and unsilence: `--threshold` (dB, default
-35), `--min-silence` (seconds, default 0.5), `--padding` (seconds, default 0.3),
`--profile` (speech|interview, default speech), `--json`, `--config`, `--fps`
(default 30). `render` and `unsilence` share the encode flags (`--preset`,
`--crf`, `--audio-codec`, `--audio-bitrate`) through one definition.

`cut` and `resolve` share `--no-markers` and `--replace`; `cut` also takes `--json`
because it reads a plan file rather than detecting.

**Invariant 3 below is stale and should be read as superseded.** "Resolve
integration is optional" was true when the tool only placed markers. Since
AD-005 the in-place edit *is* the product, and the file render is the optional
part. See `docs/decisions/AD-005-*.md`.

Installed as a console script (`pip install -e .`), so it runs as `vosilence` on
PATH and as `python -m vosilence.cli` from a checkout.