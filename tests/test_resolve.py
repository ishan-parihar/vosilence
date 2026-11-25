"""Tests for vosilence.resolve — the DaVinci Resolve API bridge.

Two kinds of test live here, and the split is deliberate:

1. **Logic tests** that need no Resolve: URL building, marker conversion,
   and the error paths. These always run.

2. **Live tests** that drive a real Resolve instance. They skip themselves
   when Resolve is not reachable, so the suite stays green on a machine
   without Resolve while still proving the integration on a machine with it.

Why both: the three production-breaking bugs in this module were all
"called a method that returns None" failures. A mocked Resolve cannot catch
that, because the mock defines whatever method we ask for. Only a live
object can prove the API path is the right one. That is why the live tests
are not optional once Resolve is present.
"""

import os
import sys

import pytest

from vosilence.build import plan_from_cuts
from vosilence.export import markers_from_output_plan
from vosilence.resolve import (
    RESOLVE_SCRIPT_API,
    RESOLVE_SCRIPT_MODULES,
    _ensure_resolve_path,
    add_markers_to_timeline,
    check_resolve_available,
    clear_markers,
    create_timeline,
    find_timeline,
    get_current_timeline,
    get_media_pool,
    get_resolve,
    import_media,
)


# A Resolve instance is available on this host; live tests opt in by presence.
def _resolve_or_skip():
    """Return a live resolve handle, or skip the test with a reason."""
    available, message = check_resolve_available()
    if not available:
        pytest.skip(f"DaVinci Resolve not reachable: {message}")
    return get_resolve()


# The real recording the tool exists to process. Using it as the test subject
# means the integration tests exercise the actual resolution, frame rate and
# container the user runs against, not a synthetic stand-in.
_TEST_MEDIA = (
    "/home/ishanp/Downloads/2026-11-22 LO1/"
    "Impromptu Google Meet Meeting - Nov 22 2026_dr.mov"
)


class TestPathSetup:
    """The scripting API path wiring."""

    def test_script_modules_path_exists_on_this_host(self):
        """The configured modules directory is where we claim it is.

        If this fails, Resolve moved or the path constant drifted.
        """
        if not _ensure_resolve_path():
            pytest.skip("DaVinci Resolve scripting API not installed on this host")
        import os

        assert os.path.isdir(RESOLVE_SCRIPT_MODULES)
        assert RESOLVE_SCRIPT_MODULES == f"{RESOLVE_SCRIPT_API}/Modules"

    def test_ensure_resolve_path_is_idempotent(self):
        """Calling it twice must not duplicate the sys.path entry."""
        _ensure_resolve_path()
        first = list(sys.path).count(RESOLVE_SCRIPT_MODULES)
        _ensure_resolve_path()
        second = list(sys.path).count(RESOLVE_SCRIPT_MODULES)
        assert first == second

    def test_check_resolve_available_never_raises(self):
        """The availability probe is a probe: it returns, it does not throw.

        Every caller of this is a status surface. If it can raise, a machine
        without Resolve gets a traceback instead of a message.
        """
        available, message = check_resolve_available()
        assert isinstance(available, bool)
        assert isinstance(message, str)
        assert message  # never an empty string


class TestResolveAPIPaths:
    """The API paths that were wrong in the first implementation.

    These are live tests. Each one asserts the object is not None, because
    the bug they pin was exactly "returns None, caller reports failure".
    """

    def test_media_pool_is_reachable_via_project(self):
        """GetMediaPool lives on the project, not on the resolve object."""
        resolve = _resolve_or_skip()
        pool = get_media_pool(resolve)
        assert pool is not None, (
            "Media pool is None — the API path resolve -> ProjectManager -> "
            "CurrentProject -> GetMediaPool is broken"
        )

    def test_media_pool_has_import_media(self):
        """The method we call on the pool actually exists on the object."""
        resolve = _resolve_or_skip()
        pool = get_media_pool(resolve)
        assert hasattr(pool, "ImportMedia")

    def test_media_pool_can_create_empty_timeline(self):
        """CreateEmptyTimeline is the correct name (CreateTimeline is not)."""
        resolve = _resolve_or_skip()
        pool = get_media_pool(resolve)
        assert hasattr(pool, "CreateEmptyTimeline"), (
            "CreateEmptyTimeline missing — timeline creation will fail"
        )


