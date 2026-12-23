# Runbook — exact commands, environment traps

| task | command | traps |
|---|---|---|
| install the tool | `pip install -e .` | system Python may need `--break-system-packages` on Arch |
| refresh generated zones | `genome emit` | stale until re-run: a zone shows old counts after entity writes, and hand-editing one is E006 |
| run the linter | `genome lint` | must be green before `genome close` |
| check project state | `genome wake` | shows current state, resume point, operator asks |
| run the full test suite | `python3 -m pytest tests/ -q` | <!-- derived:tests -->417<!-- --> tests; live Resolve tests skip themselves if Resolve is down |
| is Resolve reachable? | `vosilence check` | exit 0 = connected, 1 = not; Resolve must be running with scripting on Local |
| detect silence, print plan | `vosilence detect "<file>" --min-silence 1.0` | ffmpeg must be on PATH; ~2.3s on a 72-min file |
| detect and emit JSON | `vosilence detect "<file>" --json` | stdout is JSON; the progress lines go to stderr |
| send cuts to Resolve | `vosilence resolve "<file>" --min-silence 1.0 --fps 30` | Resolve must be running; cuts the **active** timeline in place and marks it (it does not create a timeline) |
| tune the threshold | `vosilence detect "<file>" --threshold -40 --min-silence 1.0` | lower dB = more sensitive; quiet speech below the threshold is cut as silence |
| write the plan without touching Resolve | `vosilence plan "<file>" -o cutplan.json` | the input to `cut`/`render`; safe to run any time |
| cut the active timeline from a plan | `vosilence cut cutplan.json` | cuts the timeline the operator is looking at, in place, and verifies the result |
| render a plan to a file | `vosilence render cutplan.json -o cut.mov` | ffmpeg path; PCM audio in a MOV, because Resolve here cannot read AAC |
| unsilence a file in one step | `vosilence unsilence "<file>"` | detect+plan+render, no Resolve; writes `<name>-unsilenced` next to the input; video and audio-only both work |
| use the interview profile | `vosilence detect "<file>" --profile interview` | reserved and inactive: refuses with exit 1 by design |

## Verified run (2026-11-23, Resolve Studio 21.0.4.5)

```
$ vosilence check
OK  DaVinci Resolve 21.0.4 connected.

$ vosilence detect "Impromptu Google Meet Meeting - Nov 22 2026_dr.mov" --min-silence 1.0
Cut plan: 105 silence region(s)
Duration: 01:12:23.670 -> 01:05:55.661 (cut 06:28.009, 8.9%)

$ vosilence resolve "Impromptu Google Meet Meeting - Nov 22 2026_dr.mov" --min-silence 1.0 --fps 30
  Timeline: Timeline 1, Markers added: 104
```

The resulting timeline holds 104 markers (one per join) and its earliest marker sits
exactly at the timeline start frame. Re-running is idempotent: the second run produces
the same timeline, because the cut is planned from the source media, not from whatever
the previous run left behind.

The marker count is `keeps - 1`, not `cuts`. A plan for the sample above cuts 105 spans
and keeps 105, and the last keep runs to the end of the file -- its boundary is the end
of the edit, not a join between two kept spans, so 105 cuts give 104 markers. A cut at
the very end of the media is a real thing (trailing silence) and it gets no marker.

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
| Filler detection | vosilence.filler | word/phrase scan over a transcript; pure function |
| Filler cuts | vosilence.build.plan_from_reasons | filler spans become cut spans in the same plan, each keeping its own reason |
| B-roll placement | vosilence.broll | second video track, verified by re-reading the track |
| Live verification | vosilence.verify | reads the timeline back and asserts span, counts and gaps |

## Not available here

- **No video encoding on the edit path**: `cut` and `resolve` move existing frames inside Resolve and never re-encode. `render` is the separate file-deliverable path and it does encode (`libx264` by default); AD-005 made the in-place edit the product, it did not remove the render.
- **No audio processing**: No denoising, normalization, or EQ. Audio passes through untouched.
- **No multi-track *ingest***: only the first audio and video stream are processed.
  B-roll is the exception -- `vosilence broll` places media on a higher video track.
- **No live input**: Batch processing of files only; pipes/stdin are not supported.
- **No DaVinci Resolve without Studio**: The scripting API requires a Studio license.