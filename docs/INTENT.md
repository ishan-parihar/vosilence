# Intent

vosilence is a Python CLI tool that automatically detects and removes silent gaps from
long-form video recordings — specifically, the Law of One India study session recordings —
and places the cuts on a DaVinci Resolve timeline so the user can review and render.

The detection engine is built on [unsilence](https://github.com/lagmoellertim/unsilence)'s
`ffmpeg silencedetect`-based interval detection with custom refinement rules for speech content.

The user (Ishan) records 60-120 minute Google Meet study sessions of the Law of One material.
Manual silence removal is tedious. Vosilence automates detection and places cut markers on a
Resolve timeline for review and final render.

## Outcome

A 72-minute study session gets reduced to ~40-55 minutes of continuous speech with natural
breathing room preserved, without manual frame-by-frame editing. The user reviews the
auto-generated timeline in DaVinci Resolve and renders the final cut.

## Non-goals

- **Not a replacement for DaVinci Resolve**: Vosilence detects and marks; Resolve renders.
  We do not re-encode video on the edit path -- Resolve handles final delivery of the cut
  timeline. `vosilence render` and `vosilence unsilence` are the exceptions, a
  separate file deliverable that does trim/concat and encode, and it is not the
  product path.
- **Not a generic video editor**: No trimming, merging, color correction, titles, or transitions.
  The scope is: detect silence → place cuts on timeline.
- **No audio processing**: We do not denoise, normalize, or EQ. Audio stays as-is.
- **Not a live/streaming tool**: Batch processing of recorded files only.
- **Interview formats not yet active**: The architecture reserves hooks for interview-mode
  (prayer, meditation, Q&A protection) but no such profiles ship yet.

## Acceptance claims

| ID | Claim | Observable result |
|---|---|---|
| AC-1 | Detects silence gaps in a video file and reports cut ranges | `vosilence detect input.mov` prints a table of silence ranges with timestamps |
| AC-2 | Places cuts on a DaVinci Resolve timeline as markers | Timeline shows markers at each cut boundary in Resolve |
| AC-3 | Produces a JSON cut plan for pipeline/automation use | `vosilence detect input.mov --json` outputs valid JSON with kept/cut ranges |
| AC-4 | Speech profile preserves natural pauses (0.5s min silence) | Speech profile cuts gaps ≥0.5s with 0.3s padding, keeps thoughtful pauses |
| AC-5 | Interview profile protects prayer/meditation segments (reserved) | Config loads with `profile=interview` and protection rules are applied |
| AC-6 | Works with the actual 72-minute Google Meet recording format | `vosilence detect "Impromptu Google Meet Meeting - Nov 22 2026_dr.mov"` produces a valid plan |

## Decision boundaries

- **Agent may decide**: threshold values, padding amounts, min-silence duration, output format
  (JSON/table), which Resolve project to target (default: current project).
- **Operator decides**: whether to render (Resolve's job, not ours), whether to keep a specific
  segment flagged for protection, final approval of the cut plan.

## Assumptions

- The input file is a standard video file readable by ffmpeg (MP4, MOV, etc.)
- DaVinci Resolve is running when the `--resolve` flag is used (pid must be active)
- The user has a DaVinci Resolve Studio license (required for scripting API)
- Audio is mono or stereo, single track (multi-track support is future work)
- Python 3.11+ with ffmpeg on PATH
- The Resolve scripting API is at `/opt/resolve/Developer/Scripting/Modules/` on this Linux host