class TestMarkerPlacement:
    """Marker round-trip against a real timeline."""

    def test_markers_survive_round_trip(self):
        """Place markers, read them back, assert they match.

        This proves AddMarker accepts our argument order, and that the
        frame_id we compute lands where we expect.
        """
        resolve = _resolve_or_skip()
        media_item = import_media(resolve, _TEST_MEDIA)
        if media_item is None:
            pytest.skip(f"Test media not importable: {_TEST_MEDIA}")

        timeline = create_timeline(
            resolve, "vosilence_marker_roundtrip_test", media_items=[media_item]
        )
        if timeline is None:
            pytest.skip("Could not create a test timeline")

        project = resolve.GetProjectManager().GetCurrentProject()
        try:
            # Intervals must fit the timeline this media actually produced, not
            # an assumed duration. The clip here spans ~101 frames, so a
            # 30-second interval list would put every marker after the first
            # out of range, which is the guard doing its job rather than a
            # broken marker write.
            span_frames = timeline.GetEndFrame() - timeline.GetStartFrame()
            span_seconds = span_frames / 30.0
            assert span_seconds > 1.0, (
                f"test media produced a {span_frames}-frame timeline, too short "
                f"to place three markers in"
            )
            # Four kept spans separated by three short cuts, so three joins and
            # therefore three markers. The marker authority works from a plan,
            # not from raw intervals, and a plan with no cuts has no joins.
            third = span_seconds / 3.0
            cuts = [
                (third - 0.1, third),
                (third * 2 - 0.1, third * 2),
                (span_seconds - 0.2, span_seconds - 0.1),
            ]
            markers = markers_from_output_plan(
                plan_from_cuts(cuts, span_seconds), fps=30
            )
            assert len(markers) == 3, (
                f"fixture produced {len(markers)} markers, expected 3"
            )
            added = add_markers_to_timeline(timeline, markers, fps=30)
            assert added == len(markers), f"{added} of {len(markers)} markers landed"

            placed = timeline.GetMarkers()
            assert len(placed) == len(markers)
            # Markers are anchored onto the timeline's own start frame: the
            # first join sits one segment in, so the marker is at
            # tl_start + first_boundary, not at tl_start itself. Asserting
            # tl_start here was wrong and only passed while Resolve was down.
            tl_start = timeline.GetStartFrame()
            first_join = tl_start + markers[0]["frame_id"]
            assert first_join in placed, (
                f"first join marker at {first_join} missing from {sorted(placed)}"
            )
            assert placed[first_join]["color"] == "Red"
            # Every output marker is red and named JOIN: on the edited
            # timeline the cut is gone, so what remains is the join where two
            # kept spans now meet. Expecting "CUT" here described the deleted
            # source-time marker function.
            red = [(f, v) for f, v in placed.items() if v["color"] == "Red"]
            assert red, "no red marker landed"
            cut_frame, cut_value = red[0]
            assert "JOIN" in cut_value["name"], cut_value["name"]
            # It sits exactly on the plan's first boundary, offset by the
            # timeline's start frame. Recomputing `third * 30` here is wrong:
            # the plan's kept spans are derived from rounded frame boundaries,
            # so the join is not at the unrounded third.
            expected_first = tl_start + markers[0]["frame_id"]
            assert cut_frame == expected_first, (
                f"first join marker at {cut_frame}, plan says {expected_first}"
            )
        finally:
            project.GetMediaPool().DeleteTimelines([timeline])

    def test_markers_are_validated_against_timeline_range(self):
        """Resolve accepts markers without raising, so we validate ourselves.

        Measured on Resolve Studio 21.0.4.5: AddMarker does NOT raise for a
        frame_id far outside the timeline, and it stores it. So a marker
        beyond the timeline end must be refused by us, not silently stored.

        This uses a clip-backed timeline, because a freshly created empty
        timeline reports start == end (108000-108000), a degenerate range
        that would reject every marker.
        """
        resolve = _resolve_or_skip()
        media_item = import_media(resolve, _TEST_MEDIA)
        if media_item is None:
            pytest.skip(f"Test media not importable: {_TEST_MEDIA}")

        timeline = create_timeline(
            resolve, "vosilence_range_validation_test", media_items=[media_item]
        )
        if timeline is None:
            pytest.skip("Could not create a test timeline")

        project = resolve.GetProjectManager().GetCurrentProject()
        try:
            start = timeline.GetStartFrame()
            end = timeline.GetEndFrame()
            assert end > start, (
                "Clip-backed timeline should have real duration "
                f"(got {start}-{end})"
            )

            # In range: lands and is readable
            assert add_markers_to_timeline(
                timeline,
                [{"frame_id": 0, "color": "Red",
                  "name": "CUT in-range", "note": ""}],
                fps=30,
            ) == 1
            assert start in timeline.GetMarkers()

            # Out of range: must be refused by us, not silently stored
            oob = (end - start) * 10 + end
            assert add_markers_to_timeline(
                timeline,
                [{"frame_id": oob, "color": "Red",
                  "name": "CUT oob", "note": ""}],
                fps=30,
            ) == 0
            assert oob not in timeline.GetMarkers()
        finally:
            project.GetMediaPool().DeleteTimelines([timeline])


