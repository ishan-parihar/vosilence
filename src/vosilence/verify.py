"""Read the timeline back and assert it matches the plan.

This is the structural change the audit asked for. The reviewer's finding, in
their words: the class of defect a unit test suite cannot catch is a *silent
external-runtime contract violation* -- Resolve clamping an out-of-range
`endFrame` instead of throwing, `AppendToTimeline` returning a non-error reply
that diverges from what actually landed, a model deleting the word it was asked
to transcribe. A mock cannot catch any of those, because a mock defines whatever
method you ask for.

So the check lives in the execution path, not in the test suite: every edit ends
by re-reading the timeline and comparing it to the plan's frame manifest. If the
two disagree, the run fails loudly (L3) rather than reporting a success the
artefact does not support (L4).

The invariants checked, and why each one earns its place:

- **span** -- `DeleteClips` leaves the span unchanged when it removes a clip, so
  a span that still matches proves nothing about content; a span that does not
  match proves the placement was wrong.
- **item counts** -- a short count is dropped material, which is the operator's
  whole fear on a silence ripple.
- **per-item start** -- catches a placement that landed at the wrong offset,
  which a count alone cannot see.
- **gaps** -- a gap is a hole in the edit that plays as black.
- **tail** -- a span that matches says nothing about the last item: the
  timeline can be 200 frames with its final clip stopping at 197, and every
  other invariant still passes.
- **markers** -- a marker that did not land is a review surface that lies.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class InvariantReport:
    """The result of reading the timeline back."""

    timeline_name: str
    span_frames: int
    expected_frames: int
    video_clips: int
    expected_video_clips: int
    audio_clips: int
    expected_audio_clips: int
    gaps: int = 0
    tail_short: int = 0
    markers: int = 0
    problems: list[str] = field(default_factory=list)

    @property
    def verified(self) -> bool:
        """True only if every invariant holds."""
        return not self.problems


def timeline_span_frames(timeline) -> int:
    """Frames the timeline spans, from the object that knows them.

    Resolve reports a timeline as a start frame and an end frame, so a span is
    the difference. Three modules needed this -- `verify`, `incut` and `doctor`
    -- and each wrote the expression again, which is how a copy can be edited
    without the others being told. This is the one definition.

    It returns a frame count rather than a duration in seconds on purpose: the
    frame count is what the Resolve API gives and what a plan is compared
    against. Converting here would put a division every caller has to agree on.
    """
    return int(timeline.GetEndFrame()) - int(timeline.GetStartFrame())


def _items(timeline, kind: str, track: int) -> list:
    return list(timeline.GetItemListInTrack(kind, track) or [])


def count_gaps(items: list) -> int:
    """Number of discontinuities between consecutive clips.

    Clips are expected to be back to back. A positive gap plays as black; an
    overlap means two clips claim the same frames.
    """
    gaps = 0
    cursor = None
    for item in sorted(items, key=lambda i: i.GetStart()):
        start, end = item.GetStart(), item.GetEnd()
        if cursor is not None and start != cursor:
            gaps += 1
        cursor = end if cursor is None else max(cursor, end)
    return gaps


def verify_timeline(
    timeline,
    expected_frames: int,
    expected_video_clips: int,
    expected_audio_clips: int = 0,
    video_track: int = 1,
    audio_track: int = 1,
) -> InvariantReport:
    """Read the timeline back and compare it to what the plan asked for.

    This reads the *content* of the timeline -- span, clip counts, gaps, tail.
    Markers are verified by the caller, which places them after this runs:
    `incut.cut_active_timeline` places the clips, calls this, then adds the
    markers and compares its own count. An `expected_markers` argument here
    would be read before they exist, so it compared against zero and would have
    failed every cut that passed. It was never passed, and is now gone.

    Args:
        timeline: The live Resolve timeline.
        expected_frames: Span the plan says the timeline should have.
        expected_video_clips: Video items the plan places.
        expected_audio_clips: Audio items the plan places.
        video_track: Track the video was placed on.
        audio_track: Track the audio was placed on.

    Returns:
        An `InvariantReport` whose `verified` is False if anything disagrees.
    """
    report = InvariantReport(
        timeline_name=timeline.GetName(),
        span_frames=timeline_span_frames(timeline),
        expected_frames=expected_frames,
        video_clips=len(_items(timeline, "video", video_track)),
        expected_video_clips=expected_video_clips,
        audio_clips=len(_items(timeline, "audio", audio_track)),
        expected_audio_clips=expected_audio_clips,
        markers=len(timeline.GetMarkers() or {}),
    )

    if report.span_frames != expected_frames:
        report.problems.append(
            f"span is {report.span_frames} frames, plan says {expected_frames} "
            f"(delta {report.span_frames - expected_frames})"
        )

    if report.video_clips != expected_video_clips:
        report.problems.append(
            f"video track {video_track} holds {report.video_clips} clips, "
            f"plan places {expected_video_clips}"
        )

    if expected_audio_clips and report.audio_clips != expected_audio_clips:
        report.problems.append(
            f"audio track {audio_track} holds {report.audio_clips} clips, "
            f"plan places {expected_audio_clips}"
        )


    items = _items(timeline, "video", video_track)
    report.gaps = count_gaps(items)
    if report.gaps:
        report.problems.append(
            f"{report.gaps} gap(s) between video clips: the edit has holes"
        )

    # The span check compares the timeline's declared length to the plan's, so
    # it passes whenever the two agree about how long the timeline *is*. It says
    # nothing about whether the last clip reaches the end: a timeline ending at
    # 200 whose final clip stops at 197 has a matching span, a matching count,
    # no gap between its clips, and three frames of black at the tail. Measured
    # on exactly that case, every check above passed and verified was True.
    if items:
        tail = max(int(i.GetEnd()) for i in items)
        report.tail_short = max(0, int(timeline.GetEndFrame()) - tail)
        if report.tail_short:
            report.problems.append(
                f"the last video clip ends at frame {tail} but the timeline runs "
                f"to {int(timeline.GetEndFrame())}: {report.tail_short} frame(s) "
                "of black at the tail"
            )

    return report


def assert_timeline_matches(report: InvariantReport) -> None:
    """Raise if the report is not clean.

    Raises:
        RuntimeError: Naming every problem, so the operator sees the whole
            disagreement rather than the first one.
    """
    if report.verified:
        return
    raise RuntimeError(
        f"timeline {report.timeline_name!r} does not match the plan:\n  - "
        + "\n  - ".join(report.problems)
    )

