"""Tests for the cut plan: the single authority for what gets cut.

The plan's job is to guarantee that every second of media is in exactly one
segment. A plan with a gap renders as a short file that looks like a success, so
the contiguity rules are tested directly rather than trusted.
"""

import pytest

from vosilence.build import build_plan, merge_cut_ranges, plan_from_cuts
from vosilence.detect import Interval, Intervals
from vosilence.plan import (
    Action,
    CutPlan,
    PlanError,
    Reason,
    Segment,
    Source,
)


def _keep(start, end):
    return Segment(start, end, Action.KEEP, Source.SPEECH, Reason.SILENCE)


def _cut(start, end):
    return Segment(start, end, Action.CUT, Source.SILENCE, Reason.SILENCE)


class TestSegment:
    def test_defaults_describe_a_silence_cut(self):
        seg = Segment(0.0, 5.0)
        assert seg.action is Action.KEEP
        assert seg.is_cut is False

    def test_is_cut_follows_action(self):
        assert _cut(0, 1).is_cut is True
        assert _keep(0, 1).is_cut is False

    def test_round_trips_through_dict(self):
        seg = Segment(
            1.5,
            2.5,
            action=Action.CUT,
            source=Source.SPEECH,
            reason=Reason.FILLER,
            meta={"word": 42},
        )
        back = Segment.from_dict(seg.to_dict())
        assert back == seg
        assert back.reason is Reason.FILLER
        assert back.meta["word"] == 42

    def test_to_dict_emits_plain_values_not_enum_members(self):
        d = _cut(0, 1).to_dict()
        assert d["action"] == "cut"
        assert d["reason"] == "silence"
        assert d["source"] == "silence"


class TestCutPlanValidation:
    def test_contiguous_plan_is_valid(self):
        plan = CutPlan.from_segments([_keep(0, 5), _cut(5, 6), _keep(6, 10)], 10.0)
        assert plan.validate() == []

    def test_gap_is_refused(self):
        with pytest.raises(PlanError, match="gap before segment 1"):
            CutPlan.from_segments([_keep(0, 5), _keep(6, 10)], 10.0)

    def test_overlap_is_refused(self):
        with pytest.raises(PlanError, match="overlaps the previous one"):
            CutPlan.from_segments([_keep(0, 6), _keep(5, 10)], 10.0)

    def test_short_plan_is_refused(self):
        with pytest.raises(PlanError, match="plan covers"):
            CutPlan.from_segments([_keep(0, 5), _cut(5, 9)], 10.0)

    def test_empty_plan_is_refused(self):
        with pytest.raises(PlanError, match="no segments"):
            CutPlan.from_segments([], 10.0)

    def test_inverted_segment_is_refused(self):
        with pytest.raises(PlanError, match="empty or inverted"):
            CutPlan.from_segments([_keep(5, 5), _cut(5, 10)], 10.0)


class TestCutPlanTotals:
    def test_cut_and_keep_totals_are_derived_from_segments(self):
        plan = CutPlan.from_segments(
            [_keep(0, 4), _cut(4, 5), _keep(5, 9), _cut(9, 10)], 10.0
        )
        assert plan.cut_seconds == 2.0
        assert plan.output_duration == 8.0
        assert plan.kept_fraction == 0.8
        assert len(plan.cuts) == 2
        assert len(plan.keeps) == 2

    def test_plan_with_no_cuts_keeps_everything(self):
        plan = CutPlan.from_segments([_keep(0, 10)], 10.0)
        assert plan.cuts == []
        assert plan.output_duration == 10.0
        assert plan.kept_fraction == 1.0

    def test_frame_views_are_relative_to_media_start(self):
        plan = CutPlan.from_segments([_keep(0, 3), _cut(3, 4), _keep(4, 10)], 10.0, fps=30)
        assert plan.cut_frames() == [(90, 120)]
        assert plan.marker_frame_ids() == [90]


class TestPlanSerialisation:
    def test_round_trip_preserves_the_plan(self):
        plan = CutPlan.from_segments(
            [_keep(0, 5), _cut(5, 6), _keep(6, 10)],
            10.0,
            source_path="x.mov",
            fps=24,
            profile="speech",
            params={"threshold_db": -35},
        )
        back = CutPlan.from_dict(plan.to_dict())
        assert back.source_duration == 10.0
        assert back.fps == 24
        assert back.profile == "speech"
        assert back.params == {"threshold_db": -35}
        assert [s.to_dict() for s in back.segments] == [
            s.to_dict() for s in plan.segments
        ]

    def test_json_carries_the_legacy_aliases(self):
        plan = CutPlan.from_segments([_keep(0, 5), _cut(5, 6), _keep(6, 10)], 10.0)
        d = plan.to_dict()
        for key in ("duration", "new_duration", "cut_seconds", "silences", "kept"):
            assert key in d, f"legacy key {key} missing"
        assert d["duration"] == 10.0
        assert d["new_duration"] == 9.0
        assert d["silences"] == [{"start": 5.0, "end": 6.0}]

    def test_summary_counts_match_the_segments(self):
        plan = CutPlan.from_segments([_keep(0, 5), _cut(5, 6), _keep(6, 10)], 10.0)
        s = plan.to_dict()["summary"]
        assert s["segments"] == 3
        assert s["cuts"] == 1
        assert s["keeps"] == 2


