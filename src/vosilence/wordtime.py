"""Word timings derived from text plus phrase windows.

The problem this solves: an agent that wants to cut a recording by *topic* needs
to know which words are where. Speech-to-text engines on this host give text and
no timings -- handy's `--json` emits `text` and nothing else, for every model
installed (measured on parakeet-unified, canary, whisper-base.en, orukeet and
parakeet-tdt_ctc). So the words are known and their times are not.

The method is openscript's, not mine. Its `hinglish_ggml_transcriber.py` records
that whisper.cpp's `-owts` was tried and abandoned:

    "-owts (word timestamps) is NOT requested -- whisper.cpp writes a karaoke
     bash script (not SRT), requires a font (-fp) or writes a 0-byte file, and
     emits subword BPE fragments."

What it does instead is split each phrase window into words proportional to
character count. That is an *estimate inside an accurate window*, which is a
different thing from a global guess: the window boundaries are measured, so the
error is bounded by the window and does not accumulate.

Accuracy is roughly 0.1-0.3s, which is what a cut at a sentence boundary needs.
It is not frame-exact and does not claim to be.

The windows come from `ffmpeg silencedetect`, which vosilence already runs. Every
stretch of speech between two silences is a phrase window, so the boundaries are
measured rather than assumed.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TimedWord:
    """One word with an estimated start and end, in seconds."""

    word: str
    start: float
    end: float

    @property
    def duration(self) -> float:
        return self.end - self.start


def split_window(text: str, start: float, end: float) -> list[TimedWord]:
    """Split one phrase window into words proportional to character count.

    Each word's slice is `span * len(word) / total_chars`, and the last word
    takes the remainder, so the words tile the window exactly: word N's end is
    word N+1's start, with no gap and no overlap. A gap would make a cut land in
    the wrong place; an overlap would cut the same audio twice.

    Args:
        text: The words in this window.
        start: Window start, seconds.
        end: Window end, seconds.

    Returns:
        Words in order. Empty text gives an empty list; a zero-length window
        gives an empty list rather than zero-duration words, because a
        zero-duration cue is a divide-by-zero waiting downstream.
    """
    words = text.split()
    span = end - start
    if not words or span <= 0:
        return []

    total_chars = sum(len(w) for w in words)
    # A window shorter than one millisecond per word cannot give every word a
    # positive slice, and a zero or negative duration would make a cut span run
    # backwards. Refuse the guess instead of emitting corrupt cues.
    if span < len(words) * 0.001:
        return []

    out: list[TimedWord] = []
    cursor = start
    for i, word in enumerate(words):
        if i == len(words) - 1:
            word_end = end
        else:
            frac = len(word) / total_chars if total_chars else 1.0 / len(words)
            word_end = cursor + span * frac
        out.append(TimedWord(word=word, start=cursor, end=word_end))
        cursor = word_end
    return out


def words_from_windows(
    windows: list[tuple[float, float, str]],
) -> list[TimedWord]:
    """Build word timings from `(start, end, text)` phrase windows.

    Args:
        windows: Phrase windows in any order. Each is `(start_seconds,
            end_seconds, text)`.

    Returns:
        Every word with a time, in transcript order, tiling each window.

    Raises:
        ValueError: If two windows overlap, which would produce two words
            claiming the same audio.
    """
    out: list[TimedWord] = []
    previous_end: float | None = None
    for start, end, text in sorted(windows):
        if previous_end is not None and start < previous_end - 1e-6:
            raise ValueError(
                f"window {start:.3f}-{end:.3f} overlaps the previous one "
                f"ending at {previous_end:.3f}"
            )
        out.extend(split_window(text, start, end))
        previous_end = end
    return out


def distribute_by_anchors(
    words: list[str], anchors: list[tuple[float, int]]
) -> list[TimedWord]:
    """Place words using measured words-per-second anchors.

    A uniform split assumes speech density is constant. It is not: measured on a
    72-minute recording, the first five minutes run 0.66 words/sec and minutes
    15-20 run 0.24, a 3x swing. Spreading 2221 words evenly across 3902 seconds
    of speech put audio from 5:15 at 7:32, 117 seconds late, which is far worse
    than the 0.1-0.3s the method claims.

    An anchor is `(time_seconds, cumulative_word_count)`: after transcribing
    chunk N, we know exactly how many words precede time N*300. Interpolating
    between anchors gives a local words-per-second, so a dense stretch gets more
    words per second than a sparse one and the drift does not accumulate.

    Args:
        words: Every word, in order.
        anchors: `(seconds, words_before_that_point)`, ascending. Must start at
            `(0.0, 0)`.

    Returns:
        Words with times, tiling `[anchors[0][0], anchors[-1][0]]`.

    Raises:
        ValueError: If anchors are not ascending or do not start at zero, which
            would silently place words at negative times.
    """
    if not anchors or anchors[0][0] != 0.0 or anchors[0][1] != 0:
        raise ValueError("anchors must start at (0.0, 0)")
    for (t0, w0), (t1, w1) in zip(anchors, anchors[1:], strict=False):
        if t1 <= t0 or w1 < w0:
            raise ValueError(
                f"anchors must ascend: ({t0}, {w0}) then ({t1}, {w1})"
            )

    out: list[TimedWord] = []
    index = 0
    for (t0, w0), (t1, w1) in zip(anchors, anchors[1:], strict=False):
        count = w1 - w0
        chunk = words[index : index + count]
        index += count
        if not chunk:
            continue
        out.extend(split_window(" ".join(chunk), t0, t1))

    # Any words past the last anchor (a final partial chunk) go in the last
    # anchor's span, so no word is silently dropped.
    if index < len(words):
        t0 = anchors[-1][0]
        out.extend(split_window(" ".join(words[index:]), t0, t0 + 1.0))
    return out


def words_to_segments(words: list[TimedWord]) -> list[tuple[str, int, int, str]]:
    """Convert to the `(id, start_ms, end_ms, text)` shape the filler wants.

    Args:
        words: Output of `words_from_windows`.

    Returns:
        One segment per word, ids `w0`, `w1`, ... in order.
    """
    return [
        (f"w{i}", round(w.start * 1000), round(w.end * 1000), w.word)
        for i, w in enumerate(words)
    ]


def speech_windows(
    silences: list[tuple[float, float]], duration: float
) -> list[tuple[float, float]]:
    """Invert silence spans into speech spans.

    The complement of the silences within `[0, duration]`. These are the phrase
    windows: measured boundaries, so a word assigned to one cannot drift outside
    the speech it belongs to.

    Args:
        silences: `(start, end)` second pairs, any order, possibly overlapping.
        duration: Total media length.

    Returns:
        Speech spans in order, with no gap and no overlap.
    """
    merged: list[tuple[float, float]] = []
    for start, end in sorted(silences):
        start = max(0.0, start)
        end = min(duration, end)
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))

    windows: list[tuple[float, float]] = []
    cursor = 0.0
    for start, end in merged:
        if start > cursor + 1e-6:
            windows.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < duration - 1e-6:
        windows.append((cursor, duration))
    return windows


def protected_word_spans(
    words: list[TimedWord],
    protected_ranges: list[tuple[float, float]],
    protected_keywords: list[str] | tuple[str, ...] | frozenset[str] | set[str],
) -> list[tuple[float, float]]:
    """Spans that must not be cut: ranges, and words naming what must be kept.

    `Profile.protected_keywords` was set in three places and read nowhere, so
    "protect the prayer by its words" was documentation. This is the reader.
    A keyword covers the whole span of every word matching it, so a cut that
    lands anywhere on the word is dropped.

    Matching is case-insensitive and whole-word: "amen" must not match
    "symptoms", because a substring sweep protects the wrong material.
    """
    spans: list[tuple[float, float]] = list(protected_ranges)

    wanted = {
        k.strip().lower()
        for k in (protected_keywords or [])
        if k and k.strip()
    }
    if wanted:
        for word in words:
            if word.word.strip().lower() in wanted:
                spans.append((word.start, word.end))

    return [
        (float(s), float(e))
        for s, e in spans
        if e > s
    ]
