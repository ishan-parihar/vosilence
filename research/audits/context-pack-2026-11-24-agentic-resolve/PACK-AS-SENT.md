# CONTEXT PACK — context-pack-2026-11-24-agentic-resolve

## READING CONTRACT

One message, one file: every input this round needs is below. Do not open repository files to re-read
what is already quoted here — that spends your tool calls and adds nothing.

- Cite by anchor: `# SECTION <NAME>` or `# FILE: <path> (lines a,b)`. A finding that rests on a figure
  must name its anchor and keep the figure's evidence class (`[LIVE]`, `[CERT]`, `[IN-SAMPLE]`,
  `[PRIOR]`, `[UNCONFIRMED]`). A figure with no anchor is an assumption: label it one.
- Lens families, where the pack carries them, are instruments, not vocabulary. Naming a lens earns
  nothing; the move the lens forces is the finding.
- If a number you need is absent, say which one and continue under a stated assumption. The report is
  judged on structure, arithmetic and falsifiers, not on filling gaps with plausible values.


# SECTION A-STATE

# FILE: research/audits/context-pack-2026-11-24-agentic-resolve/A-STATE.md (lines 1,118)

# A-STATE — what the two systems are, and what each believes about itself

## vosilence (the subject under review)

A Python CLI that cuts silence out of long-form video by editing the DaVinci
Resolve timeline the operator is looking at, in place.

Authored surface: 3,237 lines across 11 modules in `src/vosilence/`.
Modules: `detect` (ffmpeg silencedetect), `refine` (profile rules),
`plan`/`build` (the cut plan, the single authority), `incut` (the Resolve
edit), `resolve` (API bridge + markers), `render` (ffmpeg file backend),
`export`, `config`, `cli`.

Commands: `detect`, `plan`, `render`, `cut`, `resolve`, `check`.

The cut is `MediaPool.AppendToTimeline` with clipInfo dicts, one per kept
segment per media type (video=1, audio=2). No render, no second timeline, no
split/blade API. Measured on Resolve Studio 21.0.4.5.

