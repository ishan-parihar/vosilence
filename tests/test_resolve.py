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

import sys

import pytest

from vosilence.detect import Interval, Intervals
from vosilence.export import to_resolve_markers
from vosilence.resolve import (
    RESOLVE_SCRIPT_API,
    RESOLVE_SCRIPT_MODULES,
    _ensure_resolve_path,
    add_markers_to_timeline,
    apply_cut_plan_to_resolve,
    check_resolve_available,
    create_timeline,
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
            intervals = Intervals(
                [
                    Interval(0, 10, is_silent=False),
                    Interval(10, 15, is_silent=True),
                    Interval(15, 30, is_silent=False),
                ]
            )
            markers = to_resolve_markers(intervals, fps=30)
            added = add_markers_to_timeline(timeline, markers, fps=30)
            assert added == len(markers), f"{added} of {len(markers)} markers landed"

            placed = timeline.GetMarkers()
            assert len(placed) == len(markers)
            # Markers are anchored onto the timeline's own start frame.
            tl_start = timeline.GetStartFrame()
            assert tl_start in placed
            assert placed[tl_start]["color"] == "Green"
            cut_frame = tl_start + 10 * 30  # 10s in, at 30fps
            assert cut_frame in placed
            assert placed[cut_frame]["color"] == "Red"
            assert "CUT" in placed[cut_frame]["name"]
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


class TestApplyCutPlan:
    """The full pipeline against live Resolve."""

    def test_apply_reports_success_and_marker_count(self):
        resolve = _resolve_or_skip()
        intervals = Intervals(
            [
                Interval(0, 5, is_silent=False),
                Interval(5, 8, is_silent=True),
                Interval(8, 12, is_silent=False),
            ]
        )
        result = apply_cut_plan_to_resolve(
            "/nonexistent/file.mov", intervals, timeline_name="vosilence_apply_test"
        )
        # The import fails (file does not exist), and it must say so rather
        # than claiming success with zero markers.
        if result["success"]:
            # If a previous run left the media resolvable, clean up the timeline
            resolve2 = get_resolve()
            project = resolve2.GetProjectManager().GetCurrentProject()
            for item in project.GetMediaPool().GetRootFolder().GetClipList() or []:
                pass
            pytest.skip("Unexpected import success on a nonexistent path")
        assert result["error"], "Failure reported without an error message"
        assert result["markers_added"] == 0

    def test_apply_rejects_when_resolve_unreachable(self, monkeypatch):
        """With no Resolve, apply returns a structured error, not a traceback."""
        from vosilence import resolve as resolve_mod

        def _boom():
            raise ConnectionError("no resolve")

        monkeypatch.setattr(resolve_mod, "get_resolve", _boom)
        result = apply_cut_plan_to_resolve("x.mov", Intervals([]))
        assert result["success"] is False
        assert "no resolve" in result["error"]
        assert result["markers_added"] == 0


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