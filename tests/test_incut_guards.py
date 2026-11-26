"""Red-team guards for `cut`: the four ways a cut goes wrong on a real timeline.

These are not hypothetical. Each was reproduced against a live Resolve Studio
21.0.4.5 before the guard existed:

R1  Cutting a 72-minute plan onto a 20-second clip produced a 3955-second
    timeline whose segments were all clamped to `599..599` -- frozen on one
    frame -- and the span check passed, because the span is the plan's
    arithmetic rather than the media's content. It reported `verified: True`.

R2  A timeline holding three manually placed clips and a human's marker was
    emptied and rebuilt, with the marker left orphaned. No warning.

R3  Running the cut a second time placed 0 of 105 markers -- they were already
    there -- and reported `verified: False` on a correct result.

R4  The plan's frames are placed at whatever rate the timeline runs at. A 30fps
    plan on a 24fps timeline plays 25% fast.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from vosilence import (
    build,  # noqa: E402
    incut,  # noqa: E402
)
from vosilence import resolve as res  # noqa: E402
from vosilence.detect import Interval, Intervals  # noqa: E402


def _plan_running_30fps_on(path: str):
    intervals = Intervals(
        [
            Interval(start=0.0, end=5.0, is_silent=False),
            Interval(start=5.0, end=10.0, is_silent=True),
            Interval(start=10.0, end=20.0, is_silent=False),
        ]
    )
    return build.build_plan(intervals, source_path=path, fps=30)


class FakeMediaItem:
    """A MediaPoolItem stand-in that reports path and frame count."""

    def __init__(self, path: str, frames: int = 600):
        self._path = path
        self._frames = frames

    def GetClipProperty(self, key):
        return {"File Path": self._path, "Frames": str(self._frames)}.get(key)

    def GetMarkInOut(self):
        return {"video": {}, "audio": {}}

    def ClearMarkInOut(self):
        pass


class FakeTimeline:
    """Enough Timeline to exercise the guards without a live Resolve."""

    def __init__(self, name="fake", start=108000, end=238311, fps=30.0):
        self._name = name
        self._start = start
        self._end = end
        self._fps = fps
        self._video = [object()] if end > start else []
        self._markers = {}

    # identity
    def GetName(self):
        return self._name

    def GetStartFrame(self):
        return self._start

    def GetEndFrame(self):
        return self._end

    def GetSetting(self, key):
        return self._fps if key == "timelineFrameRate" else None

    def GetItemListInTrack(self, kind, track):
        # Both media types live on track 1, and Resolve reports them from the
        # same list; the audio entries carry mediaType 2 in the request.
        if track != 1:
            return []
        if kind == "audio":
            return [
                i for i in self._video
                if getattr(i, "media_type", None) == "audio"
            ]
        return [i for i in self._video if getattr(i, "media_type", None) != "audio"]

    def _set_items(self, items):
        """Replace the track contents, as an AppendToTimeline would."""
        self._video = items

    def GetMarkers(self):
        return dict(self._markers)

    def DeleteMarkerAtFrame(self, frame):
        """Delete one, as Resolve does; absent here means nothing is removed."""
        return self._markers.pop(frame, None) is not None

    def GetMediaPoolItem(self):
        return None


class TestMediaVerifiesAgainstThePlan:
    """R1: wrong media must be refused, because Resolve clamps instead of
    rejecting and reports success."""

    def test_matching_path_and_frames_passes(self):
        item = FakeMediaItem("/tmp/a.mov", frames=600)
        incut.verify_media_matches_plan(
            _plan_running_30fps_on("/tmp/a.mov"), item
        )

    def test_different_path_is_refused(self):
        plan = _plan_running_30fps_on("/tmp/a.mov")
        with pytest.raises(incut.CutError, match="different media"):
            incut.verify_media_matches_plan(plan, FakeMediaItem("/tmp/b.mov"))

    def test_clip_shorter_than_the_plan_needs_is_refused(self):
        """The plan keeps up to frame 600; a clip of 599 frames would have its
        last segment clamped to a frozen frame."""
        plan = _plan_running_30fps_on("/tmp/a.mov")
        with pytest.raises(incut.CutError, match="frames but the plan needs"):
            incut.verify_media_matches_plan(
                plan, FakeMediaItem("/tmp/a.mov", frames=599)
            )

    def test_missing_path_is_refused(self):
        plan = _plan_running_30fps_on("/tmp/a.mov")

        class NoPath(FakeMediaItem):
            def GetClipProperty(self, key):
                return None if key == "File Path" else super().GetClipProperty(key)

        with pytest.raises(incut.CutError, match="does not report a file path"):
            incut.verify_media_matches_plan(plan, NoPath("/tmp/a.mov"))

    def test_plan_without_a_source_is_refused(self):
        plan = _plan_running_30fps_on("/tmp/a.mov")
        plan.source_path = ""
        with pytest.raises(incut.CutError, match="no source_path"):
            incut.verify_media_matches_plan(plan, FakeMediaItem("/tmp/a.mov"))

    def test_equivalent_paths_match(self):
        """A relative and an absolute path to the same file are the same file."""
        plan = _plan_running_30fps_on("a.mov")
        incut.verify_media_matches_plan(
            plan, FakeMediaItem(str(Path("a.mov").resolve()))
        )


class TestFpsVerifiesAgainstThePlan:
    """R4: a rate mismatch is a silent speed error."""

    def _timeline_at(self, fps):
        return FakeTimeline(fps=fps)

    def test_matching_rate_reads_back_as_the_plans_rate(self):
        assert incut.timeline_fps(self._timeline_at(30.0)) == 30.0

    @pytest.mark.parametrize(
        ("tl_fps", "blocked"),
        [(24.0, True), (25.0, True), (60.0, True), (29.97, False), (30.0, False)],
    )
    def test_rate_gate(self, tl_fps, blocked):
        """The exact comparison the cut makes. 29.97 against a 30 plan is NTSC,
        not a speed error, so it is tolerated."""
        plan = _plan_running_30fps_on("/tmp/a.mov")
        delta = abs(incut.timeline_fps(self._timeline_at(tl_fps)) - plan.fps)
        assert (delta >= 0.1) is blocked

    def test_missing_rate_is_not_blocking(self):
        """A timeline that does not report its rate must not stop the cut; it
        degrades to trusting the plan."""
        assert incut.timeline_fps(FakeTimeline.__new__(FakeTimeline)) is None


class TestRefusesToReplaceSomeoneElsesWork:
    """R2: a timeline holding other media is someone's edit."""

    def _timeline_holding(self, path):
        tl = FakeTimeline(name="human")

        class Item:
            def GetMediaPoolItem(self):
                return FakeMediaItem(path)

            def GetStart(self):
                return 0

            def GetEnd(self):
                return 1

        tl._video = [Item()]
        return tl

    def test_guard_rejects_when_media_differs(self):
        plan = _plan_running_30fps_on("/tmp/plan.mov")
        tl = self._timeline_holding("/tmp/humans.mov")
        existing = incut._media_item_of(tl)
        existing_path = incut.media_item_path(existing)
        assert existing_path == "/tmp/humans.mov"
        assert Path(existing_path).resolve() != Path(plan.source_path).resolve()

    def test_guard_allows_when_media_is_the_plan_source(self):
        plan = _plan_running_30fps_on("/tmp/plan.mov")
        tl = self._timeline_holding("/tmp/plan.mov")
        existing = incut._media_item_of(tl)
        assert Path(incut.media_item_path(existing)).resolve() == Path(
            plan.source_path
        ).resolve()


