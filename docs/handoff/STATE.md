# State

Current snapshot only (no history: that is the worklog). The first `## ` block is
what `genome wake` shows.

## State — 2026-11-23

**Status:** working, verified end to end on the real artefact.

**What it does now:** `vosilence` is installed as a console script and detects
silence in a long recording, then places the cut plan as markers on a DaVinci
Resolve timeline. Nothing is re-encoded; Resolve renders.

**Verified against:** the 72-minute Law of One India study session
(`Impromptu Google Meet Meeting - Nov 22 2026_dr.mov`) with DaVinci Resolve
Studio 21.0.4.5.

| Run | Result |
|---|---|
| `vosilence check` | OK, Resolve 21.0.4 connected |
| `vosilence detect <file> --min-silence 1.0` | 105 silence regions, 01:12:23 -> 01:05:55 (8.9% cut), 2.3s |
| `vosilence resolve <file> --min-silence 1.0 --fps 30` | `vosilence_auto` timeline, 210 markers |

The `vosilence_auto` timeline spans frames 108000-238311 (130311 frames =
4343.7s at 30fps) and holds 210 markers: 105 Red (CUT) and 105 Green (KEEP).
The earliest marker sits exactly at the timeline start frame, and none are out
of range.

**Test state:** 193 tests pass, lint clean. Live Resolve tests run for real on this
host (Resolve Studio 21.0.4.5 is up), so nothing is skipped in the green run
above. Untested public functions: 0 (was 12).
`tests/test_resolve.py` drives live Resolve with a skip guard, so the suite
stays green on a machine without Resolve.

**Open decisions:** none blocking.

**Known limits:** detection is energy-based `silencedetect`, so `--threshold`
needs tuning per recording (the Nov 22 session measures mean -22.2 dB, and
-35 dB at 1.0s min-silence was the working setting). The `interview` profile is
reserved and inactive by design (AD-003). `protected_keywords` has no reader
until a transcript/ASR integration lands.

**Resume here:** to change cut aggressiveness, tune `--threshold` and
`--min-silence` and re-run `vosilence detect` before touching Resolve. To
activate the interview profile, flip `active` in `BUILTIN_PROFILES` and supply
protection rules. See AD-001, AD-002, AD-003 for why the current shape was
chosen.