---
ID: "AD-003"
Title: "Ship speech-only with the interview profile reserved, so interview support is a config change rather than a code change"
Status: "Active"
Date: "2026-11-24"
Description: "Ship speech-only with the interview profile reserved, so interview support is a config change rather than a code change"
---

# AD-003: Ship speech-only with the interview profile reserved, so interview support is a config change rather than a code change

Immutable once numbered: a correction is a new record that supersedes this one.

## Context

The Law of One India study sessions are speech-only today: a single
speaker or a small group talking, no prayers, no meditation, no structured Q&A
blocks. But the recording format is stable and the series will likely grow other
segment types, where a long natural pause is content rather than dead air.

Building those protections now would mean guessing at rules for segments that do
not exist yet. Building nothing would mean a code change when they arrive.

## Decision

Ship one active profile (`speech`) and reserve `interview` in
`BUILTIN_PROFILES` with `active = False`. The interview profile carries the shape
of the answer already: a longer `min_silence_sec`, more generous `padding_sec`, and
populated `protected_keywords`. `protected_ranges` and `_apply_protection` are
implemented and tested, so time-range protection works today.

The CLI refuses an inactive profile with a clear message rather than silently
running with defaults.

Activating interview support is therefore a config change (flip `active`, supply
the protection rules), not a code change.

## Consequences

+ The protection machinery is tested now (`_apply_protection`), so the reserved
  profile is not untested code waiting to fail.
+ Adding a new session type is a config edit, matching the pluggable-profile
  invariant in docs/ARCHITECTURE.md.
+ `--profile interview` fails loudly instead of half-working.
- A reserved profile is a profile nobody exercises end to end. Its thresholds
  (-35 dB, 0.8s, 0.5s) are guesses pending a real interview recording.
- `protected_keywords` has no reader yet: no ASR or transcript integration
  exists, so the keyword list is inert. It is declared for when one lands.
- Two profiles is a small registry; if session types proliferate, the config
  file format is the thing that will need work.

## Revisions

- 2026-11-24: created
