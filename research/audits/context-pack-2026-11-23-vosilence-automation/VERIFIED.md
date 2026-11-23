# VERIFIED: the hydrogen findings, each checked against the source

Reviewer: Gemini 4 Hydrogen (aistudio, xhigh), 38,318 B pack, 14,917 char reply.
Protocol: every finding re-verified against the named artefact before adoption.

## Adopted (verified true)

**H1. `_filter_short_silences` has a leading-silence drop bug.** (refine.py:66)
The `elif len(intervals.intervals) > 0: pass` branch drops the interval with a
comment claiming "the next audible will absorb it". Nothing absorbs it. Verified
by reading lines 46-85: when the first interval is a short silence and
`new_intervals` is empty, the interval is discarded.

Severity: measured coverage loss is 0.00s and 0 gaps on the real file, because
`detect_silence` emits intervals that already tile [0, duration] and the merge
step closes the seam. So the bug is latent, not live. It becomes live for any
input whose first interval is a short silence, which no current profile produces.

**H2. `find_timeline` and `create_timeline` disagree about index 0.** (resolve.py)
`find_timeline` correctly skips null slots. But `create_timeline` calls
`find_timeline` first and only creates when it returns None, so a timeline at
index 0 that reads as null is invisible and gets recreated. This is the mechanism
behind the duplicate-timeline accumulation.

Hydrogen's proposed fix `range(1, count+1)` is WRONG: it would skip index 0
permanently. The correct fix is to make the lookup tolerant and the create path
authoritative, which is what `find_timeline` already does. Adopting the finding,
not the proposed patch.

**H3. Double `clear_markers` on the reuse path.** (resolve.py:201 and :465)
`create_timeline` calls `clear_markers(existing)` at line 201, and
`apply_cut_plan_to_resolve` calls `clear_markers(timeline)` again at line 465.
The second call finds an empty timeline and returns 0, so it is wasted work, not
a correctness bug. Measured cost 3.4s per 210 markers when non-empty.

**H4. `success = True` is unconditional.** (resolve.py)
`apply_cut_plan_to_resolve` sets `result["success"] = True` after
`add_markers_to_timeline` regardless of how many markers landed. If every marker
is skipped as out of range, the tool reports success with zero markers. This is
the exact silent-failure class L6 forbids.

**H5. 105 cuts and 151 keep segments cannot coexist.** (C-MEASURED.md)
Verified: raw detection gives 198 silent / 198 audible. After
`refine_intervals` at min_silence=1.0, padding=0.3, both are 105. The 151 figure
came from an earlier probe at different settings and was carried into C-MEASURED
as if it were the same run. The pack conflated two quantities.

**H6. `_apply_protection` DOES have a caller.** (refine.py:40-41)
D-LENSES Lens 5 claimed the protected-range machinery had no caller. Wrong:
`refine_intervals` calls `_apply_protection` whenever `profile.protected_ranges`
is truthy. What is true is that no shipped profile populates `protected_ranges`
(both speech and interview set `[]`), so the code is reachable but unexercised.

**H7. `--min-silence` and `profile.min_silence_sec` are the same value, not two.**
Verified: the CLI does `replace(profile, min_silence_sec=min_silence)` before
calling `refine_intervals`. So `--min-silence 1.0` reaches the filter as 1.0. My
earlier claim of a "second independent threshold" was wrong; the drop from 198 to
105 is that single filter doing its job at 1.0s.

## Rejected (verified wrong or not applicable)

**H8. "L1 permits (c)."** (C-ASK Q1 vs B-LAW L1)
Hydrogen is right that this is a contradiction. B-LAW L1 says review happens
"before any render" and cuts must be "correctable in Resolve". A rendered file
alone fails that. Adopted as a real inconsistency in my own pack.

**H9. `Is_silent` cannot express a word-range cut.**
Correct and it is the strongest finding in the review. Verified by reading
`_apply_padding`: it expands every `is_silent=False` interval by 0.3s on each
side into adjacent silence. A filler word cut at 12.4-12.7s would be marked
`is_silent=True` to mean "cut", and padding would then shrink it by 0.6s,
erasing it entirely (0.3s < 0.6s). The boolean is doing two jobs: "is this
acoustic silence" and "should this be cut".

## Not verified (out of scope for this round)

- Whether `MediaPool.ImportTimelineFromFile` exists in Resolve 21.0.4.5
- Whether an FCPXML/OTIO interchange import would yield enumerable items
- Full-length 151-segment render completion (killed at 600s having produced
  1547s of 3949s at 2.58x realtime, clean decode, 88 MB)

## The reviewer's three ranked gaps, with my assessment

1. **No verified end-to-end cut assembly.** Agreed, and this is the real blocker.
2. **Silent failures and missing verification readers.** Agreed, H4 is the proof.
3. **Fragmented cut-boundary ownership and `is_silent`-coupled schema.** Agreed,
   H9 is the proof.
