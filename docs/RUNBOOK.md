# Runbook — exact commands, environment traps

| task | command | traps |
|---|---|---|
| refresh the generated zones (counts, indexes, views) | `./scripts/genome emit` | stale until re-run: a generated zone shows old counts after entity writes, and hand-editing one is E006 |
| run the linter | `./scripts/genome lint` | must be green before `genome close` |
| check project state | `./scripts/genome wake` | shows current state, resume point, operator asks |
| run tests | `python3 -m pytest tests/ -v` | requires pytest; install with `pip install pytest` |
| detect silence in a file | `vosilence detect "input.mov"` | ffmpeg must be on PATH; output is a table of silence ranges |
| detect and output JSON | `vosilence detect "input.mov" --json` | stdout is valid JSON for piping |
| detect with custom threshold | `vosilence detect "input.mov" --threshold -40 --min-silence 1.0` | lower threshold = more sensitive (catches quieter speech as sound) |
| send cuts to Resolve | `vosilence detect "input.mov" --resolve` | Resolve must be running with scripting enabled |
| use interview profile | `vosilence detect "input.mov" --profile interview` | interview profile is reserved; protection rules are defined but not yet active |

## Capabilities and tools

What this project provides and consumes, and the tool that does each.

| Capability | Tool | How |
|---|---|---|
| Silence detection | ffmpeg `silencedetect` | Subprocess call; parses `silence_start`/`silence_end` from stderr |
| Interval optimization | vosilence.detect (custom) | Merge short intervals, stretch audible edges, combine fragments |
| Session profiles | vosilence.config | YAML/JSON config with per-profile thresholds, padding, protection rules |
| Cut plan export | vosilence.export | JSON, table, and Resolve timeline format |
| Resolve integration | DaVinci Resolve Python API | Connects to running Resolve via `/opt/resolve/Developer/Scripting/Modules/` |
| Config management | vosilence.config | `vosilence.yaml` at repo root or `~/.config/vosilence/config.yaml` |

## Not available here

- **No video encoding**: Vosilence never re-encodes video. Final render is Resolve's job.
- **No audio processing**: No denoising, normalization, or EQ. Audio passes through untouched.
- **No multi-track support**: Only the first audio and video stream are processed.
- **No live input**: Batch processing of files only; pipes/stdin are not supported.
- **No DaVinci Resolve without Studio**: The scripting API requires a Studio license.