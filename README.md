# vosilence

Silence clipping for DaVinci Resolve — automatic editing for long-form videos.

Detects silent gaps in your recordings and cuts them automatically, in place on the DaVinci Resolve timeline you are looking at. Rendering to a file is also available when a file is what you need.

Requires media that Resolve can read: PCM audio in a MOV. `~/.local/bin/dr-import`
produces exactly that (video stream-copied, audio re-wrapped to PCM), and it is
why working recordings here carry a `_dr.mov` suffix. Resolve on this host will
not read AAC audio.

Built on [unsilence](https://github.com/lagmoellertim/unsilence)'s `ffmpeg silencedetect`-based interval detection with custom refinement rules for speech content. The architecture is ready for interview-mode profiles (prayer, meditation, Q&A protection) but ships speech-only.

## Install

```bash
git clone https://github.com/ishanparihar/vosilence.git
cd vosilence
pip install -e .
```

Requires: Python 3.11+, ffmpeg on PATH. DaVinci Resolve Studio is only needed
for the `cut` and `resolve` commands, which edit the timeline Resolve is showing.

On Arch the system Python may need `pip install -e . --break-system-packages`.

## Usage

### Cut the timeline you are looking at

```bash
vosilence plan "recording_dr.mov"       # write the cut plan
vosilence cut                          # cut the active timeline, in place
```

`cut` rebuilds the active timeline from the plan's kept segments and places a
marker at every join. It edits the timeline Resolve is showing: no render, no
second timeline, no intermediate file. It runs in about a second.

### Cut and mark in one command

```bash
vosilence resolve "recording_dr.mov"       # detect, then cut the active timeline
```

Same in-place edit as `cut`, with detection run first: it marks the active
timeline's spans so you can see what it is about to remove, then cuts it. It
edits the timeline Resolve is showing and creates nothing else. `--no-markers`
skips the marks, `--replace` allows cutting a timeline that holds different
media than the plan was computed from.

`--min-silence` and `--fps` apply as they do to `detect`.

### Unsilence a file in one command (no Resolve)

```bash
vosilence unsilence "recording_dr.mov"        # detect, cut, render, verify
vosilence unsilence "recording.mp3"          # audio-only works too
```

Writes `<name>-unsilenced` next to the input (`.mov` unless the input is
already `.mov`/`.mp4`/`.mkv`; override with `-o`). `--plan-out plan.json`
keeps the cut plan for a later re-render, `--dry-run` shows the filter graph
without encoding. This is `plan` + `render` as one command; use the two-step
form when you want to inspect the plan before anything is written.

### Render a plan to a file (when a file is the deliverable)

```bash
vosilence plan "recording_dr.mov" --json
vosilence render                        # render it, and verify it
```

`render` reports `verified: true` only after checking the output against the
plan: duration within tolerance, plus a clean full decode. ffmpeg returns 0 for
a short or corrupt file, so without this a broken render would report success.

### Detect and inspect

```bash
vosilence detect "recording.mov"      # table of cut regions
vosilence detect "recording.mov" --json
vosilence plan "recording.mov" --json
```

Resolve must be running with scripting enabled. Vosilence cuts the timeline you are looking at in place -- it does not import media, does not build a new timeline, and does not leave one behind. A red marker is placed at every join, one marker per cut boundary. There is no green marker: on an edited timeline every remaining frame is kept, so a keep marker would assert something that is not true.

### Word timings, for cutting by topic

Speech-to-text on this host gives text and no times. `words` derives them:
text plus the measured phrase windows, split proportionally inside each window.

```bash
# 1. transcribe in fixed-length chunks (handy crashes on a 72-min file whole)
#    each chunk yields an anchor: [seconds, words_before]
# 2. detect the silences you already detect
vosilence detect "recording.mov" --json > sil.json

# 3. derive word timings, and the SRT that plan reads
vosilence words --transcript transcript.txt \
  --silences sil.json --duration 4320 --anchors anchors.json \
  --out words.json --srt words.srt
```

Accuracy is 0.1-0.3s *within a chunk*: the window boundaries are measured, only
the split inside is estimated. That is a sentence boundary, not a frame.

Pass `--anchors` on anything longer than a few minutes. Without them the words
are spread evenly, which assumes speech density is constant; it is not. On the
72-minute test recording the first five minutes run 0.66 words/sec and minutes
15-20 run 0.24, and the even spread put audio from 5:15 at 7:32 -- 117 seconds
late. Anchors give each stretch its own measured rate, and the error stops
accumulating. The JSON reports which mode it used, because the two accuracies
are not comparable.

The output is `(id, start_ms, end_ms, text)`, the shape the filler detector
already reads, so derived timings feed the existing cutter with no translation
step:

```bash
vosilence plan "recording.mov" --filler-transcript words.srt
```

### Custom settings

```bash
vosilence detect "my-recording.mov" \
  --threshold -40 \      # more sensitive (catches quieter sounds as audible)
  --min-silence 1.0 \    # only cut gaps >= 1 second
  --padding 0.5 \        # keep 0.5s of breathing room around speech
  --profile speech        # or interview (reserved)
```

### Check if Resolve is available

```bash
vosilence check
```

### Verified on a real recording

DaVinci Resolve Studio 21.0.4.5, a 72-minute Google Meet study session:

```
$ vosilence check
OK  DaVinci Resolve 21.0.4 connected.

$ vosilence detect "Impromptu Google Meet Meeting - Nov 22 2026_dr.mov" --min-silence 1.0
Cut plan: 105 silence region(s)
Duration: 01:12:23.670 -> 01:05:55.661 (cut 06:28.009, 8.9%)

$ vosilence resolve "Impromptu Google Meet Meeting - Nov 22 2026_dr.mov" --min-silence 1.0 --fps 30
  Timeline: vosilence_ripple, Markers added: 105
```

That edits the active timeline in place. On this recording it went from 4343.670s
to 3955.567s (118667 frames at 30fps) with 105 video and 105 audio clips and no
gaps. The 105 markers are red at each cut position, one per removed span.

On this host Resolve cannot read AAC audio, so a rendered file must carry PCM
(`dr-import` produces PCM s16le in a MOV container). `vosilence render` now
defaults to `pcm_s16le` in a `.mov` and warns if you ask for a lossy codec.

## How it works

```mermaid
flowchart LR
  A[recording_dr.mov] -->|silencedetect| B[detect.py]
  B -->|silence intervals| C[refine.py]
  C --> D[plan.py]
  D -->|Segment + CutPlan| E[incut.py]
  D -->|markers + cut| F[cli.py cut / resolve]
  D -->|same plan| G[render.py]
  E -->|cut timeline| H[Resolve]
  F -->|cut timeline| H
  G -->|verified file| I[render.mov]
```

1. **Detect** -- `ffmpeg silencedetect` finds silent regions at a dB threshold
2. **Refine** -- merge micro-silences, pad speech boundaries, drop degenerate
   regions. This is the only place a cut boundary is decided.
3. **Plan** -- intervals become `Segment`s carrying `source`, `action`, and
   `reason`. A plan with a gap or overlap is refused rather than acted on.
4. **Cut or render** -- two backends, one plan. `cut` and `resolve` edit the
   active timeline; `render` writes a standalone file.

`incut.py` places the kept segments on the active timeline with
`MediaPool.AppendToTimeline`, which is how Resolve edits when no split API
exists: you do not delete the silence, you place what survives. See
[`docs/RESOLVE_API.md`](docs/RESOLVE_API.md) for the measured surface, including
what does not work.

## Session profiles

| Profile | Threshold | Min silence | Padding | Status |
|---------|-----------|-------------|---------|--------|
| speech | -35 dB | 0.5s | 0.3s | Active |
| interview | -35 dB | 0.8s | 0.5s | Reserved |

The interview profile is architecturally present (protection rules for prayer/meditation/Q&A segments) but not yet active. Add custom profiles via `vosilence.yaml`:

```yaml
profiles:
  meditation:
    threshold_db: -45.0
    min_silence_sec: 2.0
    padding_sec: 1.0
    protected_keywords: [om, shanti, peace]
```

## Development

```bash
pip install -e ".[dev]"
python3 -m pytest tests/ -q
```

<!-- derived:tests -->417<!-- --> tests. The suite includes live DaVinci Resolve tests that drive a real
Resolve Studio instance; they skip themselves when Resolve is not reachable, so
the suite stays green on a machine without it. Run them on a machine with
Resolve before trusting a change to `vosilence/resolve.py` or
`vosilence/incut.py` — a mocked Resolve cannot catch a wrong API path,
because a mock defines whatever method you ask for.

## License

MIT

## Documentation

- [Architecture](docs/ARCHITECTURE.md) — component design, invariants, verification map
- [Outline](docs/OUTLINE.md) — how the parts fit together, in pipeline order
- [Intent](docs/INTENT.md) — project goals, acceptance claims, decision boundaries
- [Runbook](docs/RUNBOOK.md) — exact commands and environment traps
- [Agent interface](docs/AGENT_INTERFACE.md) — the whole CLI surface for agents, in one place