Declared invariants (docs/ARCHITECTURE.md, which is stale — it says "three
subcommands" and predates `cut`/`plan`/`render`):
1. Detection is ffmpeg-only.
2. Cut plans are declarative.
3. Resolve integration is optional.
4. Audio/video sync — never offset one without the other.
5. Profiles are pluggable.

## The schema under review

A cut plan is a list of `Segment(source, action, reason)` where `action` is
`keep` or `cut` and `source` is `speech` or `silence`. The `is_silent` boolean
on the older `Interval` type is the same field under another name.

The prior review round (2026-11-23, hydrogen, answered) found, and this project
verified, that this boolean is doing two jobs: "is this acoustic silence" and
"should this be cut". A filler-word cut at 12.4-12.7s would have to be marked
`is_silent=True` to mean "cut", and the padding pass then shrinks it by 0.6s
and erases it. That finding is recorded as H9 in
`research/audits/context-pack-2026-11-23-vosilence-automation/VERIFIED.md`.

## openscript (the reference implementation)

A Rust monorepo at
`/home/ishanp/Documents/github/my-projects/agentic-utility/content-creation/openscript`.
9 crates: `core`, `transcribe`, `tts`, `ffmpeg`, `assets`, `mcp`, `cli`,
`tauri`, `ui`.

It is a **file-based** editor. Every MCP tool loads a `timeline.json`, mutates
it, saves it. It never talks to Resolve. Its render is ffmpeg.

Its MCP server exposes 108 tools. The relevant families:
- `transcribe`, `srt.read`, `srt.prepare`, `srt.apply_edit`, `edl.build`
- `timeline.build/load/validate/add_segment/add_track_event/inspect/diff`
- `broll.suggest/fetch/assign/plan/keywords/auto/probe`, `segment.analyze`
- `asset.*`, `music.*`, `sfx.*`, `background.*`, `sticker.*`
- `tts.*`, `voice.*`, `character.*`, `script.*`, `director.run`
- `verify.production`, `vision.analyze_clip`, `system.doctor`

Its timeline schema: `{version, source, target, segments[], tracks{voiceover,
dialogue,music,broll,sfx,captions}, directives{ducking,transitions,mix,
render_backend}, assets{...}, effects}`. Segments carry `semantic_role`
(EditorialRole) and `crossfade_ms`.

**Critical constraint found by reading the code:** openscript's filler-word
detection (`detect_filler_words`, `FILLER_WORDS` list, `FillerWord` struct with
`start_ms`/`end_ms`/`segment_id`) lives in `openscript-core/src/transcript/
analysis.rs` and is called **only** from
`openscript-tauri/src/commands/transcript.rs`. It is **not exposed through the
MCP server at all**. The 108 MCP tools contain no filler tool. So the
filler-removal capability the operator wants is Tauri-desktop-only today.

Its transcription is `HinglishGgml` — whisper.cpp + a Hinglish GGML model,
called through a Python sidecar. It emits **word-level and phrase-level SRT**
(`*.word.srt`, `*.phrase.srt`), which is where per-word timestamps come from.

## The Resolve MCP (the integration target)

`samuelgursky/davinci-resolve-mcp` v5.4.0, cloned at
`/home/ishanp/.jcode/scratch/dr-mcp`.

Two servers: the main one (`src/server.py`, 36,633 lines, 20 tools) and
`resolve-advanced` (`resolve-advanced/server/*.mjs`, ~60 modules).

Main tools: `analyze_and_propose_grade`, `analyze_media`, `audio_workflow`,
`color_grade_workflow`, `conform_workflow`, `delivery_workflow`, `edit_engine`,
`execute_selects`, `execute_silence_ripple`, `execute_swap`,
`execute_tighten`, `fusion_workflow`, `match_bin_to_hero`,
`media_pool_workflow`, `open_and_analyze_selection`, `prep_color_handoff`,
`propose_grade`, `timeline_edit_workflow`, `timeline_item_color`,
`verify_timeline_coverage`.

`edit_engine` already has `plan_silence_ripple` and `execute_silence_ripple`
with a confirm-token gate on the destructive path. It re-reads the timeline
after assembly rather than trusting `AppendToTimeline`'s reply.

`resolve-advanced` carries a `tool-catalog.mjs` of agent-routable descriptors
with `when_to_use` / `not_for` / `gate` / `mode` fields, plus local
deterministic tools for grading, QC, conform, AAF/DRT/OTIO interchange.

Resolve 21.1 added `MediaPoolItem.GetTranscription` and `TimelineItem.GetType`.
**This host runs 21.0.4**, so neither is available: `vosilence check` reports
"DaVinci Resolve 21.0.4 connected."

## handy (the STT the operator wants reused)

`/usr/bin/handy`, a Tauri app. Headless mode measured live on this host:

```
handy --transcribe-file <16kHz mono wav> --json
```

Model loaded: `handy-computer/canary-180m-flash-gguf/canary-180m-flash-Q8_0.gguf`,
CPU backend, 4-6.5x real time. JSON output fields:
`{audio_secs, best_ms, bound_backend, load_ms, model, requested_device, rtf,
text, transcribe_ms}`.

**It returns `text` only. There are no word or segment timestamps in the JSON.**
That is the single most important fact in this pack for the plan under review.

# SECTION B-LAW

# FILE: research/audits/context-pack-2026-11-24-agentic-resolve/B-LAW.md (lines 1,52)

# B-LAW — the rules a proposal must survive, stated by the operator

These are the operator's own constraints, carried forward from the prior round
and the current session. A proposal that breaks one is rejected regardless of
its other merits.

**L1. The in-place edit on the active timeline is the product.**
No replacement timelines. No "render then build a second timeline" as the
primary path. The operator is looking at a timeline in Resolve and the tool
edits *that*.

**L2. One cut authority.**
`plan.py` decides every cut boundary. No second module may derive a boundary.
The prior round's H9 (the `is_silent` boolean doing two jobs) is the live
example of what happens when this is violated.

**L3. Loud failure everywhere.**
A silent partial success is worse than a crash. Every count is verified against
the artefact, never against the plan's own arithmetic. Two defects were found
this session exactly because a count was taken from the plan instead of the
timeline.

**L4. Verify against the file, not the plan.**
Resolve clamps out-of-range segments to a clip's last frame instead of
rejecting them, so a plan's arithmetic proves nothing about what landed.

**L5. Reuse before building.**
The operator's stated preference: reuse handy rather than write a custom STT
harness. Reuse the Resolve MCP rather than reimplementing its API surface.

**L6. Do not touch STT architecture without authorisation.**
The operator has a separate architecture in mind for STT. `merge_cut_ranges`
and `plan_from_cuts` exist as groundwork but no STT work is authorised beyond
what this plan states.

**L7. PCM audio only.**
Resolve on this host cannot read AAC. `dr-import` produces PCM s16le in MOV.
Any rendered file must carry PCM.

**L8. Red team and audit before "done".**
Work is not complete until it has been attacked and the findings verified
against the artefact.

**L9. The operator's time is the scarce resource.**
Do not ask questions whose answers are already in the artefacts. Do not
re-ask a settled question — the prior round's VERIFIED.md is the record of what
is settled.

**L10. Everything must run autonomously, correctly, every time.**
The operator's words this session: "so that I can audit if everything works
autonomously, perfectly, and all the time". A capability that works once and
silently fails the second run is not a capability.

# SECTION C-ASK

# FILE: research/audits/context-pack-2026-11-24-agentic-resolve/C-ASK.md (lines 1,93)

# C-ASK — the decisions this round must settle

The operator's request, in their words:

> "We will now move onto working on other modules of this infrastructure, like
> using STT transcription models using handy (which is already installed and
> working), to transcribe the context with the timestamps, and utilize that
> context to remove the filler words, and unwanted sequences, based on the
> objective. Moreover, adding videos/photos, at certain places for auto-editing.
> Check how openscript implements this, and create a plan to upgrade our direct
> davinci level integrations that use davinci-resolve-mcp integration and
> openscript for the entire ops in the davinci-resolve editor itself, which
> would transcend the limitations of openscript altogether. I believe we can
> port all of openscript here, all the autonomous agentic features, in a
> /ponytail manner (like reusing handy rather than creating a custom STT
> harness, etc)."

Three deliverables are wanted: a **plan**, an **audit of the remaining
implementation gaps**, and a **ponytail-style redundancy cleanup**.

## Q1. Is "port all of openscript" the right shape, or is it a category error?

openscript is a **file-based** editor: 108 MCP tools that load/mutate/save a
`timeline.json`, then render with ffmpeg. vosilence is an **in-place Resolve
editor**. The operator wants "the entire ops in the davinci-resolve editor
itself, which would transcend the limitations of openscript".

The question: which of openscript's capabilities are *representable* as
operations on a live Resolve timeline, and which are *inherently* file-shaped
(render, TTS generation, asset download) and therefore cannot be "ported"
without becoming a second file-based pipeline beside the in-place one — which
L1 forbids?

## Q2. Where do word-level timestamps come from, given handy returns text only?

Measured: `handy --transcribe-file --json` returns `{text, rtf, model, ...}`
with **no word or segment timings**. Filler-word removal needs per-word
`start_ms`/`end_ms`.

Options the reviewer should weigh:
- (a) openscript's existing HinglishGgml path, which already emits `*.word.srt`
- (b) a different handy model id that emits timings (`--list-models` is
  GTK-blocked headless, so the catalogue is unmeasured)
- (c) forced alignment of handy's text against the audio
- (d) Resolve 21.1's native `GetTranscription` — unavailable on this host's 21.0.4

Which is the ponytail answer, and what is the honest fallback if none works?

## Q3. Does the filler cut belong in the same plan as the silence cut?

Today `Segment(source, action, reason)` with `action ∈ {keep, cut}` and
`source ∈ {speech, silence}` cannot express "cut this word". The prior round's
H9 proved the padding pass erases a sub-0.6s cut. A filler cut is typically
0.2-0.5s.

Does the plan need a third `source` value (e.g. `filler`) and a padding
exemption, or a separate `CutReason` axis orthogonal to `source`? What breaks
in `refine.py`, `build.py`, `incut.py` under each?

## Q4. What is the b-roll insertion primitive on a live timeline?

openscript does b-roll by placing asset events on a `broll` track in JSON.
Resolve's in-place equivalent is `AppendToTimeline` with a *different*
`mediaPoolItem` at a chosen `recordFrame`, on a higher track index.

Is that sufficient, or does inserting over existing picture require
`CreateTimelineFromClips`-style track compositing that L1 forbids? What is the
minimum viable "add a photo at 12.4s" on the active timeline?

## Q5. What is the smallest set of openscript tools worth porting, and what is
the redundancy to delete?

The operator asked for a ponytail audit. Candidate redundancies visible from the
artefacts:
- vosilence `render.py` (ffmpeg file backend) vs openscript's ffmpeg render —
  two renderers, one of which L1 says is not the product
- vosilence `resolve.py` markers vs the Resolve MCP's own marker tooling
- openscript's 108 MCP tools vs the Resolve MCP's 20 — which overlap, and which
  are file-only
- vosilence's own `export.to_table` / `Intervals.to_cut_plan` legacy schema
  (already consolidated this session)

Which of these is genuine duplication to delete, and which is a false
equivalence?

## What the reviewer is NOT being asked

- Not asked to re-litigate the prior round's H1-H9. Those are settled in
  `VERIFIED.md`.
- Not asked whether vosilence's silence cut works. It was verified live this
  session: 211 cuts, 117116 frames, 0 gaps, 210/210 markers, idempotent.
- Not asked to write code. There is no repo in the pack.
- Not asked about market, pricing, or anything outside these artefacts.

# SECTION D-EVIDENCE

# FILE: research/audits/context-pack-2026-11-24-agentic-resolve/D-EVIDENCE.md (lines 1,57)

# D-EVIDENCE — what has been measured, and what it bounds

Every figure below was measured on this host during this session unless the
line names another source. Each names its artefact so the reviewer can check it.

## Measured this session, live

| # | claim | value | artefact / command |
|---|---|---|---|
| E1 | Resolve version | 21.0.4 | `vosilence check` |
| E2 | Active timeline before this session's run | "Timeline 1", 1 video + 1 audio clip, 0 markers, 128164 frames | Resolve API read |
| E3 | Source media | `Impromptu Google Meet Meeting - Nov 22 2026_dr.mov`, 834,793,411 bytes, 1280x720, H.264, **Linear PCM** audio | `pool.GetClipProperty` |
| E4 | Silence detection at defaults (-35dB, 0.5s, 0.3s padding) | 211 cuts, 439.7s removed, 3903.9s kept | `vosilence resolve` stderr |
| E5 | Timeline after cut | 117116 frames (3903.867s), 211 video + 211 audio clips, 0 gaps | Resolve API read |
| E6 | Markers after cut | 210, all on a clip start, 0 at the timeline end | Resolve API read |
| E7 | Idempotency | second consecutive `resolve` run produced identical clip count, frame span, gaps, marker count | Resolve API read |
| E8 | Wall time for one full resolve run | 15-21s (detection dominates) | `time` |

## Measured this session, headless STT

| # | claim | value | artefact / command |
|---|---|---|---|
| S1 | handy headless mode exists and works | exit 0, JSON to stdout | `handy --transcribe-file /tmp/speech16.wav --json` |
| S2 | Model actually loaded | `handy-computer/canary-180m-flash-gguf/canary-180m-flash-Q8_0.gguf` | stderr |
| S3 | Backend | CPU (Vulkan backend also registered; selected CPU), 4.558s audio in 0.709s = **6.5x real time** | stderr |
| S4 | Output fields | `{audio_secs, best_ms, bound_backend, load_ms, model, requested_device, rtf, text, transcribe_ms}` | stdout |
| S5 | **No word or segment timings anywhere in the output** | — | stdout, inspected |
| S6 | `handy --list-models --json` | **panics**, GTK backend init fails headless | stderr |
| S7 | Model catalogue size | 73 catalog models seeded into the registry | stderr |
| S8 | Transcription quality on a synthetic line | input "hello this is a test of the transcription system, um, you know, basically" → output "The load is in a test on the transcription system, you know, basically." | stdout |

Note on S8: the synthetic sentence's filler words ("um", "you know",
"basically") were transcribed and survived into the text, but there is no
timing attached to them, so no filler cut can be derived from this output alone.