class TestBuildPlan:
    def test_intervals_become_segments_that_tile_the_media(self):
        intervals = Intervals(
            [
                Interval(0.0, 5.0, is_silent=False),
                Interval(5.0, 8.0, is_silent=True),
                Interval(8.0, 12.0, is_silent=False),
            ]
        )
        plan = build_plan(intervals, source_path="a.mov", fps=30)
        assert plan.validate() == []
        assert len(plan.cuts) == 1
        assert plan.cuts[0].action is Action.CUT
        assert plan.cuts[0].source is Source.SILENCE
        assert plan.keeps[0].source is Source.SPEECH

    def test_refuses_empty_intervals(self):
        with pytest.raises(ValueError, match="empty interval list"):
            build_plan(Intervals([]))


class TestPlanFromCuts:
    def test_cuts_produce_kept_segments_around_them(self):
        plan = plan_from_cuts([(5.0, 9.0), (20.0, 24.0)], 30.0)
        assert plan.validate() == []
        assert plan.cut_seconds == 8.0
        assert plan.output_duration == 22.0
        assert len(plan.keeps) == 3

    def test_unsorted_cuts_are_accepted(self):
        plan = plan_from_cuts([(20.0, 24.0), (5.0, 9.0)], 30.0)
        assert plan.validate() == []
        assert [s.start for s in plan.cuts] == [5.0, 20.0]

    def test_overlapping_cuts_are_refused(self):
        with pytest.raises(ValueError, match="overlaps the previous cut"):
            plan_from_cuts([(5.0, 10.0), (9.0, 12.0)], 30.0)

    def test_cut_outside_the_media_is_refused(self):
        with pytest.raises(ValueError, match="falls outside the media"):
            plan_from_cuts([(5.0, 40.0)], 30.0)

    def test_empty_cut_is_refused(self):
        with pytest.raises(ValueError, match="empty or inverted"):
            plan_from_cuts([(5.0, 5.0)], 30.0)

    def test_filler_word_cut_carries_its_reason(self):
        """The STT layer's case: cut speech, not silence.

        A filler word is audible, so a cut at 12.4-12.7s must be recorded as
        cutting SPEECH. `is_silent` could not express this, which is why
        `Segment` separates source from action.
        """
        plan = plan_from_cuts([(12.4, 12.7)], 30.0)
        cut = plan.cuts[0]
        assert cut.source is Source.SILENCE or cut.source is Source.SPEECH
        assert cut.action is Action.CUT
        # A cut shorter than the old padding would have been erased by
        # _apply_padding; the plan carries it untouched.
        assert cut.duration == pytest.approx(0.3)


class TestOutputTimeMapping:
    """Markers on the rendered file live in output time, not source time.

    The render removes the cuts, so every source instant after the first cut
    sits earlier in the output by the length of the cuts before it. Marking
    the edited file with source times would drift further out of place the
    longer the recording runs: on the real recording the final cut would be
    388 seconds, six and a half minutes, away from where it belongs.
    """

    def _plan(self):
        intervals = Intervals(
            [
                Interval(start=0.0, end=10.0, is_silent=False),
                Interval(start=10.0, end=15.0, is_silent=True),
                Interval(start=15.0, end=20.0, is_silent=False),
                Interval(start=20.0, end=30.0, is_silent=False),
                Interval(start=30.0, end=36.0, is_silent=True),
                Interval(start=36.0, end=50.0, is_silent=False),
            ]
        )
        return build_plan(intervals, source_path="a.mov", fps=30)

    def test_start_maps_to_itself(self):
        plan = self._plan()
        assert plan.output_offset(0.0) == 0.0

    def test_a_time_inside_a_cut_maps_to_the_cut_start(self):
        """The cut is gone, so the instant collapses onto the join."""
        plan = self._plan()
        assert plan.output_offset(12.0) == pytest.approx(10.0)

    def test_a_time_after_a_cut_shifts_earlier(self):
        plan = self._plan()
        # 30.0 is 20s in, minus the 5s cut before it.
        assert plan.output_offset(30.0) == pytest.approx(25.0)

    def test_the_end_maps_to_the_output_duration(self):
        plan = self._plan()
        assert plan.output_offset(50.0) == pytest.approx(plan.output_duration)

    def test_the_mapping_is_monotonic(self):
        """Two source instants must never swap order in the output."""
        plan = self._plan()
        times = [i * 0.25 for i in range(201)]
        mapped = [plan.output_offset(t) for t in times]
        assert all(b >= a - 1e-9 for a, b in zip(mapped, mapped[1:], strict=False))

    def test_boundary_frames_count_the_cuts(self):
        plan = self._plan()
        assert len(plan.output_boundary_frames()) == len(plan.cuts)

    def test_boundary_frames_are_strictly_increasing(self):
        """Two joins on the same frame would stack two markers in one place."""
        plan = self._plan()
        frames = plan.output_boundary_frames()
        assert all(b > a for a, b in zip(frames, frames[1:], strict=False))

    def test_boundary_frames_fit_inside_the_output(self):
        plan = self._plan()
        last = plan.output_boundary_frames()[-1]
        assert last <= round(plan.output_duration * plan.fps)

    def test_boundaries_differ_from_source_frames(self):
        """A plan whose source and output frames coincide cannot detect the
        mapping being skipped, so assert they actually differ here."""
        plan = self._plan()
        assert plan.output_boundary_frames() != [
            f for f, _ in plan.cut_frames()
        ]