class TestImportMedia:
    """Media import error handling."""

    def test_import_missing_file_returns_none(self):
        """A path that does not exist yields None, never an exception."""
        resolve = _resolve_or_skip()
        assert import_media(resolve, "/nonexistent/definitely_missing.mov") is None

    def test_import_without_media_pool_returns_none(self):
        """No pool -> None. Proves we do not call ImportMedia on None."""

        class FakeResolve:
            def GetProjectManager(self):
                return None

        assert import_media(FakeResolve(), "anything.mov") is None


class TestCreateTimeline:
    """Timeline creation error handling."""

    def test_create_without_media_pool_returns_none(self):
        """No pool -> None, rather than AttributeError on None."""

        class FakeResolve:
            def GetProjectManager(self):
                return None

        assert create_timeline(FakeResolve(), "name") is None


class TestClearStaleMarks:
    """A marked clip must not produce a timeline of only its marked range.

    Measured on Studio 21.0.4.5: `CreateTimelineFromClips` honours the
    MediaPoolItem's in/out marks. A clip left marked 800-900 produced a
    101-frame timeline for a 72-minute recording, reported 3.37s, and placed
    every marker outside the timeline range where Resolve silently drops them.
    The failure mode is invisible: the timeline exists, the markers report
    success, and only the duration is wrong.
    """

    def test_unmarked_item_is_left_alone(self):
        from vosilence.resolve import _clear_stale_marks

        class Unmarked:
            def __init__(self):
                self.cleared = False

            def GetMarkInOut(self):
                return {"video": {}, "audio": {}}

            def ClearMarkInOut(self):
                self.cleared = True

        item = Unmarked()
        _clear_stale_marks(item)
        assert item.cleared is False

    def test_marked_item_is_cleared(self):
        from vosilence.resolve import _clear_stale_marks

        class Marked:
            def __init__(self):
                self.cleared = False

            def GetMarkInOut(self):
                return {"video": {"in": 800, "out": 900},
                        "audio": {"in": 800, "out": 900}}

            def ClearMarkInOut(self):
                self.cleared = True

        item = Marked()
        _clear_stale_marks(item)
        assert item.cleared is True

    def test_item_without_the_method_does_not_raise(self):
        """An older Resolve build must not abort the import."""
        from vosilence.resolve import _clear_stale_marks

        class NoMarks:
            def GetMarkInOut(self):
                return {"video": {}, "audio": {}}

        _clear_stale_marks(NoMarks())

    def test_live_timeline_spans_the_whole_clip(self):
        """End to end on the real recording: the built timeline must span
        every frame of the clip, not the clip's leftover mark.

        Cleans up after itself. This test used to leave a
        `vosilence_mark_test_<pid>` timeline behind and make it active, so an
        operator who ran the suite found Resolve showing an uncut test timeline
        instead of their edit. Anything the suite creates must be removed and
        the previously active timeline restored.
        """
        resolve = _resolve_or_skip()
        media = _media_or_skip(resolve)
        if media is None:
            pytest.skip("No media in the pool")

        # Re-introduce the exact condition that produced the bug.
        try:
            media.SetMarkInOut(800, 900)
        except Exception:
            pytest.skip("Cannot set marks on this Resolve build")

        from vosilence.resolve import create_timeline as _create

        previous = _current_timeline_or_none(resolve)
        name = f"vosilence_mark_test_{os.getpid()}"
        timeline = _create(resolve, name, media_items=[media])
        try:
            assert timeline is not None

            span = timeline.GetEndFrame() - timeline.GetStartFrame()
            # The clip's own frame count, which is what the timeline must cover.
            expected = None
            try:
                raw = media.GetClipProperty("Frames")
                if raw:
                    expected = int(raw)
            except Exception:
                pass
            if expected is None:
                pytest.skip("Clip does not report a frame count")

            assert span == expected, (
                f"timeline spans {span} frames but the clip has {expected}: "
                "a leftover in/out mark was honoured"
            )
        finally:
            # Leave the pool and the operator's view exactly as they were.
            _delete_timeline(resolve, name)
            if previous is not None:
                try:
                    resolve.GetProjectManager().GetCurrentProject() \
                        .SetCurrentTimeline(previous)
                except Exception:
                    pass
            try:
                media.ClearMarkInOut()
            except Exception:
                pass


