"""Session-type-aware refinement rules for cut plans.

Takes the raw Intervals from detection and applies profile-specific rules:
- Speech profile: moderate cutting with natural padding
- Interview profile (reserved): segment protection for prayers, meditations, Q&A
- Custom protection ranges (time-based)

The output is always a refined Intervals object that can be converted to a cut plan.
"""


from vosilence.config import Profile
from vosilence.detect import Interval, Intervals


def refine_intervals(
    intervals: Intervals,
    profile: Profile,
) -> Intervals:
    """Apply profile-specific refinement rules to detected intervals.

    Args:
        intervals: Raw detected intervals from detect_silence()
        profile: Session profile with thresholds and protection rules

    Returns:
        Refined Intervals with protection rules applied.
    """
    if not intervals.intervals:
        return intervals

    # Filter out micro-silences that are too short to be worth cutting
    intervals = _filter_short_silences(intervals, profile.min_silence_sec)

    # Apply padding: expand audible intervals by padding_sec on each side
    refined = _apply_padding(intervals, profile.padding_sec)

    # Padding can leave a silence remnant a few milliseconds long: a 0.55s
    # silence shrunk by 0.3s on each side keeps 0.05s of "cut". At 30fps that
    # is ~2 frames — the render splices the neighbouring keeps together for
    # no removed time, and the splice itself can click. The Dec 6 LO1 plan
    # carried 18 such cuts, down to 1ms. They are not cuts; fold them back
    # into the kept audio.
    refined = _drop_micro_cuts(refined)

    # Apply protection ranges: merge silent intervals that overlap with
    # protected ranges back into audible
    if profile.protected_ranges:
        refined = _apply_protection(refined, profile.protected_ranges)

    return refined


# Shortest silence worth a concat join. Two frames at 30fps; anything below
# removes less time than the join itself costs in boundary rounding.
_MIN_CUT_SEC = 0.07


def _drop_micro_cuts(intervals: Intervals) -> Intervals:
    """Fold silent intervals shorter than _MIN_CUT_SEC back into kept audio.

    Only ordinary detected silence is eligible: a span another layer marked
    for removal (a filler word, an objective cut) is intentionally short and
    must survive. Flipping the interval to audible keeps the tiling guarantee
    — nothing is dropped, the audio is simply kept.
    """
    if not intervals.intervals:
        return intervals

    out: list[Interval] = []
    changed = False
    for iv in intervals.intervals:
        if (
            iv.is_silent
            and iv.reason is None
            and iv.duration < _MIN_CUT_SEC
        ):
            out.append(Interval(iv.start, iv.end, is_silent=False))
            changed = True
        else:
            out.append(iv)

    if not changed:
        return intervals

    merged = [out[0]]
    for iv in out[1:]:
        if merged[-1].is_silent == iv.is_silent:
            merged[-1].end = iv.end
        else:
            merged.append(iv)
    return Intervals(merged)


def _filter_short_silences(
    intervals: Intervals,
    min_silence_sec: float,
) -> Intervals:
    """Merge silent intervals shorter than min_silence_sec into adjacent audible.

    Very short silences (0.04s, 0.11s) are detection artifacts or natural
    speech gaps. They should not be cut.
    """
    if not intervals.intervals or min_silence_sec <= 0:
        return intervals

    new_intervals: list[Interval] = []
    # A short silence with no audible before it is held here until the next
    # audible arrives to absorb it. Without this the interval was dropped and
    # the span became a hole in the timeline.
    pending_silence_end: float | None = None
    for iv in intervals.intervals:
        # A span some other layer marked for removal is not a detection
        # artifact. A 0.3s filler word is shorter than min_silence_sec and
        # would be folded into the neighbouring speech here, which erases the
        # cut before padding ever sees it. The STT layer's spans pass through.
        if iv.reason is not None:
            if not iv.is_silent and pending_silence_end is not None:
                iv.start = min(iv.start, pending_silence_end)
                pending_silence_end = None
            new_intervals.append(iv)
            continue

        if iv.is_silent and iv.duration < min_silence_sec:
            # Too short to cut: fold it into the neighbouring audible range so
            # no audio is ever unaccounted for.
            if new_intervals and not new_intervals[-1].is_silent:
                # Previous audible absorbs it forward.
                new_intervals[-1].end = iv.end
            else:
                # No audible before it (leading silence, or two silences in a
                # row): hold it and let the next audible absorb it backward.
                # The old code did `pass` here, which dropped the interval and
                # left a hole that only sometimes got closed by the merge pass.
                pending_silence_end = iv.end
                continue
        else:
            if not iv.is_silent and pending_silence_end is not None:
                # This audible starts after a dropped short silence: pull it
                # back so the dropped span stays inside the kept range.
                iv.start = min(iv.start, pending_silence_end)
                pending_silence_end = None
            new_intervals.append(iv)

    # Merge adjacent same-type intervals
    if new_intervals:
        merged = [new_intervals[0]]
        for iv in new_intervals[1:]:
            if merged[-1].is_silent == iv.is_silent:
                merged[-1].end = iv.end
            else:
                merged.append(iv)
        new_intervals = merged

    return Intervals(new_intervals)


