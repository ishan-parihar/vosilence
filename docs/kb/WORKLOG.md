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

## 2026-11-25 — the remaining gaps, executed in plan order

Plan: `docs/plans/remaining-gaps-2026-11-25.md`. Commits `f07522f`, `92773c8`,
`143f821`, `9221ad7`, `5a0b682`, `35d94b1`, `2a318b2`.

The gate was "only continue if gaps exist". They did, and the largest was not a
missing feature: filler detection, filler cuts and b-roll were all built earlier
this session and **none was reachable from the CLI**. Measured at the time: 6
subcommands, zero mentions of filler or b-roll, and `build_plan` takes no filler
argument, so `vosilence plan` could not emit a plan containing a filler cut.

### G5 — counts derived, not typed

`scripts/doc_counts.py` measures pytest's collected total, the module count and
the CLI command count, and rewrites `<!-- derived:key -->N<!-- -->` markers.
`--check` fails on drift and is registered as a genome emitter plus a
close-checklist item, so a typed count cannot come back.

Two real bugs found while writing it, both mine: the collect-only line is wrapped
in `=` rules so the first regex matched nothing and reported 0 tests; and an
optional closing group `(?P<close>-->)?` lets the engine skip the group, so the
match ended before the closer and a rewrite left a stray `-->`. Fixed with two
explicit patterns, closed form first, and a test that pins the regression.

Stale docs fixed: RUNBOOK said 193 tests (truth now 272), omitted
plan/cut/render, still described `resolve` as creating a timeline, and claimed no
multi-track support. ARCHITECTURE listed 5 of 16 modules. `AGENTS.md` pointed at
`docs/OUTLINE.md`, which did not exist.

### G2 — one marker authority

`export.py` held three marker functions; two had zero callers in `src/`, and
`resolve.py`'s docstring still pointed readers at one of the dead ones. Deleted
both. The agreement tests were retargeted rather than copied: the source-media
invariants do not transfer to the output function, so asserting them would have
meant asserting something false. Added a guard that the old functions stay
deleted.

### G3 — one definition of "verified"

`incut` had a span check plus three bespoke raises, and
`verify.assert_timeline_matches` had no caller anywhere. Now `incut` calls it and
translates the `RuntimeError` into `CutError`, so every problem is named at once.

### G1a — filler cuts from the CLI

`filler.parse_srt`, `filler.fillers_to_cuts`, `build.plan_from_reasons` (per-cut
reason, which `plan_from_cuts` cannot express), and `--filler-transcript` /
`--filler-word` on detect, resolve and plan. Off by default: which speech
categories are cuts is the operator's decision.

Verified on a generated 4s file with a 2s gap: silence-only 1 cut, with a
transcript 3 cuts, reasons distinct, tiling intact, and a filler inside the pause
merges to one cut rather than two.

### G1b — b-roll from the CLI

`vosilence broll PLAN --cues JSON`. Cue `at` is *source* seconds mapped through
`CutPlan.output_offset`, because b-roll lands on the timeline the cut produced;
multiplying by the frame rate would misplace every cue after the first cut.
Proven: source 5.0s with a 2s cut is frame 90, not 150.

Also extracted `cli._load_plan`, replacing three copies of the plan-file error
handling that render, cut and broll each had.

### G4 — an agent can chain unaided

`nextstep.py` emits `{"step", "commands": [{"argv", "why"}]}` on every `--json`.
Fields, not prose, so a caller runs the command without parsing anything. The
detail that matters: a **failed** cut points at `doctor`, not at `render`, so a
caller chaining blindly cannot render a timeline that was never cut.

`doctor.py` reports ffmpeg, Resolve, the plan, the active timeline and the
transcript in one pass, each with a remedy, and counts only *required* checks in
the verdict. `--plan` verifies the live timeline against the plan, which is the
only way to know the edit landed without cutting again.

### Found while running the suite

`place_broll` connected to Resolve before checking whether a timeline and media
pool had been injected, so a caller supplying everything the function uses still
needed Resolve running. That was a live defect in the C4 code from earlier this
session and it meant 9 of 11 b-roll tests could not run without Resolve. Fixed:
connect only for what was not supplied.

### State

259 passed, 13 skipped (Resolve is down; those are the live tests), ruff clean.
16 modules, 8 subcommands.

### Found by running the chain end to end: audio-only sources could never render

After wiring `nextstep` I ran the suggested chain exactly as an agent would, and
`vosilence render` failed on a WAV. `build_filter_graph` emitted a `[0:v]trim`
for every segment unconditionally, so on a file with no video stream ffmpeg
died with "Stream specifier ':v' ... matches no streams". Confirmed pre-existing
by stashing my changes and reproducing on the same file.

This matters more than it looks: the render path is the escape hatch for anyone
who does not have Resolve, and it was broken for every audio-only input. Fixed
by building the graph from the streams the file actually has, refusing a file
with neither, and keeping one concat input per segment (my first attempt appended
a second label and gave concat more inputs than segments -- caught immediately by
the video+audio render, which is why both paths are now tested).

