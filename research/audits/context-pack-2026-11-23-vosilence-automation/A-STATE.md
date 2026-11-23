# A-STATE: what vosilence is, in its own words

## Purpose

Detect silence in a long-form video recording and place cut markers on a DaVinci
Resolve timeline, so a human can review and render.

## Why

Law of One India study session recordings: 72-minute Google Meet files. Removing
dead air by hand is tedious. The corpus is speech-only today; interview sessions
with prayers and meditations are planned, which is why the profile system exists.

## Parts

- `detect.py` (326 lines) - wraps ffmpeg `silencedetect`, builds Interval/Intervals
  dataclasses, merges and stretches
- `refine.py` (178 lines) - profile-aware padding, micro-silence filtering,
  protected ranges
- `export.py` (108 lines) - JSON, table, Resolve marker dicts
- `config.py` (143 lines) - profiles: speech active, interview reserved with
  `active=False`
- `resolve.py` (473 lines) - the DaVinci Resolve Python API bridge
- `cli.py` (222 lines) - detect / resolve / check

## The claim the project makes about itself

From README.md: "A Python CLI that detects silence in long-form video recordings
and places cut markers on a DaVinci Resolve timeline for review and render."

That sentence is accurate and it is also the whole limitation. The system places
markers. It does not cut.

## What was measured about its behaviour

- Detection: 2.3s for a 72-minute file
- Marker placement: 210 markers, 3-4s
- Idempotency: re-running on the same timeline name clears and replaces, does not
  duplicate
- `--active` marks whichever timeline Resolve is showing
- `--timeline-name` names a timeline for side-by-side profile comparison

## What it cannot do

- Perform an edit
- Render a file
- Transcribe
- Express a cut that is not a silence range

## Where the code has been wrong

Three API facts were each gotten wrong by assumption and corrected by measurement:

1. `GetMarkerCount()` does not exist on a Timeline in Resolve 21. It raises
   TypeError. The real accessor is `GetMarkers()`, which returns a dict.
2. A duplicate timeline name does not return an error. It raises a MODAL DIALOG
   that a scripted call cannot see or dismiss; the call blocks and returns None.
3. `AddMarker` accepts any frame id with no validation. A marker 108000 frames
   before the timeline start is accepted, stored, and invisible.

Each produced a plausible-looking success. The pattern is the same in all three:
an API contract assumed from a docstring or a reference implementation, not
measured against the live object.