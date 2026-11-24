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