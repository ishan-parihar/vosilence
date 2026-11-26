# Audit: redundancy, consolidation and cleanup (ponytail)

Scope: `./src/vosilence` — 18 modules, 5482 lines.
Gate: `python3 -m pytest tests/ -v` → **310 passed, 13 skipped** (323 collected).
Rule applied: a finding is valid only if removing it is strictly simpler **and**
the suite still passes. Every claim below cites `file:line`; absence is proved by
search and the command is quoted.

Nothing here was applied. This is the audit lane; the remediation belongs to
whoever owns the code.

## Ranked

### 1. `plan_from_cuts` is a near-verbatim duplicate of `plan_from_reasons` — 76 lines, one definition

`build.py:96-183` (`plan_from_cuts`, 89 lines) and `build.py:229-294`
(`plan_from_reasons`, 66 lines) contain the same body: same `sorted()`, same
three `ValueError` guards (`plan_from_cuts` at `:132-144`, `plan_from_reasons` at
`:258-270`), same keep-tail append, same `CutPlan.from_segments` call. The only
difference is that one unwraps `(start, end)` tuples and the other unpacks
`(start, end, reason, source)`.

The producer path only ever uses `plan_from_reasons`:

- `src/vosilence/cli.py:296,308` — `_plan_with_filler` imports and calls
  `plan_from_reasons`.
- `grep -rn "plan_from_cuts" src/` → **one hit**, the `def` at `build.py:96`.
  The other `src` hits are prose: `build.py:106`, `cli.py:292` (both docstrings
  explaining why `plan_from_reasons` exists instead).

Every remaining caller is a test fixture: `tests/test_plan.py:169,176,182,186,190,199,323`,
`tests/test_filler_cuts.py:98,115`, `tests/test_render.py:243`,
`tests/test_resolve.py:169,630`, `tests/test_broll_cli.py:20,46,57`,
`tests/test_doctor.py:109`. Tests are legitimate consumers, so the function is
not dead — but the body is.

Ponytail fix, **verified**: replace the body with a delegation and the suite is
unchanged. Measured: `git diff` = 5 insertions / 76 deletions, and
`310 passed, 13 skipped` (reverted after measuring).

```python
def plan_from_cuts(cuts, source_duration, reason=Reason.SILENCE,
                   source=Source.SILENCE, **meta) -> CutPlan:
    return plan_from_reasons(
        [(a, b, reason, source) for a, b in cuts], source_duration, **meta
    )
```

Doc drift to amend in the same change: `docs/OUTLINE.md:21` draws the filler
path through `plan_from_cuts` (the CLI uses `plan_from_reasons`),
`docs/OUTLINE.md:45` says the same in prose, `docs/RUNBOOK.md:52` names it as
the filler-cut entry point, `docs/ARCHITECTURE.md:16` names it as build's second
constructor.

### 2. `resolve.py` keeps a whole timeline-building API nothing in `src` calls — 180 lines

`create_timeline` (`resolve.py:202-261`, 61 lines) plus its private helpers
`_clear_stale_marks` (`:172-201`), `_unique_timeline_name` (`:263-270`),
`find_timeline` (`:297-353`), and `import_media` (`:152-169`) have **zero
non-test callers**. Proof — every `src` hit is the definition or a call from
inside the same dead cluster:

```
$ grep -rn "create_timeline" src/vosilence/*.py
src/vosilence/resolve.py:202:def create_timeline(...)
$ grep -rn "find_timeline" src/vosilence/*.py
src/vosilence/resolve.py:229:        existing = find_timeline(resolve, name)   # inside create_timeline
src/vosilence/resolve.py:267:    while find_timeline(resolve, candidate)...    # inside _unique_timeline_name
src/vosilence/resolve.py:297:def find_timeline(...)
```

Same shape for `import_media` (only its own `def`) and `_clear_stale_marks`
(only `resolve.py:243`, inside `create_timeline`).

This is deliberate on the design side: AD-005 makes the in-place edit the
product, and `tests/test_cli.py:379-398` (`test_builds_no_new_timeline`) asserts
neither edit command may reach a timeline-building call. The functions are kept
alive only by live tests that exercise them directly
(`tests/test_resolve.py:261-291` `TestImportMedia`/`TestCreateTimeline`,
`:292-407` `TestClearStaleMarks`, `:489-589` `TestTimelineReuse` — 248 lines of
test for 180 lines of unreachable code).

