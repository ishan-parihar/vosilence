# E-ANALYSIS — the artefacts under review, verbatim

## E1. The cut plan schema (src/vosilence/plan.py)

```python
class Action(str, Enum):
    """What happens to this segment in the output."""
    KEEP = "keep"
    CUT = "cut"


class Reason(str, Enum):
    """Why the decision was made.

    `SILENCE` is the only reason silence detection can produce. `FILLER` and
    `OBJECTIVE` belong to the STT layer; `PROTECTED` marks a region the profile
    forbids cutting even though it is silent.
    """
    SILENCE = "silence"
    FILLER = "filler"
    OBJECTIVE = "objective"
    PROTECTED = "protected"


class Source(str, Enum):
    """What the audio in this range actually is, as measured.

    Kept separate from `action` because a filler word is speech that we cut,
    and a protected prayer is silence that we keep. Collapsing the two is the
    bug this module exists to prevent.
    """
    SILENCE = "silence"
    SPEECH = "speech"
```

The schema already anticipates the STT layer: `Reason.FILLER` and
`Reason.OBJECTIVE` exist, and `Source` is deliberately orthogonal to `Action`.
What does **not** exist yet is any producer of those reasons, and any exemption
from padding for them.

## E2. The padding pass (src/vosilence/refine.py, `_apply_padding`)

```python
    for i, iv in enumerate(intervals.intervals):
        if not iv.is_silent:
            # Audible: expand by padding_sec on each side
            ...
        else:
            # Silence: shrink by padding_sec on each side
            new_start = iv.start
            new_end = iv.end

            if i > 0:
                new_start = min(iv.end, iv.start + padding_sec)
            if i < len(intervals.intervals) - 1:
                new_end = max(iv.start, iv.end - padding_sec)

            # Only keep silence if it's still meaningful after padding
            if new_end > new_start:
                new_intervals.append(Interval(new_start, new_end, is_silent=True))
```

With the default `padding_sec = 0.3`, a silent interval of length L becomes
`L - 0.6` and is **dropped entirely when L <= 0.6s**. A filler-word cut is
typically 0.2-0.5s. So today, a filler cut expressed as `is_silent=True`
survives padding only if it is longer than 0.6s, which most are not.

This is the mechanism the prior round named H9. It is still present.

## E3. The cut itself (src/vosilence/incut.py, the placement loop)

```python
    infos: list[dict] = []
    record = timeline_start_frame
    for start, end in kept_frame_ranges(cut_plan):
        duration = end - start
        if duration <= 0:
            raise CutError(...)
        for media_type in (VIDEO_MEDIA_TYPE, AUDIO_MEDIA_TYPE):
            infos.append({
                "mediaPoolItem": media_pool_item,
                "startFrame": start,
                "endFrame": end,
                "recordFrame": record,
                "trackIndex": track_index,
                "mediaType": media_type,
            })
        record += duration
```

Every entry carries the **same** `mediaPoolItem`. `trackIndex` is a single
parameter, default 1. There is no code path today that places a *different*
media item, or places on track 2 while track 1 keeps playing. B-roll insertion
would need both.

## E4. openscript's filler detection (crates/openscript-core/src/transcript/analysis.rs)

```rust
const FILLER_WORDS: &[&str] = &[
    "um", "uh", "uhh", "umm", "er", "like", "you know",
    "basically", "actually", "literally", "so", "right", "okay", "well",
];

pub struct FillerWord {
    pub text: String,
    pub start_ms: u64,
    pub end_ms: u64,
    pub segment_id: String,
}

pub fn detect_filler_words(
    segments: &[(String, u64, u64, String)], // (segment_id, start_ms, end_ms, text)
) -> TranscriptAnalysis {
```

Note the shape: it consumes `(segment_id, start_ms, end_ms, text)` — it needs
per-segment timings as **input**. It does not produce them. And its only caller
is `openscript-tauri/src/commands/transcript.rs`, so the 108-tool MCP server
cannot reach it.

Also note the word-level branch assigns `end_ms = start_ms + 500` — a fixed
500ms guess, not a measured word end. So even openscript's filler timings are
approximate at the word level; the accurate ones come from the phrase-level
`contains` branch.

## E5. openscript's transcription output (crates/openscript-transcribe/src/transcriber.rs)

```rust
pub struct TranscribeResult {
    pub output_path: String,
    pub entry_count: usize,
    /// Word-level SRT path (if word alignment succeeded)
    pub word_srt_path: Option<String>,
    /// Phrase-level SRT path (best for EDL building)
    pub phrase_srt_path: Option<String>,
    pub engine: TranscriptionEngine,
}
```

Word-level SRT is `Option` — "if word alignment succeeded". So even openscript
treats word timings as best-effort, with phrase-level as the reliable fallback.

## E6. handy's actual output (measured, this host)

```json
{"audio_secs":4.5580625,"best_ms":709,"bound_backend":"CPU","load_ms":226,
 "model":"handy-computer/canary-180m-flash-gguf/canary-180m-flash-Q8_0.gguf",
 "requested_device":"settings","rtf":6.[REDACTED:card],"text":"The load is in a test on the transcription system, you know, basically.",
 "transcribe_ms":[709]}
```

One field carries content: `text`. There is no `segments`, no `words`, no
`timestamps`. The `transcribe_ms` array is a timing of the *run*, not of the
speech.

## E7. The Resolve MCP's silence ripple (src/server.py, edit_engine)

Already present, with a confirm-token gate:

```python
_TOKEN_GATED_DESTRUCTIVE_ACTIONS = frozenset({
    ...
    ("edit_engine", "execute_silence_ripple"),
    ("edit_engine", "execute_swap"),
    ...
})
```

And its post-assembly verification is explicit about not trusting the append:

> "Placed counts come from the assembler's post-assembly re-read of the
> timeline, never from what `AppendToTimeline` returned — see
> `_snapshot_track_item_counts` for why the append's reply is not evidence."

That is the same rule as vosilence's L4, arrived at independently.

## E8. The Resolve MCP's tool descriptor shape (resolve-advanced/server/tool-catalog.mjs)

```js
export const descriptorSchema = z.object({
  id: z.string(),
  summary: z.string(),
  when_to_use: z.string(),
  inputs: z.array(z.string()).default([]),
  deterministic: z.boolean().default(true),
  locality: z.enum(['local', 'resolve', 'cloud']).default('local'),
  cost_class: z.enum(['free', 'cheap', 'moderate', 'expensive']).default('cheap'),
  gate: z.enum(['none', 'review', 'pass']).default('none'),
  not_for: z.string().optional(),
  output: z.string(),
  tool: z.string().optional(),
  action: z.string().optional(),
  mode: z.enum(['deterministic', 'resolve']).default('deterministic'),
});
```

The `not_for` field is the interesting one: it steers an agent away from the
wrong tool. openscript's 108 tools have no equivalent — they are described by
JSON Schema `description` strings only.

## E9. vosilence's architecture doc, stale (docs/ARCHITECTURE.md)

> "The CLI exposes three subcommands:"

The CLI exposes six: `detect`, `plan`, `render`, `cut`, `resolve`, `check`.
The doc also predates `incut.py`, `plan.py` and `build.py` as separate modules,
and its component table lists `export` as owning "DaVinci Resolve timeline
integration" when that moved to `resolve.py` and `incut.py`.