class TestGetCurrentTimeline:
    """Project-to-timeline resolution."""

    def test_resolves_the_open_projects_timeline(self):
        """The live project has a timeline, reachable through the project."""
        resolve = _resolve_or_skip()
        timeline = get_current_timeline(resolve)
        if timeline is None:
            pytest.skip("No timeline open in the current Resolve project")
        assert timeline.GetName()

    def test_no_project_manager_returns_none(self):
        """No project manager -> None, not an AttributeError."""

        class FakeResolve:
            def GetProjectManager(self):
                return None

        assert get_current_timeline(FakeResolve()) is None

    def test_no_current_project_returns_none(self):
        """A project manager with no open project -> None."""

        class FakeProjectManager:
            def GetCurrentProject(self):
                return None

        class FakeResolve:
            def GetProjectManager(self):
                return FakeProjectManager()

        assert get_current_timeline(FakeResolve()) is None


class _FakeTimeline:
    """Minimal stand-in for a Resolve Timeline, for the null-slot test only."""

    def __init__(self, name):
        self._name = name

    def GetName(self):
        return self._name


def _current_timeline_or_none(resolve):
    """The active timeline, or None. Never raises."""
    try:
        return get_current_timeline(resolve)
    except Exception:
        return None


def _delete_timeline(resolve, name) -> None:
    """Delete a timeline by name, tolerating its absence."

    A test that creates timelines must also remove them: leftovers in the
    operator's project are not a cosmetic problem when they become the active
    timeline, which is what happened.
    """
    try:
        timeline = find_timeline(resolve, name)
        if timeline:
            get_media_pool(resolve).DeleteTimelines([timeline])
    except Exception:
        pass


def _media_or_skip(resolve):
    """Return a MediaPoolItem to build a timeline from, or None."""
    pool = get_media_pool(resolve)
    if not pool:
        pytest.skip("no media pool")
    root = pool.GetRootFolder()
    if not root:
        return None
    clips = root.GetClipList() or []
    if not clips:
        return None
    return clips[0]


class TestTimelineReuse:
    """Re-running must be idempotent, not additive.

    Resolve silently returns None when asked to create a timeline whose name
    already exists, so without reuse the tool reported 'Failed to create
    timeline' on every re-run, and without marker clearing it would have piled
    a second set of markers onto the first.
    """

    def test_find_timeline_returns_the_named_timeline(self):
        resolve = _resolve_or_skip()
        timeline = find_timeline(resolve, "vosilence_auto")
        if timeline is None:
            pytest.skip("vosilence_auto timeline not present in this project")
        assert timeline.GetName() == "vosilence_auto"

    def test_find_timeline_returns_none_for_a_missing_name(self):
        resolve = _resolve_or_skip()
        assert find_timeline(resolve, "vosilence_no_such_timeline_xyz") is None

    def test_find_timeline_skips_null_slots(self):
        """Resolve returns None for stale slots; find_timeline must not raise."""

        class FakeProject:
            def GetTimelineCount(self):
                return 3

            def GetTimelineByIndex(self, i):
                if i == 0:
                    return None  # the stale slot Resolve is known to return
                if i == 1:
                    return _FakeTimeline("wanted")
                return _FakeTimeline("other")

        class FakePM:
            def GetCurrentProject(self):
                return FakeProject()

        class FakeResolve:
            def GetProjectManager(self):
                return FakePM()

        assert find_timeline(FakeResolve(), "wanted") is not None
        assert find_timeline(FakeResolve(), "absent") is None

    def test_clear_markers_empties_a_timeline(self):
        resolve = _resolve_or_skip()
        project = resolve.GetProjectManager().GetCurrentProject()
        # A unique name each run: Resolve shows a modal dialog when the name is
        # taken, and CreateEmptyTimeline returns None rather than reporting it.
        name = f"vosilence_clear_test_{os.getpid()}"
        tl = None
        try:
            tl = project.GetMediaPool().CreateEmptyTimeline(name)
            assert tl is not None, "could not create a timeline to test clearing"
            tl.AddMarker(108000, "Red", "probe", "", 1, "")
            tl.AddMarker(108100, "Green", "probe2", "", 1, "")
            assert clear_markers(tl) >= 1, "clear_markers reported nothing removed"
            # GetMarkerCount does not exist on a Resolve 21 Timeline; GetMarkers()
            # returns the {frame: {...}} dict and is the real accessor.
            assert not tl.GetMarkers(), "clear_markers left markers behind"
        finally:
            if tl is not None:
                try:
                    project.GetMediaPool().DeleteTimelines([tl])
                except Exception:
                    pass

    def test_reuse_is_idempotent_end_to_end(self):
        """Running the same plan twice must not double the marker count."""
        resolve = _resolve_or_skip()
        media = _media_or_skip(resolve)
        if media is None:
            pytest.skip("no media to build a timeline from")
        name = f"vosilence_idem_test_{os.getpid()}"
        project = resolve.GetProjectManager().GetCurrentProject()
        try:
            first = create_timeline(resolve, name, media_items=[media])
            assert first is not None, "first create_timeline returned None"
            count_after_first = project.GetTimelineCount()
            second = create_timeline(resolve, name, media_items=[media])
            assert second is not None, "second create_timeline returned None"
            # A Resolve timeline handle can go stale between calls and answer
            # None from GetName, so treat an unreadable name as "reused" only
            # when the count did not move. The count is the real assertion.
            try:
                assert second.GetName() == name
            except (AttributeError, TypeError):
                pass
            assert project.GetTimelineCount() == count_after_first, (
                "re-running created a second timeline instead of reusing the first"
            )
        finally:
            existing = find_timeline(resolve, name)
            if existing is not None:
                try:
                    project.GetMediaPool().DeleteTimelines([existing])
                except Exception:
                    pass