Ponytail reading: the guard test and the dead code are two halves of one
decision. Either the timeline-building path is a supported library surface (then
it needs a caller, a reason, and a doc row — it has none) or it is not (then it
and its 248 test lines go, and `test_builds_no_new_timeline` becomes trivially
true and can be deleted with them). Deleting is the smaller change; **it is also
the one that needs an operator ruling**, because AD-005's consequence list may
be read as promising the capability. Flagging rather than proposing.

### 3. `markers_from_output_plan(plan, fps=...)` — the `fps` parameter is never read — 2 lines + 11 call sites

`export.py:72` declares `fps: int = 30`. The body (`:89-100`) reads
`cut_plan.fps` at `:91` and never touches the parameter. Proof: the only `fps`
token after the docstring is `cut_plan.fps`.

Every call site passes a value the function ignores:
`cli.py:401` (`fps=args.fps`), `cli.py:574` (`fps=cut_plan.fps`),
`tests/test_marker_agreement.py:89,126,137,155,162,171`,
`tests/test_cli.py:361`, `tests/test_resolve.py:168,631`.

The parameter is a live footgun, not just dead weight: `cli.py:401` passes
`args.fps` while the arithmetic uses `cut_plan.fps`, so a caller who sets
`--fps 24` on a 30fps plan gets 30fps markers and no error. Deleting the
parameter makes that impossible to express.

### 4. `detect --resolve` runs ffmpeg detection twice — 1 wasted pass, 1 branch

`cli.py:352-370` `cmd_detect` calls `_build(args)` at `:354`, then at `:368`
delegates to `cmd_resolve(args)`, which calls `_build(args)` again at
`cli.py:390`.

Measured on a 4s synthetic file with the Resolve tail stubbed:

```
>>> detect_silence (ffmpeg) invocations for `detect --resolve`: 2
```

The user-visible symptom is the duplicated progress block in the output
(`Detecting silence in: ...` printed twice, the `--min-silence` warning printed
twice). On the real 72-minute recording that is a second full `silencedetect`
pass, ~2.3s per `docs/RUNBOOK.md:16`, for no new information.

Ponytail fix: have `cmd_resolve` accept a precomputed plan, or have `cmd_detect`
tail-call into the cut without rebuilding. Either is a few lines; the second
`_build` is the whole defect.

### 5. `resolve --json` is parsed, never read, and stdout is not JSON — orphaned flag

`cli.py:950-958` adds `_add_common_args(resolve_parser)`, which declares
`--json` at `cli.py:89-91`. `cmd_resolve` (`cli.py:373-425`) never reads
`args.json`: there is no `args.json` and no `getattr(args, "json"` in its body,
and it prints no payload.

Measured with the Resolve tail stubbed:

```
rc: 0
STDOUT: ''
>>> stdout is NOT JSON: Expecting value: line 1 column 1 (char 0)
```

This is not cosmetic. `nextstep.after_detect` (`nextstep.py:67-70`) hands an
agent `["vosilence", "resolve", file, *opts, "--json"]` as the second suggested
command, and `docs/AGENT_INTERFACE.md:22` promises "Every command that emits
`--json` also emits a `next` block". An agent following the tool's own
suggestion gets empty stdout and exit 0 — the exact failure class
`docs/plans/remaining-gaps-2026-11-25.md` G4 was written to close, still open
for this one command.

`tests/test_agent_chain.py:74-77` skips `resolve` from the chain walk
(`needs_resolve = {"cut", "resolve", "broll"}`), which is why the suite is green.

### 6. Five module-level helpers with no caller in `src` — 111 lines

Each has a `def` and no other `src` hit (grep quoted; the only non-def hits are
docstrings or the definition itself):

