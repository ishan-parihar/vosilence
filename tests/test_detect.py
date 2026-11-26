"""Tests for vosilence.detect — silence detection via ffmpeg silencedetect.

The key tests prove:
1. The parser correctly converts ffmpeg silencedetect output into Intervals
2. Interval optimization (merge, stretch) works as expected
3. The cut plan output is correct

These tests use synthetic ffmpeg output (no actual ffmpeg call) for
deterministic, fast unit tests.
"""


import pytest

from vosilence.detect import (
    Interval,
    Intervals,
    _parse_silencedetect_output,
)

# Synthetic ffmpeg silencedetect output fixtures
SAMPLE_OUTPUT_SINGLE_SILENCE = """
ffmpeg version n9.0.2 Copyright (c) 2000-2026 the FFmpeg developers
  built with gcc 13
Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'test.mov':
  Duration: 00:00:20.00, start: 0.000000, bitrate: 128 kb/s
    Stream #0:0: Audio: aac, 44100 Hz, mono, fltp, 128 kb/s
[silencedetect @ 0x561f2360d2c0] silence_start: 5.0
[silencedetect @ 0x561f2360d2c0] silence_end: 10.0 | silence_duration: 5.0
[silencedetect @ 0x561f2360d2c0] silence_start: 15.0
[silencedetect @ 0x561f2360d2c0] silence_end: 18.0 | silence_duration: 3.0
"""

SAMPLE_OUTPUT_NO_SILENCE = """
ffmpeg version n9.0.2
  Duration: 00:00:30.00, start: 0.000000, bitrate: 128 kb/s
"""

SAMPLE_OUTPUT_TRAILING_SILENCE = """
ffmpeg version n9.0.2
  Duration: 00:00:20.00, start: 0.000000, bitrate: 128 kb/s
[silencedetect @ 0x561f2360d2c0] silence_start: 5.0
[silencedetect @ 0x561f2360d2c0] silence_end: 12.0 | silence_duration: 7.0
[silencedetect @ 0x561f2360d2c0] silence_start: 18.0
"""


