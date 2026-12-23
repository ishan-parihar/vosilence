# vosilence for agents

The whole surface, in one place. If you are an agent driving vosilence, this is
everything you need; you do not need the README or the runbook.

vosilence edits a **DaVinci Resolve timeline in place**. Resolve must be running
with scripting enabled. It does not render a file unless you ask it to.

## The loop

Every command that emits `--json` also emits a `next` block. Follow it; do not
reconstruct the pipeline from memory.

```
detect -> plan -> cut -> (render | broll)
```

When the deliverable is a file rather than a timeline, `unsilence FILE`
collapses detect+plan+render into one command; it emits the same `rendered`
`next` block `render` does. Use `plan` + `render` separately only when the cut
decision must be inspected before anything is written.

```json
{"next": {"step": "detected",
          "commands": [{"argv": ["vosilence","plan","recording.mov","-o","cutplan.json","--json"],
                        "why": "..."}]}}
```

`argv` is a real command line. Run it verbatim. `step` is the pipeline's own
vocabulary, so a caller that has seen one output has seen them all:
`detected`, `planned`, `cut`, `rendered`, `broll_placed`, `checked`.

## Commands

| Command | Does | Needs Resolve |
|---|---|---|
| `detect FILE --json` | Silence spans, kept duration, next step | No |
| `plan FILE --json` | Writes the cut plan, the single authority on what is cut | No |
| `cut PLAN --json` | Edits the active timeline, then re-reads it to verify | Yes |
| `render PLAN -o OUT --json` | Renders to a file (the escape hatch) | No |
| `unsilence FILE -o OUT --json` | Detect + plan + render in one step; the file deliverable without a plan file | No |
| `broll PLAN --cues CUES --json` | Overlays b-roll on a higher track | Yes |
| `words --transcript T --silences S --duration D --json` | Word timings | No |
| `check --json` / `doctor --json` | Is Resolve reachable / what is wrong | No |

`cut` and `broll` verify against the timeline, not against the plan's arithmetic.
A `verified: false` means the edit did not land; do not report success.

## Cutting by topic, not by silence

`detect` finds silence. To cut by *meaning*, get word timings first:

```bash
vosilence words --transcript transcript.txt --silences sil.json \
  --duration 4320 --anchors anchors.json --out words.json --srt words.srt --json
```

Then search `words.json` for your topic, take the timestamps, and cut those spans.
Each word is `{"i", "start", "end", "word"}` in seconds.

**Pass `--anchors` on anything longer than a few minutes.** Anchors are
`[[seconds, words_before], ...]`, one per fixed-length transcription chunk.
Without them words are spread evenly, which assumes constant speech density; on
the 72-minute test recording that put audio from 5:15 at 7:32. The JSON's
`accuracy` field says which mode ran, because the two are not comparable.

## What is guaranteed, and what is not

- Word timings are **measured** when a local ASR produced them, **derived** when
  only text was available. `accuracy` in the JSON tells you which.
- `verified` is always checked against the artefact, never the plan.
- A command that cannot do the work exits non-zero with the reason on stderr.
  It does not print a traceback and it does not return success after a failure.

## Not in scope

vosilence does not transcribe, render arbitrary compositions, or edit anything
outside Resolve. Three upstream repos were surveyed for this surface
(`docs/decisions/AD-006`): hyperframes (Apache-2.0, HTML renderer), remotion
(React renderer, non-MIT license), OpenMontage (AGPL, re-encodes). None edits a
Resolve timeline, so none is vendored. `external-repos/` holds the clones for
reference only.