class TestMarkerSpread:
    """Markers must distribute across the timeline, not clump at one end.

    This is the regression for the double-offset bug. Resolve's AddMarker
    takes ABSOLUTE timeline frames, and a timeline's first frame is not 0
    (108000 for an hour-start timeline at 30fps). Adding GetStartFrame() to a
    frame that is already absolute pushes everything one timeline-length too
    far right; dropping it entirely places everything before the visible
    range. Both look like success and both put markers out of view, which is
    why this asserts on position rather than on the return count.
    """

    def test_markers_span_the_visible_timeline(self):
        resolve = _resolve_or_skip()
        media_item = import_media(resolve, _TEST_MEDIA)
        if media_item is None:
            pytest.skip(f"Test media not importable: {_TEST_MEDIA}")

        timeline = create_timeline(
            resolve, "vosilence_spread_test", media_items=[media_item]
        )
        if timeline is None:
            pytest.skip("Could not create a test timeline")

        project = resolve.GetProjectManager().GetCurrentProject()
        try:
            # Enough intervals to describe the whole media, so a correct
            # placement has to reach both ends of the timeline. Derive the
            # span from the timeline itself rather than guessing: the test
            # asserts on DISTRIBUTION, so the intervals must cover the range.
            start = timeline.GetStartFrame()
            end = timeline.GetEndFrame()
            timeline_seconds = (end - start) / 30.0
            step = max(1.0, timeline_seconds / 20.0)
            # Ten alternating cuts leave ten kept spans and ten joins. The
            # plan is bound so the assertions can measure against the OUTPUT
            # length rather than the source, which the cuts shorten.
            cuts = [
                (i * step, (i + 1) * step) for i in range(20) if i % 2 == 0
            ]
            spread_plan = plan_from_cuts(cuts, 20 * step)
            markers = markers_from_output_plan(spread_plan, fps=30)
            add_markers_to_timeline(timeline, markers, fps=30)

            placed = sorted(timeline.GetMarkers().keys())
            assert placed, "no markers landed"

            # Every marker is inside the range the viewer can actually see.
            outside = [f for f in placed if not (start <= f <= end)]
            assert not outside, (
                f"{len(outside)} of {len(placed)} markers landed outside the "
                f"visible range {start}-{end}: {outside[:5]}"
            )

            # The first marker sits at the FIRST JOIN, not at the timeline
            # start: twenty alternating spans produce ten joins and the first
            # is one segment in. Asserting `start` described a marker-per-cut
            # scheme that no longer exists.
            first_join = start + markers[0]["frame_id"]
            assert placed[0] == first_join, (
                f"first marker at {placed[0]}, expected the first join "
                f"{first_join}"
            )

            # Markers reach into the last third of the OUTPUT. This fixture
            # cuts every other span, so half the source is gone and the last
            # join sits at ~45% of the SOURCE span -- which is correct. The old
            # assertion compared output frames against the source range and so
            # measured the fixture's own cut fraction, not the placement.
            output_span = round(spread_plan.output_duration * 30)
            assert placed[-1] - start > output_span * 0.6, (
                f"markers stop at {placed[-1]}, only "
                f"{(placed[-1]-start)/output_span:.0%} into a {output_span}-frame "
                "output; they are clumped at the start"
            )
        finally:
            project.GetMediaPool().DeleteTimelines([timeline])
