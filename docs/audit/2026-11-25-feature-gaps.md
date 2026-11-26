# Feature and operational audit — `src/vosilence`

Baseline: `git rev-parse HEAD` = `8809ee7` (feat measured word timings + fixes
for holey plans and the words->plan hint). Gate: `python3 -m pytest tests/ -q` →
**318 passed, 13 skipped**.

Note on scope: the coordinator's lane was feature/operational upgrades for the
"Descript for an AI agent" goal. A parallel session is landing redundancy
cleanup (see `docs/audit/2026-11-25-redundancy-cleanup.md`) and committed two
fixes while this audit ran — `922ee38` (words->plan hint now runnable) and
`8809ee7` (cut/broll/render --dry-run now refuse a non-tiling plan). Those two
of my findings were therefore re-verified below as *residual*, not open.
Everything else is open at HEAD.

Ranking is value x smallness. "S" is ~1 file and <20 lines; "M" touches two
modules.

---

## 1. Topic cutting works, and then the next step silently undoes it

`--topic-spans` landed at HEAD (`src/vosilence/cli.py:41`) and it works. A
keep-span list is inverted to cut spans and routed through `plan_from_reasons`
(`cli.py:324-339`, `_topic_cuts` at `cli.py:347-386`). Measured end to end:

```
$ echo '{"spans": [[0.5, 2.0]]}' > sp.json
$ vosilence plan m.wav --topic-spans sp.json -o ts.json --json
cut  objective speech 0.0 -> 0.5
keep silence  speech 0.5 -> 2.0
cut  objective speech 2.0 -> 4.0
```

So the schema question in the brief is answered: `Reason.OBJECTIVE` is reachable
and an agent *can* cut by meaning. The guard is also right — an empty or
inverted span is refused loudly rather than clamped (`cli.py:377-384`), because
`(30, 20)` would silently keep the opposite of what was asked.

**The defect is that the decision does not survive the chain.**
`_detection_options` (`cli.py:218-241`) builds the argv the `next` block carries,
and it never looks at `topic_spans`. Measured, following `next.argv` verbatim
after a topic detect:

```
$ vosilence detect m.wav --topic-spans sp.json --json      # -> next.argv
$ vosilence plan m.wav --fps 30 -o cutplan.json --json     # run it verbatim
cuts: 1, kept: 3.55
$ python -c "..."  # reasons in the resulting plan
  {'silence'}
```

The follow-up plan is a *silence-only* plan. An agent that asks for a topic cut,
follows the exact command vosilence offered, and then runs `cut` gets a 3.55s
silence edit instead of a 1.5s topic cut — and every exit code says 0. This is
the same class of bug the module already guards elsewhere: `_detection_options`
carries `--min-silence` through precisely because dropping it silently changes
the amount cut (`cli.py:202-207`). `--topic-spans` is a bigger decision and it
is the one flag not carried.

Fix: one entry in `_detection_options`, next to the `filler_transcript` one at
`cli.py:236-237`:

```python
if getattr(args, "topic_spans", None) is not None:
    opts += ["--topic-spans", str(args.topic_spans)]
```

3 lines, one file, and it closes the loop on the feature that otherwise works.

**Residual, separately.** The `words` -> `plan` hint is still wrong on the
*derived* path. `922ee38` made the hint name a media file as `plan`'s positional
(`src/vosilence/nextstep.py:190`), which is right for `--transcribe`. The derived
path has no media, so `cli.py:1016-1019` passes `transcript_path` instead:

```
$ vosilence words --transcript t.txt --silences sil.json --duration 3 \
    --out w.json --json        # then run next.argv verbatim
argv: ['vosilence', 'plan', 't.txt', '--filler-transcript', 'w.json', '--json']
Error: ffmpeg failed with exit code 183 on t.txt
```

`tests/test_agent_chain.py:161` asserts the hint never names the *transcript* as
media, and the derived branch then passes the transcript anyway. Fix: give
`after_words` an explicit `media` and have the derived branch either take
`--media` as a `words` flag or emit no positional and say why.

## 2. A clip that stops mid-timeline is reported as verified

