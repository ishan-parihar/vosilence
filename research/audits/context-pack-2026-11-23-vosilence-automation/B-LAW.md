# B-LAW: the rules any proposal must survive

## L1. The operator reviews in Resolve before any render

Set by the operator, stated in the first session. The pipeline must produce a
timeline a human opens and scrubs. A tool that writes a file directly and skips
the review surface is out of scope.

Consequence: whatever cuts the media must be visible and correctable in Resolve.
A black-box ffmpeg file with no Resolve counterpart fails this rule even if the
bytes are right.

## L2. Speech-only now, interview-ready by construction

No prayers or meditations in the current corpus. The architecture must accept an
interview session later without a redesign. Activation is a config change
(`config.py` already carries `active=False` for the interview profile), not a code
change. Any proposal that hard-codes the speech case fails.

## L3. Every decision is recorded as a decision record with the measurement that forced it

AD-001 (port unsilence detection, discard its renderer), AD-002 (Resolve API
paths and measured behaviours), AD-003 (speech-only, interview reserved) already
exist. The pattern is: name the decision, cite the measurement, state the
alternative rejected.

## L4. Marker placement is a REVIEW surface, not the deliverable

The operator's words: markers coagulated in one zone and the timeline looked
empty. Markers tell a human where to cut. They are not the cut. A system whose
terminal state is "markers placed" has not delivered the edit.

## L5. The agent must be able to run the whole job without a human in the loop

The infrastructure exists so agents perform tedious work at high token and
tool-call efficiency. A step that requires a human to notice a modal dialog, click
a button, or read a warning is a step that will silently not happen.

## L6. Failure must be loud

Measured failures that were silent: AddMarker accepts any frame id with no
validation; a duplicate timeline name shows a modal dialog and returns None;
GetMarkerCount raises TypeError rather than returning 0; a timeline reports a
length with no enumerable items. Each of these produced a plausible-looking
success. Any proposal must convert these into explicit failures.

## L7. One operator, one process, one Resolve instance

The load is a single recording at a time on one machine. Concurrency is not a
requirement and adding it is a finding, not a feature.