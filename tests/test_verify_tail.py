"""The tail invariant: a clip that stops short of the timeline end.

`verify_timeline` checked span, counts, per-item coverage and gaps. The span
check asks whether the timeline is as long as the plan says, and the gap check
asks whether the clips are back to back. Neither asks whether the last clip
reaches the end, because between them they cover a timeline that *is* 200 frames
while its final clip stops at 197: a matching span, a matching count, no gap,
and three frames of black on the end of the edit.

Measured on that exact case before this check existed, every invariant above
passed and `verified` was True. It is the strongest kind of failure this repo
names, because a green verification is the whole reason the caller does not
look at the artefact.
"""

import pytest

from vosilence.verify import assert_timeline_matches, verify_timeline


class FakeItem:
    def __init__(self, start, end, path="/tmp/source.mov"):
        self._start, self._end, self._path = start, end, path

    def GetStart(self):
        return self._start

    def GetEnd(self):
        return self._end

    def GetMediaPoolItem(self):  # some callers ask
        return self


class FakeTimeline:
    def __init__(self, items, start=0, end=200):
        self._items, self._start, self._end = items, start, end

    def GetName(self):
        return "fake timeline"

    def GetStartFrame(self):
        return self._start

    def GetEndFrame(self):
        return self._end

    def GetItemListInTrack(self, kind, track):
        return list(self._items)

    def GetMarkers(self):
        return {}


def _verify(items, end=200):
    """Verify with the counts set to what we placed, so only the tail varies."""
    return verify_timeline(
        FakeTimeline(items, end=end),
        expected_frames=end - 0,
        expected_video_clips=len(items),
        expected_audio_clips=len(items),
    )


class TestTheTailInvariant:
    def test_a_short_last_clip_is_not_verified(self):
        report = _verify([FakeItem(0, 100), FakeItem(100, 197)])
        assert not report.verified, (
            "a timeline whose last clip stops 3 frames short reported verified; "
            f"problems={report.problems}"
        )
        assert report.tail_short == 3

    def test_the_gap_check_still_catches_a_hole_between_clips(self):
        """Adding the tail must not subsume the hole-between-clips case."""
        report = _verify([FakeItem(0, 100), FakeItem(103, 200)])
        assert not report.verified
        assert report.gaps == 1, f"the between-clips hole stopped being loud: {report.problems}"

    def test_a_complete_tiling_is_verified(self):
        """The whole point of the check is that it passes when it should."""
        report = _verify([FakeItem(0, 100), FakeItem(100, 200)])
        assert report.verified, report.problems
        assert report.tail_short == 0

    def test_a_single_clip_reaching_the_end_is_verified(self):
        assert _verify([FakeItem(0, 200)]).verified

    def test_an_empty_timeline_is_not_charged_a_tail(self):
        """With no items there is no last clip; the count checks own this."""
        report = _verify([])
        assert report.tail_short == 0, report.problems

    def test_it_raises_through_the_shared_assert(self):
        report = _verify([FakeItem(0, 100), FakeItem(100, 197)])
        with pytest.raises(RuntimeError, match="tail"):
            assert_timeline_matches(report)


def test_one_definition_of_a_timeline_span():
    """Three modules needed the span; one writes it.

    `verify`, `incut` and `doctor` each rederived
    `GetEndFrame() - GetStartFrame()`. Copies drift, and this one is the frame
    count a plan is verified against, so a drift here is a wrong `verified`.
    """
    import inspect
    import re

    import vosilence.doctor as doctor
    import vosilence.incut as incut
    import vosilence.verify as verify

    assert not hasattr(verify, "_span"), "the private copy came back"
    assert not hasattr(incut, "_timeline_span"), "the private copy came back"
    assert inspect.signature(verify.timeline_span_frames).parameters.__len__() == 1

    # Neither consumer may re-derive the arithmetic from the API directly.
    # Matched on the shape `GetEndFrame()) - int(` rather than a substring, so
    # a copy pasted with different spacing is still a copy.
    pattern = re.compile(r"int\(\s*timeline\.GetEndFrame\(\)\s*\)\s*-\s*int\(")
    for module in (doctor, incut):
        body = inspect.getsource(module)
        assert not pattern.search(body), (
            f"{module.__name__} derives the span itself again"
        )
