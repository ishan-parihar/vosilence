# My own audit findings — verified by running, not by reading

Each of these I confirmed on the host today. The subagent fleet findings will be
merged into the outline-plan separately; this file is the evidence I personally
stand behind.

## F1. The plan's frame arithmetic is computed two different ways

`round(seconds * fps)` appears in 4 modules:

- `plan.py:292` — `round(s.start * self.fps), round(s.end * self.fps)` (cut frames)
- `plan.py:357` — `position += round(seg.end * fps) - round(seg.start * fps)`
- `incut.py:101` — `round(seg.start * fps), round(seg.end * fps)`
- `broll.py:249` — `round(output_seconds * fps)`

**Measured on the real 72-min plan** (`/tmp/vt/cutplan.json`, fps 30, 422
segments, 211 keeps): 51 of 211 keep segments disagree by >= 1 frame between
`round(e*fps)-round(s*fps)` and `round((e-s)*fps)`. Total frame count differs by
3. Randomised check: 25% of boundaries diverge.

**Harm (corrected after measuring):** the divergence is real but bounded. It does NOT corrupt marker placement: on the real plan, all 210 joins land at exactly the marker frames (59, 143, 195...). It does NOT corrupt the cut verification: `incut.expected_span_frames` (incut.py:157) deliberately sums rounded boundaries and agrees with what AppendToTimeline places. And render's tolerance (render.py:35) already scales one frame per boundary precisely for this reason.

What it does do is make the plan's *reported* `output_duration` (117118 frames) disagree with the frames actually placed (117116) by 2. That is a 2-frame discrepancy between the JSON the agent reads and the timeline it gets, on a 422-segment plan. An operator comparing the two has no code that explains it.

**Fix:** one `to_frames(seconds)` on CutPlan, used by all five sites, and report the boundary-summed total wherever a frame count is published.

## F2. `cut` and `broll` load a plan without validating it

`render.py:294` calls `plan.validate()`. `cut` and `broll` go through
`cli.py:462 _load_plan` → `CutPlan.from_dict`, which does not validate.

**Measured:** `CutPlan.from_dict({'version': 99, ...})` accepts a future
version silently. `from_dict({...})` with missing keys loads with 0 segments.
`validate()` reports "plan has no segments", but nothing calls it on the cut path.

**Harm:** an agent can hand `cut` a malformed plan and it will start editing a
live timeline before discovering the plan is empty.

**Fix:** `_load_plan` calls `validate()` and refuses on problems, same refuse-loud
contract as `render`.

## F3. `protected_keywords` has zero readers

`config.py:37` defines the field, `config.py:50/59/78/105` populate it, and
`tests/test_config.py` asserts it exists. No module in `src/` ever reads it.

`grep -rn protected_keywords --include=*.py .` → config.py and test_config.py
only. Compare `protected_ranges`, which `refine.py:40` genuinely consumes.

**Harm:** the `interview` profile is reserved (AD-003) and its only distinctive
feature is a field nothing reads, so the profile is a shell that would behave
identically to `speech` if it were activated. That is worse than not having it.

**Fix (ponytail):** delete the field, its test assertions, and the doc claim. If
topic protection is wanted, it should arrive as `Reason.PROTECTED` + a keyword
matcher in one change, not as a config field that has never been wired.

## F4. `"version": 1` is stamped but never checked

`plan.py:234` writes it. `from_dict` ignores it. A plan from a future schema
loads as if it were current.

**Fix:** either check it in `_load_plan` (fail on a version this build does not
know) or delete the field. Stamping an unchecked version is the worst of the two:
it implies compatibility that is not enforced.

## F5. cli.py `main()` is two jobs fused: it builds the parser, then dispatches

286 lines. Lines 926-1178 construct nine subparsers; lines 1178-1210 dispatch
through a nine-branch `if/elif`. `_build` (103), `_plan_with_filler` (318),
`_merge_cut_spans` (~347) and `_load_plan` (462) are already extracted, so the
extraction pattern exists — the parser construction is simply the last big block
left inline.

**Deletion test:** extracting `_build_parser()` removes ~250 lines from `main`,
leaving it a dispatch table. Complexity is not moved to callers, it is named.

**Fix:** `def _build_parser() -> ArgumentParser` plus a `COMMANDS` dict mapping
name to handler, replacing the `if/elif` chain.

## Not a problem (checked, no action)

- `_build()` is genuinely the single detection path — `detect`, `plan`,
  `resolve` all call it (`cli.py:354/390/435`), `render` loads a plan file.
  No fragmentation here.
- `output_offset` is O(n) per call; measured 0.02ms per cue, 0.8ms for 50 cues.
  Not a bottleneck, do not optimise.
- No orphaned CLI flags: all 38 `--flag` names are read by their handler.
- `frames_for_cues` is a proper single-authority helper on `output_offset`.
## F6. `words --json` reports `method` on one branch only

`cli.py:782` sets `"method": "measured"`. The derived path sets no `method` at
all, only an `accuracy` sentence.

**Measured:** the derived run emits keys `accuracy, anchored, count, duration,
next, out, speech_windows, words` — no `method`. An agent that reads
`method` to decide whether timings are trustworthy gets `undefined`, which
falsifies to `derived` in most languages but is not stated.

**Harm:** the AGENT_INTERFACE.md contract says "`accuracy` in the JSON tells you
which". It does not: `accuracy` is prose whose wording differs by branch. A
field is what was promised.

**Fix:** emit `method: "derived"` on the derived path, and a
`probability` field consistently (present on measured words, absent on derived).

## F7. Topic-span cutting works in the library and is unreachable from the CLI

This is the same shape as the earlier G1 finding, still open for the topic case.

**Verified:** `build.plan_from_cuts(cuts, source_duration,
reason=Reason.OBJECTIVE)` builds a correct plan today. I ran it on the real
72-min plan: spans [(0,240),(480,4343.67)] produced a 3-segment plan with
`Reason.OBJECTIVE` on both cuts.

**But:** `Reason.OBJECTIVE` has no producer and no consumer in `src/`. The only
two reasons any CLI path emits are `SILENCE` (cli.py:301) and `FILLER`
(cli.py:305). `vosilence plan --help` has no topic or span flag. An agent that
wants "keep the 4 minutes about healing" must write Python and invert the spans
to the complement by hand.

**Verified safe:** the library already refuses bad input loudly. Overlapping
topic spans -> "cut 200.000-480.000 overlaps the previous cut ending at
240.000". Out of range -> "falls outside the media [0, 4343.600]". Both
ValueError with the numbers, so a CLI seam would inherit validation for free.

**Fix:** a `--topic-spans JSON` flag on `plan` taking keep-spans; the CLI
computes the complement and calls `plan_from_reasons` with
`Reason.OBJECTIVE`. No new module, no config format. Reuse:
`build.plan_from_reasons`, `cli._merge_cut_spans`.

## F9. `validate()` does not check fps; a zero-fps plan passes and does nothing

**Measured:** `CutPlan.from_dict({... 'fps': 0})` → `validate()` returns `[]`
(no problems) while `cut_frames()` returns `[]`. So a plan with fps 0 is
"valid" and produces zero markers, zero frames, and an empty edit.

`render.py:36` has `fps = plan.fps or 30`, the single occurrence of that pattern,
so render would silently run at a different rate than the plan claims. `cut`
would place nothing.

**Fix:** `validate()` returns "fps must be positive" when `self.fps <= 0`, and
`_load_plan` (F2) refuses on it. Delete the `or 30` fallback in render: it is
only reachable via an invalid plan.