Verified live: WAV renders to 2.4999s against a 2.5s plan, audio-only output
holds one audio stream; a generated video+audio file still renders with both
streams and verifies.

## 2026-11-25 — operationalization tested against the live 72-minute sample

Question: what operationalization is actually efficacious for an AI agent, and
does it work? Tested, not argued. Resolve was started, the real 4343.7s / 211-clip
/ 210-marker timeline was used, and a driver (`/tmp/vt/agent_driver.py`) was
written that reads **only** `next.commands[].argv` from `--json` and runs it. No
runbook, no source reading.

### Result: the chain completes from --json alone

```
[detect] exit=0   step: detected
[plan]   exit=0   step: planned, cuts: 211
[auto0]  exit=0   (cut: 211 segments, span 117116/117116, 210/210 markers)
[auto1]  exit=0   (b-roll: 1 clip on V2 at 1587, V1 untouched)
RESULT: chain completed from --json alone
```

Four defects fell out of running it, none of which any test caught:

1. **`doctor` reported OK while a check had FAILED.** `check_timeline` returned
   `required=False`, so a timeline that no longer matched the plan printed
   `FAIL timeline ... span is 117116, plan says 118667` and then `OK`, exit 0.
   That is the exact silent-success shape this project exists to prevent.
2. **Suggested argv dropped `--json`.** Step 2 went quiet, so a caller following
   the hints lost the machine-readable surface mid-chain and had to read a file.
3. **Suggested argv dropped the caller's flags.** `plan <file>` with no
   `--min-silence` re-detects with defaults: 211 cuts becomes 105 on this sample.
   The follow-up silently cut the wrong amount.
4. **B-roll was offered with no cues file.** Following it gave "cues file not
   found" and stopped the chain. A hint that cannot run is worse than no hint.

### What is efficacious, measured

| operationalization | result |
|---|---|
| prose runbook | an agent must read and interpret; the chain lived only there |
| `--json` with `next.argv` | agent ran detect -> plan -> cut -> b-roll unaided |
| exit codes | 0/1 carried the verdict correctly at every step |
| `doctor` | answered "is the environment ready" in one call, with remedies |

The load-bearing parts are: **fields not prose** (`argv` is runnable without
parsing), **the options ride along** (a hint that changes the meaning is a trap),
**the hint is gated on its inputs existing**, and **the verdict is required when
the question was asked**.

### Also fixed: three live tests asserted deleted semantics

They only passed while Resolve was down. The round-trip test asserted a marker at
`tl_start` (joins are one segment in) and named it CUT (the authority names it
JOIN); the spread test measured output frames against the source span, so it
measured its own fixture's cut fraction; two doctor tests asserted Resolve was
unavailable. All pinned or corrected.

281 passed, 1 skipped, Resolve up. ruff clean. New: `tests/test_agent_chain.py`.

## 2026-12-23 — `unsilence`: detect+plan+render as one command

Operator asked for a quick CLI path to unsilence any video/audio file without
DaVinci. The pieces already existed (`plan` writes the cut plan, `render`
encodes and verifies it); what was missing was the one-step door.

Added `vosilence unsilence <file>`: runs the shared `_build` detection path,
optionally writes the plan (`--plan-out`), renders via `render_plan`, and
reports through the same `_report_render` `render` now uses (encode args were
extracted to `_add_encode_args` so the two commands cannot drift). Default
output is `<stem>-unsilenced` next to the input — `.mov` unless the input is
already `.mov`/`.mp4`/`.mkv`; audio-only input lands in `.mov` with pcm_s16le,
which `build_filter_graph` already handles. `--dry-run` prints the plan
summary and filter graph without encoding.

413 passed, 4 skipped. ruff clean. Verified live on the Dec 20 LO1 .mov
(57.8 min, h264+pcm): detection ~40s, render in progress at close.

## 2026-12-23 (cont.) — render correctness: micro-cuts and frame-grid snapping

Found uncommitted in the tree from an earlier session; verified and committed
with the `unsilence` work. Two fixes, both measured on the Dec 6 LO1 render:

- `refine._drop_micro_cuts`: padding can leave silence remnants a few ms long
  (18 on the Dec 6 plan, down to 1ms). Below `_MIN_CUT_SEC` (0.07s, ~2 frames
  at 30fps) they are folded back into kept audio — a concat join costs more
  boundary rounding than the cut removes, and the splice can click. Only
  reason-less detected silence is eligible; filler/objective cuts survive.
- `render.build_filter_graph`: every trim boundary is snapped to the frame
  grid identically for video and audio. Video trim quantises to frames while
  atrim is sample-exact, so un-snapped spans differed by up to a frame per
  segment and concat padded the shorter stream — ~4ms of digital silence per
  join, ~1s over 216 joins. Keeps shorter than half a frame after snapping
  are dropped rather than rendered empty.
- `test_resolve.py`: dropped a redundant `fps=30` arg (the plan's own fps is
  the authority now that the `or 30` fallback is gone).
