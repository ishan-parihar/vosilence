# Outline — how the parts fit together

The facts (language, layout, entry points) are in the generated zone in
`AGENTS.md`. This file is the prose the zone points at: what the pipeline is,
in the order the data moves.

## The one-sentence version

Detect silence with ffmpeg, turn it into a declarative cut plan, and place that
plan on the DaVinci Resolve timeline the operator is already looking at — in
place, then verify the result against the timeline rather than against the plan.

## The pipeline

```mermaid
flowchart LR
    A[media file] -->|ffmpeg silencedetect| B[detect.Intervals]
    B -->|refine| C[refined Intervals]
    C -->|build_plan| D[CutPlan]
    T[transcript] -->|filler.detect_filler_words| F[filler spans]
    F -->|plan_from_reasons| D
    D -->|incut.cut_active_timeline| E[active Resolve timeline]
    E -->|verify.verify_timeline| V[verified / loud failure]
    D -->|render.render_plan| R[media file]
```

## Who owns what

| Stage | Module | The rule it enforces |
|---|---|---|
| detect | `detect.py` | ffmpeg only; no other audio analysis for silence |
| refine | `refine.py` | never shortens a span that carries a `reason` (H9) |
| plan | `plan.py` | the single authority for what is cut and why |
| build | `build.py` | refuses a plan with a gap or an overlap |
| filler | `filler.py` | pure function; policy is the operator's, not the code's |
| incut | `incut.py` | places kept segments; never builds a new timeline |
| verify | `verify.py` | defines "verified" once, from the timeline |
| broll | `broll.py` | track 1 is never touched |
| render | `render.py` | the escape hatch, not the product (AD-005) |

## The two directions a plan can be built

- **From silence** — `build_plan(intervals)`: the common case. Intervals come
  from ffmpeg, get refined, and the kept spans are the complement.
- **From explicit cuts** — `plan_from_reasons(cuts_with_reasons, duration)` in
  the CLI, since the transcript path carries `Reason.FILLER` alongside silences
  and one reason for every cut would label them wrong. `plan_from_cuts` is the
  one-reason form of the same call, kept for tests that build a plan from
  `(start, end)` pairs. Given the spans to remove, the kept spans are whatever
  is left. This is why a word-level cut never has to re-derive silence
  boundaries.

Both produce the same `CutPlan`, so every downstream consumer is identical.

## Why in-place is the product

The operator reviews a timeline in Resolve. A tool that builds a *second*
timeline moves them away from what they were looking at and leaves the
uncut original behind (this was MF1 in the audit). So the edit lands on the
active timeline, and `verify.py` re-reads it afterwards: a span that disagrees,
a short clip count, or a gap between clips is a loud failure, not a success
message with a warning attached.

## What "verified" means, exactly

`verify_timeline` checks four things against the plan's frame manifest:

1. the timeline span equals the plan's kept frames,
2. the video track holds exactly the planned number of clips,
3. the audio track does too,
4. there are no gaps between consecutive clips.

A mock cannot prove any of these, because a mock defines whatever method you ask
for. That is why the check lives in the execution path and not in the test suite.

## Where the CLI is thin

The library can detect filler, cut it, and place b-roll. The CLI exposes
silence detection, planning, cutting, rendering and checking. Closing that gap
is the work in `docs/plans/remaining-gaps-2026-11-25.md`.
