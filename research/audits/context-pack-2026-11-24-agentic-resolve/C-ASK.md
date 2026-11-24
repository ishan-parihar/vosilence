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