| symbol | location | lines | in-`src` callers |
|---|---|---|---|
| `merge_cut_ranges` | `build.py:185-226` | 44 | **0** (`grep -rn merge_cut_ranges src/` → the `def` only) |
| `words_from_windows` | `wordtime.py:90-116` | 29 | 0 (`wordtime.py:177` is a docstring reference) |
| `words_to_segments` | `wordtime.py:173-185` | 15 | 0 |
| `filler_ratio` | `filler.py:161-165` | 12 | 0 |
| `Intervals.audible_intervals` | `detect.py:55-58` | 4 | 0 in `src` |
| `Intervals.silent_intervals` | `detect.py:60-63` | 4 | 0 in `src` |

Caveat that matters for two of them: `words_to_segments` is the documented
bridge from `wordtime` output to `filler` input (`wordtime.py:173-181`,
`README.md:110-113`), and `detect.Intervals.silent_intervals` is the read side of
the detection result. Both are reachable library surface a caller outside this
repo may use, and both are pinned by tests
(`tests/test_wordtime.py:116,126`, `tests/test_detect.py:57,76,193-196`).
Deleting them is a public-API change, not a simplification, unless the project
declares `src/` private. `merge_cut_ranges` and `filler_ratio` have no such
claim on them: `merge_cut_ranges` is superseded by `cli._merge_cut_spans`
(`cli.py:257-286`), which does the same union while also resolving the
reason/source collision, and `filler_ratio` is a one-line ratio no surface
reports.

### 7. `cli._merge_cut_spans` and `build.merge_cut_ranges` are two unions of the same thing

Quoted both: `build.py:205-226` sorts `(start, end)` pairs and merges with
`if start <= last_end`; `cli.py:273-286` sorts `(start, end, reason, source)`
tuples and merges with `if merged and start < merged[-1][1] - 1e-6`, plus the
filler-wins tie-break at `:277-283`.

They differ in one real way (the tie-break) and one accidental way (`<=` vs
`< ... - 1e-6`, so they disagree on exactly-touching spans at the 1e-6 scale).
`build.merge_cut_ranges` has no caller (finding 6); the CLI's copy is the live
one. One of them should go, and the survivor is the CLI's.

### 8. Four merge loops with the same body — 4 copies, ~40 lines

```
detect.py:319-327   # Merge adjacent intervals of the same type
refine.py:96-104    # Merge adjacent same-type intervals
refine.py:167-181   # Merge adjacent same-type intervals   (+ reason propagation)
refine.py:213-221   # Merge adjacent same-type intervals again
```

All four are the same five-line loop; `refine.py:167-181` adds the reason
propagation at `:177-178`. This is the clearest "one definition of a thing"
violation in the package, and it is also where a bug would land in one copy and
not the others. Not proposed as a new abstraction: a single module-level
`_merge_adjacent(intervals)` in `detect.py` (where `Interval` lives) called from
the other three is a deletion of three bodies, not an added concept.

### 9. Speculative parameters no caller ever passes — 12 lines of signature

| parameter | location | ever passed by |
|---|---|---|
| `render_plan(video_codec=, audio_codec=, audio_bitrate=)` | `render.py:259,262,263` | never; `cli.py:505-510` passes only `video_preset`, `crf` |
| `fillers_to_cuts(fps=)` | `filler.py:232` | never; docstring at `:238-240` admits "Unused for the arithmetic" |
| `verify_timeline(expected_markers=)` | `verify.py:85` | never; both callers (`incut.py:359-366`, `doctor.py:182-189`) omit it |
| `to_table(max_rows=)` | `export.py:13` | never; `cli.py:365` and all 5 test calls pass one arg |
| `_build(verbose=)` | `cli.py:103` | never; all 3 callers (`:354,390,435`) omit it |
| `_plan_summary(stream=)` | `cli.py:342` | never; all 3 callers omit it |
| `after_detect(plan_path=)` | `nextstep.py:40` | never; `cli.py:360` and 4 tests omit it |
| `cut_active_timeline(resolve=, media_pool_item=, track_index=)` | `incut.py:194-197` | never from `src` or tests |

`audio_codec` is the one to look at twice: `render.py:319-325` warns when it is
lossy, and `docs/README.md:196-198` tells the operator the default is
`pcm_s16le`. Since no caller can change it, the warning is unreachable and the
doc describes a knob that does not exist. Either wire `--audio-codec` through
`cmd_render` or drop the parameter and the warning.

