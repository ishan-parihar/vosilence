"""Tests for vosilence.export — cut plan export formats."""

import json

import pytest

from vosilence.detect import Interval, Intervals
from vosilence.export import to_json, to_resolve_markers, to_table


class TestToJson:
    """Tests for JSON export."""

    def test_valid_json(self):
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 10, is_silent=True),
            Interval(10, 15, is_silent=False),
        ])
        result = to_json(intervals)
        data = json.loads(result)
        assert "duration" in data
        assert "silences" in data
        assert "kept" in data
        assert "cut_seconds" in data
        assert "new_duration" in data

    def test_json_structure(self):
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 10, is_silent=True),
            Interval(10, 15, is_silent=False),
        ])
        data = json.loads(to_json(intervals))
        assert data["duration"] == 15.0
        assert data["silences"] == [{"start": 5.0, "end": 10.0}]
        assert data["kept"] == [
            {"start": 0.0, "end": 5.0},
            {"start": 10.0, "end": 15.0},
        ]
        assert data["cut_seconds"] == 5.0
        assert data["new_duration"] == 10.0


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


class TestToResolveMarkers:
    """Tests for Resolve marker export."""

    def test_markers_for_silence_and_audible(self):
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 10, is_silent=True),
            Interval(10, 15, is_silent=False),
        ])
        markers = to_resolve_markers(intervals)
        assert len(markers) == 3

        # First marker: KEEP (audible)
        assert markers[0]["color"] == "Green"
        assert "KEEP" in markers[0]["name"]
        assert markers[0]["frame_id"] == 0  # 0 * 30fps

        # Second marker: CUT (silence)
        assert markers[1]["color"] == "Red"
        assert "CUT" in markers[1]["name"]
        assert markers[1]["frame_id"] == 150  # 5 * 30fps

        # Third marker: KEEP (audible)
        assert markers[2]["color"] == "Green"
        assert markers[2]["frame_id"] == 300  # 10 * 30fps

    def test_markers_have_notes(self):
        intervals = Intervals([Interval(0, 5, is_silent=False)])
        markers = to_resolve_markers(intervals)
        assert len(markers) == 1
        assert "note" in markers[0]
        assert "Audible" in markers[0]["note"]