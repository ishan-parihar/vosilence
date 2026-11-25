# VERIFIED — the hydrogen findings, each checked against the source

Reviewer: Gemini 4 Hydrogen (aistudio, xhigh), 27,846 B pack, 24,726 char reply.
Protocol: every finding re-verified against the named artefact before adoption.
Verdicts are kept separate: *theirs, verified*; *mine, prompted by theirs*;
*not in evidence*.

## Adopted — their finding, verified against the artefact

**V1. My pack contradicted its own quoted schema on Q3.** (C-ASK Q3, E-ANALYSIS E1)
I wrote that `Segment(source, action, reason)` "cannot express cut this word"
without a third `Source` value or a new axis. The E1 quote I shipped in the same
pack shows `Source.SPEECH`, `Action.CUT`, and `Reason.FILLER` already exist, with
a docstring saying "a filler word is speech that we cut". So the schema was
already right and my question was wrong. **Adopted.** The real gap is a
*producer* for `Reason.FILLER` and a padding exemption, not a schema change.

**V2. My A-STATE claim that `Interval.is_silent` and `Segment`'s field are "the
same field under another name" is false for `plan.py` and true only for
`refine.py`.** (A-STATE, E2)
Verified: `plan.py` has `Source`/`Action`/`Reason` as three separate axes. Only
`refine.py`'s `Interval` still carries the boolean. **Adopted** — the conflation
is in `refine.py`, not in the plan.

**V3. handy silently DROPS filler words; it does not transcribe them verbatim.**
(E-ANALYSIS E6, D-EVIDENCE S8)
I wrote that the fillers "were transcribed and survived into the text". Re-run
live: input `"hello this is a test of the transcription system, um, you know,
basically"` → output `"The load is in a test on the transcription system, you
know, basically."` **"um" is gone**, and "hello this is" became "The load is".
**Adopted, and it is worse than I said**: a model that deletes disfluencies
cannot be aligned against them, so the forced-alignment fallback I listed in the
plan is not merely unbuilt, it is impossible on this output.

**V4. My throughput figure was arithmetically wrong.** (D-EVIDENCE S3, A-STATE)
`4.558 / 0.709 = 6.43`, not 6.5; including `load_ms: 226` it is `4.87`. And the
"4-6.5x" range in A-STATE has no second measurement behind its lower bound.
**Adopted** — corrected to 6.4x (4.9x with model load), single measurement.

**V5. My E2 "before" figure was wrong, and the reviewer's arithmetic closes.**
(D-EVIDENCE E2 vs E4/E5)
I recorded the pre-cut timeline as 128,164 frames. The source is 4343.67s =
130,310 frames, and after the cut the timeline is 117,116. `117116 + 13191`
(439.7s at 30fps) = **130,307 ≈ 130,310**. So E4's 439.7s is right and my E2
snapshot was a misread of a different timeline. **Adopted** — E2 corrected; the
discrepancy the reviewer flagged was mine, not the tool's.

**V6. My R7/Lens-6 test counts disagreed (196 vs 195).** (D-EVIDENCE R7, F-LENSES)
Verified: the suite is 196 passed, 1 skipped. Lens 6 said 195. **Adopted** —
corrected to 196.

**V7. The phrase-level `contains` branch is not the "accurate" path I claimed.**
(E-ANALYSIS E4)
Verified in source: the word branch assigns `end_ms = start_ms + 500` (a fixed
guess), and the phrase branch does `text_lower.contains(phrase)` over the **whole
segment** for any multi-word filler. `"so"`, `"like"`, `"well"` are in
`FILLER_WORDS`, so a segment containing "I think so" is flagged as a filler
phrase and its whole span is marked. **Adopted** — my note that the accurate
timings "come from the phrase-level contains branch" was wrong in both halves.

## Adopted — their finding, prompted by theirs (mine)

**V8. `render.py` is live code, not dead.** (their "single safest deletion")
They recommended deleting `vosilence/render.py` and flagged that `cli.py`/`tests/`
were not in evidence. Checked: `cli.py` imports `render_plan` and
`build_filter_graph` at two sites, and `tests/test_render.py` has 19 tests.
Deleting it is a **feature removal** (the `render` subcommand), not a cleanup.
**Not adopted as a deletion.** It is a legitimate escape hatch for a file
deliverable; L1 says it is not the *product*, not that it must not exist.

**V9. The MCP does have marker actions.** (their "not in evidence" on markers)
They were right that the pack did not evidence it. Checked:
`src/server.py` has `add_markers`, `clip_marker_plan`, `AddMarker`,
`DeleteMarkerAtFrame`, `GetMarkerByCustomData`. So the "false equivalence"
verdict stands but for a better reason: both sides have markers, and vosilence's
are the live-verified ones.

**V10. The padding fix has a second edge they named and I had not.** (their Lens 3)
Beyond the 0.6s erasure: at 30fps a 0.2s filler is 6 frames, and two fillers
close together can leave a **0-frame kept sliver**, which `incut.py` rejects with
`CutError("kept segment is empty")`. So the fix needs coalescing, not just an
exemption. **Adopted** — this is the sharpest technical finding in the reply.

## Not adopted

**V11. "Delete `docs/ARCHITECTURE.md` stale claims" as the safest deletion.**
Zero-risk, but it is documentation, not a redundancy. The doc needs rewriting
against the current six commands, not deleting. **Superseded by V8's reasoning.**

## Not in evidence (their own flags, upheld)

- Whether openscript's `HinglishGgml` runs on this host and transcribes "um"
  verbatim. Unmeasured. This is now the **critical path** for C1 and the one
  thing the plan cannot proceed without.
- Resolve 21.0.4 `AppendToTimeline` behaviour over an existing V2. **Now
  measured** (see the plan's C4): it works once `AddTrack("video")` has run, and
  silently no-ops with `[None]` when the track is absent.
- `build.py` internals, `resolve-advanced`'s module count.

## The reviewer's three ranked gaps, with my assessment

1. **No word timestamps or verbatim disfluencies from STT.** Agreed, and V3
   makes it worse than the pack said: the model deletes the very words we want
   to cut. This is the true blocker.
2. **Padding erases sub-0.6s cuts.** Agreed, and V10 adds the 0-frame-sliver
   edge that makes the fix more than an exemption.
3. **B-roll on 21.0.4 unmeasured.** Was true when sent; **measured since** —
   works after `AddTrack`, silent no-op before. Downgraded from blocker to
   "needs a loud failure on `[None]`".

## What this changes in the plan

- C1's fallback (forced alignment) is **dead** — V3. The only paths are
  openscript's word SRT or a Resolve upgrade.
- C3 gains a coalescing requirement (V10), not just an exemption.
- The "delete render.py" recommendation is **rejected** (V8).
- C4 is confirmed feasible (measured), needs the `[None]` guard.
- Q3's framing was wrong (V1): no schema change, only a producer + exemption.