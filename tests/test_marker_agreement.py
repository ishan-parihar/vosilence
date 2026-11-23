"""The Resolve review surface and the ffmpeg render must agree on the cut.

AD-004 makes `CutPlan` the single authority for where a cut lands. Two
backends consume it, and for one session they consumed two different things:
`render.py` read the plan's rounded frames while `resolve.py` read raw
intervals through `to_resolve_markers`, which floors each start with
`int(start * fps)`. On the real recording 52 of 105 red markers landed one
frame before the frame ffmpeg actually trimmed at.

Nothing failed loudly. Both outputs were produced, both looked correct, and
the disagreement was only visible by comparing the two marker lists
frame by frame. These tests exist so that comparison happens automatically.
"""


import pytest

from vosilence.export import markers_from_cut_plan
from vosilence.plan import Action, CutPlan, Reason, Segment, Source


def _alternating(starts, fps=30):
    """A plan whose segment starts are deliberately not frame-aligned.

    Unaligned starts are the whole point: an aligned start rounds and floors
    to the same frame, so it cannot detect the divergence this module guards.
    """
    segments = []
    for i, s in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else s + 5.0
        is_cut = i % 2 == 0
        segments.append(Segment(
            start=s,
            end=end,
            action=Action.CUT if is_cut else Action.KEEP,
            source=Source.SILENCE if is_cut else Source.SPEECH,
            reason=Reason.SILENCE,
        ))
    return CutPlan(source_path="x.mp4", segments=segments, fps=fps)


class TestMarkersFollowThePlan:
    def test_every_marker_frame_equals_the_plans_own_frame(self):
        """A marker must sit on the frame the plan says the cut is at.

        `CutPlan.cut_frames` is what the renderer trims at, so a marker frame
        that differs from it points the reviewer at a different instant than
        the one that gets removed.
        """
        plan = _alternating([0.0, 1.234, 2.5, 3.777, 9.01])
        markers = markers_from_cut_plan(plan, fps=plan.fps)
        planned = [round(s.start * plan.fps) for s in plan.segments]
        assert [m["frame_id"] for m in markers] == planned

    def test_frames_are_rounded_not_floored(self):
        """The exact bug: floor(1.234 * 30) is 37, round is 37 too, but
        2.5 * 30 = 75.0 both ways; use a value where they differ."""
        plan = _alternating([37.222813])
        marker = markers_from_cut_plan(plan, fps=30)[0]
        assert marker["frame_id"] == 1117        # round
        assert int(37.222813 * 30) == 1116       # what the old path did

    def test_one_marker_per_segment(self):
        plan = _alternating([0.0, 5.0, 6.0, 7.5, 8.0, 30.0])
        assert len(markers_from_cut_plan(plan, fps=30)) == len(plan.segments)

    def test_cuts_are_red_and_keeps_are_green(self):
        plan = _alternating([0.0, 5.0, 6.0])
        colors = [m["color"] for m in markers_from_cut_plan(plan, fps=30)]
        assert colors == ["Red", "Green", "Red"]

    def test_marker_note_names_the_reason(self):
        """The note carries why, not just that: a filler-word cut and a
        silence cut must not look identical to a reviewer."""
        plan = CutPlan(
            source_path="x.mp4",
            segments=[
                Segment(start=1.0, end=2.0, action=Action.CUT,
                        source=Source.SPEECH, reason=Reason.FILLER),
            ],
            fps=30,
        )
        marker = markers_from_cut_plan(plan, fps=30)[0]
        assert "filler" in marker["note"]

    def test_marker_names_carry_source_timecodes(self):
        plan = _alternating([12.5, 20.0])
        marker = markers_from_cut_plan(plan, fps=30)[0]
        assert "12.5s" in marker["name"] and "20.0s" in marker["name"]


class TestBackendsAgree:
    def test_render_frames_and_marker_frames_are_identical(self):
        """The property that matters: what is marked is what is cut.

        `CutPlan.cut_frames` feeds the ffmpeg filter graph and
        `markers_from_cut_plan` feeds Resolve. If these two ever disagree,
        the review surface lies about the deliverable.
        """
        plan = _alternating([0.0, 1.234, 2.5, 3.777, 9.01, 44.44])
        red = [m["frame_id"] for m in markers_from_cut_plan(plan, fps=30)
               if m["color"] == "Red"]
        assert red == [start for start, _ in plan.cut_frames()]

    def test_keeps_and_cuts_partition_every_segment(self):
        plan = _alternating([0.0, 5.0, 6.0, 7.5])
        markers = markers_from_cut_plan(plan, fps=30)
        assert len(markers) == len(plan.cuts) + len(plan.keeps)


class TestLegacyPathStillWorks:
    def test_apply_refuses_when_given_neither(self):
        """A caller that passes nothing used to raise TypeError deep in
        marker conversion. It now fails with a message naming the problem."""
        from vosilence.resolve import apply_cut_plan_to_resolve

        result = apply_cut_plan_to_resolve("x.mp4")
        assert result["success"] is False
        assert "no cut plan" in result["error"]


class TestNoSecondFrameDerivation:
    def test_export_no_longer_holds_the_only_floor_based_path(self):
        """`to_resolve_markers` is kept for the legacy caller but is no
        longer what the CLI reaches. This test pins that the plan-based
        function exists and is the one used, so the floor-based path cannot
        silently come back as the default."""
        import vosilence.export as export
        import vosilence.resolve as resolve

        assert hasattr(export, "markers_from_cut_plan")

        import inspect
        src = inspect.getsource(resolve.apply_cut_plan_to_resolve)
        assert "markers_from_cut_plan" in src


class TestOutputMarkers:
    """Markers for the timeline built on the rendered file.

    These are a different thing from `markers_from_cut_plan`: that one marks
    the source media, where a cut is a span. On the edited file the cut is
    gone, so what remains is the join where two kept spans now meet.
    """

    def _real_plan(self):
        import json
        from pathlib import Path

        from vosilence.plan import CutPlan

        path = Path(__file__).parent.parent / "deliverable" / "cutplan.json"
        if not path.exists():
            pytest.skip("deliverable/cutplan.json not present")
        return CutPlan.from_dict(json.loads(path.read_text()))

    def test_one_marker_per_join(self):
        from vosilence.export import markers_from_output_plan

        plan = self._real_plan()
        markers = markers_from_output_plan(plan, fps=30)
        assert len(markers) == len(plan.cuts)

    def test_every_marker_is_red(self):
        """A green marker on an edited file would claim a frame is a "keep",
        but every remaining frame is kept by definition."""
        from vosilence.export import markers_from_output_plan

        plan = self._real_plan()
        assert all(m["color"] == "Red"
                   for m in markers_from_output_plan(plan, fps=30))

    def test_frames_match_the_plan_boundaries(self):
        from vosilence.export import markers_from_output_plan

        plan = self._real_plan()
        frames = [m["frame_id"]
                  for m in markers_from_output_plan(plan, fps=30)]
        assert frames == plan.output_boundary_frames()

    def test_marker_names_are_seconds_not_frames(self):
        """The name is read by a human scrubbing the timeline. Printing a
        frame number where seconds belong makes every marker look wrong."""
        from vosilence.export import markers_from_output_plan

        plan = self._real_plan()
        first = markers_from_output_plan(plan, fps=30)[0]
        assert first["name"] == "JOIN 5.1s"
        assert "154.0s" not in first["name"]

    def test_frames_differ_from_source_frames(self):
        """If these agreed, the output mapping would not be applied and the
        test above could not tell."""
        plan = self._real_plan()
        assert (plan.output_boundary_frames()
                != [f for f, _ in plan.cut_frames()])