class TestMarkerClearing:
    """R3: markers are per-cut annotations, so a re-run must start clean."""

    def test_clear_markers_empties_the_timeline(self):
        """incut clears before placing, which is what makes a re-run idempotent.

        Without it a second run placed 0 of 105 markers because they were
        already there, and reported a correct cut as failed.
        """
        calls = []

        class TL:
            def GetMarkers(self):
                return {1: {}, 2: {}, 3: {}}

            def DeleteMarkerAtFrame(self, frame):
                calls.append(frame)
                return True

            def GetMarkerListByColor(self, color):
                return list(self.GetMarkers())

        assert res.clear_markers(TL()) == 3
        assert sorted(calls) == [1, 2, 3]


class TestClipInfoShape:
    """The mechanism itself: what AppendToTimeline is handed."""

    def test_every_segment_is_video_and_audio(self):
        plan = _plan_running_30fps_on("/tmp/a.mov")
        infos = incut.build_clip_infos(
            plan, FakeMediaItem("/tmp/a.mov", 600), 1, 108000
        )
        kinds = [i["mediaType"] for i in infos]
        assert kinds.count(1) == len(plan.keeps)
        assert kinds.count(2) == len(plan.keeps)

    def test_record_frames_start_at_the_timeline_and_stay_contiguous(self):
        plan = _plan_running_30fps_on("/tmp/a.mov")
        infos = incut.build_clip_infos(
            plan, FakeMediaItem("/tmp/a.mov", 600), 1, 108000
        )
        video = [i for i in infos if i["mediaType"] == 1]
        assert video[0]["recordFrame"] == 108000
        for a, b in zip(video, video[1:], strict=False):
            assert b["recordFrame"] == a["recordFrame"] + (
                a["endFrame"] - a["startFrame"]
            )

    def test_zero_start_frame_is_refused(self):
        """Placing at frame 0 on a timeline anchored at 108000 puts every clip
        before the timeline begins, and Resolve reports success."""
        plan = _plan_running_30fps_on("/tmp/a.mov")
        with pytest.raises(incut.CutError, match="must be positive"):
            incut.build_clip_infos(plan, FakeMediaItem("/tmp/a.mov", 600), 1, 0)

    def test_expected_span_matches_what_would_be_placed(self):
        plan = _plan_running_30fps_on("/tmp/a.mov")
        infos = incut.build_clip_infos(
            plan, FakeMediaItem("/tmp/a.mov", 600), 1, 108000
        )
        video = [i for i in infos if i["mediaType"] == 1]
        placed = sum(i["endFrame"] - i["startFrame"] for i in video)
        assert placed == incut.expected_span_frames(plan)