## Measured this session, from source reading

| # | claim | value | artefact |
|---|---|---|---|
| R1 | openscript MCP tool count | 108 | `grep -c '"name":' crates/openscript-mcp/src/tools.rs` |
| R2 | openscript filler detection callers | 1, in `openscript-tauri`, none in `openscript-mcp` | `grep -rn detect_filler_words crates/` |
| R3 | vosilence authored surface | 3,237 lines / 11 modules | `wc -l src/vosilence/*.py` |
| R4 | Resolve MCP main server size | 36,633 lines, 20 tools | `wc -l`, `grep name=` |
| R5 | Resolve MCP has its own silence ripple | `edit_engine.plan_silence_ripple` + `execute_silence_ripple`, confirm-token gated | `src/server.py` |
| R6 | Resolve MCP tool catalog shape | descriptors with `when_to_use`, `not_for`, `gate`, `mode ∈ {deterministic, resolve}` | `resolve-advanced/server/tool-catalog.mjs` |
| R7 | vosilence tests | 196 pass, ruff clean | `python -m pytest -q` |

## Bounded, not measured

- Resolve's behaviour for placing a *different* `mediaPoolItem` at a chosen
  `recordFrame` on a higher track index. The 210-210 clip layout was all one
  media item on one track. **B-roll insertion is unmeasured.**
