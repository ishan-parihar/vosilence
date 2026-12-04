# Records — decisions (AD) and regressions (RG)

Generated zones below are written by `genome rec emit`; never hand-edit them.
Topic → governing record notes go above the zones.

<!-- genome:zone records sha=548b6e596dc4 -->
**Decisions** (5)

| ID | Title | Status | Description |
|---|---|---|---|
| AD-001 | Detect silence with ffmpeg silencedetect, ported from unsilence, and hand the cut plan to Resolve rather than re-encoding | Active | Detect silence with ffmpeg silencedetect, ported from unsilence, and hand the cut plan to Resolve rather than re-encoding |
| AD-002 | Build the Resolve timeline from the imported clip and validate marker frames ourselves, because AddMarker accepts any frame id | Active | Build the Resolve timeline from the imported clip and validate marker frames ourselves, because AddMarker accepts any frame id |
| AD-003 | Ship speech-only with the interview profile reserved, so interview support is a config change rather than a code change | Active | Ship speech-only with the interview profile reserved, so interview support is a config change rather than a code change |
| AD-005 | Cut inside Resolve by placing kept segments with MediaPool.AppendToTimeline, not by rendering | Active | Cut inside Resolve by placing kept segments with MediaPool.AppendToTimeline, not by rendering |
| AD-006 | Use upstream video repos as subprocesses, never vendor them; take real ASR word timings over derived ones | Active | Survey of hyperframes, remotion and OpenMontage: integrate none, port two ideas, and replace derived word timings with measured ones from local faster-whisper |
<!-- genome:end records -->

<!-- genome:zone idmap sha=c02eb6e82e2c -->
| Retired | Owner now | Status |
|---|---|---|
| AD-004 | AD-005 | Superseded |
<!-- genome:end idmap -->
