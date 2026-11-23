# C-ASK: the decisions that are open

Four questions, each of which a proposal must answer.

## Q1. What is the deliverable surface?

(a) Resolve timeline with markers, human does the edit by hand.
(b) Resolve timeline with actual cuts performed, human reviews and renders.
(c) A rendered file, produced automatically, with a Resolve timeline as provenance.

The operator asked for (b) or (c): "fix this bug towards automated editing". L1
permits (b) and (c) and rules out (a) as terminal. But (b) and (c) are different
builds: (b) needs Resolve-side segment assembly, (c) needs an ffmpeg render.

## Q2. If Resolve-side (b): how are segments assembled, given no split API?

Mechanism A (SetMarkInOut + AppendToTimeline) measures as functional but the
resulting timeline cannot be enumerated by the API, so the system cannot verify
its own output. That is a correctness hole: the tool would report success and be
unable to prove it.

Alternatives not yet measured:

- `Timeline.CreateCompoundClip` then edit inside it
- `Timeline.DetectSceneCuts` to get split points, then DeleteClips
- Importing the file once per segment as a separate MediaPoolItem

## Q3. What is the single source of truth for cut boundaries?

Currently the cut plan is computed twice by two code paths that disagree:
`detect_silence(min_duration=1.0)` gives 198 silent regions, and
`refine_intervals(profile)` re-filters at `profile.min_silence_sec` (0.5s) giving
151. The CLI reports 105. Three different numbers for one question.

A proposal must name which is authoritative and delete the others, or the STT
layer will inherit the same ambiguity.

## Q4. Where does STT fit, and does it change the cut model?

The operator's stated next step: transcribe with timestamps, then use the text to
remove filler words and unwanted sequences based on the objective.

Filler-word removal cannot be done by silence detection alone, because "um" is
speech, not silence. It needs a different unit of edit: a WORD range, not a
silence range. That means the cut plan's data model must express "cut from word
N to word M", which silence intervals cannot represent.

Question: does the cut model need redesigning now, or can words be mapped onto
the existing interval model later?