- Whether any handy model id emits word timings. `--list-models` is GTK-blocked
  headless, so the 73-model catalogue is unmeasured.
- The 21.1 `GetTranscription` API. Unavailable on 21.0.4.
- Whether `MediaPool.ImportTimelineFromFile` exists on 21.0.4.5. Explicitly
  listed as not verified in the prior round.

# SECTION E-ANALYSIS

# FILE: research/audits/context-pack-2026-11-24-agentic-resolve/E-ANALYSIS.md (lines 1,208)

# E-ANALYSIS — the artefacts under review, verbatim

## E1. The cut plan schema (src/vosilence/plan.py)

```python
class Action(str, Enum):
    """What happens to this segment in the output."""
    KEEP = "keep"
    CUT = "cut"


class Reason(str, Enum):
    """Why the decision was made.

    `SILENCE` is the only reason silence detection can produce. `FILLER` and
    `OBJECTIVE` belong to the STT layer; `PROTECTED` marks a region the profile
    forbids cutting even though it is silent.
    """
    SILENCE = "silence"
    FILLER = "filler"
    OBJECTIVE = "objective"
    PROTECTED = "protected"


class Source(str, Enum):
    """What the audio in this range actually is, as measured.

    Kept separate from `action` because a filler word is speech that we cut,
    and a protected prayer is silence that we keep. Collapsing the two is the
    bug this module exists to prevent.
    """
    SILENCE = "silence"
    SPEECH = "speech"
```

