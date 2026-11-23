# D-LENSES: the instruments this round requires the reviewer to apply

Each lens must produce at least one finding, and must say when the subject's own
words cannot answer it.

## Lens 1 - Bottleneck census

Name the single slowest or most blocking step in the proposed pipeline, and say
whether it is inherent or an artefact of the current design.

Measured inputs to reason from: detection is 1.7s for 72 minutes; marker
placement is ~3-4s for 210 markers; ffmpeg encoding 20 segments took 15.2s. The
Resolve API is a synchronous single-threaded bridge, so every call is a round
trip. `clear_markers` on 210 markers measured 3.4s, which is ~16ms per marker.

Question this lens must answer: at what point does the Resolve round-trip cost
dominate, and is there a batching or local alternative?

## Lens 2 - Fragmentation map

The system has three layers that each compute or transform cut boundaries:
`detect.py` (ffmpeg silence), `refine.py` (profile filtering), `export.py`
(marker conversion). Each has its own notion of what an interval is.

Question this lens must answer: where does a boundary change meaning between
layers, and which layer owns the truth?

## Lens 3 - Verification gap

Every mechanism the system depends on must have a reader that proves it worked.
List each mechanism and its reader. Where a mechanism has no reader, that is the
finding.

Known readers that exist: `TestMarkerSpread` asserts markers land in range and
reach 60% of the timeline. `vosilence check` proves Resolve is reachable.

Known readers that do NOT exist: nothing verifies that appended segments contain
the correct frames. Nothing verifies that a rendered file has the expected
duration for the general case. Nothing verifies audio sync across 151 concat
boundaries.

## Lens 4 - Silent-failure inventory

List every place where the code can report success while doing the wrong thing.
The project has a track record here: three API contracts were assumed and each
produced a plausible-looking success.

Candidates to check: a marker outside the range, a timeline that exists but cannot
be enumerated, an interval filtered by a threshold nobody set, an ffmpeg exit code
ignored.

## Lens 5 - Lean pass

What should be deleted, merged, or simplified?

Known redundancy: `refine.py` `_filter_short_silences` applies a second threshold
at `profile.min_silence_sec` that silently overrides the user's `--min-silence`.
That is both a redundancy and a correctness defect.

Known dead ends to check: the `interview` profile with `active=False` has no
activating path. The protected-range machinery in `refine.py` has no caller.

## Lens 6 - STT readiness

The next layer is word-level transcription with timestamps, to remove filler
words and unwanted sequences. Judge the current data model against it.

Question this lens must answer: can `Interval(start, end, is_silent)` express
"cut from word 412 to word 419"? If not, what is the smallest change that makes it
able to, and is that change better made now or later?