This is the verification gap that matters most, because it is the one the docs
reserve the strongest language for ("`verified` is always checked against the
artefact, never the plan", `docs/AGENT_INTERFACE.md:63`).

`verify.py` checks span, per-track counts and gaps, but **not the last clip's
end frame against the timeline end**. Measured on a fake timeline whose last
clip ends 3 frames short:

```
video track 1 holds 2 clips, plan places 2
report.verified == True
```

The gap between clips is caught (`verify.py:64-77`), so a hole *between* items is
loud. A truncation *after* the last item is not. On a 70-minute recording with a
truncated render that is the last clip missing, and the run reports success.

Fix: one more check in `verify_timeline` — `max(item.GetEnd()) == GetEndFrame()`.
5 lines, and `assert_timeline_matches` already raises on any `problems` entry.

## 3. `cut` on a timeline holding different media clears it before it can refuse

`incut.cut_active_timeline` clears tracks first (`cli.py`-side order is fine, but
`src/vosilence/incut.py:318`) and only then appends. The R2 guard
(`incut.py:299-316`) runs *before* the clear, which is correct — but there is a
narrower hole: the guard compares `File Path` and, when Resolve reports one, the
frame count (`incut.py:438-479`). `media_item_frames` returns `None` when Resolve
reports nothing, and the whole length check is skipped
(`incut.py:473`: `if frames is not None`). Same for `timeline_fps`
(`incut.py:423-435`), which returns `None` and disables the R4 rate gate
entirely (`incut.py:275`). Measured both are reachable: the guards are only as strong as two
`GetClipProperty` calls and one `GetSetting` that any Resolve build may decline.

`cli.py:332-339` `--replace` is the documented override. The fix is not a new
flag: when either guard is *skipped* rather than passed, `CutResult.warnings`
should say which guard did not run, so an unattended agent knows the edit went
in unverified. Right now an unverifiable cut is indistinguishable from a clean
one in the JSON (`incut.py:70-83`).

## 4. Operator markers on a replaced timeline are destroyed with no warning

`clear_markers` (`src/vosilence/resolve.py:273-294`) runs on every cut to make
re-runs idempotent (R3). It is correct for the CLI's own markers. It cannot
distinguish them from the human's.

Measured, with a fake timeline carrying two operator markers and media matching
the plan: `verified: True`, `markers_added: 0`, and the operator's two markers
are gone. Nothing in `CutResult.warnings` mentions it.

Fix: count the markers before clearing, and if any survive to the report as
"removed 2 pre-existing marker(s) that were not this run's", with a `--keep-markers`
escape. Small, and it is the difference between "idempotent" and "destroyed
someone's annotations".

## 5. A mid-`AppendToTimeline` failure leaves the timeline empty, with no undo

`_clear_timeline` empties tracks 1-8 (`incut.py:176-189`) then
`pool.AppendToTimeline` (`incut.py:323`). If that call raises — the bridge
restarting, a modal dialog, Resolve being killed — the exception propagates out
of `cmd_cut`/`cmd_resolve`, and the timeline is left **empty**. The operator's
work is not in a file, not in undo history that the tool can reach, and `cut` has
no way to put it back. The runbook's "re-running is idempotent"
(`docs/RUNBOOK.md:21`) is true only when the run *completes*.

Fix that respects the in-place constraint: snapshot the pre-clear item list
(media path, track, start, end — the same four fields `verify.py` already reads)
into the `CutResult`, and write it to the plan file or a sidecar when the append
throws. That is the minimum an unattended agent needs to recover. Larger, and
worth naming as a real gap: the Resolve API has `MediaPool.DeleteTimelines`
(`docs/RESOLVE_API.md:54`) but nothing that duplicates one, so a true backup
timeline is not available through this bridge.

## 6. `doctor --transcript` alone is silently ignored

`doctor.run` gates the transcript check behind a plan:

```
if plan_path is not None:
    report.checks.append(check_plan(plan_path))
    report.checks.append(check_transcript(transcript))
```

(`src/vosilence/doctor.py:265-269`.)

`cli.py:1170-1178` accepts `--transcript` unconditionally. Measured:
`doctor --transcript nope.srt --no-timeline --json` reports only `['ffmpeg',
'resolve']` and ok=False for *resolve*, saying nothing about a transcript that
will not parse. The flag is accepted and dropped. This is exactly the failure the
module docstring claims to prevent (`doctor.py:1-12`: "A caller should be able to
ask once, get every check with a pass/fail and a remedy, and decide").

Fix: hoist `check_transcript` out of the `if`, ~3 lines.

## 7. `doctor` never reports that measured word timings are unavailable

`asr.available()` exists (`src/vosilence/asr.py:40-50`) and has exactly one
caller, `transcribe_words`' own guard (`asr.py:100`). `doctor` reports ffmpeg and
Resolve (`doctor.py:262-263`) and stops. On this host `asr.available()` is
`False` (measured), so `words --transcribe` fails at execution time with
"install faster-whisper" — after the agent has already picked the command.

`doctor.check_asr` is ~8 lines, plugs into the same list, `required=False` so it
cannot fail the report — which is right, because derived timings still work. That
is the "know when it needs to work, and how" requirement
(`docs/AGENT_INTERFACE.md:11-12`) applied to the one capability that is
environment-dependent.

## 8. `resolve --json` prints nothing on stdout

`cmd_resolve` (`cli.py:461-513`) accepts `--json` via `_add_common_args`
(`cli.py:89-91`) and reads it nowhere. Measured:
`resolve m.wav --json > /dev/null` gives exit 1 and **0 bytes** on stdout, all
detail on stderr. An agent that asks for JSON gets an empty document and a
non-zero exit it cannot diagnose.

The fix is 6 lines: reuse `cmd_cut`'s payload shape
(`cli.py:692-697`) — `result.to_dict()` plus `after_cut`. The contract says every
`--json` carries a `next` block (`docs/AGENT_INTERFACE.md:11`); `resolve` is the
only command that breaks it.

Note `detect --resolve --json` *does* emit JSON, but for the *plan*, with
`next.step == "detected"` and no cut result at all — the cut happened and the
payload says the pipeline is at step 1. Fix both by making `detect --resolve` go
through the `cmd_cut` payload path.

## 9. `broll` hard-codes 30fps for cue duration

`src/vosilence/broll.py:170`:

```python
"endFrame": min(int(cue.duration * 30), frames),
```

Every other frame in this module goes through `plan.fps` (see `frames_for_cues`,
`broll.py:218-255`, which correctly uses `round(output_seconds * fps)`). Only
the clip's *own length* is hard-coded. Measured on a 24fps plan: a 1.0s cue
places 30 frames = 1.25s of b-roll, and `place_broll` re-reads the track and
verifies 30 frames, so it reports success with the wrong duration. Nothing
catches it because the check is against the (wrong) request.

Fix: `int(cue.duration * plan_fps)`, passing fps in `place_broll` from the plan.
7 lines including the signature.

## 10. Audio-only render silently produces AAC, which Resolve cannot read

`render_plan` picks encoders at `render.py:339-351`. When the source has audio
but no video, `out_labels` is `["[aout]"]` (`build_filter_graph`, `render.py:192-197`),
so the `len(out_labels) > 1` branch (`render.py:337-338`) is skipped, `-an` is
added (`render.py:351`), and **`-c:a pcm_s16le` is never on the command line**. ffmpeg then picks its own
default: AAC. Measured:

```
$ vosilence render p.json -o ao.mov --json   # source is a WAV
{... "verified": true, "warnings": [] ...}
$ ffprobe -v error -show_entries stream=codec_name -of csv=p=0 ao.mov
aac
```

`verified: true` with the one format this host's Resolve cannot read, and the
warning that would have caught it (`render.py:319-325`) only fires when the
caller *chose* a lossy codec — pcm_s16le was chosen here and lost anyway.

Fix: always pass `-c:a <audio_codec>` when an audio stream is present, not only
when there are two output labels (`render.py:347-351`). 2 lines.

## 11. Video-only input fails with a meaningless exit code

`detect_silence` runs `ffmpeg -vn -af silencedetect ... -f null -`
(`detect.py:212-220`). With no audio stream ffmpeg exits 234 with "Output file
does not contain any stream", and `detect.py:233-236` reports
`Error: ffmpeg failed with exit code 234 on v.mov` — no mention of the actual
cause, and no remedy. `render.py` already solves this exact problem with
`_stream_kinds` (`render.py:89-121`). The same 6 lines at the top of
`detect_silence` turns a confusing failure into "this file has no audio stream;
vosilence detects silence, not shot boundaries".

## 12. `ffmpeg` timing out after 600s raises an uncaught traceback

`detect.py:231` `process.wait(timeout=600)`. `subprocess.TimeoutExpired`
subclasses `SubprocessError`, not `RuntimeError`, so `cli.py:172-173`'s
`except RuntimeError` does not catch it. Measured by stubbing a slow process:
the CLI prints a full `TimeoutExpired` traceback and exits 1. This is the
"does not print a traceback" contract at `docs/AGENT_INTERFACE.md:66-67`, and it
is not a defensive `# pragma: no cover` path — a 120-minute recording with a slow
or network filesystem can take 600s.

Fix: `except subprocess.TimeoutExpired` beside the existing clause at
`cli.py:183-185`, message naming the timeout and the file. 3 lines.

## 13. An unwritable output path prints a traceback on three commands

Not a permission-denied curiosity — `docs/AGENT_INTERFACE.md:66` says a command
that cannot do the work exits non-zero with the reason on stderr and does not
print a traceback. Measured, each with a full `Traceback` on stderr:

| command | leaking line |
|---|---|
| `plan F -o /root/nope/p.json` | `cli.py:524` (`open`), `cli.py:525` (`dump`) |
| `render P -o /root/nope/o.mov` | `render.py:313` (`out.parent.mkdir`) |
| `words ... --out /root/w.json` | `cli.py:900`, `cli.py:1003` |
| `broll P --cues cdir` (a directory) | `cli.py:768` (`IsADirectoryError`) |

The write paths only handle `FileNotFoundError`/`JSONDecodeError`. Fix: wrap each
`Path.write_text`/`open` in `except OSError` and report `Error: cannot write X: e`
— one helper, used in four places. 10 lines total.

## 14. Protection is unreachable, and what does reach it is not protected

Two findings about the same config surface, both measured:

1. `Profile.protected_keywords` has **no reader at all** in `src/`. Verified:
   ```
   $ git grep -n "protected_keywords" HEAD -- src/ | grep -v config.py
   (empty)
   ```
   It is set in three places (`config.py:37,50,59`) and read in one
   (`config.py:105`, the loader). Nothing consumes it. So "protect a prayer by
   its words" is not implementable today; the field is documentation.

2. `protected_ranges` *is* consumed (`refine.py:186-222`), but it covers only
   intervals with `reason is None`. Measured: a filler-marked silent span inside
   a protected range is still cut after `refine_intervals`. So an operator who
   protects 30-40s still loses a filler word found there.

There is also no CLI surface for either: `detect --help` and `plan --help` match
zero `protected` flags. Protection is reachable only by writing a
`vosilence.yaml` (`config.py:65-109`) — which works (verified: a profile with
`protected_ranges: [[0,5]]` keeps 0-5) — and the ranges are not recorded in the
plan (`params` at `cli.py:196-201` carries threshold/min-silence/padding only),
so a protected plan is not reproducible from its own artefact.

Smallest fix, and I would take it in this order: record `protected_ranges` and
`protected_keywords` in `params` (2 lines, makes the feature auditable);
route protection through `reason is None` so protected ranges beat STT cuts (2
lines in `_apply_protection`); then wire `protected_keywords` to
`words.json` — `{i,start,end,word}` per word is exactly the input a keyword sweep
needs, and that turns `protected_keywords` from a comment into the guard it
claims to be.

## 15. Nothing records what a run did

After a `cut`, the operator has the timeline, the markers and a stderr line. No
timestamp, no plan path, no before-state. `CutResult.to_dict()`
(`incut.py:70-83`) is the only record and it is printed to stdout and gone.

Measured: `~/.vosilence` does not exist, and no run artefact is written. The
`render` path at least leaves a file the operator can re-probe; the `cut` path
leaves nothing, so "which plan produced this timeline, and when" is a question
the tool cannot answer half an hour later.

Smallest thing that pays: append one JSON line per `cut`/`broll` run to
`~/.vosilence/history.jsonl` carrying `{when, command, plan_path, timeline,
verified, span_frames, expected_frames}`. That is the operator's undo
*investigation* even if it is not undo itself, and it costs about 15 lines. It
also gives the diagnostics that finding 5 above currently has nowhere to put.

---

## What I checked and confirmed is already correct

Not speculation — these were each exercised and they hold:

- **Cut verification is real.** `verify_timeline` + `assert_timeline_matches`
  catch span mismatch, short clip counts, missing audio and gaps between clips
  (`incut.py:356-370`, `verify.py:115-142`). A simulated failure of all four
  reported each problem by name.
- **A holey plan no longer reaches the timeline** at HEAD. This was my top
  finding before the commit landed; re-verified after `8809ee7` —
  `cut`, `render --dry-run` and `render` all refuse with "not a usable plan".
  `doctor --plan` still says `plan: ok` for the same holey file
  (`doctor.py:120-125` parses but never validates), which is a 2-line residual:
  `check_plan` should run the same `validate()` `_load_plan` now runs.
- **The R1/R2/R4 guards work** on the paths they cover
  (`incut.py:438-479`, tested at `tests/test_incut_guards.py:102-168`).
- **`broll` verifies by re-reading the track**, not by trusting the append
  (`broll.py:188-207`), and reports `[None]` entries loudly
  (`broll.py:180-186`).
- **`output_offset` drift handling** is sound and tested
  (`plan.py:300-325`, `tests/test_plan.py:231-250`).