def _apply_padding(intervals: Intervals, padding_sec: float) -> Intervals:
    """Expand audible intervals by padding_sec, shrinking adjacent silence.

    This gives speech a natural breath around it and prevents cuts that
    feel too tight.
    """
    if not intervals.intervals or padding_sec <= 0:
        return intervals

    new_intervals: list[Interval] = []
    for i, iv in enumerate(intervals.intervals):
        if not iv.is_silent:
            # Audible: expand by padding_sec on each side
            new_start = iv.start
            new_end = iv.end

            # Expand into preceding silence, but never into a span another
            # layer marked for removal: that span is a cut, and letting the
            # audible side grow into it would erase it from the other end.
            if (
                i > 0
                and intervals.intervals[i - 1].is_silent
                and intervals.intervals[i - 1].reason is None
            ):
                prev = intervals.intervals[i - 1]
                new_start = max(prev.start, iv.start - padding_sec)

            # Expand into following silence, same rule.
            if i < len(intervals.intervals) - 1:
                nxt = intervals.intervals[i + 1]
                if nxt.is_silent and nxt.reason is None:
                    new_end = min(nxt.end, iv.end + padding_sec)

            new_intervals.append(Interval(new_start, new_end, is_silent=False))
        else:
            # Silence: shrink by padding_sec on each side.
            #
            # A span some other layer marked for removal (a filler word, an
            # objective cut) is exempt. Padding exists to give *speech* a
            # natural breath, and a filler word has no breath to preserve:
            # shrinking it by 0.3s on each side erases any cut shorter than
            # 0.6s, which is most of them. This is the H9 defect.
            if iv.reason is not None:
                new_intervals.append(Interval(iv.start, iv.end, is_silent=True, reason=iv.reason))
                continue

            new_start = iv.start
            new_end = iv.end

            if i > 0:
                new_start = min(iv.end, iv.start + padding_sec)
            if i < len(intervals.intervals) - 1:
                new_end = max(iv.start, iv.end - padding_sec)

            # Only keep silence if it's still meaningful after padding
            if new_end > new_start:
                new_intervals.append(Interval(new_start, new_end, is_silent=True))

    # Merge adjacent same-type intervals
    if new_intervals:
        merged = [new_intervals[0]]
        for iv in new_intervals[1:]:
            if merged[-1].is_silent == iv.is_silent:
                merged[-1].end = iv.end
                # A reason-marked span that meets an ordinary one keeps its
                # reason: the merged span is still a cut the STT layer asked
                # for. An ordinary span that meets a marked one stays ordinary,
                # because most of the merged length is padding.
                if iv.reason is not None and merged[-1].reason is None:
                    merged[-1].reason = iv.reason
            else:
                merged.append(iv)
        new_intervals = merged

    return Intervals(new_intervals)


def _apply_protection(
    intervals: Intervals,
    protected_ranges: list[tuple],
) -> Intervals:
    """Merge silent intervals that overlap with protected ranges into audible.

    If a protected range (e.g., a prayer) overlaps with a detected silence,
    that silence is converted to audible (keep) so it doesn't get cut.
    """
    if not protected_ranges or not intervals.intervals:
        return intervals

    new_intervals: list[Interval] = []
    for iv in intervals.intervals:
        is_protected = False
        for p_start, p_end in protected_ranges:
            # Check overlap
            if iv.start < p_end and iv.end > p_start:
                is_protected = True
                break

        if iv.is_silent and is_protected:
            # Convert silent to audible (protect it)
            new_intervals.append(Interval(iv.start, iv.end, is_silent=False))
        else:
            new_intervals.append(iv)

    # Merge adjacent same-type intervals again
    if new_intervals:
        merged = [new_intervals[0]]
        for iv in new_intervals[1:]:
            if merged[-1].is_silent == iv.is_silent:
                merged[-1].end = iv.end
            else:
                merged.append(iv)
        new_intervals = merged

    return Intervals(new_intervals)
