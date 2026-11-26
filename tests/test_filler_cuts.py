"""Tests for filler cuts in the plan: the H9 defect and its fix.

The prior hydrogen round named this H9 and the follow-up verified it was still
present: `_apply_padding` shrinks every silent interval by `padding_sec` on each
side and drops it when the result is empty. At the default 0.3s that erases any
cut shorter than 0.6s, and a filler word is 0.2-0.5s.
"""

from vosilence import refine
from vosilence.build import build_plan, merge_cut_ranges, plan_from_cuts
from vosilence.config import load_profiles
from vosilence.detect import Interval, Intervals
from vosilence.plan import Action, Reason, Source

PROFILE = load_profiles()["speech"]


def _intervals(pairs):
    return Intervals([Interval(a, b, silent) for a, b, silent in pairs])


def test_sub_0_6s_filler_cut_survives_padding():
    """The H9 defect, stated as a test.

    A 0.3s filler cut marked silent is erased by 0.3s of padding on each side.
    With a reason attached it must survive at full length.
    """
    ivs = _intervals([
        (0.0, 2.0, False),
        (2.0, 5.0, True,),
        (5.0, 7.0, False),
    ])
    ivs.intervals[1].reason = Reason.FILLER

    refined = refine.refine_intervals(ivs, PROFILE)
    filler_spans = [
        (iv.start, iv.end)
        for iv in refined.intervals
        if iv.reason == Reason.FILLER
    ]
    assert filler_spans == [(2.0, 5.0)], (
        f"filler cut was altered by padding: {filler_spans}"
    )


def test_the_same_span_without_a_reason_is_still_shrunk():
    """The exemption is keyed on reason, not on length.

    Otherwise exemption would be a blanket "short cuts are kept", which would
    defeat padding for ordinary micro-silences.
    """
    ivs = _intervals([
        (0.0, 2.0, False),
        (2.0, 5.0, True),
        (5.0, 7.0, False),
    ])
    # No reason set: this is ordinary detected silence.
    refined = refine.refine_intervals(ivs, PROFILE)
    spans = [(iv.start, iv.end) for iv in refined.intervals if iv.is_silent]
    assert spans == [(2.3, 4.7)], spans


def test_a_0_3s_filler_survives_at_full_length():
    """The shortest realistic filler, at the default padding."""
    ivs = _intervals([
        (0.0, 1.0, False),
        (1.0, 1.3, True),
        (1.3, 3.0, False),
    ])
    ivs.intervals[1].reason = Reason.FILLER

    refined = refine.refine_intervals(ivs, PROFILE)
    kept = [(iv.start, iv.end) for iv in refined.intervals if iv.reason == Reason.FILLER]
    assert kept == [(1.0, 1.3)], kept


def test_filler_reason_carries_into_the_segment():
    """A filler cut must reach the plan as speech-that-is-cut."""
    ivs = _intervals([
        (0.0, 1.0, False),
        (1.0, 1.3, True),
        (1.3, 3.0, False),
    ])
    ivs.intervals[1].reason = Reason.FILLER
    refined = refine.refine_intervals(ivs, PROFILE)

    plan = build_plan(refined, source_path="x.mov", fps=30)
    filler = [s for s in plan.segments if s.reason == Reason.FILLER]
    assert len(filler) == 1
    assert filler[0].action == Action.CUT
    assert filler[0].source == Source.SPEECH, (
        "a filler word is speech we cut, not silence we heard"
    )


def test_plan_from_cuts_expresses_a_filler_cut():
    """The STT layer's entry point carries the reason explicitly."""
    plan = plan_from_cuts(
        [(12.4, 12.7)],
        source_duration=60.0,
        source_path="x.mov",
        fps=30,
        reason=Reason.FILLER,
        source=Source.SPEECH,
    )
    cuts = plan.cuts
    assert len(cuts) == 1
    assert cuts[0].reason == Reason.FILLER
    assert cuts[0].source == Source.SPEECH
    assert cuts[0].action == Action.CUT


def test_plan_from_cuts_defaults_to_silence():
    """The silence layer's call site is unchanged."""
    plan = plan_from_cuts([(1.0, 2.0)], source_duration=10.0, fps=30)
    assert plan.cuts[0].reason == Reason.SILENCE
    assert plan.cuts[0].source == Source.SILENCE


