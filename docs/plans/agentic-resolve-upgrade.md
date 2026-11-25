# Plan: agentic Resolve editing on top of vosilence

Status: revised after the hydrogen round (`research/audits/context-pack-2026-11-24-agentic-resolve/VERIFIED.md`).
The reviewer's findings were re-verified against the artefacts before adoption; five of
my own claims in the first draft were wrong and are corrected below.
Every claim below is tagged with the artefact it rests on. Where a claim is
measured on this host it says so; where it is inference it says that too.

## The one-paragraph version

Do not port openscript. Port **four capabilities** out of it, each as a small
module beside `plan.py`, and let the existing in-place cut be the only thing that
touches the timeline. The four are: word timings, filler detection, filler cuts,
and b-roll placement. Everything else in openscript's 108 tools is either
file-shaped (render, TTS, asset download) or already covered by the Resolve MCP,
and pulling it across would build the second pipeline L1 forbids.

## What is already true, and therefore not to be built

| capability | state | evidence |
|---|---|---|
| In-place cut on the active timeline | works, verified, idempotent | E4-E7 |
| Cut plan as single authority | `plan.py`, `Segment(source, action, reason)` | E1 |
| `Reason.FILLER` / `Reason.OBJECTIVE` in the schema | already present | E1 |
| `Source` orthogonal to `Action` | already present, deliberately | E1 |
| Word-level SRT from an STT engine | openscript emits `*.word.srt` | E5 |
| Filler word list + detector | openscript `analysis.rs`, 14 words | E4 |
| Resolve MCP with 20 tools incl. its own silence ripple | installed | R4, R5 |
| `MediaPool.ImportTimelineFromFile` on 21.0.4 | **exists** (measured this session) | live probe |
| B-roll on a second video track | **works once the track exists** | live probe |

Two of those rows were open questions in the prior round and are now settled by
measurement: `ImportTimelineFromFile` exists on 21.0.4, and b-roll placement
works.

## The four capabilities, in dependency order

### C1. Word timings (blocks everything else)

**The gap.** handy returns `{text}` and nothing else (S4, S5). openscript's
filler detector *consumes* `(segment_id, start_ms, end_ms, text)` and does not
produce timings (E4). So the filler feature has no timestamp source today.

**What I measured this session (this was the open question):**

- `handy --list-models` **works** without `--json`; only the `--json` path needs
  GTK and panics. 73 models are catalogued, 2 installed.
- Both installed models were run headless on a known sentence:
  - `canary-180m-flash` -> `supports_streaming=false, supports_translate=true`
  - `parakeet-unified-en-0.6b` -> `supports_streaming=true, supports_translate=false`
  - **Neither reports timestamp support**, and neither `--json` output carries
    `words`, `segments` or `timestamps`.
- The binary does contain a timestamp-capable path (`t0_ms`, `t1_ms`,
  `word_index`, `Timings`, `timestamp_kind`, and catalogue entries with
  `"timestamps": true`). So the capability exists in the engine but **not in the
  headless `--transcribe-file` output**, and not in either installed model.
