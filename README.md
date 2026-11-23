# vosilence

Silence clipping for DaVinci Resolve — automatic editing for long-form videos.

Detects silent gaps in your recordings and places cut markers on a DaVinci Resolve timeline, so you review and render in Resolve instead of scrubbing frame by frame.

Built on [unsilence](https://github.com/lagmoellertim/unsilence)'s `ffmpeg silencedetect`-based interval detection with custom refinement rules for speech content. The architecture is ready for interview-mode profiles (prayer, meditation, Q&A protection) but ships speech-only.

## Install

```bash
git clone https://github.com/ishanparihar/vosilence.git
cd vosilence
pip install -e .
```

Requires: Python 3.11+, ffmpeg on PATH, DaVinci Resolve Studio (for `--resolve` flag).

## Usage

### Detect silence and print a cut plan

```bash
vosilence detect "my-recording.mov"
```

### Output JSON for pipelines

```bash
vosilence detect "my-recording.mov" --json
```

### Send cuts to DaVinci Resolve

```bash
vosilence resolve "my-recording.mov"
```

Resolve must be running with scripting enabled. Vosilence imports the media, creates a timeline, and adds color-coded markers (red = cut, green = keep) at every cut boundary.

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

## How it works

1. **Detect** — `ffmpeg silencedetect` finds silent regions at a configurable dB threshold
2. **Refine** — Custom rules merge micro-silences, pad speech boundaries, and protect segments (interview mode)
3. **Export** — Cut plan as JSON, table, or DaVinci Resolve timeline markers

Vosilence never re-encodes video. The final render is DaVinci Resolve's job.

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
python3 -m pytest tests/ -v
```

## License

MIT

## Documentation

- [Architecture](docs/ARCHITECTURE.md) — component design, invariants, verification map
- [Intent](docs/INTENT.md) — project goals, acceptance claims, decision boundaries
- [Runbook](docs/RUNBOOK.md) — exact commands and environment traps