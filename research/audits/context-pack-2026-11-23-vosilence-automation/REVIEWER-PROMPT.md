# REVIEWER PROMPT

You are reviewing a small Python tool called **vosilence**. It detects silence in
long video recordings and places cut markers on a DaVinci Resolve timeline.

**Treat the pack's claims as CLAIMS TO AUDIT, not as ground truth.** Where the
pack asserts something, check it against the artefact named beside it. Where you
cannot verify a claim from the pack, say **"not in evidence"** rather than
inferring.

The tool works as a marker placer. It does not perform the edit. The operator
wants it to perform automated editing, and has asked for a re-architecture.

Answer these five questions. For each, give a direct recommendation, not a survey
of options.

## 1. Is the marker-only design the right terminal state, or must the tool cut?

The pack's A-STATE and C-ASK describe three possible deliverables. B-LAW L1 says
the operator reviews in Resolve before any render, and L4 says markers are a
review surface, not the deliverable. Given those constraints and the measured API
facts in C-MEASURED, which deliverable should this tool produce, and what is the
smallest build that reaches it?

## 2. Resolve has no split API. How should segments be assembled?

C-MEASURED establishes that `TimelineItem` has no delete method, that no split or
blade exists anywhere, and that `SetMarkInOut` + `AppendToTimeline` produces a
timeline whose length matches the appends but whose contents the API cannot
enumerate.

That last fact is the crux. A cut mechanism that cannot be verified is not a cut
mechanism. Given only what is in the pack, is Resolve-side assembly viable at all,
or should the ffmpeg trim-and-concat path (measured working, 20 segments, 120.0s,
clean decode) be the primary render path with Resolve used for review?

If you think there is a Resolve-side path the pack missed, name it and say what
would have to be measured to confirm it.

## 3. There are three different answers to "how much is silent". Which is authoritative?

C-ASK Q3 states the problem: `detect_silence(min_duration=1.0)` gives 198 silent
regions, `refine_intervals(profile)` re-filters at the profile's own 0.5s threshold
and gives 151, the CLI reports 105. Three numbers for one question, produced by two
code paths that both run on every invocation.

Recommend which single definition should own the cut boundary, and what the other
code paths should become. Say what the user's `--min-silence` flag should mean once
that decision is made.

## 4. What is the highest-value operational upgrade, and what is the biggest redundancy to delete?

Judge the tool as an agent-operated instrument. The operator runs it through a CLI
and wants high token and tool-call efficiency. Name the one change that most
improves that, and the one thing that should be deleted.

Be specific about deletions. The pack names two candidates: the double threshold in
`_filter_short_silences`, and the `interview` profile that is reserved but has no
activating path. Say whether each should go, and what breaks if it does.

## 5. Does the data model survive the STT layer?

The next layer transcribes with timestamps and removes filler words. C-ASK Q4 asks
whether `Interval(start, end, is_silent)` can express a word-range cut, or whether
the model needs redesigning now.

Answer it as an engineer making a sequencing call: redesign now, or map words onto
the existing model later? Say what specifically forces your answer.

## What would change your mind

For each recommendation, state the one measurement that would overturn it. If you
believe a claim in the pack is wrong, say which one and why, using only what is in
the pack.

## Output shape

For each of the five questions:
- **Recommendation:** one or two sentences.
- **Because:** the specific artefact or measurement it rests on.
- **Risk if wrong:** what breaks.
- **Would change if:** the measurement that would overturn it.

Then a final section: **the three gaps that most block automated editing**, ranked,
each with the concrete first step.

Do not restate the pack. Do not propose a general framework. Assume the reader has
the pack open and wants decisions.