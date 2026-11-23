"""Integration tests for vosilence — end-to-end detection on synthetic audio.

These tests generate a short audio file with ffmpeg and run the full
detect → refine → export pipeline on it. They are slower than unit tests
but prove the real ffmpeg integration works.
"""

import json
import subprocess
import tempfile
from pathlib import Path

import pytest

from vosilence.config import get_profile
from vosilence.detect import detect_silence
from vosilence.export import to_json, to_table
from vosilence.refine import refine_intervals


def _generate_test_audio(duration_sec: float, silence_start: float, silence_end: float) -> str:
    """Generate a test WAV file with a known silence gap using ffmpeg.

    The audio has a tone from 0 to silence_start, silence from
    silence_start to silence_end, and a tone from silence_end to duration.

    Args:
        duration_sec: Total duration of the audio in seconds
        silence_start: When the silence begins
        silence_end: When the silence ends

    Returns:
        Path to the generated WAV file (caller must clean up).
    """
    # Generate a sine wave tone, then use the concat filter to create silence
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        output_path = f.name

    # Generate tone segments and silence, then concat
    tone1_dur = silence_start
    silence_dur = silence_end - silence_start
    tone2_dur = duration_sec - silence_end

    cmd = [
        "ffmpeg", "-y", "-v", "error",
        # Generate tone 1 (1kHz sine, 0.5 volume)
        "-f", "lavfi", "-i", f"sine=frequency=1000:duration={tone1_dur}:sample_rate=44100",
        # Generate silence
        "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=mono,atrim=duration={silence_dur}",
        # Generate tone 2
        "-f", "lavfi", "-i", f"sine=frequency=1000:duration={tone2_dur}:sample_rate=44100",
        # Concat all three
        "-filter_complex", "[0:a][1:a][2:a]concat=n=3:v=0:a=1[out]",
        "-map", "[out]",
        output_path,
    ]

    subprocess.run(cmd, capture_output=True, timeout=30)
    return output_path


class TestEndToEndDetection:
    """End-to-end tests running real ffmpeg on synthetic audio."""

    def test_detect_silence_on_synthetic_audio(self):
        """Detect a known silence gap in a generated audio file."""
        audio_path = _generate_test_audio(
            duration_sec=15.0,
            silence_start=5.0,
            silence_end=10.0,
        )

        try:
            intervals = detect_silence(
                audio_path,
                silence_level=-35.0,
                min_duration=0.5,
            )

            # The detection should find approximately one silence region
            # (between 5s and 10s, give or take detection tolerance)
            assert intervals.duration > 14.0  # Should be ~15s
            silences = intervals.silent_intervals
            assert len(silences) >= 1

            # The silence should be roughly in the 5-10s range
            found = False
            for s in silences:
                if s.start >= 4.0 and s.end <= 11.0:
                    found = True
                    break
            assert found, f"No silence found in expected range. Silences: {silences}"

        finally:
            Path(audio_path).unlink(missing_ok=True)

    def test_full_pipeline_detect_refine_export(self):
        """Test the full pipeline: detect → refine → export as JSON."""
        audio_path = _generate_test_audio(
            duration_sec=10.0,
            silence_start=3.0,
            silence_end=7.0,
        )

        try:
            # Detect
            intervals = detect_silence(
                audio_path,
                silence_level=-35.0,
                min_duration=0.5,
            )

            # Refine
            profile = get_profile("speech")
            refined = refine_intervals(intervals, profile)

            # Export
            json_output = to_json(refined)
            data = json.loads(json_output)

            assert "duration" in data
            assert "silences" in data
            assert "kept" in data
            assert data["duration"] > 9.0  # ~10s

            # The refined intervals should have at least one silence
            assert len(refined.silent_intervals) >= 1

        finally:
            Path(audio_path).unlink(missing_ok=True)

    def test_table_output_format(self):
        """Test that table output has the expected structure."""
        audio_path = _generate_test_audio(
            duration_sec=8.0,
            silence_start=2.0,
            silence_end=5.0,
        )

        try:
            intervals = detect_silence(audio_path, silence_level=-35.0, min_duration=0.5)
            refined = refine_intervals(intervals, get_profile("speech"))
            table = to_table(refined)

            assert "Cut plan" in table
            assert "Kept segments" in table
            assert "Silence to cut" in table

        finally:
            Path(audio_path).unlink(missing_ok=True)

    def test_no_silence_returns_all_audible(self):
        """Test that a file with no silence returns one audible interval."""
        # Generate a pure tone with no silence at all
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            audio_path = f.name

        cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "sine=frequency=1000:duration=5.0:sample_rate=44100",
            audio_path,
        ]
        subprocess.run(cmd, capture_output=True, timeout=30)

        try:
            intervals = detect_silence(audio_path, silence_level=-35.0, min_duration=0.5)
            # Should have at least one audible interval, no silences
            assert len(intervals.audible_intervals) >= 1
        finally:
            Path(audio_path).unlink(missing_ok=True)