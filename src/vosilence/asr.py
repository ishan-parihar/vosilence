"""Measured word timings from local speech recognition.

`wordtime.py` derives timings by splitting text across measured phrase windows.
That is a fallback: it needs no model, but its accuracy is bounded by the window
and it drifts when speech density varies (117 seconds on the 72-minute test
recording, fixed only by passing per-chunk anchors).

This module gets the real thing. `faster-whisper` with `word_timestamps=True`
returns a start, end and probability for every word, measured against the audio.
On this host, 300 seconds of audio transcribes in 57 seconds on CPU int8.

The dependency is optional and heavy, so it is imported lazily: vosilence must
work without it, and the caller is told which method produced the timings.

The audio is passed as raw float32 PCM rather than a path, because the installed
`av` version rejects faster-whisper's `metadata_errors` argument. ffmpeg is
already a dependency, so decoding costs nothing new.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass

SAMPLE_RATE = 16000
CHANNELS = 1


@dataclass(frozen=True)
class MeasuredWord:
    """One word with a measured start, end and confidence."""

    word: str
    start: float
    end: float
    probability: float


def available() -> bool:
    """Whether measured timings are possible on this host.

    Checks the import and the ffmpeg binary, because both are required and
    neither is guaranteed. Cheap enough to call on every run.
    """
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return shutil.which("ffmpeg") is not None


def decode_pcm(path: str) -> bytes:
    """Decode any media to 16kHz mono float32 PCM.

    Args:
        path: Media file ffmpeg can read.

    Returns:
        Raw little-endian float32 samples.

    Raises:
        RuntimeError: If ffmpeg fails, with its stderr, because a silent
            decode failure would produce empty timings that look valid.
    """
    proc = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-i", path,
            "-f", "f32le", "-ac", str(CHANNELS), "-ar", str(SAMPLE_RATE),
            "-",
        ],
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"ffmpeg could not decode {path}: "
            f"{proc.stderr.decode('utf-8', 'replace').strip()}"
        )
    return proc.stdout


def transcribe_words(
    path: str, model_size: str = "base.en"
) -> list[MeasuredWord]:
    """Transcribe and return measured word timings.

    Args:
        path: Media file.
        model_size: faster-whisper model name. `base.en` is English-only and
            runs in about 5x realtime on this host; larger models are slower
            and more accurate.

    Returns:
        Words in order with measured times and probabilities.

    Raises:
        RuntimeError: If the dependency or ffmpeg is missing, so the caller can
            fall back to derived timings rather than crashing.
    """
    if not available():
        raise RuntimeError(
            "measured word timings need faster-whisper and ffmpeg; "
            "install faster-whisper or omit --transcribe"
        )

    import numpy as np
    from faster_whisper import WhisperModel

    pcm = decode_pcm(path)
    audio = np.frombuffer(pcm, dtype=np.float32)

    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments, _info = model.transcribe(
        audio, word_timestamps=True, vad_filter=False
    )

    out: list[MeasuredWord] = []
    for segment in segments:
        for word in segment.words or []:
            text = word.word.strip()
            if not text:
                continue
            out.append(
                MeasuredWord(
                    word=text,
                    start=round(float(word.start), 3),
                    end=round(float(word.end), 3),
                    probability=round(float(word.probability), 3),
                )
            )
    return out
