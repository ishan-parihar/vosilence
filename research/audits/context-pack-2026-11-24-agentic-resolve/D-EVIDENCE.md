# D-EVIDENCE — what has been measured, and what it bounds

Every figure below was measured on this host during this session unless the
line names another source. Each names its artefact so the reviewer can check it.

## Measured this session, live

| # | claim | value | artefact / command |
|---|---|---|---|
| E1 | Resolve version | 21.0.4 | `vosilence check` |
| E2 | Active timeline before this session's run | "Timeline 1", 1 video + 1 audio clip, 0 markers. **CORRECTED after review (V5):** the 128164-frame figure recorded here was a misread of a different timeline; the pre-cut length implied by E4+E5 is 130,307 frames, within 3 of the 130,310-frame source | Resolve API read |
| E3 | Source media | `Impromptu Google Meet Meeting - Nov 22 2026_dr.mov`, 834,793,411 bytes, 1280x720, H.264, **Linear PCM** audio | `pool.GetClipProperty` |
| E4 | Silence detection at defaults (-35dB, 0.5s, 0.3s padding) | 211 cuts, 439.7s removed, 3903.9s kept | `vosilence resolve` stderr |
| E5 | Timeline after cut | 117116 frames (3903.867s), 211 video + 211 audio clips, 0 gaps | Resolve API read |
| E6 | Markers after cut | 210, all on a clip start, 0 at the timeline end | Resolve API read |
| E7 | Idempotency | second consecutive `resolve` run produced identical clip count, frame span, gaps, marker count | Resolve API read |
| E8 | Wall time for one full resolve run | 15-21s (detection dominates) | `time` |

## Measured this session, headless STT

| # | claim | value | artefact / command |
|---|---|---|---|
| S1 | handy headless mode exists and works | exit 0, JSON to stdout | `handy --transcribe-file /tmp/speech16.wav --json` |
| S2 | Model actually loaded | `handy-computer/canary-180m-flash-gguf/canary-180m-flash-Q8_0.gguf` | stderr |
| S3 | Backend | CPU (Vulkan backend also registered; selected CPU), 4.558s audio in 0.709s = **6.43x real time** (4.87x including `load_ms: 226`). **CORRECTED after review (V4):** 6.5x was an arithmetic slip | stderr |
| S4 | Output fields | `{audio_secs, best_ms, bound_backend, load_ms, model, requested_device, rtf, text, transcribe_ms}` | stdout |
| S5 | **No word or segment timings anywhere in the output** | — | stdout, inspected |
| S6 | `handy --list-models --json` | **panics**, GTK backend init fails headless | stderr |
| S6b | `handy --list-models` (no `--json`) | **works**, lists the catalogue | stdout |
| S6c | Installed models | 2 of 73: `canary-180m-flash`, `parakeet-unified-en-0.6b` | stdout |
| S6d | Timestamp support, both installed models | **neither** reports it; `supports_streaming`/`supports_translate` only | stderr |
| S6e | Timestamp-capable models in catalogue | exist (`"timestamps": true` entries in the binary) but none installed | `strings /usr/bin/handy` |
| S6f | `.srt` sidecar from headless path | **none written**; `.srt` appears 0 times in the binary | `strings`, filesystem |
| S7 | Model catalogue size | 73 catalog models seeded into the registry | stderr |
| S8 | Transcription quality on a synthetic line | input "hello this is a test of the transcription system, um, you know, basically" → output "The load is in a test on the transcription system, you know, basically." | stdout |

Note on S8, **CORRECTED after review (V3)**: I first wrote that the fillers
"survived into the text". Re-run live, they do not: input
"...system, um, you know, basically" returns
"...system, you know, basically" -- **"um" is silently dropped**, and "hello
this is" became "The load is". This is worse than a missing timestamp: a model
that deletes disfluencies cannot be aligned against them, so forced alignment of
this output is impossible, not merely unbuilt.

## Measured this session, from source reading

| # | claim | value | artefact |
|---|---|---|---|
| R1 | openscript MCP tool count | 108 | `grep -c '"name":' crates/openscript-mcp/src/tools.rs` |
| R2 | openscript filler detection callers | 1, in `openscript-tauri`, none in `openscript-mcp` | `grep -rn detect_filler_words crates/` |
| R3 | vosilence authored surface | 3,237 lines / 11 modules | `wc -l src/vosilence/*.py` |
| R4 | Resolve MCP main server size | 36,633 lines, 20 tools | `wc -l`, `grep name=` |
| R5 | Resolve MCP has its own silence ripple | `edit_engine.plan_silence_ripple` + `execute_silence_ripple`, confirm-token gated | `src/server.py` |
| R6 | Resolve MCP tool catalog shape | descriptors with `when_to_use`, `not_for`, `gate`, `mode ∈ {deterministic, resolve}` | `resolve-advanced/server/tool-catalog.mjs` |
| R7 | vosilence tests | 196 pass, 1 skipped, ruff clean | `python -m pytest -q` |

## Bounded, not measured

- Resolve's behaviour for placing a *different* `mediaPoolItem` at a chosen
  `recordFrame` on a higher track index. The 210-210 clip layout was all one
  media item on one track. **B-roll insertion is unmeasured.**
- Whether a *timestamp-capable* handy model would emit word timings through
  `--transcribe-file`. The catalogue has such models (S6e) but none is installed,
  and the headless output shape is unmeasured for them (S6d, S6f).
- The 21.1 `GetTranscription` API. Unavailable on 21.0.4.
- Whether `MediaPool.ImportTimelineFromFile` exists on 21.0.4.5. Explicitly
  listed as not verified in the prior round.