- No `.srt` sidecar is written by the headless path (`.srt` appears zero times
  in the binary's strings).

**The ponytail move, revised by that measurement.** Do not write an STT harness
(L5), and do not download a model on spec. In order:

1. **Use openscript's existing HinglishGgml path for word timings.** It already
   emits `*.word.srt` and `*.phrase.srt` (E5). That is reuse, not a build, and
   it is the only measured source of word timings on this host.
2. **Keep handy for what it is good at**: a fast text pass (6.5-7.7x real time,
   S3) when timings are not needed.
3. **Only if a timestamp-capable model is wanted** would a download be
   justified, and that is a separate decision with a cost, not a default.

**The fallback I first wrote here is dead.** I proposed forced alignment of handy's
text against the audio. The reviewer caught that handy **deletes** disfluencies
rather than transcribing them: the measured run turned "...system, um, you know,
basically" into "...system, you know, basically" (V3, re-verified live). There is
nothing to align. So the only two paths are:

- openscript's word SRT (unverified on this host — **the critical path**), or
- a Resolve upgrade to >= 21.1 for `MediaPoolItem.GetTranscription`.

If neither is available, the honest scope is **phrase-level `Reason.OBJECTIVE`
cuts only**, with `Reason.FILLER` disabled until verbatim disfluency recall is
proven on a ground-truth clip.

**Exit criterion:** a `transcribe.py` that takes a media path and returns
`[{text, start_ms, end_ms}]`, with the source of the timings named in the
output. No filler work starts before this exists.

### C2. Filler detection (depends on C1)

**The gap.** openscript's detector is Tauri-only (R2). The 108 MCP tools cannot
reach it.

**The move.** Port `detect_filler_words` and the `FILLER_WORDS` list as a
~40-line Python function. It is a pure function over
`[(segment_id, start_ms, end_ms, text)]` — no Rust, no Tauri, no state. This is
the single cheapest port in the whole plan.

**Do not** port the Tauri command layer, the character system, or the TTS. None
of them are reachable from a CLI and none serve the objective.

**Exit criterion:** `filler.py` with `detect_filler_words(segments) ->
[FillerWord]`, tested against a fixture transcript with known fillers.

### C3. Filler cuts in the plan (depends on C1, C2)

**The gap.** `_apply_padding` shrinks every silent interval by
`padding_sec` on each side and **drops it when the result is empty** (E2). At
the default 0.3s that erases any cut shorter than 0.6s. A filler word is
0.2-0.5s. So a filler cut expressed as `is_silent=True` is silently deleted —
the prior round's H9, still present.

**The move.** The schema already has what is needed: `Reason.FILLER` exists and
`Source` is orthogonal to `Action` (E1). What is missing is a **padding
exemption keyed on reason**, not a new field. Concretely: `_apply_padding`
takes the reason into account and does not shrink an interval whose reason is
`FILLER` or `OBJECTIVE`.

**What it costs.** A filler cut keeps its full length, so the breath-around-speech
rule is not applied to it. That is correct: a filler word has no breath to
preserve. Ordinary silence keeps the current behaviour unchanged.

**A second edge the reviewer caught (V10), which I had missed.** At 30fps a 0.2s
filler is 6 frames, and two fillers close together can leave a **0-frame kept
sliver** between them. `incut.py` rejects that with
`CutError("kept segment is empty")`. So the fix is not only an exemption: the
plan must also **coalesce** adjacent cuts and drop 0-frame kept spans before
placement.

**Do not** add a third `Source` value. `Source` describes what the audio *is*;
a filler word is `SPEECH`. The reason axis already carries "why we cut it".

**Exit criterion:** a plan with a 0.3s filler cut survives `refine_intervals`
and produces a 9-frame cut at 30fps. Test asserts the cut exists after refine.

### C4. B-roll placement (depends on nothing, but is unproven in the product)

**The gap.** Every `clipInfo` in `incut.py` carries the same `mediaPoolItem`
and one `trackIndex` (E3). B-roll needs a different item on a different track.

**What I measured this session, live:**
- `AppendToTimeline` on `trackIndex: 2` when the timeline has **1** video track
  returns `[None]`, places nothing, and raises no error. Silent no-op.
- `timeline.AddTrack("video")` returns True and the track count goes 1 -> 2.
- With the track present, the same append places the clip at the requested
  `recordFrame` and track 1 is untouched.

So the capability is **already parameterised and merely unused** — the only
missing piece is ensuring the track exists, plus a loud failure when an append
returns `[None]`. That is exactly the L3/L4 rule applied to a new call site.

**The move.** A `broll.py` that: ensures track N exists, builds clipInfos for a
second `mediaPoolItem` at chosen `recordFrame`s, appends, and **verifies by
re-reading the track** rather than trusting the return value.

**Now measured, not inferred.** The reviewer correctly flagged this as unmeasured
when the pack was sent. It has since been measured live on this host: with one
video track, the append returns `[None]` and places nothing; after
`AddTrack("video")` the same append lands the clip at the requested `recordFrame`
with track 1 untouched. So C4 is feasible and the only new requirement is a loud
failure when an append returns `[None]` — the L3/L4 rule applied to a new call
site.

**Exit criterion:** place a 2s still at 12.4s on track 2, re-read, assert 1 item
at the expected frames and track 1 unchanged.

## What is explicitly NOT in this plan

- **No port of openscript's render.** vosilence `render.py` stays as the
  file-deliverable escape hatch; L1 says it is not the product, but it is not
  deleted either (see the audit for the redundancy call).
- **No TTS, no character system, no voice design.** File-shaped, not reachable
  from the operator's objective.
- **No asset download / Pexels / stock search.** That is a networked service
  with its own failure modes; it is a separate decision, not part of this one.
- **No second file-based pipeline.** L1.
- **No STT architecture work beyond C1.** L6.

## Sequencing

```
C1 (timings)  ──┬──> C2 (detect) ──> C3 (filler cuts) ──> [objective cuts]
                │
                └──> C4 (b-roll)  [independent, can run in parallel]
```

C1 is the critical path and the only one with real uncertainty. C4 is
independent and the cheapest to prove. C2 is a pure function. C3 is the one that
touches the existing authority and needs the most care.

## How each step is verified (L3, L4, L10)

Every step ends with a live assertion against the artefact, never against the
plan's own arithmetic:

| step | live check |
|---|---|
| C1 | timings exist for a known sentence; word count matches the text's word count |
| C2 | filler count on a fixture transcript equals the hand count |
| C3 | a 0.3s filler cut is present in the refined intervals and in the placed timeline |
| C4 | track 2 holds the expected item at the expected frames; track 1 unchanged |
| all | a second consecutive run produces an identical timeline (idempotence, as E7) |

## Open, and who owns it

- **The hydrogen round's findings** — pending collection, see `ROUND-STATE.md`.
  The plan above is written to be revised by them, not to survive them.
- ~~Whether a handy model emits word timings~~ — **settled this session**: neither
  installed model does, and the headless path writes no sidecar (S6d, S6f). The
  plan's C1 is revised accordingly.
- **Whether the objective-cut rule set is the operator's or derived** — the
  operator said "based on the objective" without naming the objective. That is
  the one question in this plan I cannot answer from the artefacts.
- **Whether openscript's HinglishGgml runs on this host and preserves "um"** —
  the critical path for C1, unmeasured, and the one thing that decides whether
  filler removal is in scope at all.

## Corrections to my first draft (from the verified review)

- **Q3 was the wrong question.** I asked whether the schema needs a third `Source`
  value or a new axis. It does not: `Source.SPEECH` + `Action.CUT` +
  `Reason.FILLER` already exist (V1). Only a *producer* and a padding exemption
  are missing.
- **`Interval.is_silent` is not the plan's schema.** The boolean lives in
  `refine.py` only; `plan.py` has three separate axes (V2).
- **Do not delete `render.py`.** The reviewer's "safest deletion" is live code:
  `cli.py` imports it at two sites and 19 tests cover it (V8). It is a file
  deliverable escape hatch, not a redundancy.
- **Throughput is 6.4x, not 6.5x** (4.9x including model load), single
  measurement (V4).
- **The pre-cut frame count in my evidence table was wrong**, which made the
  removal look inconsistent. It was not: 117,116 + 13,191 = 130,307, within
  three frames of the 130,310-frame source (V5).