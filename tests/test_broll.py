"""Tests for b-roll placement.

The live behaviour these pin was measured on Resolve Studio 21.0.4.5:
`AppendToTimeline` on a track that does not exist returns `[None]`, places
nothing, and raises no error. The module must turn that into a loud failure.
"""

import pytest

from vosilence.broll import BrollCue, ensure_video_track, place_broll
from vosilence.incut import CutError


class FakeItem:
    def __init__(self, start, end):
        self._start = start
        self._end = end

    def GetStart(self):
        return self._start

    def GetEnd(self):
        return self._end


class FakePoolItem:
    def __init__(self, frames=90, path="/tmp/x.mov"):
        self._frames = frames
        self._path = path

    def GetClipProperty(self, key):
        if key == "Frames":
            return str(self._frames)
        if key == "File Path":
            return self._path
        return ""


class FakeTimeline:
    """A timeline whose track count and items are real Python state."""

    def __init__(self, tracks=1, name="T"):
        self._tracks = tracks
        self._name = name
        self._items: dict[int, list[FakeItem]] = {}
        self.add_track_calls = 0

    def GetName(self):
        return self._name

    def GetTrackCount(self, kind):
        return self._tracks

    def AddTrack(self, kind):
        self.add_track_calls += 1
        self._tracks += 1
        return True

    def GetItemListInTrack(self, kind, track):
        return self._items.get(track, [])


class FakePool:
    """A media pool that can be told to silently drop an append."""

    def __init__(self, timeline, drop=False):
        self._tl = timeline
        self._drop = drop
        self.imported = []

    def ImportMedia(self, path):
        self.imported.append(path)
        return [FakePoolItem(path=path)]

    def AppendToTimeline(self, infos):
        if self._drop:
            return [None for _ in infos]
        out = []
        for info in infos:
            track = info["trackIndex"]
            start = info["recordFrame"]
            end = start + (info["endFrame"] - info["startFrame"])
            item = FakeItem(start, end)
            self._tl._items.setdefault(track, []).append(item)
            out.append(item)
        return out


@pytest.fixture
def media(tmp_path):
    p = tmp_path / "broll.mov"
    p.write_bytes(b"\x00" * 16)
    return str(p)


def test_places_on_an_existing_track(media):
    tl = FakeTimeline(tracks=2)
    pool = FakePool(tl)
    res = place_broll(
        [BrollCue(media, at_source=1.0, duration=2.0)],
        [110000],
        timeline=tl,
        media_pool=pool,
    )
    assert res.placed == 1
    assert res.verified
    assert tl.GetItemListInTrack("video", 2)[0].GetStart() == 110000


def test_creates_the_track_when_missing(media):
    """The measured silent no-op: without the track, nothing lands."""
    tl = FakeTimeline(tracks=1)
    pool = FakePool(tl)
    res = place_broll(
        [BrollCue(media, at_source=1.0, duration=2.0)],
        [110000],
        timeline=tl,
        media_pool=pool,
    )
    assert tl.add_track_calls == 1
    assert tl.GetTrackCount("video") == 2
    assert res.placed == 1


def test_silent_no_op_is_reported_loudly(media):
    """AppendToTimeline returning [None] must fail, not pass quietly."""
    tl = FakeTimeline(tracks=2)
    pool = FakePool(tl, drop=True)
    res = place_broll(
        [BrollCue(media, at_source=1.0, duration=2.0)],
        [110000],
        timeline=tl,
        media_pool=pool,
    )
    assert res.placed == 0
    assert res.failed, "a dropped append must be reported"
    assert not res.verified
    assert "not placed" in res.failed[0]


def test_track_one_is_untouched(media):
    """B-roll is an overlay; the cut on V1 must not move."""
    tl = FakeTimeline(tracks=2)
    tl._items[1] = [FakeItem(108000, 108059), FakeItem(108059, 108143)]
    pool = FakePool(tl)
    place_broll(
        [BrollCue(media, at_source=1.0, duration=2.0)],
        [110000],
        timeline=tl,
        media_pool=pool,
    )
    v1 = tl.GetItemListInTrack("video", 1)
    assert [(i.GetStart(), i.GetEnd()) for i in v1] == [
        (108000, 108059),
        (108059, 108143),
    ]


def test_cue_and_frame_count_must_match(media):
    tl = FakeTimeline(tracks=2)
    pool = FakePool(tl)
    with pytest.raises(CutError, match="every cue needs exactly one position"):
        place_broll(
            [BrollCue(media, at_source=1.0), BrollCue(media, at_source=2.0)],
            [110000],
            timeline=tl,
            media_pool=pool,
        )


def test_missing_media_is_a_loud_failure(media):
    tl = FakeTimeline(tracks=2)
    pool = FakePool(tl)
    with pytest.raises(CutError, match="not found"):
        place_broll(
            [BrollCue("/nope/missing.mov", at_source=1.0)],
            [110000],
            timeline=tl,
            media_pool=pool,
        )