def test_merge_cut_ranges_coalesces_close_fillers():
    """The V10 finding: two fillers 0.15s apart leave a 0-frame kept sliver.

    At 30fps a 0.15s gap is 4 frames, not zero -- but merging tut ouches spans
    here means a *zero-length* keep, which `merge_cut_ranges` is specified to
    prevent. This asserts the property that matters: no zero-length keep.
    """
    merged = merge_cut_ranges([(1.0, 1.3), (1.3, 1.6)], [(10.0, 12.0)])
    assert merged == [(1.0, 1.6), (10.0, 12.0)]
    for start, end in merged:
        assert end > start, f"zero-length span at {start}"


def test_merge_cut_ranges_union_with_silence():
    """The silence layer and the STT layer meet here, once."""
    merged = merge_cut_ranges(
        [(5.0, 8.0), (20.0, 22.0)],   # silence
        [(5.5, 6.2), (30.0, 30.4)],   # fillers, one inside the silence
    )
    assert merged == [(5.0, 8.0), (20.0, 22.0), (30.0, 30.4)]


def test_no_zero_frame_keep_in_a_filler_dense_plan():
    """Two fillers 0.15s apart at 30fps leave a 4-frame keep, not a zero one.

    This is the guard against the CutError the reviewer predicted: at 30fps a
    0.2s filler is 6 frames, and a *zero*-length keep between two cuts must
    never reach `incut.py`.
    """
    fps = 30
    merged = merge_cut_ranges([(1.0, 1.2), (1.35, 1.55)])
    # 1.2 -> 1.35 is 0.15s = 4.5 frames -> rounds to 4 frames of keep.
    keeps = [
        (merged[i][1], merged[i + 1][0]) for i in range(len(merged) - 1)
    ]
    for start, end in keeps:
        frames = round(end * fps) - round(start * fps)
        assert frames > 0, f"a {frames}-frame keep would raise CutError"


def test_filler_and_objective_both_exempt_from_padding():
    """The two STT-layer reasons behave identically in padding."""
    for reason in (Reason.FILLER, Reason.OBJECTIVE):
        ivs = _intervals([
            (0.0, 1.0, False),
            (1.0, 1.4, True),
            (1.4, 3.0, False),
        ])
        ivs.intervals[1].reason = reason
        refined = refine.refine_intervals(ivs, PROFILE)
        kept = [(iv.start, iv.end) for iv in refined.intervals if iv.reason == reason]
        assert kept == [(1.0, 1.4)], f"{reason} was altered: {kept}"


def test_touching_cuts_merge_into_one():
    """Two cuts that touch must become one, not leave a zero-length keep.

    A keep between two cuts that touch is zero frames long, and ffmpeg cannot
    trim a zero-length segment. This is also where the package's two unions
    disagreed: `build.merge_cut_ranges` merged touching spans and
    `cli._merge_cut_spans` did not, so the same boundary could land as a hole
    depending on which path built the plan.
    """
    from vosilence.cli import _merge_cut_spans
    from vosilence.plan import Reason, Source

    merged = _merge_cut_spans([
        (1.0, 2.0, Reason.SILENCE, Source.SILENCE),
        (2.0, 3.0, Reason.SILENCE, Source.SILENCE),
    ])
    assert [(s, e) for s, e, _, _ in merged] == [(1.0, 3.0)], merged


def test_the_two_unions_agree_on_touching_spans():
    """One definition of a union, or they drift again."""
    from vosilence.build import merge_cut_ranges
    from vosilence.cli import _merge_cut_spans
    from vosilence.plan import Reason, Source

    cases = [
        [(1.0, 2.0), (2.0, 3.0)],
        [(1.0, 4.0), (3.0, 6.0)],
        [(1.0, 2.0), (5.0, 6.0)],
        [(1.0, 10.0), (3.0, 4.0)],
        [(9.0, 10.0), (1.0, 2.0)],
    ]
    for spans in cases:
        from_build = merge_cut_ranges(spans)
        from_cli = [
            (s, e) for s, e, _, _ in
            _merge_cut_spans([
                (a, b, Reason.SILENCE, Source.SILENCE) for a, b in spans
            ])
        ]
        assert from_cli == from_build, (
            f"the two unions disagree on {spans}: {from_build} vs {from_cli}"
        )
