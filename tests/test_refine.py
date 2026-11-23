"""Tests for vosilence.refine — session-type-aware refinement rules."""

import pytest

from vosilence.config import Profile
from vosilence.detect import Interval, Intervals
from vosilence.refine import (
    _apply_padding,
    _apply_protection,
    _filter_short_silences,
    refine_intervals,
)


class TestFilterShortSilences:
    """Tests for micro-silence filtering."""

    def test_removes_short_silence(self):
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 5.2, is_silent=True),   # 0.2s silence
            Interval(5.2, 10, is_silent=False),
        ])
        result = _filter_short_silences(intervals, min_silence_sec=0.5)
        assert len(result.silent_intervals) == 0
        assert len(result.audible_intervals) == 1

    def test_keeps_long_silence(self):
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 8, is_silent=True),     # 3s silence
            Interval(8, 10, is_silent=False),
        ])
        result = _filter_short_silences(intervals, min_silence_sec=0.5)
        assert len(result.silent_intervals) == 1
        assert result.silent_intervals[0].duration == 3.0

    def test_keeps_exact_min_silence(self):
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 5.5, is_silent=True),   # exactly 0.5s
            Interval(5.5, 10, is_silent=False),
        ])
        result = _filter_short_silences(intervals, min_silence_sec=0.5)
        assert len(result.silent_intervals) == 1

    def test_no_silence_unchanged(self):
        intervals = Intervals([Interval(0, 10, is_silent=False)])
        result = _filter_short_silences(intervals, min_silence_sec=0.5)
        assert len(result.intervals) == 1
        assert result.intervals[0].is_silent is False


class TestApplyPadding:
    """Tests for speech padding."""

    def test_expands_audible_into_silence(self):
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 10, is_silent=True),
            Interval(10, 15, is_silent=False),
        ])
        result = _apply_padding(intervals, padding_sec=0.3)

        # Audible should expand by 0.3 into the silence on each side
        assert result.intervals[0].end == 5.3  # audible expanded
        assert result.intervals[1].start == 5.3  # silence shrunk
        assert result.intervals[1].end == 9.7  # silence shrunk
        assert result.intervals[2].start == 9.7  # audible expanded

    def test_zero_padding_unchanged(self):
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 10, is_silent=True),
        ])
        result = _apply_padding(intervals, padding_sec=0.0)
        assert result.intervals[0].end == 5.0
        assert result.intervals[1].start == 5.0

    def test_first_interval_no_leading_silence(self):
        """First audible interval shouldn't expand before the file start."""
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 10, is_silent=True),
        ])
        result = _apply_padding(intervals, padding_sec=0.5)
        assert result.intervals[0].start == 0.0  # Can't go negative
        assert result.intervals[0].end == 5.5  # Expanded into silence


class TestApplyProtection:
    """Tests for protected range handling."""

    def test_protects_silence_in_range(self):
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 10, is_silent=True),     # Inside protected range
            Interval(10, 15, is_silent=False),
        ])
        result = _apply_protection(intervals, [(5.0, 10.0)])
        # The silence should be converted to audible
        assert len(result.silent_intervals) == 0
        assert len(result.audible_intervals) == 1

    def test_does_not_protect_outside_range(self):
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 10, is_silent=True),     # Outside protected range
            Interval(10, 15, is_silent=False),
        ])
        result = _apply_protection(intervals, [(12.0, 15.0)])
        # The silence should remain
        assert len(result.silent_intervals) == 1

    def test_partial_overlap_protects(self):
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 10, is_silent=True),
            Interval(10, 15, is_silent=False),
        ])
        # Protection range partially overlaps the silence
        result = _apply_protection(intervals, [(7.0, 12.0)])
        # Silence should be protected (overlap detected)
        assert len(result.silent_intervals) == 0

    def test_empty_protected_ranges(self):
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 10, is_silent=True),
        ])
        result = _apply_protection(intervals, [])
        assert len(result.silent_intervals) == 1


class TestRefineIntervals:
    """Tests for the full refine_intervals function."""

    def test_speech_profile_basic(self):
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 8, is_silent=True),
            Interval(8, 15, is_silent=False),
            Interval(15, 18, is_silent=True),
            Interval(18, 20, is_silent=False),
        ])
        profile = Profile(name="speech", min_silence_sec=0.5, padding_sec=0.3)
        result = refine_intervals(intervals, profile)

        # Should have 2 silences after refinement (both > 0.5s)
        assert len(result.silent_intervals) == 2
        # Padding should have been applied
        assert result.intervals[0].end > 5.0  # First audible expanded

    def test_interview_profile_reserved(self):
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 8, is_silent=True),
            Interval(8, 15, is_silent=False),
        ])
        profile = Profile(
            name="interview",
            min_silence_sec=0.8,
            padding_sec=0.5,
            active=False,
        )
        # refine_intervals doesn't check active; that's the CLI's job
        result = refine_intervals(intervals, profile)
        assert len(result.silent_intervals) == 1

    def test_empty_intervals(self):
        intervals = Intervals([])
        profile = Profile(name="speech")
        result = refine_intervals(intervals, profile)
        assert len(result.intervals) == 0

    def test_all_audible(self):
        intervals = Intervals([Interval(0, 100, is_silent=False)])
        profile = Profile(name="speech", min_silence_sec=0.5, padding_sec=0.3)
        result = refine_intervals(intervals, profile)
        assert len(result.intervals) == 1
        assert result.intervals[0].is_silent is False
        assert result.intervals[0].end == 100.0