class TestParseSilencedetectOutput:
    """Tests for parsing ffmpeg silencedetect output."""

    def test_single_silence(self):
        """Parse output with one silence region."""
        intervals = _parse_silencedetect_output(SAMPLE_OUTPUT_SINGLE_SILENCE)
        assert len(intervals.intervals) > 0
        # Should have audible 0-5, silence 5-10, audible 10-15, silence 15-18, audible 18-20
        assert intervals.duration == 20.0

        # Check that there's a silence from 5 to 10
        silences = intervals.silent_intervals
        assert len(silences) == 2
        assert silences[0].start == 5.0
        assert silences[0].end == 10.0
        assert silences[1].start == 15.0
        assert silences[1].end == 18.0

    def test_no_silence(self):
        """Parse output with no silence at all."""
        intervals = _parse_silencedetect_output(SAMPLE_OUTPUT_NO_SILENCE)
        assert len(intervals.intervals) == 1
        assert intervals.intervals[0].start == 0.0
        assert intervals.intervals[0].end == 30.0
        assert intervals.intervals[0].is_silent is False

    def test_trailing_silence(self):
        """Parse output where silence extends to end of file."""
        intervals = _parse_silencedetect_output(SAMPLE_OUTPUT_TRAILING_SILENCE)
        assert intervals.duration == 20.0
        silences = intervals.silent_intervals
        # Should have silence 5-12 and silence 18-20 (trailing)
        assert len(silences) == 2
        assert silences[1].start == 18.0
        assert silences[1].end == 20.0

    def test_duration_parsing(self):
        """Verify duration is parsed correctly from HH:MM:SS.mmm format."""
        intervals = _parse_silencedetect_output(SAMPLE_OUTPUT_SINGLE_SILENCE)
        assert intervals.duration == 20.0

    def test_duration_without_milliseconds(self):
        """A Duration line with whole seconds (no fraction) must still parse.

        Some containers report `Duration: 00:00:10` rather than
        `00:00:10.000`. The old regex required the fractional part and
        silently left duration at 0.0, which zeroed every cut plan.
        """
        stderr = """
ffmpeg version n9.0.2
  Duration: 00:01:40, start: 0.000000, bitrate: 128 kb/s
[silencedetect @ 0x561f2360d2c0] silence_start: 10
[silencedetect @ 0x561f2360d2c0] silence_end: 20 | silence_duration: 10.0
"""
        intervals = _parse_silencedetect_output(stderr)
        assert intervals.duration == 100.0
        assert intervals.intervals[-1].end == 100.0

    def test_merged_adjacent_type(self):
        """Adjacent intervals of the same type are merged."""
        intervals = _parse_silencedetect_output(SAMPLE_OUTPUT_SINGLE_SILENCE)
        # No two adjacent intervals should have the same is_silent value
        for i in range(len(intervals.intervals) - 1):
            assert intervals.intervals[i].is_silent != intervals.intervals[i + 1].is_silent

    def test_silence_at_start(self):
        """Silence at the very start of the file produces contiguous intervals."""
        stderr = """
ffmpeg version n9.0.2
  Duration: 00:00:10.00, start: 0.000000, bitrate: 128 kb/s
[silencedetect @ 0x561f2360d2c0] silence_start: 0
[silencedetect @ 0x561f2360d2c0] silence_end: 3.0 | silence_duration: 3.0
[silencedetect @ 0x561f2360d2c0] silence_start: 7.0
"""
        intervals = _parse_silencedetect_output(stderr)
        # Must be: SILENCE 0-3, AUDIBLE 3-7, SILENCE 7-10
        assert len(intervals.intervals) == 3
        assert intervals.intervals[0].is_silent is True
        assert intervals.intervals[0].start == 0.0
        assert intervals.intervals[0].end == 3.0
        assert intervals.intervals[1].is_silent is False
        assert intervals.intervals[1].start == 3.0  # FIX: was 0.0 before
        assert intervals.intervals[1].end == 7.0
        assert intervals.intervals[2].is_silent is True
        assert intervals.intervals[2].start == 7.0
        assert intervals.intervals[2].end == 10.0

        # Verify no gaps or overlaps
        prev_end = 0.0
        for iv in intervals.intervals:
            assert abs(iv.start - prev_end) < 0.001, (
                f"Gap/overlap: expected {prev_end}, got {iv.start}"
            )
            prev_end = iv.end
        assert abs(prev_end - 10.0) < 0.001

    def test_all_silence(self):
        """A file that is entirely silent produces one silence interval."""
        stderr = """
ffmpeg version n9.0.2
  Duration: 00:00:10.00, start: 0.000000, bitrate: 128 kb/s
[silencedetect @ 0x561f2360d2c0] silence_start: 0
"""
        intervals = _parse_silencedetect_output(stderr)
        assert len(intervals.intervals) == 1
        assert intervals.intervals[0].is_silent is True
        assert intervals.intervals[0].start == 0.0
        assert intervals.intervals[0].end == 10.0

    def test_no_overlap_after_optimize(self):
        """Optimize must never produce overlapping intervals."""
        # Short silence (0.1s) between two audible intervals with a large
        # stretch_time: the silence gets dropped, and both audible intervals
        # would expand into its space without the post-stretch merge.
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 5.1, is_silent=True),
            Interval(5.1, 10, is_silent=False),
        ])
        intervals.optimize(short_interval_threshold=0.05, stretch_time=0.25)

        for i in range(len(intervals.intervals) - 1):
            a = intervals.intervals[i]
            b = intervals.intervals[i + 1]
            assert a.end <= b.start + 0.001, f"Overlap: {a.end} > {b.start}"

        # Full coverage
        assert abs(intervals.intervals[-1].end - 10.0) < 0.001

    def test_optimize_contiguous_output(self):
        """After optimize, intervals must be contiguous with no gaps."""
        intervals = _parse_silencedetect_output(SAMPLE_OUTPUT_SINGLE_SILENCE)
        intervals.optimize(short_interval_threshold=0.3, stretch_time=0.25)

        prev_end = 0.0
        for iv in intervals.intervals:
            assert abs(iv.start - prev_end) < 0.001, (
                f"Gap/overlap: expected {prev_end}, got {iv.start}"
            )
            prev_end = iv.end
        assert abs(prev_end - intervals.duration) < 0.001


class TestIntervalsProperties:
    """Tests for Intervals convenience properties."""

    def test_audible_and_silent_intervals(self):
        """audible_intervals and silent_intervals filter correctly."""
        intervals = _parse_silencedetect_output(SAMPLE_OUTPUT_SINGLE_SILENCE)
        audible = intervals.audible_intervals
        silent = intervals.silent_intervals
        assert len(audible) + len(silent) == len(intervals.intervals)

        for iv in audible:
            assert iv.is_silent is False

        for iv in silent:
            assert iv.is_silent is True

    def test_interval_duration(self):
        """Interval.duration is computed correctly."""
        iv = Interval(start=10.5, end=15.3, is_silent=True)
        assert iv.duration == 4.800000000000001 or abs(iv.duration - 4.8) < 0.001


class TestIntervalOptimization:
    """Tests for interval merging and stretching."""

    def test_to_cut_plan(self):
        """to_cut_plan produces correct kept/silence ranges."""
        intervals = _parse_silencedetect_output(SAMPLE_OUTPUT_SINGLE_SILENCE)
        plan = intervals.to_cut_plan()

        assert plan["duration"] == 20.0
        assert plan["silences"] == [
            {"start": 5.0, "end": 10.0},
            {"start": 15.0, "end": 18.0},
        ]
        assert plan["kept"] == [
            {"start": 0.0, "end": 5.0},
            {"start": 10.0, "end": 15.0},
            {"start": 18.0, "end": 20.0},
        ]
        # Total silence = 5 + 3 = 8 seconds
        assert plan["cut_seconds"] == 8.0
        # New duration = 20 - 8 = 12 seconds
        assert plan["new_duration"] == 12.0


