"""Build a `CutPlan` from detected intervals.

This is the one place a cut decision is made. `detect.py` produces acoustic
candidates, `refine.py` adjusts their edges, and this module turns the result
into segments that tile the source exactly.

The tiling guarantee is the load-bearing property. `CutPlan.from_segments`
refuses a plan with a gap or an overlap, so a render can never silently drop
audio. Every fix in this file exists to keep that guarantee true while still
cutting what the profile says to cut.
"""

from __future__ import annotations

from vosilence.detect import Intervals
from vosilence.plan import Action, CutPlan, Reason, Segment, Source


def intervals_to_segments(intervals: Intervals) -> list[Segment]:
    """Convert refined intervals into contiguous segments.

    `refine_intervals` returns intervals that already tile the media: audible
    and silent spans alternate with no gaps. Each becomes one segment carrying
    both what the audio is and what to do with it.
    """
    segments: list[Segment] = []
    for iv in intervals.intervals:
        if iv.is_silent:
            # A span marked by another layer keeps its reason and its true
            # source: a filler word is speech we cut, not silence we heard.
            segments.append(
                Segment(
                    start=iv.start,
                    end=iv.end,
                    action=Action.CUT,
                    source=(
                        Source.SPEECH
                        if iv.reason in (Reason.FILLER, Reason.OBJECTIVE)
                        else Source.SILENCE
                    ),
                    reason=iv.reason or Reason.SILENCE,
                )
            )
        else:
            segments.append(
                Segment(
                    start=iv.start,
                    end=iv.end,
                    action=Action.KEEP,
                    source=Source.SPEECH,
                    reason=Reason.SILENCE,
                )
            )
    return segments


def build_plan(
    intervals: Intervals,
    source_path: str = "",
    fps: int = 30,
    profile: str = "speech",
    params: dict | None = None,
) -> CutPlan:
    """Turn refined intervals into a validated cut plan.

    Args:
        intervals: Output of `refine.refine_intervals`. Must tile the media.
        source_path: Path the intervals were computed from, recorded for
            provenance.
        fps: Frame rate used for the frame-level views.
        profile: Profile name that produced these intervals.
        params: Detection parameters, recorded so a plan can be reproduced.

    Returns:
        A validated `CutPlan`.

    Raises:
        PlanError: If the intervals do not tile the media. A plan with a hole
            would render as a short file that looks like a success, so this
            fails at build time rather than at render time.
    """
    if not intervals.intervals:
        raise ValueError("cannot build a plan from an empty interval list")

    segments = intervals_to_segments(intervals)
    return CutPlan.from_segments(
        segments,
        source_duration=intervals.duration,
        source_path=source_path,
        fps=fps,
        profile=profile,
        params=params or {},
    )


def plan_from_cuts(
    cuts: list[tuple[float, float]],
    source_duration: float,
    reason: Reason = Reason.SILENCE,
    source: Source = Source.SILENCE,
    **meta,
) -> CutPlan:
    """Build a plan from explicit cut ranges.

    Used by the STT layer and by tests: given the spans to remove, the kept
    spans are whatever is left. This is the inverse of `build_plan` and it
    exists so a word-level cut does not have to re-derive silence boundaries.

    Args:
        cuts: (start, end) second pairs to remove. Need not be sorted.
        source_duration: Total media length.
        reason: Why these spans are cut. `Reason.FILLER` for a transcript-driven
            cut, `Reason.OBJECTIVE` for an editorial one. Defaults to
            `Reason.SILENCE`, which is what the silence layer passes.
        source: What the audio in the cut spans actually is. A filler word is
            `Source.SPEECH` that we cut; silence is `Source.SILENCE`. The two
            are separate axes on purpose: collapsing them is the bug
            `plan.py` exists to prevent.
        **meta: Forwarded to `CutPlan` (source_path, fps, profile, params).

    Returns:
        A validated plan whose cuts are exactly the requested ranges.

    Raises:
        ValueError: If a cut falls outside the media or two cuts overlap.
        PlanError: If the resulting segments do not tile the source.
    """
    ordered = sorted((float(a), float(b)) for a, b in cuts)

    segments: list[Segment] = []
    cursor = 0.0
    for start, end in ordered:
        if start < cursor - 1e-6:
            raise ValueError(
                f"cut {start:.3f}-{end:.3f} overlaps the previous cut "
                f"ending at {cursor:.3f}"
            )
        if start < 0 or end > source_duration + 1e-6:
            raise ValueError(
                f"cut {start:.3f}-{end:.3f} falls outside the media "
                f"[0, {source_duration:.3f}]"
            )
        if end <= start:
            raise ValueError(f"cut {start:.3f}-{end:.3f} is empty or inverted")

        # Whatever sits between the last cut and this one is kept speech.
        if start > cursor + 1e-6:
            segments.append(
                Segment(
                    start=cursor,
                    end=start,
                    action=Action.KEEP,
                    source=Source.SPEECH,
                    reason=Reason.SILENCE,
                )
            )
        segments.append(
            Segment(
                start=start,
                end=end,
                action=Action.CUT,
                source=source,
                reason=reason,
            )
        )
        cursor = end

    # The tail after the final cut is kept.
    if cursor < source_duration - 1e-6:
        segments.append(
            Segment(
                start=cursor,
                end=source_duration,
                action=Action.KEEP,
                source=Source.SPEECH,
                reason=Reason.SILENCE,
            )
        )

    return CutPlan.from_segments(
        segments, source_duration=source_duration, **meta
    )