def test_zero_frame_media_is_refused(media, tmp_path):
    """A clip with no frames would place nothing and report success."""
    empty = tmp_path / "empty.mov"
    empty.write_bytes(b"\x00" * 8)
    tl = FakeTimeline(tracks=2)
    pool = FakePool(tl)
    pool.ImportMedia = lambda p: [FakePoolItem(frames=0, path=p)]
    with pytest.raises(CutError, match="no duration"):
        place_broll(
            [BrollCue(str(empty), at_source=1.0)],
            [110000],
            timeline=tl,
            media_pool=pool,
        )


def test_multiple_cues_on_one_track(media):
    tl = FakeTimeline(tracks=2)
    pool = FakePool(tl)
    res = place_broll(
        [
            BrollCue(media, at_source=1.0, duration=1.0),
            BrollCue(media, at_source=2.0, duration=1.0),
        ],
        [110000, 120000],
        timeline=tl,
        media_pool=pool,
    )
    assert res.placed == 2
    starts = sorted(i.GetStart() for i in tl.GetItemListInTrack("video", 2))
    assert starts == [110000, 120000]


def test_ensure_video_track_is_idempotent():
    tl = FakeTimeline(tracks=2)
    assert ensure_video_track(tl, 2) is True
    assert tl.add_track_calls == 0
    assert ensure_video_track(tl, 3) is False
    assert tl.add_track_calls == 1


def test_a_cue_whose_item_is_missing_from_the_track_fails(media):
    """The append reports success but the read-back does not find the item."""
    tl = FakeTimeline(tracks=2)
    pool = FakePool(tl)
    # Make the append a no-op that still returns non-None entries.
    pool.AppendToTimeline = lambda infos: [FakeItem(0, 1) for _ in infos]
    res = place_broll(
        [BrollCue(media, at_source=1.0, duration=2.0)],
        [110000],
        timeline=tl,
        media_pool=pool,
    )
    assert res.placed == 0
    assert res.failed, "read-back must catch an append that did not land"


def test_a_clip_placed_at_the_wrong_length_is_caught(media):
    """Red team: the count and the start can both agree while the end is wrong.

    A clip that plays for the wrong duration is a real defect that a start-only
    check would pass. The verification compares the end to the requested length.
    """
    class ShortClip:
        def GetStart(self):
            return 0

        def GetEnd(self):
            return 5  # asked for 30

    tl = FakeTimeline()
    pool = FakePool(tl)
    # The append lands correctly; the read-back is what reports the short clip.
    tl.GetItemListInTrack = lambda kind, track: [ShortClip()]

    res = place_broll(
        [BrollCue(media, at_source=0.0, duration=1.0)],
        [0],
        timeline=tl,
        media_pool=pool,
    )
    assert res.placed == 0
    assert res.failed, "a wrong-length clip must fail the read-back"


def test_the_clip_length_uses_the_timelines_frame_rate(media):
    """The length was hard-coded at 30 while the rest of the module used fps.

    On a 24fps edit a 1.0s cue asked for 30 frames (1.25s of b-roll) and then
    verified against its own request, so nothing reported the overrun. Pass the
    plan's rate and the clip is the length that was asked for.
    """
    tl = FakeTimeline(tracks=2)
    pool = FakePool(tl)
    res = place_broll(
        [BrollCue(media, at_source=0.0, duration=1.0)],
        [0],
        timeline=tl,
        media_pool=pool,
        fps=24.0,
    )
    assert res.verified, res.__dict__
    placed = tl.GetItemListInTrack("video", 2)[0]
    assert placed.GetEnd() - placed.GetStart() == 24, (
        "a 1.0s cue on a 24fps timeline must be 24 frames, not 30"
    )


def test_the_default_still_matches_the_30fps_behaviour(media):
    """Callers that never said a rate keep the behaviour they were tested on."""
    tl = FakeTimeline(tracks=2)
    pool = FakePool(tl)
    place_broll(
        [BrollCue(media, at_source=0.0, duration=1.0)],
        [0],
        timeline=tl,
        media_pool=pool,
    )
    placed = tl.GetItemListInTrack("video", 2)[0]
    assert placed.GetEnd() - placed.GetStart() == 30



class TestTheTrackItLandedOn:
    """`track_index` reported 2 whatever the cues asked for.

    `BrollResult.track_index` defaulted to 2 and was never assigned, so
    `--track 3` placed on track 3 and the command printed "track 2". The field
    exists to answer "where is it", so it now names the track the b-roll
    actually landed on, and it is None when the cues used several.
    """

    def _place(self, media, tracks):
        timeline = FakeTimeline(tracks=max(tracks))
        result = place_broll(
            [
                BrollCue(media_path=media, at_source=float(i), track_index=t)
                for i, t in enumerate(tracks, start=1)
            ],
            [100 * i for i in range(1, len(tracks) + 1)],
            timeline=timeline,
            media_pool=FakePool(timeline),
            fps=30.0,
        )
        return result

    def test_it_reports_the_track_it_used(self, media):
        assert self._place(media, [5]).track_index == 5, (
            "a cue placed on track 5 was reported as some other track"
        )

    def test_several_tracks_are_not_reported_as_one(self, media):
        result = self._place(media, [3, 8])
        assert result.track_index is None, (
            "cues landed on two tracks but one was named; the caller is told "
            "nothing is knowable rather than given a number that is wrong"
        )