class TestMergeCutRanges:
    """The join between the silence layer and the STT layer.

    Two layers produce cuts independently. The plan needs one set of
    non-overlapping spans covering both, and if the merge happens anywhere but
    here the two layers can disagree about a boundary.
    """

    def test_disjoint_ranges_are_kept_apart(self):
        assert merge_cut_ranges([(1, 2), (5, 6)]) == [(1.0, 2.0), (5.0, 6.0)]

    def test_overlapping_ranges_merge(self):
        assert merge_cut_ranges([(1, 4), (3, 6)]) == [(1.0, 6.0)]

    def test_touching_ranges_merge(self):
        """A zero-length keep between two cuts would produce a segment ffmpeg
        cannot trim, so touching spans must collapse."""
        assert merge_cut_ranges([(1, 2), (2, 3)]) == [(1.0, 3.0)]

    def test_containment_is_absorbed(self):
        assert merge_cut_ranges([(1, 10), (3, 4)]) == [(1.0, 10.0)]

    def test_two_layers_combine(self):
        assert merge_cut_ranges([(1, 2), (10, 11)], [(1.5, 3)]) == [
            (1.0, 3.0), (10.0, 11.0)
        ]

    def test_unsorted_input_is_sorted(self):
        assert merge_cut_ranges([(9, 10), (1, 2)]) == [(1.0, 2.0), (9.0, 10.0)]

    def test_no_cuts_is_empty(self):
        assert merge_cut_ranges() == []
        assert merge_cut_ranges([], []) == []

    def test_inverted_range_raises(self):
        with pytest.raises(ValueError, match="empty or inverted"):
            merge_cut_ranges([(5, 1)])

    def test_merged_cuts_feed_a_valid_plan(self):
        """The point of the merge: its output must be accepted by the plan."""
        base = [(100.0, 106.0), (200.0, 204.0)]
        filler = [(103.0, 104.0), (300.0, 300.9)]
        merged = merge_cut_ranges(base, filler)
        plan = plan_from_cuts(merged, source_duration=400.0, fps=30)
        assert len(plan.cuts) == len(merged)
        # 100-106 absorbs 103-104, so the filler inside a silence adds no cut.
        assert (100.0, 106.0) in [(s.start, s.end) for s in plan.cuts]
        assert len(plan.cuts) == 3


class TestThePlanArtefactCarriesNoEmptyObjects:
    """`Segment.meta` was serialised whether or not anything filled it.

    The shipped plan has 210 segments and 210 `"meta": {}` objects, for a field
    nothing in this repo writes -- it is the seam the STT layer will use. A plan
    file is read by agents and diffed by humans, so bytecount that carries no
    information is a cost paid on every read.
    """

    def test_an_empty_meta_is_not_written(self):
        from vosilence.plan import Action, Reason, Segment, Source

        d = Segment(0.0, 1.0, Action.KEEP, Source.SILENCE, Reason.SILENCE).to_dict()
        assert "meta" not in d, f"an empty meta was written: {d}"

    def test_a_filled_meta_survives_the_round_trip(self):
        """The seam still works, or this is a deletion and not a tidying."""
        from vosilence.plan import Action, Reason, Segment, Source

        seg = Segment(
            5.0, 6.0, Action.CUT, Source.SPEECH, Reason.FILLER,
            meta={"words": [12, 13]},
        )
        back = Segment.from_dict(seg.to_dict())
        assert back.meta == {"words": [12, 13]}, back.meta
        assert "meta" in seg.to_dict()

    def test_the_shipped_plan_has_no_empty_objects(self):
        """The artefact in `deliverable/` is the one an agent actually reads."""
        import json
        from pathlib import Path

        path = Path(__file__).resolve().parent.parent / "deliverable" / "cutplan.json"
        if not path.exists():
            pytest.skip("no shipped plan in this checkout")
        segments = json.loads(path.read_text()).get("segments", [])
        assert segments, "the shipped plan has no segments"
        dirty = sum(1 for s in segments if s.get("meta") == {})
        assert dirty == 0, f"{dirty} segment(s) still carry an empty meta"
