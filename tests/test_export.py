"""Tests for vosilence.export — cut plan export formats."""


from vosilence.detect import Interval, Intervals
from vosilence.export import to_table


class TestToTable:
    """Tests for table export."""

    def test_table_contains_key_info(self):
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 10, is_silent=True),
            Interval(10, 15, is_silent=False),
        ])
        result = to_table(intervals)
        assert "Cut plan" in result
        assert "Kept segments" in result
        assert "Silence to cut" in result

    def test_table_shows_duration(self):
        intervals = Intervals([
            Interval(0, 100, is_silent=False),
        ])
        result = to_table(intervals)
        # 100 seconds = 01:40.000 in MM:SS.mmm format
        assert "01:40" in result

    def test_table_handles_empty(self):
        intervals = Intervals([])
        result = to_table(intervals)
        assert "0" in result
