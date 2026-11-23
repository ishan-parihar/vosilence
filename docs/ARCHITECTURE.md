# Architecture

The current design model, not a claim that the code conforms to it. Where
implementation and this document disagree, the disagreement is a finding: amend this
document or the code, and say which in the worklog.

## Components

| Component | Owns | Never does |
|---|---|---|
| `vosilence.detect` | Silence detection via `ffmpeg silencedetect`, interval optimization (merge, stretch, combine) | Does not render video or touch Resolve |
| `vosilence.refine` | Session-type-aware refinement rules: speech profile, interview profile (reserved), segment protection | Does not detect silence; consumes `Intervals` from detect |
| `vosilence.export` | Output formats: JSON cut plan, human-readable table, DaVinci Resolve timeline integration | Does not detect or refine |
| `vosilence.resolve` | DaVinci Resolve Python API bridge: connect, import media, create timeline, place markers | Does not detect silence; consumes cut plans from export |
| `vosilence.cli` | CLI entry point, argument parsing, config loading, profile selection | Does not implement core logic; delegates to modules |

## Invariants

1. **Detection is ffmpeg-only**: All silence detection uses `ffmpeg silencedetect`. No other
   audio analysis library is used for the core detection pass.
2. **Cut plans are declarative**: The output of detect+refine is a list of `(start, end, is_silent)`
   tuples. Any consumer (JSON, Resolve, future formats) works from this list.
3. **Resolve integration is optional**: The tool must work without Resolve running. The
   `--resolve` flag is opt-in; JSON/table output works standalone.
4. **Audio/video sync**: Cut ranges apply to both audio and video equally. We never offset one
   without the other.
5. **Profile system is pluggable**: New session types (interview, meditation, Q&A) are added
   as config profiles, not code changes to the core detection logic.

## Failure domains

- **ffmpeg not found**: Detection fails immediately with a clear error message.
- **Resolve not running**: `--resolve` flag fails with a message to start Resolve first.
  JSON/table output is unaffected.
- **Resolve scripting API not found**: Clear error about missing `/opt/resolve/Developer/Scripting/`.
- **No silence detected**: The tool reports "no silence found" and exits cleanly. This is not an error.
- **entirely silent file**: Detection returns zero audible segments. The tool refuses to produce
  an empty cut plan (exit 1, per unsilence behavior).
- **Network audio with high noise floor**: Silence threshold must be tuned. The tool reports
  the detected mean volume so the user can calibrate.

## Verification map

| Claim | Invariant | Check | Evidence path |
|---|---|---|---|
| AC-1 | Detection is ffmpeg-only | `vosilence detect <file>` produces cut ranges matching `ffmpeg silencedetect` output | `tests/test_detect.py` |
| AC-2 | Resolve integration is optional | `--resolve` flag is opt-in; without it, JSON/table output works | `tests/test_export.py` |
| AC-3 | Cut plans are declarative | JSON output contains `kept` and `silences` arrays with start/end floats | `tests/test_export.py` |
| AC-4 | Profile system is pluggable | Speech profile loads from config; interview profile is defined but not active | `tests/test_config.py` |
| AC-5 | Works with actual recording | Detection on the 72-min Google Meet .mov produces a valid plan | `tests/test_integration.py` |
| AC-6 | Interview profile protection | Config loads with protection rules; rules apply to segment filtering | `tests/test_refine.py` |

| Surface | Declaration | Proof |
|---|---|---|
| CLI | `vosilence detect <file>` / `vosilence resolve <file>` | `genome init --surface cli` |
| Library | `from vosilence import detect, refine, export` | Python import test |

## Command surface

The CLI exposes two subcommands:

- `vosilence detect <file>` — detect silence and print a cut plan (table or `--json`)
- `vosilence resolve <file>` — detect silence and place markers on the DaVinci Resolve timeline

Global flags: `--threshold` (dB, default -35), `--min-silence` (seconds, default 0.5),
`--padding` (seconds, default 0.3), `--profile` (speech|interview, default speech),
`--json` (output JSON), `--resolve` (send to Resolve, implies detect).