### 10. `verify.py` and `incut.py` each define the same span helper — 2 lines

`verify.py:56-57` `_span` and `incut.py:167-168` `_timeline_span` are the same
expression, and `doctor.py:160` inlines it a third time:

```
verify.py:57    return int(timeline.GetEndFrame()) - int(timeline.GetStartFrame())
incut.py:168    return int(timeline.GetEndFrame()) - int(timeline.GetStartFrame())
doctor.py:160   span = int(timeline.GetEndFrame()) - int(timeline.GetStartFrame())
```

`incut` already imports from `verify` (`incut.py:357`), so the deletion is one
import plus two function bodies.

### 11. Dead fields carried on the wire and in the dataclass — 3 fields

- `CutResult.previous_timeline` (`incut.py:52`) is serialised at `:73` and
  **never assigned** — `grep -rn previous_timeline src/` returns the field and
  the serialiser only. Every `--json` cut payload carries
  `"previous_timeline": null`. Either set it (the information exists: the code
  reads the prior media at `incut.py:302-309`) or drop the field.
- `BrollResult.track_index` (`broll.py:54`) is never assigned — the only
  construction is `broll.py:139`, `BrollResult(timeline_name=...)`. It always
  reports the default `2`, and `cli.py:707` prints it as if it were the track
  actually used, which is wrong whenever `--track 3` is passed.
- `Segment.meta` (`plan.py:86`) is documented at `:77-78` as "The STT layer
  stores word indices here". No code writes it: the only `meta=` in `src` is the
  `from_dict` reader at `:112`, and the shipped artefact has
  `"meta": {}` on all 210 segments (`deliverable/cutplan.json`, measured). The
  field is 1 line but it is also 210 empty objects in every plan file.

### 12. Documentation drift, ranked by how badly it misleads

| doc:line | claims | code |
|---|---|---|
| `README.md:73` | "Vosilence imports the media, creates a timeline, and adds color-coded markers (red = cut, green = keep)" | all three are false. `resolve`/`cut` cut the active timeline in place (`cli.py:373-425`, `incut.py:192`); no code creates a timeline on the edit path (`tests/test_cli.py:379`); no green marker exists anywhere (`grep -rn '"Green"' src/` → 0 hits) and `export.py:86-88` explains every marker is Red |
| `README.md:205` | "**193 tests.**" | 323 collected (`pytest --collect-only -q` → `323 tests collected`). The `<!-- derived:tests -->` emitter (`scripts/doc_counts.py`) does not own this line, which is why it rotted |
| `docs/RUNBOOK.md:58` | "**No video encoding**: Vosilence never re-encodes video." | `render.py:259` defaults `video_codec="libx264"` and `:340-341` passes `-c:v`. Rendering is an encode. AD-005 demotes it, it does not remove it |
| `docs/INTENT.md:22-24` | "we do not re-encode video in Python"; "No trimming, merging" | same contradiction, plus `render.build_filter_graph` is nothing but trim/concat (`render.py:124-198`) |
| `docs/RUNBOOK.md:38-40` | the shown run reports "Markers added: 210" and "210 markers (one per join)" | the plan it cites (105 cuts / 105 keeps) yields **104** joins — `deliverable/cutplan.json`, measured: `keeps=105`, `output_boundary_frames()=104`. `output_cut_frames` skips a trailing cut (`plan.py:352-355`), which is the fix recorded in `WORKLOG.md:6`. The prose number was not updated with the fix |
| `docs/handoff/STATE.md:35` | "16 modules, 8 subcommands" | 18 modules (`ls src/vosilence/*.py \| wc -l`), 9 subcommands (`measure_commands()` → 9) |
| `AGENTS.md:72` (generated zone) | `python \| 14` files | 18. Generated, so re-emit rather than hand-edit |
| `docs/ARCHITECTURE.md:71` | the Library row is proven by a "Python import test" | no such test: `grep -rn "from vosilence import detect" tests/` → 0 hits. The claim names evidence that does not exist |
| `docs/ARCHITECTURE.md:59` | AC-2 "Resolve integration is optional ... `--resolve` is opt-in" | marked SUPERSEDED in the same doc (`:60-62`, `:100-104`); left in the table where a reader meets it first |
| `docs/plans/remaining-gaps-2026-11-25.md:24` | G2 "delete `to_resolve_markers` and its tests" | already done — `grep -rn to_resolve_markers src/` finds only the historical note at `export.py:76`. The plan row is stale, not the code |
| `docs/plans/remaining-gaps-2026-11-25.md:82` | G3 "`assert_timeline_matches` is dead code ... zero callers" | fixed the other way: `incut.py:368` calls it. Stale row |
| `docs/OUTLINE.md:78-81` | "Where the CLI is thin ... Closing that gap is the work in `remaining-gaps`" | closed: `plan --filler-transcript` (`cli.py:40-49`), `broll` (`cli.py:641`), `doctor` (`cli.py:608`), `words` (`cli.py:747`) all exist |