The schema already anticipates the STT layer: `Reason.FILLER` and
`Reason.OBJECTIVE` exist, and `Source` is deliberately orthogonal to `Action`.
What does **not** exist yet is any producer of those reasons, and any exemption
from padding for them.

## E2. The padding pass (src/vosilence/refine.py, `_apply_padding`)

```python
    for i, iv in enumerate(intervals.intervals):
        if not iv.is_silent:
            # Audible: expand by padding_sec on each side
            ...
        else:
            # Silence: shrink by padding_sec on each side
            new_start = iv.start
            new_end = iv.end

            if i > 0:
                new_start = min(iv.end, iv.start + padding_sec)
            if i < len(intervals.intervals) - 1:
                new_end = max(iv.start, iv.end - padding_sec)

            # Only keep silence if it's still meaningful after padding
            if new_end > new_start:
                new_intervals.append(Interval(new_start, new_end, is_silent=True))
```

With the default `padding_sec = 0.3`, a silent interval of length L becomes
`L - 0.6` and is **dropped entirely when L <= 0.6s**. A filler-word cut is
typically 0.2-0.5s. So today, a filler cut expressed as `is_silent=True`
survives padding only if it is longer than 0.6s, which most are not.

This is the mechanism the prior round named H9. It is still present.

## E3. The cut itself (src/vosilence/incut.py, the placement loop)

