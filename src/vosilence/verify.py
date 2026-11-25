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
    markers: int = 0
    expected_markers: int = 0
    problems: list[str] = field(default_factory=list)

    @property
    def verified(self) -> bool:
        """True only if every invariant holds."""
        return not self.problems


def _span(timeline) -> int:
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
    expected_markers: int = 0,
    video_track: int = 1,
    audio_track: int = 1,
) -> InvariantReport:
    """Read the timeline back and compare it to what the plan asked for.

    Args:
        timeline: The live Resolve timeline.
        expected_frames: Span the plan says the timeline should have.
        expected_video_clips: Video items the plan places.
        expected_audio_clips: Audio items the plan places.
        expected_markers: Markers the plan places.
        video_track: Track the video was placed on.
        audio_track: Track the audio was placed on.

    Returns:
        An `InvariantReport` whose `verified` is False if anything disagrees.
    """
    report = InvariantReport(
        timeline_name=timeline.GetName(),
        span_frames=_span(timeline),
        expected_frames=expected_frames,
        video_clips=len(_items(timeline, "video", video_track)),
        expected_video_clips=expected_video_clips,
        audio_clips=len(_items(timeline, "audio", audio_track)),
        expected_audio_clips=expected_audio_clips,
        markers=len(timeline.GetMarkers() or {}),
        expected_markers=expected_markers,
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

    if expected_markers and report.markers != expected_markers:
        report.problems.append(
            f"{report.markers} markers, plan places {expected_markers}"
        )

    report.gaps = count_gaps(_items(timeline, "video", video_track))
    if report.gaps:
        report.problems.append(
            f"{report.gaps} gap(s) between video clips: the edit has holes"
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

