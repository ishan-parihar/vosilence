# Outline plan: architecture gaps

Three categories, as asked. Every claim below was verified by running it on this
host today; the subagent fleet's findings are merged separately in
`my_audit.md`.

## Category 1 — bottlenecks

None that matters. Checked and rejected:

- `CutPlan.output_offset` is O(n) per call. Measured 0.02ms per cue, 0.8ms for
  50 b-roll cues on a 422-segment plan. Not worth optimising.
- ffmpeg detection on the 72-min file: 632ms. Not a bottleneck.
- faster-whisper at 300s in 57s (5x realtime) is the only heavy step, and it is
  optional. It is a cost the agent chooses explicitly.

**There is no performance bottleneck in this codebase worth a ticket.** I would
rather say that than manufacture work.

## Category 2 — fragmentation and redundancy

### F5. `cli.py main()` is two jobs fused

1214 lines, 22 functions. `main` is 286 lines: lines 933-1178 construct nine
subparsers, lines 1178-1210 dispatch through a nine-branch `if/elif`.

`_build`, `_plan_with_filler`, `_merge_cut_spans` and `_load_plan` are already
extracted, so the pattern exists and only the parser block is left inline.

Deletion test: extracting `_build_parser()` leaves `main` as parse-and-dispatch.
Complexity is named, not moved to callers.

**Fix:** `_build_parser() -> ArgumentParser`; a `COMMANDS` dict replacing the
`if/elif`.

### F3. `protected_keywords` has zero readers

`config.py:37` defines it; `config.py:50/59/78/105` populate it;
`tests/test_config.py` asserts it exists. No module in `src/` ever reads it.
Contrast `protected_ranges`, which `refine.py:40` genuinely consumes.

Consequence: the `interview` profile (AD-003, reserved) has exactly one
distinctive feature and it is inert, so the profile is a shell that would behave
identically to `speech` if activated.

**Fix (ponytail):** delete the field, its test assertions, and the doc claim.

### F4. `"version": 1` is stamped but never checked

`plan.py:234` writes it; `from_dict` ignores it. A future-schema plan loads as if
current. Either check it in `_load_plan` or delete the field.

### F6. `words --json` reports `method` on one branch only

`cli.py:782` sets `"method": "measured"`. The derived branch sets none, only an
`accuracy` sentence. `AGENT_INTERFACE.md:64` promises that `accuracy` "tells you
which", but it is prose whose wording differs by branch.

**Fix:** emit `method: "derived"` too, so a field is what was promised.

## Category 3 — integration gaps

### F2. `cut` and `broll` load a plan without validating it

`render.py:294` calls `plan.validate()` and refuses loudly. `cut` and `broll` go
through `cli.py:462 _load_plan` → `CutPlan.from_dict`, which does not validate,
and `incut.py` never calls it either.

Measured: `from_dict({'version': 99, ...})` accepts silently; a plan missing keys
loads with 0 segments; `validate()` reports "plan has no segments" but nothing on
the cut path calls it.

**Harm:** an agent can hand `cut` a malformed plan and it starts editing a live
timeline (AD-005, in place, unundoable) before discovering the plan is empty.

**Fix:** `_load_plan` calls `validate()` and refuses on problems, same contract
as `render`.

### F1. Frame arithmetic computed two ways

`round(seconds * fps)` in `plan.py:292`, `plan.py:357`, `incut.py:101`,
`broll.py:249`.

Measured on the real 72-min plan: the plan's reported `output_duration` is 117118
frames; the frames actually placed by `AppendToTimeline` sum to 117116. A 2-frame
discrepancy between the JSON an agent reads and the timeline it gets, with
nothing in the code explaining it.

Corrected after measuring: this does NOT corrupt marker placement (all 210 joins
land exactly on the marker frames) and does NOT corrupt cut verification
(`incut.expected_span_frames` deliberately sums rounded boundaries, matching what
is placed). The harm is the unexplained public discrepancy, not a wrong edit.

**Fix:** one `to_frames(seconds)` on CutPlan, and report the boundary-summed
total wherever a frame count is published.

## Category 4 — feature and operational upgrades

### F7. Topic-span cutting works in the library and is unreachable from the CLI

The stated goal is "Descript for AI agents": an agent asks for a topic span and
gets the right timestamps cut.

Verified: `build.plan_from_cuts(cuts, source_duration,
reason=Reason.OBJECTIVE)` builds a correct plan today. I ran it on the real plan:
spans `[(0,240),(480,4343.67)]` produced a 3-segment plan with
`Reason.OBJECTIVE` on both cuts.

But `Reason.OBJECTIVE` has no producer and no consumer in `src/`. The only two
reasons any CLI path emits are `SILENCE` (`cli.py:301`) and `FILLER`
(`cli.py:305`). `vosilence plan --help` has no topic or span flag. An agent that
wants "keep the four minutes about healing" must write Python and invert the
spans by hand.

This is the same shape as the G1 gap fixed earlier this week, still open for the
topic case. It is the single highest-value item because it is the actual product
claim.

Verified safe: the library already refuses bad input loudly. Overlapping spans →
"cut 200.000-480.000 overlaps the previous cut ending at 240.000". Out of range →
"falls outside the media [0, 4343.600]". A CLI seam inherits that for free.

**Fix:** a `--topic-spans JSON` flag on `plan` taking keep-spans; the CLI
computes the complement and calls `plan_from_reasons` with `Reason.OBJECTIVE`.
Reuse `build.plan_from_reasons` and `cli._merge_cut_spans`. No new module, no
config format, no plugin system.

### F8. `doctor` does not check the ASR path

`doctor` checks ffmpeg and resolve (`doctor.py:65`, 263). It does not report
whether faster-whisper is importable, so an agent cannot diagnose why
`--transcribe` refused without trying it.

**Fix:** one `check_asr()` sharing `asr.available()`, which already reports
without raising.

## Recommended order

1. **F2** — plan validation on `cut`/`broll`. Small, and it protects the one
   irreversible action from a malformed input.
2. **F7** — `--topic-spans`. This is the product claim; without it "Descript for
   AI agents" is not true.
3. **F6 + F8** — one field, one check. The agent-facing contract is the deliverable.
4. **F5** — split `main`. Lowest risk first is fine but this is the biggest
   diff, so it goes after the behaviour changes.
5. **F3 + F4** — pure deletion. Do last so the deletions do not conflict with F7
   touching the same files.