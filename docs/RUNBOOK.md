# Runbook — exact commands, environment traps

| task | command | traps |
|---|---|---|
| install the tool | `pip install -e .` | system Python may need `--break-system-packages` on Arch |
| refresh generated zones | `./scripts/genome emit` | stale until re-run: a zone shows old counts after entity writes, and hand-editing one is E006 |
| run the linter | `./scripts/genome lint` | must be green before `genome close` |
| check project state | `./scripts/genome wake` | shows current state, resume point, operator asks |
| run the full test suite | `python3 -m pytest tests/ -q` | 193 tests; live Resolve tests skip themselves if Resolve is down |
| is Resolve reachable? | `vosilence check` | exit 0 = connected, 1 = not; Resolve must be running with scripting on Local |
| detect silence, print plan | `vosilence detect "<file>" --min-silence 1.0` | ffmpeg must be on PATH; ~2.3s on a 72-min file |
| detect and emit JSON | `vosilence detect "<file>" --json` | stdout is JSON; the progress lines go to stderr |
| send cuts to Resolve | `vosilence resolve "<file>" --min-silence 1.0 --fps 30` | Resolve must be running; creates a `vosilence_auto` timeline with 2 markers per region |
| tune the threshold | `vosilence detect "<file>" --threshold -40 --min-silence 1.0` | lower dB = more sensitive; quiet speech below the threshold is cut as silence |
| use the interview profile | `vosilence detect "<file>" --profile interview` | reserved and inactive: refuses with exit 1 by design |

## Verified run (2026-11-23, Resolve Studio 21.0.4.5)

```
$ vosilence check
OK  DaVinci Resolve 21.0.4 connected.

$ vosilence detect "Impromptu Google Meet Meeting - Nov 22 2026_dr.mov" --min-silence 1.0
Cut plan: 105 silence region(s)
Duration: 01:12:23.670 -> 01:05:55.661 (cut 06:28.009, 8.9%)

$ vosilence resolve "Impromptu Google Meet Meeting - Nov 22 2026_dr.mov" --min-silence 1.0 --fps 30
  Timeline: vosilence_auto, Markers added: 210
```

The resulting `vosilence_auto` timeline spans frames 108000-238311 (130311 frames =
4343.7s at 30fps), holds 210 markers (105 Red CUT + 105 Green KEEP), and its earliest
marker sits exactly at the timeline start frame.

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