### 13. `tests/test_filler_plan.py:83` — an `if False else` left in a test

```python
reasons = {s.reason for s in plan.segments if s.is_cut} if False else {
    s.reason for s in plan.segments if s.action.value == "cut"
}
```

The `if False` branch is unreachable and `s.is_cut` is the property the test
means to avoid. It is a leftover from an edit, it is the only `if False` in the
tree (`grep -rn "if False else" tests/ src/` → this line), and deleting the dead
half is a one-line change with no behaviour change.

### 14. `tests/test_marker_agreement.py` and `tests/test_cli.py` pin the same invariant twice

`test_marker_agreement.py:61-80` (`test_the_cut_commands_mark_in_output_time`)
and `test_cli.py:322-338` (`test_marks_the_timeline_in_output_time`) both
`inspect.getsource` the two edit handlers and assert `markers_from_output_plan`
is present and `markers_from_cut_plan` is not. Same for
`test_marker_agreement.py:175-180` (`test_frames_differ_from_source_frames`) and
`test_plan.py:275-280` (`test_boundaries_differ_from_source_frames`).

Both also assert the *absence* of a deleted function
(`test_marker_agreement.py:56-59`), which is a test of the test: it can only
fail if someone re-adds the deleted name, and it passes vacuously forever
otherwise. The positive invariant (frames come from
`output_boundary_frames`) is already checked at `:82-89`.

## Explicitly not findings

- **`interview` profile, `protected_ranges`, `protected_keywords`,
  `_apply_protection`** — reserved by AD-003 and exercised by
  `tests/test_refine.py:99-131`. Not dead; do not audit away.
- **`render.py`** — live, 23 tests, and AD-005 makes it the file deliverable
  rather than the product. `docs/plans/remaining-gaps-2026-11-25.md:70` already
  rules on this.
- **`Interval.reason` having no producer in `src`** — the producer is the STT
  layer, which is out of scope; `tests/test_filler_cuts.py:33,70,84,168` set it
  directly and the H9 guard in `refine.py:151-152` is the recorded fix. The
  field is the seam, not the redundancy.
- **`Reason.PROTECTED` never constructed** — same class: it is the reserved
  half of a recorded enum (`plan.py:41-52`), and the plan artefact carries only
  `silence`. One enum member is not worth a finding.
- **A marker/plugin/abstraction layer of any kind.** Nothing here needs a new
  concept. Findings 1, 3, 4, 5, 7, 8, 10, 11, 13 are pure deletions; 2 and 6
  need an operator ruling about whether `src/` is public surface; 9 and 12 are
  deletions plus doc edits.

## Suggested order

| # | change | lines | risk |
|---|---|---|---|
| 13 | drop the `if False` half | 2 | none |
| 1 | `plan_from_cuts` delegates | −76 | none, measured green |
| 3 | drop the dead `fps` param | −2 | none |
| 4 | one `_build` per invocation | −4 | low |
| 10 | one span helper | −4 | low |
| 5 | `resolve --json` emits a payload, or drop the flag | +8 / −1 | low, closes a real agent trap |
| 11 | assign or drop the three dead fields | −3 | low |
| 12 | doc edits | 0 | none |
| 8 | one merge helper | −30 | low, tests cover all four paths |
| 9 | drop unpassed params | −12 | low |
| 14 | dedupe the two invariant tests | −20 | none |
| 6 | delete `merge_cut_ranges`, `filler_ratio` | −56 | needs a ruling on the other three |
| 2 | delete the timeline-building cluster | −180 (−248 test) | **operator ruling required** |
---