def merge_cut_ranges(*cut_sets) -> list[tuple[float, float]]:
    """Union any number of cut ranges, merging overlaps and touching spans.

    This is the join between the silence layer and any later layer. The STT
    layer produces word-level cuts; the silence layer produces silence cuts;
    the plan needs one set of non-overlapping spans covering both. Doing that
    merge anywhere but here would let two layers disagree about a boundary.

    Args:
        *cut_sets: Iterables of (start, end) second pairs. Need not be sorted
            within a set, and the sets may overlap each other.

    Returns:
        Sorted, disjoint (start, end) pairs. Touching spans are merged, so
        (1, 2) and (2, 3) become (1, 3): a zero-length keep between two cuts
        would produce a degenerate segment that ffmpeg cannot trim.

    Raises:
        ValueError: If a range is inverted or empty.
    """
    flat: list[tuple[float, float]] = []
    for cut_set in cut_sets:
        for start, end in cut_set:
            start, end = float(start), float(end)
            if end <= start:
                raise ValueError(
                    f"cut {start:.3f}-{end:.3f} is empty or inverted"
                )
            flat.append((start, end))

    if not flat:
        return []

    flat.sort()
    merged: list[tuple[float, float]] = [flat[0]]
    for start, end in flat[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))
    return merged


def plan_from_reasons(
    cuts: list[tuple[float, float, Reason, Source]],
    source_duration: float,
    **meta,
) -> CutPlan:
    """Build a plan where each cut carries its own reason and source.

    `plan_from_cuts` applies one reason to every cut, which is right for a
    single layer but wrong when silence and filler cuts land in the same plan:
    a reviewer scrubbing the timeline needs to tell "this was quiet" from "this
    was a filler word", and the plan is where that distinction has to survive.

    Args:
        cuts: `(start, end, reason, source)` tuples. Need not be sorted.
        source_duration: Total media length.
        **meta: Forwarded to `CutPlan` (source_path, fps, profile, params).

    Returns:
        A validated plan whose cuts are exactly the requested ranges, each
        keeping its own reason.

    Raises:
        ValueError: If a cut falls outside the media or two cuts overlap.
        PlanError: If the resulting segments do not tile the source.
    """
    ordered = sorted((float(a), float(b), r, s) for a, b, r, s in cuts)

    segments: list[Segment] = []
    cursor = 0.0
    for start, end, reason, source in ordered:
        if start < cursor - 1e-6:
            raise ValueError(
                f"cut {start:.3f}-{end:.3f} overlaps the previous cut "
                f"ending at {cursor:.3f}"
            )
        if start < 0 or end > source_duration + 1e-6:
            raise ValueError(
                f"cut {start:.3f}-{end:.3f} falls outside the media "
                f"[0, {source_duration:.3f}]"
            )
        if end <= start:
            raise ValueError(f"cut {start:.3f}-{end:.3f} is empty or inverted")

        if start > cursor + 1e-6:
            segments.append(
                Segment(
                    start=cursor,
                    end=start,
                    action=Action.KEEP,
                    source=Source.SPEECH,
                    reason=Reason.SILENCE,
                )
            )
        segments.append(
            Segment(start=start, end=end, action=Action.CUT,
                    source=source, reason=reason)
        )
        cursor = end

    if cursor < source_duration - 1e-6:
        segments.append(
            Segment(start=cursor, end=source_duration, action=Action.KEEP,
                    source=Source.SPEECH, reason=Reason.SILENCE)
        )

    return CutPlan.from_segments(segments, source_duration, **meta)