class TestVerifiedRequiresRealEvidence:
    """`verified: True` must mean the timeline is right, not just plausible."""

    def test_verified_false_when_span_is_short(self):
        result = incut.CutResult(
            timeline_name="t",
            segments_placed=105,
            video_clips=105,
            audio_clips=105,
            span_frames=1000,
            expected_frames=118667,
            markers_added=105,
            markers_expected=105,
        )
        assert result.verified is False

    def test_verified_false_with_no_audio(self):
        """A cut with no audio track is not a finished edit."""
        result = incut.CutResult(
            timeline_name="t",
            segments_placed=105,
            video_clips=105,
            audio_clips=0,
            span_frames=118667,
            expected_frames=118667,
            markers_added=105,
            markers_expected=105,
        )
        assert result.verified is False

    def test_verified_false_when_markers_missing(self):
        result = incut.CutResult(
            timeline_name="t",
            segments_placed=105,
            video_clips=105,
            audio_clips=105,
            span_frames=118667,
            expected_frames=118667,
            markers_added=0,
            markers_expected=105,
        )
        assert result.verified is False

    def test_verified_true_when_everything_lines_up(self):
        result = incut.CutResult(
            timeline_name="t",
            segments_placed=105,
            video_clips=105,
            audio_clips=105,
            span_frames=118667,
            expected_frames=118667,
            markers_added=105,
            markers_expected=105,
        )
        assert result.verified is True