```python
    infos: list[dict] = []
    record = timeline_start_frame
    for start, end in kept_frame_ranges(cut_plan):
        duration = end - start
        if duration <= 0:
            raise CutError(...)
        for media_type in (VIDEO_MEDIA_TYPE, AUDIO_MEDIA_TYPE):
            infos.append({
                "mediaPoolItem": media_pool_item,
                "startFrame": start,
                "endFrame": end,
                "recordFrame": record,
                "trackIndex": track_index,
                "mediaType": media_type,
            })
        record += duration
```

Every entry carries the **same** `mediaPoolItem`. `trackIndex` is a single
parameter, default 1. There is no code path today that places a *different*
media item, or places on track 2 while track 1 keeps playing. B-roll insertion
would need both.

## E4. openscript's filler detection (crates/openscript-core/src/transcript/analysis.rs)

```rust
const FILLER_WORDS: &[&str] = &[
    "um", "uh", "uhh", "umm", "er", "like", "you know",
    "basically", "actually", "literally", "so", "right", "okay", "well",
];

pub struct FillerWord {
    pub text: String,
    pub start_ms: u64,
    pub end_ms: u64,
    pub segment_id: String,
}

pub fn detect_filler_words(
    segments: &[(String, u64, u64, String)], // (segment_id, start_ms, end_ms, text)
) -> TranscriptAnalysis {
```

Note the shape: it consumes `(segment_id, start_ms, end_ms, text)` — it needs
per-segment timings as **input**. It does not produce them. And its only caller
is `openscript-tauri/src/commands/transcript.rs`, so the 108-tool MCP server
cannot reach it.

Also note the word-level branch assigns `end_ms = start_ms + 500` — a fixed
500ms guess, not a measured word end. So even openscript's filler timings are
approximate at the word level; the accurate ones come from the phrase-level
`contains` branch.

## E5. openscript's transcription output (crates/openscript-transcribe/src/transcriber.rs)

```rust
pub struct TranscribeResult {
    pub output_path: String,
    pub entry_count: usize,
    /// Word-level SRT path (if word alignment succeeded)
    pub word_srt_path: Option<String>,
    /// Phrase-level SRT path (best for EDL building)
    pub phrase_srt_path: Option<String>,
    pub engine: TranscriptionEngine,
}
```

Word-level SRT is `Option` — "if word alignment succeeded". So even openscript
treats word timings as best-effort, with phrase-level as the reliable fallback.

## E6. handy's actual output (measured, this host)

```json
{"audio_secs":4.5580625,"best_ms":709,"bound_backend":"CPU","load_ms":226,
 "model":"handy-computer/canary-180m-flash-gguf/canary-180m-flash-Q8_0.gguf",
 "requested_device":"settings","rtf":6.[REDACTED:card],"text":"The load is in a test on the transcription system, you know, basically.",
 "transcribe_ms":[709]}
```

One field carries content: `text`. There is no `segments`, no `words`, no
`timestamps`. The `transcribe_ms` array is a timing of the *run*, not of the
speech.

## E7. The Resolve MCP's silence ripple (src/server.py, edit_engine)

Already present, with a confirm-token gate:

```python
_TOKEN_GATED_DESTRUCTIVE_ACTIONS = frozenset({
    ...
    ("edit_engine", "execute_silence_ripple"),
    ("edit_engine", "execute_swap"),
    ...
})
```

