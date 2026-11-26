"""The Resolve review surface and the ffmpeg render must agree on the cut.

AD-004 makes `CutPlan` the single authority for where a cut lands. For one
session two backends consumed two different things: `render.py` read the plan's
rounded frames while a marker path floored each start with `int(start * fps)`.
On the real recording 52 of 105 red markers landed one frame before the frame
ffmpeg actually trimmed at, and nothing failed loudly.

Both of those marker functions were deleted on 2026-11-25: nothing in `src/`
called either, and `markers_from_output_plan` is now the only one. These tests
pin the surviving authority's arithmetic, so a second derivation cannot come
back quietly.
"""


import pytest

from vosilence.export import markers_from_output_plan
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


class TestOneMarkerAuthority:
    """There is exactly one marker function, and the cut uses it.

    Two older functions marked the *source* media and disagreed with the plan by
    a frame. They were deleted; these tests keep a second derivation from
    returning as the default.
    """

    def test_export_exposes_only_the_output_marker_function(self):
        import vosilence.export as export

        assert hasattr(export, "markers_from_output_plan")
        assert not hasattr(export, "markers_from_cut_plan"), (
            "a source-time marker function is back; it drifts by every earlier cut"
        )
        assert not hasattr(export, "to_resolve_markers"), (
            "the floor-based marker function is back; it disagreed with the plan"
        )

    def test_the_cut_commands_mark_in_output_time(self):
        """`resolve` and `cut` apply the cut first, so they mark the result.

        Marking source spans there drifts by every earlier cut and pushes the
        tail markers off the end of the shortened timeline, where they are
        dropped and the run fails.
        """
        import inspect

        import vosilence.cli as cli

        for handler in (cli.cmd_resolve, cli.cmd_cut):
            source = inspect.getsource(handler)
            assert "markers_from_output_plan" in source, (
                f"{handler.__name__} must mark in output time"
            )
            assert "markers_from_cut_plan" not in source, (
                f"{handler.__name__} marks in source time, which drifts by "
                "every earlier cut"
            )

    def test_marker_frames_are_rounded_not_floored(self):
        """The original bug, stated against the surviving function.

        The output boundary frames come from the plan's rounded arithmetic. A
        floor-based derivation put 52 of 105 markers one frame early.
        """
        plan = _alternating([0.0, 1.234, 2.5, 3.777, 9.01])
        markers = markers_from_output_plan(plan)
        assert [m["frame_id"] for m in markers] == plan.output_boundary_frames()


class TestOutputMarkers:
    """Markers for the timeline built on the rendered file.

    On the edited file the cut is gone, so what remains is the join where two
    kept spans now meet.
    """

    def _real_plan(self):
        import json
        from pathlib import Path

        from vosilence.plan import CutPlan

        path = Path(__file__).parent.parent / "deliverable" / "cutplan.json"
        if not path.exists():
            pytest.skip("deliverable/cutplan.json not present")
        return CutPlan.from_dict(json.loads(path.read_text()))

    def test_one_marker_per_join_not_per_cut(self):
        """A cut at the media's end has no join, so it gets no marker.

        A plan's last segment can be a cut that runs to the very end of the
        file (trailing silence). Its boundary in the output is the timeline's
        last frame, which is the end of the edit, not a join between two kept
        spans. Marking it produced one marker per cut rather than one per join,
        and the extra marker sat at the timeline end where it read like "the
        file ends here" rather than "a cut happened here".

        The invariant is joins, not cuts: `keeps - 1`.
        """
        from vosilence.export import markers_from_output_plan

        plan = self._real_plan()
        markers = markers_from_output_plan(plan)
        assert len(markers) == len(plan.keeps) - 1, (
            f"{len(markers)} markers for {len(plan.keeps)} keeps: a cut with "
            "nothing after it is not a join"
        )

    def test_no_marker_sits_at_the_timeline_end(self):
        """The final frame is where the edit ends, not where a cut happened."""
        from vosilence.export import markers_from_output_plan

        plan = self._real_plan()
        markers = markers_from_output_plan(plan)
        total = sum(
            round(s.end * plan.fps) - round(s.start * plan.fps)
            for s in plan.keeps
        )
        for marker in markers:
            assert marker["frame_id"] < total, (
                f"marker at {marker['frame_id']} is at or past the {total}-frame "
                "end of the edit"
            )

    def test_every_marker_is_red(self):
        """A green marker on an edited file would claim a frame is a "keep",
        but every remaining frame is kept by definition."""
        from vosilence.export import markers_from_output_plan

        plan = self._real_plan()
        assert all(m["color"] == "Red"
                   for m in markers_from_output_plan(plan))

    def test_frames_match_the_plan_boundaries(self):
        from vosilence.export import markers_from_output_plan

        plan = self._real_plan()
        frames = [m["frame_id"]
                  for m in markers_from_output_plan(plan)]
        assert frames == plan.output_boundary_frames()

    def test_marker_names_are_seconds_not_frames(self):
        """The name is read by a human scrubbing the timeline. Printing a
        frame number where seconds belong makes every marker look wrong."""
        from vosilence.export import markers_from_output_plan

        plan = self._real_plan()
        first = markers_from_output_plan(plan)[0]
        assert first["name"] == "JOIN 5.1s"
        assert "154.0s" not in first["name"]

    def test_frames_differ_from_source_frames(self):
        """If these agreed, the output mapping would not be applied and the
        test above could not tell."""
        plan = self._real_plan()
        assert (plan.output_boundary_frames()
                != [f for f, _ in plan.cut_frames()])


def test_no_fps_argument_on_the_marker_authority():
    """An `fps` parameter could only disagree with the plan's own.

    The plan carries the frame rate it was built with and it is the plan the
    timeline was cut from, so an `fps` argument is a chance to be wrong rather
    than a setting: `cmd_detect --resolve` passed `args.fps`, so `--fps 24`
    against a 30fps plan silently produced 30fps markers. Removing the parameter
    makes that unstateable, and this stops it coming back.
    """
    import inspect

    from vosilence.export import markers_from_output_plan

    params = list(inspect.signature(markers_from_output_plan).parameters)
    assert params == ["cut_plan"], (
        f"markers_from_output_plan now takes {params}; the frame rate must "
        "come from the plan, not from a caller who can be wrong"
    )


def test_markers_come_from_the_plan_fps_not_a_default():
    """The same defect behaviourally, in case a default comes back.

    A 24fps plan must produce 24fps markers whatever a caller would like.
    """
    from vosilence.export import markers_from_output_plan

    class Stub:
        fps = 24
        cuts = []
        cut_seconds = 1.0

        def output_boundary_frames(self):
            return [48, 96]

    markers = markers_from_output_plan(Stub())
    # 48 frames at 24fps is 2.0s, not the 1.6s a 30fps default would give.
    assert markers[0]["name"] == "JOIN 2.0s", markers[0]["name"]