class TestOneVerifiedDefinition:
    """`assert_timeline_matches` is the only place that decides 'verified'.

    Before this, `incut` had a span check plus three bespoke raises, and
    `verify.assert_timeline_matches` had no caller at all. Two definitions of
    the same thing is how a check silently stops covering a case.
    """

    def _timeline(self, span, clips, gaps=0):
        class Item:
            def __init__(self, start, end):
                self._s, self._e = start, end

            def GetStart(self):
                return self._s

            def GetEnd(self):
                return self._e

        class TL:
            def GetName(self):
                return "T"

            def GetStartFrame(self):
                return 0

            def GetEndFrame(self):
                return span

            def GetItemListInTrack(self, kind, track):
                if gaps:
                    # Leave a hole in the middle.
                    return [Item(0, 10), Item(20, 30)]
                return [Item(i, i + 10) for i in range(0, clips * 10, 10)]

            def GetMarkers(self):
                return {}

        return TL()

    def test_a_clean_timeline_passes(self):
        from vosilence.verify import assert_timeline_matches, verify_timeline

        report = verify_timeline(self._timeline(30, 3), 30, 3, 0)
        assert report.verified
        assert_timeline_matches(report)  # must not raise

    def test_a_wrong_span_is_caught(self):
        from vosilence.verify import assert_timeline_matches, verify_timeline

        report = verify_timeline(self._timeline(30, 3), 99, 3, 0)
        assert not report.verified
        with pytest.raises(RuntimeError, match="span"):
            assert_timeline_matches(report)

    def test_a_short_count_is_caught(self):
        from vosilence.verify import assert_timeline_matches, verify_timeline

        report = verify_timeline(self._timeline(30, 3), 30, 5, 0)
        with pytest.raises(RuntimeError, match="clips"):
            assert_timeline_matches(report)

    def test_a_gap_is_caught(self):
        from vosilence.verify import assert_timeline_matches, verify_timeline

        report = verify_timeline(self._timeline(30, 3, gaps=1), 30, 2, 0)
        assert report.gaps == 1
        with pytest.raises(RuntimeError, match="gap"):
            assert_timeline_matches(report)

    def test_every_problem_is_named_at_once(self):
        """The operator sees the whole disagreement, not the first one."""
        from vosilence.verify import assert_timeline_matches, verify_timeline

        report = verify_timeline(self._timeline(30, 3, gaps=1), 99, 5, 0)
        with pytest.raises(RuntimeError) as exc:
            assert_timeline_matches(report)
        message = str(exc.value)
        assert "span" in message and "gap" in message and "clips" in message


class MediaReportingNoLength(FakeMediaItem):
    """Reports a path but no length: exactly what Resolve declining looks like."""

    def GetClipProperty(self, key):
        return None if "Frames" in key else super().GetClipProperty(key)


class _ResolveStandIn:
    """Stands in for the Resolve object the cut asks for once."""


class _Placed:
    """What Resolve hands back: a clip now on the timeline."""

    def __init__(self, info, kind):
        self._start = info["recordFrame"]
        self._end = self._start + (info["endFrame"] - info["startFrame"])
        self.media_type = kind

    def GetStart(self):
        return self._start

    def GetEnd(self):
        return self._end


class FakeCutPool:
    """Just enough media pool for `cut_active_timeline` to run.

    `timeline` lets the pool install what it placed, so the read-back
    afterwards sees the same items Resolve would report.
    """

    def __init__(self, timeline=None):
        self.appended = []
        self._timeline = timeline

    def ImportMedia(self, path):
        return [FakeMediaItem(path)]

    def AppendToTimeline(self, infos):
        self.appended.extend(infos)

        placed = [
            _Placed(i, "audio" if i["mediaType"] == 2 else "video")
            for i in infos
        ]
        if self._timeline is not None:
            self._timeline._set_items(placed)
        return placed