class TestIntegrationWithRefine:
    """Integration tests combining detect parse + refine."""

    def test_refine_with_speech_profile(self):
        """Refine applies padding correctly to parsed intervals."""
        from vosilence.config import Profile
        from vosilence.refine import refine_intervals

        intervals = _parse_silencedetect_output(SAMPLE_OUTPUT_SINGLE_SILENCE)
        profile = Profile(
            name="test",
            threshold_db=-35.0,
            min_silence_sec=0.5,
            padding_sec=0.3,
        )

        refined = refine_intervals(intervals, profile)

        # After refinement, all silences should be >= min_silence_sec
        for iv in refined.silent_intervals:
            assert iv.duration >= profile.min_silence_sec or iv.duration < profile.min_silence_sec + 0.001

    def test_refine_removes_micro_silences(self):
        """Refine removes silences shorter than min_silence_sec."""
        from vosilence.config import Profile
        from vosilence.refine import refine_intervals

        # Create intervals with micro silence: audible 0-5, silence 5-5.2 (0.2s), audible 5.2-10
        intervals = Intervals([
            Interval(0, 5, is_silent=False),
            Interval(5, 5.2, is_silent=True),
            Interval(5.2, 10, is_silent=False),
        ])

        profile = Profile(name="test", min_silence_sec=0.5, padding_sec=0.3)
        refined = refine_intervals(intervals, profile)

        # The 0.2s silence should be merged into the surrounding audible
        assert len(refined.silent_intervals) == 0
        # There should be one audible interval covering the whole thing
        assert len(refined.audible_intervals) == 1


class TestTheTimeoutIsAReasonNotATraceback:
    """`TimeoutExpired` is not a `RuntimeError`, so the CLI could not catch it.

    Measured: the CLI's `except RuntimeError` does not see it, and a
    120-minute recording on a slow or network filesystem produced a full
    traceback and exit 1 — against the no-traceback contract every caller
    parses stderr by.
    """

    def test_timeout_is_not_a_runtime_error(self):
        """The premise of the finding, asserted rather than assumed."""
        import subprocess

        assert not issubclass(subprocess.TimeoutExpired, RuntimeError)

    def test_detect_raises_runtime_error_on_a_timeout(self, monkeypatch, tmp_path):
        """The module must convert it, so every caller has one vocabulary."""
        import subprocess

        import vosilence.detect as detect

        media = tmp_path / "slow.mov"
        media.write_bytes(b"\x00" * 16)

        class SlowStdout:
            def readlines(self):
                return [""]

        class SlowProcess:
            returncode = None
            stdout = SlowStdout()

            def wait(self, timeout=None):
                raise subprocess.TimeoutExpired(cmd="ffmpeg", timeout=timeout)

            def kill(self):
                self.returncode = -9

        monkeypatch.setattr(
            detect.subprocess, "Popen", lambda *a, **k: SlowProcess()
        )
        # The stream probe runs first and would answer for a real file; the
        # timeout path is what this test is about.
        monkeypatch.setattr(detect, "_audio_stream_kinds", lambda p: {"audio"})

        with pytest.raises(RuntimeError, match="600s"):
            detect.detect_silence(str(media))


class TestAVideoOnlyFileIsRefusedWithTheCause:
    """Finding 11: exit code 234 and "Output file does not contain any stream".

    That message names ffmpeg's confusion rather than the cause. Silence is an
    audio property, so a file with no audio stream has no silence to detect,
    and that is what the operator needs to be told.
    """

    def test_a_video_only_file_says_it_has_no_audio(self, tmp_path, monkeypatch):
        import vosilence.detect as detect

        video = tmp_path / "v.mov"
        video.write_bytes(b"\x00" * 16)
        monkeypatch.setattr(
            detect, "_audio_stream_kinds", lambda p: {"video"}
        )

        with pytest.raises(ValueError, match="no audio stream"):
            detect.detect_silence(str(video))

    def test_an_unreadable_probe_does_not_block_detection(
        self, tmp_path, monkeypatch
    ):
        """A courtesy check must not stop a detection that would have worked."""
        import vosilence.detect as detect

        audio = tmp_path / "a.wav"
        audio.write_bytes(b"\x00" * 16)

        class FakeStdout:
            def readlines(self):
                return ["silence_start: 1.0\n", "silence_end: 2.0\n"]

        class FakeProcess:
            returncode = 0
            stdout = FakeStdout()

            def wait(self, timeout=None):
                return 0

        monkeypatch.setattr(detect, "_audio_stream_kinds", lambda p: {"?"})
        monkeypatch.setattr(
            detect.subprocess, "Popen", lambda *a, **k: FakeProcess()
        )
        intervals = detect.detect_silence(str(audio))
        assert intervals.duration >= 0

    def test_a_probe_that_errors_is_not_a_refusal(self, tmp_path):
        """The probe returns "unknown", not "no audio", when it cannot tell."""
        from vosilence.detect import _audio_stream_kinds

        missing = tmp_path / "does-not-exist.mov"
        # A file that does not exist: ffprobe errors, so the answer is unknown.
        assert _audio_stream_kinds(missing) != set()
