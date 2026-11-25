"""Measured word timings from local ASR.

The dependency is optional, so the tests must pass on a host without it. What is
tested here is the contract: availability reporting, the decode step, and the
refusal when the model is missing. The transcribe path itself needs a model
download and is exercised manually, not in CI.
"""

import subprocess

import pytest

from vosilence import asr


class TestAvailable:
    def test_available_is_a_bool(self):
        assert isinstance(asr.available(), bool)

    def test_missing_dependency_is_reported_not_raised(self, monkeypatch):
        """A caller must be able to fall back without catching an ImportError."""
        import builtins

        real_import = builtins.__import__

        def fake(name, *args, **kwargs):
            if name.startswith("faster_whisper"):
                raise ImportError("no module")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", fake)
        assert asr.available() is False


class TestDecodePcm:
    def test_decodes_to_raw_float32(self, tmp_path):
        """faster-whisper rejects the path, so we decode with ffmpeg ourselves."""
        wav = tmp_path / "t.wav"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi",
             "-i", "sine=frequency=440:duration=1",
             "-ar", "16000", "-ac", "1", str(wav)],
            check=True, capture_output=True,
        )
        pcm = asr.decode_pcm(str(wav))
        assert len(pcm) == 16000 * 4, "1s of float32 mono at 16kHz"

    def test_a_bad_path_raises_with_the_reason(self, tmp_path):
        """A silent decode failure would produce empty timings that look valid."""
        with pytest.raises(RuntimeError, match="could not decode"):
            asr.decode_pcm(str(tmp_path / "missing.wav"))


class TestTranscribeRefuses:
    def test_missing_dependency_raises_a_clear_error(self, monkeypatch):
        monkeypatch.setattr(asr, "available", lambda: False)
        with pytest.raises(RuntimeError, match="faster-whisper"):
            asr.transcribe_words("anything.wav")