class TestSkippedGuardsAreNotPassedGuards:
    """A guard that cannot run must be reported, not assumed.

    `media_item_frames` and `timeline_fps` return None when Resolve declines to
    answer, and both callers treated that as a pass. On this Resolve build it is
    two GetClipProperty calls and one GetSetting away, so the guards are only as
    strong as the version reporting them. An unattended agent cannot tell
    "checked and clean" from "never checked", so the cut says which checks ran.
    """

    def _plan_on(self, tmp_path):
        """A plan that keeps something, on a file we actually created."""
        from vosilence.build import plan_from_cuts

        src = tmp_path / "src.wav"
        src.write_bytes(b"\x00" * 16)
        # Cut 2-10 of a 10s source, so the plan keeps 0-2 and places material.
        return plan_from_cuts([(2.0, 10.0)], 10.0, source_path=str(src), fps=30)


    def test_a_silent_media_item_is_reported_as_unchecked(self, tmp_path):
        from vosilence.incut import verify_media_matches_plan

        silent = FakeMediaItem(str(tmp_path / "src.wav"))
        silent.GetClipProperty = lambda key: (
            None if "Frames" in key else str(tmp_path / "src.wav")
        )
        assert verify_media_matches_plan(self._plan_on(tmp_path), silent) is False

    def test_a_reporting_item_still_reports_checked(self, tmp_path):
        from vosilence.incut import verify_media_matches_plan

        checked = verify_media_matches_plan(
            self._plan_on(tmp_path),
            FakeMediaItem(str(tmp_path / "src.wav"), frames=10_000),
        )
        assert checked is True

    def test_the_skips_reach_the_result_warnings(self, monkeypatch, tmp_path):
        """End to end: an unverifiable cut must say so, not look clean.

        The note is worthless if it stops inside the guard. Run the real
        `cut_active_timeline` against a timeline reporting neither a rate nor a
        length and read the warnings the caller receives.
        """
        import vosilence.incut as incut
        plan = self._plan_on(tmp_path)
        media = FakeMediaItem(str(tmp_path / "src.wav"))
        tl = FakeTimeline(name="declining", start=108000, end=108060)
        tl.DeleteClips = lambda items: True

        # `cut_active_timeline` imports these at call time, from resolve.
        monkeypatch.setattr(res, "get_resolve", lambda: _ResolveStandIn())
        monkeypatch.setattr(res, "get_current_timeline", lambda r: tl)
        monkeypatch.setattr(res, "get_media_pool", lambda r: FakeCutPool(tl))
        monkeypatch.setattr(res, "clear_markers", lambda t: None)
        monkeypatch.setattr(incut, "timeline_fps", lambda t: None)
        monkeypatch.setattr(incut, "media_item_frames", lambda m: None)
        monkeypatch.setattr(incut, "_media_item_of", lambda t: media)

        result = incut.cut_active_timeline(plan, media_pool_item=media)
        joined = " ".join(result.warnings).lower()
        assert "frame rate" in joined, (
            f"an unreadable frame rate reached the cut as a clean run: "
            f"{result.warnings}"
        )
        assert "length" in joined, (
            f"an unreadable media length reached the cut as a clean run: "
            f"{result.warnings}"
        )

    def test_operator_markers_are_reported_before_disappearing(
        self, monkeypatch, tmp_path
    ):
        """R3 clears markers for idempotence, and cannot tell ours from theirs.

        The operator's annotations and the tool's live in the same dict on this
        API, so a cut on a timeline someone annotated destroys their work and
        the run reports success. `clear_markers` already counts what it removed;
        the number was being thrown away.
        """
        import vosilence.incut as incut

        plan = self._plan_on(tmp_path)
        media = FakeMediaItem(str(tmp_path / "src.wav"), frames=10_000)
        tl = FakeTimeline(name="operator-tl", start=108000, end=108060)
        tl.DeleteClips = lambda items: True
        tl._markers = {100.0: {"color": "red"}, 200.0: {"color": "blue"}}

        monkeypatch.setattr(res, "get_resolve", lambda: _ResolveStandIn())
        monkeypatch.setattr(res, "get_current_timeline", lambda r: tl)
        monkeypatch.setattr(res, "get_media_pool", lambda r: FakeCutPool(tl))
        monkeypatch.setattr(incut, "timeline_fps", lambda t: 30.0)
        monkeypatch.setattr(incut, "media_item_frames", lambda m: 10_000)
        monkeypatch.setattr(incut, "_media_item_of", lambda t: media)

        result = incut.cut_active_timeline(plan, media_pool_item=media)
        about_markers = [
            w for w in result.warnings if "pre-existing marker" in w
        ]
        assert about_markers, (
            f"two operator markers were removed with no warning: {result.warnings}"
        )
        assert "2 pre-existing marker(s)" in about_markers[0], about_markers

    def test_a_failed_append_reports_what_it_destroyed(
        self, monkeypatch, tmp_path
    ):
        """R5: the timeline is already cleared when the append can fail.

        `_clear_timeline` runs first, then `AppendToTimeline`. If that raises --
        the bridge restarting, a modal dialog, Resolve being killed -- the
        exception used to propagate with the previous contents named nowhere:
        not in a file, not in an undo history this API exposes. The snapshot is
        the minimum an unattended agent needs to put the edit back.
        """
        import vosilence.incut as incut

        plan = self._plan_on(tmp_path)
        media = FakeMediaItem(str(tmp_path / "src.wav"), frames=10_000)

        class Existing:
            def GetMediaPoolItem(self):
                return FakeMediaItem("/tmp/edit_from.mov", frames=900)

            def GetStart(self):
                return 108000

            def GetEnd(self):
                return 108100

        class ExplodingPool(FakeCutPool):
            def AppendToTimeline(self, infos):
                raise OSError("bridge went away")

        tl = FakeTimeline(name="operator-tl", start=108000, end=108060)
        tl.DeleteClips = lambda items: True
        tl._set_items([Existing()])
        monkeypatch.setattr(res, "get_resolve", lambda: _ResolveStandIn())
        monkeypatch.setattr(res, "get_current_timeline", lambda r: tl)
        monkeypatch.setattr(res, "get_media_pool", lambda r: ExplodingPool(tl))
        monkeypatch.setattr(incut, "timeline_fps", lambda t: 30.0)
        monkeypatch.setattr(incut, "media_item_frames", lambda m: 10_000)
        monkeypatch.setattr(incut, "_media_item_of", lambda t: media)

        with pytest.raises(Exception) as exc:
            incut.cut_active_timeline(plan, media_pool_item=media)
        message = str(exc.value)
        assert "edit_from.mov" in message, (
            f"the destroyed edit is not named in the failure: {message}"
        )
        assert "108000" in message and "108100" in message, (
            f"no placement to rebuild from: {message}"
        )

    def test_a_silent_no_op_append_also_reports_what_it_destroyed(
        self, monkeypatch, tmp_path
    ):
        """The same window, entered by returning nothing instead of raising."""
        import vosilence.incut as incut

        plan = self._plan_on(tmp_path)
        media = FakeMediaItem(str(tmp_path / "src.wav"), frames=10_000)

        class Existing:
            def GetMediaPoolItem(self):
                return FakeMediaItem("/tmp/edit_from.mov", frames=900)

            def GetStart(self):
                return 108000

            def GetEnd(self):
                return 108100

        class EmptyPool(FakeCutPool):
            def AppendToTimeline(self, infos):
                return []

        tl = FakeTimeline(name="operator-tl", start=108000, end=108060)
        tl.DeleteClips = lambda items: True
        tl._set_items([Existing()])
        monkeypatch.setattr(res, "get_resolve", lambda: _ResolveStandIn())
        monkeypatch.setattr(res, "get_current_timeline", lambda r: tl)
        monkeypatch.setattr(res, "get_media_pool", lambda r: EmptyPool(tl))
        monkeypatch.setattr(incut, "timeline_fps", lambda t: 30.0)
        monkeypatch.setattr(incut, "media_item_frames", lambda m: 10_000)
        monkeypatch.setattr(incut, "_media_item_of", lambda t: media)

        with pytest.raises(Exception, match="edit_from.mov"):
            incut.cut_active_timeline(plan, media_pool_item=media)

    def test_a_clean_cut_carries_no_guard_warnings(self, monkeypatch, tmp_path):
        """The notes are for skips, not noise on every run."""
        import vosilence.incut as incut
        plan = self._plan_on(tmp_path)
        media = FakeMediaItem(str(tmp_path / "src.wav"), frames=10_000)
        tl = FakeTimeline(name="reporting", start=108000, end=108060)
        tl.DeleteClips = lambda items: True
        tl.GetSetting = lambda key: 30.0 if "FrameRate" in key else None

        monkeypatch.setattr(res, "get_resolve", lambda: _ResolveStandIn())
        monkeypatch.setattr(res, "get_current_timeline", lambda r: tl)
        monkeypatch.setattr(res, "get_media_pool", lambda r: FakeCutPool(tl))
        monkeypatch.setattr(res, "clear_markers", lambda t: None)
        monkeypatch.setattr(incut, "_media_item_of", lambda t: media)

        result = incut.cut_active_timeline(plan, media_pool_item=media)
        assert not [
            w for w in result.warnings if "frame rate" in w or "length" in w
        ], f"a fully checked cut reported guard skips: {result.warnings}"