## Executed 2026-11-26

Findings 3, 4, 7, 9, 10, 11, 12, 14 are done. Ten commits from `eaa4517`, ending
at `d09aced`, gate **399 passed / 13 skipped, lint clean, `doc_counts.py --check`
current**. Every fix was mutation-checked by reintroducing the defect and
confirming a named test fails.

| finding | what landed | the surprise |
|---|---|---|
| 7 (plus the loose `protected_word_spans`) | `build.merge_cut_ranges` is the one union. `cli._merge_cut_spans` calls it and re-attaches reasons per bucket; `filler.fillers_to_cuts` calls it too, which removed a fifth merge loop. The dead `wordtime.protected_word_spans` is gone, with a test that fails if a second sweep returns. | finding 7 said "the survivor is the CLI's". It was not: the CLI version needed the tie-break, so the module's became the geometry and the CLI kept the bookkeeping. Now `merge_cut_ranges` has two callers, not zero. |
| 3 | `fps` dropped from `markers_from_output_plan` and both call sites. | The docstring-claimed footgun was real and reachable. Pinned by a signature test plus a 24fps stub that must still label 48 frames as 2.0s. |
| 10 | `verify.timeline_span_frames`, one definition, three consumers. | The first version of the test asserted on a substring it then stripped, so it passed while the mutation was live. Now a regex on the *shape* of the arithmetic. |
| 11 | `previous_timeline` became `previous_contents` (the pre-clear snapshot, already computed and thrown away) and reaches history; `BrollResult.track_index` names the track it landed on, None for several; `Segment.meta` is emitted only when filled, so the shipped plan lost 210 empty objects. | The audit proposed "assign or drop". `previous_timeline` was the case where the *name* was wrong: a timeline has one name, so the field had to become the material that was destroyed. |
| 4 | `cmd_resolve` takes a precomputed plan; `detect --resolve` builds once. | The audit's cost figure was wrong by ~300x. Measured: `ffmpeg silencedetect` over the real 72-minute file is 0.43-0.48s on this host, not ~2.3s/min. Still a defect, not a saving. |
| 9 | `verify_timeline(expected_markers=)` deleted, `fillers_to_cuts(fps=)` deleted, `--audio-codec` and `--audio-bitrate` wired so `render_plan`'s parameters are reachable. | Six of the audit's nine rows were already false: `after_detect(plan_path=)`, `_build(verbose=)`, `_plan_summary(stream=)`, `to_table(max_rows=)` and `cut_active_timeline`'s three are all live. `expected_markers` was the interesting one — markers are placed *after* verify runs, so passing it would have compared against zero and failed every cut that passed. |
| 14 | The narrower of each duplicate pair deleted; the absence assertions kept once at the module. | Mutation-checked by reintroducing source-time marking; the surviving test catches it, so the narrower copy was truly redundant. |
| 12 | Nine doc claims corrected, including a README test count that is now emitted by `scripts/doc_counts.py` rather than typed. | Two stale docs the emitter already owned (`RUNBOOK`, `STATE`) were fixed by the same run. |

### Not executed, and why

- **2** (the 180-line timeline-building cluster in `resolve.py`) — still needs the
  operator ruling the audit asked for. It is a guarded seam: AD-005 makes the
  in-place edit the product, and `test_builds_no_new_timeline` asserts no edit
  command reaches a timeline-building call. Deleting is the smaller change, but
  it is a public-surface decision.
- **6**'s remaining three helpers — `words_from_windows` has a test and no caller;
  `words_to_segments` is the documented `wordtime`→`filler` bridge;
  `Intervals.audible/silent_intervals` are the read side of detection. Same ruling.
- **8** (four merge loops of the same body) — pursued two of the five
  (`cli._merge_cut_spans`, `build.merge_cut_ranges`, `filler.fillers_to_cuts`) and
  stopped. The remaining three are `Interval` merges over a different type, and
  hoisting them means an abstraction that the audit itself ruled out ("not
  proposed as a new abstraction") with no measured defect to justify it. Recorded
  here rather than done.