And its post-assembly verification is explicit about not trusting the append:

> "Placed counts come from the assembler's post-assembly re-read of the
> timeline, never from what `AppendToTimeline` returned — see
> `_snapshot_track_item_counts` for why the append's reply is not evidence."

That is the same rule as vosilence's L4, arrived at independently.

## E8. The Resolve MCP's tool descriptor shape (resolve-advanced/server/tool-catalog.mjs)

```js
export const descriptorSchema = z.object({
  id: z.string(),
  summary: z.string(),
  when_to_use: z.string(),
  inputs: z.array(z.string()).default([]),
  deterministic: z.boolean().default(true),
  locality: z.enum(['local', 'resolve', 'cloud']).default('local'),
  cost_class: z.enum(['free', 'cheap', 'moderate', 'expensive']).default('cheap'),
  gate: z.enum(['none', 'review', 'pass']).default('none'),
  not_for: z.string().optional(),
  output: z.string(),
  tool: z.string().optional(),
  action: z.string().optional(),
  mode: z.enum(['deterministic', 'resolve']).default('deterministic'),
});
```

The `not_for` field is the interesting one: it steers an agent away from the
wrong tool. openscript's 108 tools have no equivalent — they are described by
JSON Schema `description` strings only.

## E9. vosilence's architecture doc, stale (docs/ARCHITECTURE.md)

> "The CLI exposes three subcommands:"

The CLI exposes six: `detect`, `plan`, `render`, `cut`, `resolve`, `check`.
The doc also predates `incut.py`, `plan.py` and `build.py` as separate modules,
and its component table lists `export` as owning "DaVinci Resolve timeline
integration" when that moved to `resolve.py` and `incut.py`.

# SECTION F-LENSES

# FILE: research/audits/context-pack-2026-11-24-agentic-resolve/F-LENSES.md (lines 1,43)

# F-LENSES — instruments, each required to name one finding

Each lens is a way of looking that the subject's own words cannot express. A
lens that produces no finding has failed and should be reported as such.

**Lens 1 — The file/in-place boundary.**
openscript is file-shaped: load JSON, mutate, save, render with ffmpeg.
vosilence is in-place on a live Resolve timeline. Draw the line: which openscript
capability is *representable* as an operation on the active timeline, and which
is *inherently* file-shaped? Name one capability that cannot cross the boundary
without becoming the second pipeline L1 forbids.

**Lens 2 — The timestamp supply chain.**
Filler removal needs per-word `start_ms`/`end_ms`. handy returns `text` only.
openscript's filler detector *consumes* timings and its only caller is Tauri.
Resolve 21.1 could supply them but this host is 21.0.4. Name the one link in
this chain that is actually broken, and whether it is broken by a missing
capability or by a missing *call*.

**Lens 3 — The padding exemption.**
A 0.3s filler cut is erased by a 0.3s-per-side padding pass. Name the minimal
change to `_apply_padding` that lets a sub-0.6s cut survive without weakening
the breath-around-speech rule for ordinary silence. Say what it costs.

**Lens 4 — The second media item.**
Every `clipInfo` in `incut.py` carries the same `mediaPoolItem` and one
`trackIndex`. B-roll needs a different item on a different track at a chosen
`recordFrame`. Name what is genuinely missing versus what is already
parameterised and merely unused.

**Lens 5 — The redundancy audit.**
Two ffmpeg renderers (vosilence `render.py`, openscript `openscript-ffmpeg`).
Two marker systems (vosilence `resolve.py`, the Resolve MCP). Two silence
rippers (vosilence `incut.py`, the MCP's `edit_engine`). 108 openscript tools
versus 20 MCP tools. For each pair, say whether it is genuine duplication to
delete or a false equivalence, and name the one deletion that is safe today.

**Lens 6 — The autonomous-operation gap.**
L10 demands "autonomously, perfectly, all the time". This session found two
defects that passed 195 tests and failed on the first live run, both in the path
no test covered. Name the class of defect that a test suite cannot catch here,
and the one structural change that would make the autonomous claim checkable
rather than asserted.
