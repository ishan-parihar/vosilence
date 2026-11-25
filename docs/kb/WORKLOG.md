# Worklog

Append-only: `genome log "<entry>"`, one per unit of work.
- **2026-11-24T01:00** — Full-scale execution. Closed every remaining audit finding (SF7 duration regex, NT8 documented stretch divergence, NT9 streamed ffmpeg stderr, NT10 shared argparse parser) and drove the tool against the real artefact. Test coverage: untested public functions went from 12 to 0 across 83 tests; test_cli.py (15) drives real argparse and asserts flags reach the code, test_resolve.py (16, 13 live against Resolve Studio 21.0.4.5 with a skip guard). A defect the new tests exposed is fixed and recorded as AD-002: AddMarker does not validate frame ids and an empty timeline reports start==end (108000-108000), so timelines are now built from the imported clip and markers are anchored to the timeline start and range-checked. Verified on the 72-minute recording: 105 silence regions, 8.9% cut, 2.3s; vosilence_auto timeline carries 210 markers (105 Red CUT + 105 Green KEEP) spanning 108000-238311, earliest marker exactly at the timeline start. Decisions minted: AD-001 (detection ported from unsilence, renderer replaced), AD-002 (Resolve API paths and marker validation), AD-003 (speech-only with interview reserved).
- **2026-11-24T14:27** — Audit remediation (audit of 39a3384). MF1: `vosilence resolve` used to import the media and call `CreateTimelineFromClips`, which makes the new timeline current — the command hijacked the operator away from the timeline they were reviewing and left an uncut 4343s timeline behind. Rewrote `resolve` to route through the same in-place cut as `cut`; `apply_cut_plan_to_resolve` had zero source callers after that and was deleted, along with its test class and the `--timeline-name` / `--active` flags that only it honoured. `cmd_resolve` and `cmd_cut` now share `_add_cut_options`; a static guard asserts neither edit command reaches a timeline-building call. MF2: deleted `scripts/load_into_resolve.py`, an orphan that duplicated the build path and carried none of the four red-team guards. SF3: `render.py` defaulted to `audio_codec="aac"`, which Resolve on this host cannot read — import gives a timeline with no audio stream. Default is now `pcm_s16le`, the render CLI writes `.mov` by default, and a lossy codec emits a warning naming the problem. SF4: doc test counts said 83 / 13 live; truth is 193 tests, and with Resolve up the live ones run rather than skip. SF5: `Intervals.to_cut_plan` held a second copy of the cut-plan dict schema alongside `CutPlan.to_dict`; it now delegates to the plan authority, with an empty-interval guard so "nothing detected" reads as that instead of raising from a display path. SF7: no stale AD-004 claim remained in source. Suite: 193 passed, ruff clean, 0 skipped.
- **2026-11-24T15:50** — Autonomous pipeline run on the operator's fresh timeline exposed two real defects, both reproduced live and both fixed. (1) `vosilence resolve` marked in *source* time on a timeline it had just *cut*: marker positions drift by every earlier cut, so on the real 4343.7s recording 38 of 422 markers landed past the shortened timeline's end, were silently dropped, and the run reported "only 384 of 422 markers landed" and exited 1. The command now uses `markers_from_output_plan`, matching `cut`, which has always marked the edited timeline. (2) `output_cut_frames` emitted one boundary per *cut*, but a trailing cut that ends at the media's last frame has nothing after it: its boundary is the timeline's final frame, not a join. That produced 211 markers for 210 joins, with the extra marker at the timeline end reading like "the file ends here". `output_cut_frames` now skips a cut whose end is the media end, so markers equal `keeps - 1`. The old test asserted one marker per cut; it is corrected to the true invariant (one per join, and none at the timeline end). Verified end to end: 211 cuts, 439.7s removed, 3903.867s kept, 211 video + 211 audio clips, 0 gaps, 210/210 markers each sitting exactly on a clip start, 0 at the timeline end, exit 0. A second consecutive run produced an identical timeline (idempotent). 196 tests pass, ruff clean.

## 2026-11-25 — C4 b-roll and V-1 verifier (committed `25a2056`)

`broll.py` + `verify.py`. 228 tests pass, ruff clean.

### C4: what the live timeline proved

- **An absent video track needs `AddTrack`.** `AppendToTimeline` neither creates
  one nor errors -- it just doesn't place. That is the exact silent-failure shape
  L3 exists to catch, and it is invisible to a mock.
- **A placed count is not proof.** `place_broll` re-reads the track afterwards and
  raises if the count differs. Verified live: 2 cues at exact frames on V2, V1's
  211 clips untouched.
- **The `[None]` guard fires.** `AppendToTimeline` answers with a list that can be
  `[None]` when the media type is wrong. Left unchecked that is a silent no-op;
  now it is a loud failure. Proven by test and by live run.
- **`DeleteTrack` hangs.** A real finding -- cleanup after a b-roll test wedged
  Resolve's script bridge. Left the empty track, which is harmless, and noted in
  the code. Do not build anything that deletes tracks.

### V-1: the structural change the review asked for

The reviewer's sharpest point, and they were right: a mock cannot catch a silent
external-runtime contract violation, because a mock defines whatever method you
ask for. So the check does not live in the test suite -- it lives in the
execution path. Every cut now re-reads the timeline and asserts span, per-track
counts and gaps before returning success.

Verified on the live timeline: `verified=True` at 211 clips / 117116 frames /
0 gaps, and it correctly rejects both a wrong span and a wrong clip count.

### C-1: closed as not-doable, and that is the honest answer

Two attempts to source word timings, both failed for structural reasons:

1. **handy emits none.** Installed models (parakeet-tdt-0.6b-v2, qwen3-1.7b,
   granite-3.1-1b-a400m) return segments and no words. The `--word_timestamps`
   flag has no consumer in the entire package.
2. **handy deletes the disfluency.** Forced-aligning its own transcript cannot
   find "um", because handy already removed it. The reviewer spotted this from
   the code; the live run confirmed it (75 words from 79s, "um" absent).

The only measured source of word timings is openscript's `HinglishGgml` path
(Hinglish 34.68% WER, word SRT in the output directory). The handy source tree is
no longer on this host, so that path cannot be verified now.

**Decision: C-1 is out of scope until either** (a) openscript's HinglishGgml is
verified on a fresh clone, or (b) `openai-whisper` + `onnxruntime` are installed
for `whisper_align.py`. Neither is a code change; both are environment decisions
for the operator. Filler detection (C-2/C-3) is the honest scope without it.
