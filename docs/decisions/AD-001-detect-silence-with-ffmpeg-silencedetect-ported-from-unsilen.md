---
ID: "AD-001"
Title: "Detect silence with ffmpeg silencedetect, ported from unsilence, and hand the cut plan to Resolve rather than re-encoding"
Status: "Active"
Date: "2026-11-24"
Description: "Detect silence with ffmpeg silencedetect, ported from unsilence, and hand the cut plan to Resolve rather than re-encoding"
---

# AD-001: Detect silence with ffmpeg silencedetect, ported from unsilence, and hand the cut plan to Resolve rather than re-encoding

Immutable once numbered: a correction is a new record that supersedes this one.

## Context

Recordings are 60-120 minute Google Meet study sessions with a high noise floor
(measured mean -22.2 dB on the Nov 22 session). The editing task is: find the
dead air, cut it, keep the speech. Three approaches were available.

(a) Reimplement energy-based silence detection from scratch over the raw PCM.
(b) Use unsilence (lagmoellertim/unsilence) as a library and reuse its renderer.
(c) Port unsilence's detection and replace its renderer entirely.

Option (a) duplicates a working, well-tested ffmpeg integration for no gain.
Option (b) fails on the actual requirement: unsilence renders with ffmpeg
re-encodes, and the user's workflow ends in DaVinci Resolve, where the final
cut needs to be reviewable before it is rendered. A re-encoded MP4 is a dead end
in that workflow; markers on a Resolve timeline are not.

## Decision

Port unsilence's detection layer into `vosilence.detect`: the `ffmpeg silencedetect`
invocation and the state-machine parser over its stderr. Skip unsilence's
renderer (`MediaRenderer`, `RenderIntervalThread`) entirely and emit the cut plan
as data instead.

The cut plan is a declarative list of `(start, end, is_silent)` intervals. Any
consumer can read it: JSON for pipelines, a table for a human, or Resolve markers.

Deliberate divergence from upstream, recorded so it is not "fixed" back:
`Intervals.optimize` stretches audible edges by the full `stretch_time` per side,
where unsilence uses `stretch_time / 2`. This gives roughly twice the breathing
room, which reads as less clipped on multi-speaker speech.

## Consequences

+ No video re-encoding anywhere in vosilence; Resolve remains the renderer.
+ The cut plan is inspectable before anything is written to Resolve.
+ Detection is inherited from a maintained upstream, not hand-rolled.
+ unsilence's renderer is deliberately unused; a reader may wonder why and
  should find this record.
- Detection quality is bounded by energy-based `silencedetect`. Quiet room tone
  above the threshold counts as speech; very quiet speech below it counts as
  silence. `--threshold` must be tuned per recording, and the tool reports the
  chosen threshold so the choice is visible.
- The parser is ours now. Upstream bug fixes do not flow in automatically.

## Revisions

- 2026-11-24: created
