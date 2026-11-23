---
ID: "AD-004"
Title: "Render with ffmpeg and mark with Resolve, because Resolve cannot cut"
Status: "Superseded"
Date: "2026-11-23"
Description: "Render with ffmpeg and mark with Resolve, because Resolve cannot cut"
SupersededBy: "AD-005"
---

# AD-004: Render with ffmpeg and mark with Resolve, because Resolve cannot cut

Immutable once numbered: a correction is a new record that supersedes this one.

## Context

vosilence placed markers on a Resolve timeline. The operator's objective is
automated editing: the tool must produce a cut, not a plan for a human to
follow. The question was whether the cut could be performed inside Resolve,
keeping one tool and one review surface.

## What was measured

Enumerated the Resolve Python API surface rather than trusting documentation:

- `TimelineItem` has no method to delete a range. Nothing to call.
- No split or blade exists on `Timeline`, `MediaPool`, or `TimelineItem`.
  `Timeline` exposes `DeleteClips` and `DetectSceneCuts`, neither of which
  splits at a chosen frame.
- `MediaPoolItem` has `SetMarkInOut(in, out)` and `GetMarkInOut()`, not
  `SetIn`/`SetOut` as documentation elsewhere suggests.
- `SetMarkInOut` + `AppendToTimeline` does append segments: three 100-frame
  segments produced a 303-frame timeline. So the mechanism exists.
- The resulting timeline cannot be read back. `GetItemListInTrack('video', 0..5)`
  all return zero items even though `GetEndFrame() - GetStartFrame()` is 303.
  A fresh handle returns the same empty list.

The last fact is decisive. A cut mechanism that cannot be enumerated cannot be
verified, so a Resolve-side render would always be a leap of faith: the tool
would report success and be structurally unable to prove it did the right thing.

By contrast, ffmpeg's trim-and-concat path was measured working end to end: 12
kept segments from the real recording rendered 233.400s against a plan's
233.366s, with video and audio both present and aligned to within a frame, and
a clean full decode.

## Decision

Two backends with one authority between them:

- `plan.py` owns the cut decision. `Segment` separates `source` (what the audio
  is), `action` (keep/cut), and `reason` (silence/filler/objective/protected).
- `render.py` produces the file from the plan and verifies it.
- `resolve.py` produces the review surface from the same plan.

The render target is ffmpeg. Resolve is where the operator reviews, not where
the cut is made.

## Why `Segment` has three fields instead of a boolean

The previous `Interval.is_silent` meant two things at once: "this is acoustic
silence" and "this should be cut". `_apply_padding` expands every
`is_silent=False` interval by `padding_sec` on each side into adjacent silence,
which means a filler-word cut marked silent and shorter than `2 * padding` would
be erased by the padding pass. The STT layer cuts speech, not silence, so it
needs `source="speech"` with `action="cut"`. A schema that cannot express that
is a schema the next layer has to replace.

## Consequences

- **Resolve remains the review surface.** The operator marks a timeline, opens
  it, and scrubs it, as before. The render adds a file.
- **The plan is validated before anything acts on it.** A plan with a gap would
  render as a short file that looks like success, so `CutPlan.from_segments`
  refuses it and names the unaccounted seconds.
- **Every render is verified.** ffmpeg returns 0 for a short or corrupt file,
  so each render ends with an ffprobe duration check against the plan and a
  full decode. The first implementation of that check used a fixed one-frame
  tolerance and wrongly rejected a correct 12-segment render; it now scales one
  frame per concat boundary.
- **Failure is loud everywhere.** `apply_cut_plan_to_resolve` reports success
  only when every marker landed; `AddMarker`'s bool return is counted; a
  duplicate timeline name reuses the existing one rather than hitting a modal
  dialog and returning None.

## Two API facts found while verifying

Both were found by measurement, not documentation, and both were silent.

**Resolve 21.0.4.5's Python surface has no way to delete or enumerate a
 timeline.** `Project` exposes `GetCurrentTimeline`, `GetTimelineByIndex`,
 `GetTimelineCount`, `SetCurrentTimeline` and nothing else. There is no
 `GetTimelineList` and no `DeleteTimeline` on `Project` or `MediaPool`, and
 `GetTimelineByIndex(0)` returns `None` for every index queried. A stale or
 doubled review timeline therefore cannot be cleaned up by script, only by
 hand in the Resolve UI. This does not block rendering, which is why the
 render target is ffmpeg, but it makes the review timeline a write-mostly
 surface.

**`CreateTimelineFromClips` honours the clip's in/out marks.** A
 `MediaPoolItem` left marked 800-900 produced a 101-frame timeline for a
 72-minute recording. `GetEndFrame` reported 3603.367s against a plan of
 3955.661s, the create call returned a valid object, and every marker fell
 outside the timeline range where Resolve drops them without comment. The
 only visible symptom was a wrong duration. `create_timeline` now clears
 marks first (`_clear_stale_marks`).

Both share a shape: Resolve reports success for work it did not do as asked.
That is the same reason the render target is ffmpeg, where success can be
checked against the file.

## Alternatives rejected

- **Cut inside Resolve with re-imported clips.** No split API exists, so this
  reduces to the append path above, which cannot be verified.
- **FCPXML / OTIO interchange import.** `Timeline.Export` exists, so an
  interchange cut list is plausible, but whether `MediaPool.ImportTimelineFromFile`
  exists and works in Resolve 21.0.4.5 is unmeasured. Worth one bounded
  experiment if a Resolve-side cut is ever wanted.
- **Keep markers only.** This is deliverable (a) from the audit's three options.
  It fails the operator's stated objective, and the system would remain a marker
  placer no matter how clean its internals.

## Reference

- Enumerated APIs and the 303-frame / 0-item measurement: the audit record at
  `research/audits/context-pack-2026-11-23-vosilence-automation/C-MEASURED.md`
- The render proof: `render.py`, with tests in `tests/test_render.py`
- The plan invariants: `plan.py`, with tests in `tests/test_plan.py`

## Revisions

- 2026-11-24: superseded by AD-005 — AD-004 claimed Resolve cannot cut. MediaPool.AppendToTimeline places kept segments and produces a real edit; MediaPool.DeleteTimelines also exists, contrary to AD-004. Verified live on Studio 21.0.4.5.
