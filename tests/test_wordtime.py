"""Word timings from text plus phrase windows.

The invariant that matters is TILING: word N's end is word N+1's start. A gap
makes a cut land in the wrong place; an overlap cuts the same audio twice. Both
are silent, so both are tested directly.
"""

import json

import pytest

from vosilence.wordtime import (
    distribute_by_anchors,
    speech_windows,
    split_window,
    words_from_windows,
    words_to_segments,
)


class TestSplitWindowTiles:
    def test_words_tile_the_window_exactly(self):
        words = split_window("one two three four", 0.0, 4.0)
        assert len(words) == 4
        assert words[0].start == 0.0
        assert words[-1].end == pytest.approx(4.0)
        for a, b in zip(words, words[1:], strict=False):
            assert a.end == pytest.approx(b.start), (
                f"gap or overlap between {a.word!r} and {b.word!r}"
            )

    def test_a_longer_word_gets_a_longer_slice(self):
        words = split_window("a longishword b", 0.0, 3.0)
        by_word = {w.word: w for w in words}
        assert by_word["longishword"].duration > by_word["a"].duration

    def test_a_single_word_takes_the_whole_window(self):
        (word,) = split_window("hello", 1.5, 2.5)
        assert (word.start, word.end) == (1.5, 2.5)

    def test_empty_text_gives_no_words(self):
        assert split_window("", 0.0, 1.0) == []
        assert split_window("   ", 0.0, 1.0) == []

    def test_a_zero_length_window_gives_no_words(self):
        """A zero-duration cue is a divide-by-zero waiting downstream."""
        assert split_window("hello", 1.0, 1.0) == []

    def test_no_word_is_zero_length(self):
        words = split_window("a b c d e f g h", 0.0, 1.0)
        assert all(w.duration > 0 for w in words)


class TestWordsFromWindows:
    def test_windows_need_not_be_sorted(self):
        words = words_from_windows(
            [(2.0, 3.0, "second"), (0.0, 1.0, "first")]
        )
        assert [w.word for w in words] == ["first", "second"]

    def test_overlapping_windows_are_refused(self):
        """Two words claiming the same audio is a silent corruption."""
        with pytest.raises(ValueError, match="overlaps"):
            words_from_windows([(0.0, 2.0, "a"), (1.0, 3.0, "b")])

    def test_each_window_tiles_independently(self):
        words = words_from_windows(
            [(0.0, 1.0, "a b"), (2.0, 3.0, "c d")]
        )
        assert words[0].start == 0.0 and words[1].end == 1.0
        assert words[2].start == 2.0 and words[3].end == 3.0


class TestSpeechWindows:
    def test_silences_invert_to_speech(self):
        assert speech_windows([(0.5, 1.0), (2.0, 3.0)], 4.0) == [
            (0.0, 0.5),
            (1.0, 2.0),
            (3.0, 4.0),
        ]

    def test_no_silence_means_one_window(self):
        assert speech_windows([], 10.0) == [(0.0, 10.0)]

    def test_silence_at_the_start_and_end(self):
        assert speech_windows([(0.0, 1.0), (3.0, 4.0)], 4.0) == [(1.0, 3.0)]

    def test_overlapping_silences_merge(self):
        windows = speech_windows([(0.0, 2.0), (1.0, 3.0)], 5.0)
        assert windows == [(3.0, 5.0)]

    def test_silences_outside_the_media_are_clipped(self):
        windows = speech_windows([(-1.0, 1.0), (3.0, 99.0)], 4.0)
        assert windows == [(1.0, 3.0)]

    def test_windows_tile_the_media(self):
        """No gap and no overlap across the whole duration.

        Silence at 2-3 and 6-7.5 leaves speech at 0-2, 3-6 and 7.5-10: the
        windows are the complement, so they tile by construction.
        """
        duration = 10.0
        windows = speech_windows([(2.0, 3.0), (6.0, 7.5)], duration)
        assert windows == [(0.0, 2.0), (3.0, 6.0), (7.5, 10.0)]
        assert windows[0][0] == 0.0
        assert windows[-1][1] == duration
        # Consecutive windows do NOT touch: the silence between them is the
        # gap, and that is the whole point of inverting the silences.
        for a, b in zip(windows, windows[1:], strict=False):
            assert a[1] < b[0], "two speech windows must be separated by silence"


class TestWordsToSegments:
    def test_shape_matches_what_the_filler_wants(self):
        words = split_window("um hello", 0.0, 1.0)
        segments = words_to_segments(words)
        assert segments[0][0] == "w0"
        assert segments[0][3] == "um"
        assert isinstance(segments[0][1], int), "milliseconds, not floats"

    def test_a_filler_is_detected_in_derived_timings(self):
        """The end-to-end point: derived timings feed the existing detector."""
        from vosilence.filler import detect_filler_words

        words = words_from_windows([(0.0, 2.0, "um this is a test")])
        found = detect_filler_words(words_to_segments(words))
        assert [f.text for f in found] == ["um"]
        assert found[0].start_ms == 0


class TestCmdWords:
    """The CLI path: text in, timed words out, ready for the filler."""

    def _run(self, tmp_path, text, silences, duration=10.0):
        from vosilence.cli import main

        (tmp_path / "t.txt").write_text(text, encoding="utf-8")
        (tmp_path / "s.json").write_text(
            __import__("json").dumps(silences), encoding="utf-8"
        )
        out = tmp_path / "w.json"
        code = main([
            "words", "--transcript", str(tmp_path / "t.txt"),
            "--silences", str(tmp_path / "s.json"),
            "--duration", str(duration), "--out", str(out),
        ])
        assert code == 0
        return __import__("json").loads(out.read_text(encoding="utf-8"))

    def test_words_are_timed_and_ordered(self, tmp_path, capsys):
        # Silence 5-10 leaves speech 0-5.
        payload = self._run(
            tmp_path, "one two three four five", [[5.0, 10.0]], duration=10.0
        )
        assert payload["count"] == 5
        assert payload["words"][0]["start"] == 0.0
        assert payload["words"][-1]["end"] == 5.0

    def test_detect_json_shape_is_accepted(self, tmp_path, capsys):
        """`detect --json` emits objects, so words must read them directly."""
        payload = self._run(
            tmp_path, "a b", [{"start": 8.0, "end": 10.0}], duration=10.0
        )
        assert payload["count"] == 2
        assert payload["words"][0]["start"] == 0.0

    def test_words_land_inside_speech_not_silence(self, tmp_path, capsys):
        """The point of using measured windows: no word sits in a silence."""
        # Silences at 2-3 and 7-8 leave speech 0-2, 3-7 and 8-10.
        payload = self._run(
            tmp_path, "a b c d", [[2.0, 3.0], [7.0, 8.0]], duration=10.0
        )
        speech = [(0.0, 2.0), (3.0, 7.0), (8.0, 10.0)]
        for w in payload["words"]:
            inside = any(s <= w["start"] and w["end"] <= e for s, e in speech)
            assert inside, f"{w['word']} at {w['start']} is outside speech"

    def test_an_empty_transcript_is_refused(self, tmp_path, capsys):
        """main() turns a refusal into an exit code, so assert on that."""
        from vosilence.cli import main

        (tmp_path / "t.txt").write_text("   ", encoding="utf-8")
        (tmp_path / "s.json").write_text("[[5, 10]]", encoding="utf-8")
        code = main([
            "words", "--transcript", str(tmp_path / "t.txt"),
            "--silences", str(tmp_path / "s.json"),
            "--duration", "10", "--out", str(tmp_path / "w.json"),
        ])
        assert code == 1
        assert "empty" in capsys.readouterr().err

    def test_all_silence_is_refused(self, tmp_path, capsys):
        """No speech window means no honest place to put a word."""
        from vosilence.cli import main

        (tmp_path / "t.txt").write_text("hello", encoding="utf-8")
        (tmp_path / "s.json").write_text("[[0, 10]]", encoding="utf-8")
        code = main([
            "words", "--transcript", str(tmp_path / "t.txt"),
            "--silences", str(tmp_path / "s.json"),
            "--duration", "10", "--out", str(tmp_path / "w.json"),
        ])
        assert code == 1
        assert "silence" in capsys.readouterr().err


class TestDegenerateWindows:
    """A negative duration would make a cut span run backwards.

    Found by red-teaming the splitter with a sub-millisecond window: the old
    zero-length guard pushed word ends past the window end, so 7 of 8 words came
    out with negative durations. Refusing is the only honest answer.
    """

    def test_a_too_short_window_is_refused(self):
        assert split_window("a b c d e f g h", 0.0, 0.001) == []

    def test_no_word_ever_has_a_non_positive_duration(self):
        for span in (0.001, 0.005, 0.01, 0.05, 0.5, 3.0):
            words = split_window("a b c d e f g h", 0.0, span)
            if not words:
                continue
            assert all(w.duration > 0 for w in words), f"span={span}"

    def test_the_last_word_ends_exactly_at_the_window_end(self):
        words = split_window("one two three", 1.0, 4.0)
        assert words[-1].end == 4.0


class TestWordSrt:
    """The SRT is the handoff to `plan --filler-transcript`, so it must parse."""

    def test_srt_round_trips_through_the_filler_parser(self):
        from vosilence.cli import to_word_srt
        from vosilence.filler import detect_filler_words, parse_srt

        words = split_window("um this is a test", 0.0, 2.0)
        segments = parse_srt(to_word_srt(words))
        assert len(segments) == 5, "one cue per word"
        found = detect_filler_words(segments)
        assert [f.text for f in found] == ["um"]

    def test_a_filler_gets_its_own_span_not_the_sentence(self):
        """Sentence-level SRT would mark the whole line for one 'um'."""
        from vosilence.cli import to_word_srt
        from vosilence.filler import parse_srt

        words = split_window("um hello there", 0.0, 3.0)
        segments = parse_srt(to_word_srt(words))
        assert segments[0][3] == "um"
        assert segments[0][2] < segments[-1][2], "the cue must end early"

    def test_timestamps_are_formatted_as_srt(self):
        from vosilence.cli import to_word_srt

        words = split_window("hi", 3661.5, 3662.0)
        assert "01:01:01,500 --> 01:01:02,000" in to_word_srt(words)


class TestWordsJson:
    """An agent drives this from --json alone, so the flag must exist.

    Found by trying to: `words` had no --json, so it was the one command that
    could not hand an agent its next step.
    """

    def test_json_carries_a_next_argv(self, tmp_path, capsys):
        from vosilence.cli import main

        (tmp_path / "t.txt").write_text("um hello", encoding="utf-8")
        (tmp_path / "s.json").write_text("[[5, 10]]", encoding="utf-8")
        srt = tmp_path / "w.srt"
        media = tmp_path / "rec.mov"
        media.write_bytes(b"")
        code = main([
            "words", "--transcript", str(tmp_path / "t.txt"),
            "--silences", str(tmp_path / "s.json"), "--duration", "10",
            "--out", str(tmp_path / "w.json"), "--srt", str(srt),
            "--media", str(media), "--json",
        ])
        assert code == 0
        payload = json.loads(capsys.readouterr().out)
        argv = payload["next"]["commands"][0]["argv"]
        assert argv[:3] == ["vosilence", "plan", str(media)], argv
        assert str(srt) in argv, "the next step must point at the SRT"
        assert "--json" in argv, "the hint must keep the chain machine-readable"


class TestAnchors:
    """Uniform spreading drifts by minutes on a long recording.

    Measured: 2221 words over 3902s of speech, but the first five minutes run
    0.66 words/sec and minutes 15-20 run 0.24. Spreading evenly put audio from
    5:15 at 7:32, 117 seconds late. Anchors fix it by measuring density per
    stretch instead of assuming one global rate.
    """

    def test_anchors_place_words_at_their_measured_rate(self):
        words = [f"w{i}" for i in range(200)]
        # 100 words in the first 100s, 100 in the next 900s: a 9x density change.
        timed = distribute_by_anchors(words, [(0.0, 0), (100.0, 100),
                                              (1000.0, 200)])
        assert len(timed) == 200
        # The dense stretch must hold all its words in 100s, not spread over 1000.
        dense = [w for w in timed if w.start < 100.0]
        assert len(dense) == 100, "density must be honoured, not averaged"

    def test_no_word_is_dropped(self):
        words = [f"w{i}" for i in range(37)]
        timed = distribute_by_anchors(words, [(0.0, 0), (10.0, 20)])
        assert len(timed) == 37, "the tail past the last anchor must be kept"

    def test_anchors_must_start_at_zero(self):
        with pytest.raises(ValueError, match="start at"):
            distribute_by_anchors(["a"], [(5.0, 0), (10.0, 1)])

    def test_anchors_must_ascend(self):
        with pytest.raises(ValueError, match="ascend"):
            distribute_by_anchors(["a", "b"], [(0.0, 0), (10.0, 5),
                                               (5.0, 6)])

    def test_timing_is_monotonic(self):
        words = [f"w{i}" for i in range(60)]
        timed = distribute_by_anchors(words, [(0.0, 0), (30.0, 30),
                                              (60.0, 60)])
        for a, b in zip(timed, timed[1:], strict=False):
            assert a.end == pytest.approx(b.start), "no gap, no overlap"


class TestWordsTranscribe:
    """`--transcribe` measures timings instead of deriving them."""

    def test_missing_asr_is_a_clear_refusal(self, tmp_path, capsys, monkeypatch):
        from vosilence import asr
        from vosilence.cli import main

        monkeypatch.setattr(asr, "available", lambda: False)
        media = tmp_path / "m.wav"
        media.write_bytes(b"")
        code = main([
            "words", "--transcribe", "--media", str(media),
            "--duration", "10", "--out", str(tmp_path / "w.json"),
        ])
        assert code == 1
        assert "faster-whisper" in capsys.readouterr().err

    def test_no_source_at_all_is_refused(self, tmp_path, capsys):
        from vosilence.cli import main

        code = main([
            "words", "--duration", "10", "--out", str(tmp_path / "w.json"),
        ])
        assert code == 1
        assert "nothing to time" in capsys.readouterr().err


def test_no_second_keyword_guard_definition():
    """One keyword guard, or the two drift apart again.

    `wordtime.protected_word_spans` sat next to `cli._protected_spans` doing the
    same sweep two ways -- against TimedWords here, against SRT cue text there.
    Only the SRT one was reachable, so this is the one that stays and the module
    helper is gone. There is no `TimedWord` in the cue path to sweep.
    """
    import vosilence.wordtime as wordtime

    assert not hasattr(wordtime, "protected_word_spans"), (
        "a second keyword guard was added: cli._protected_spans is the one "
        "reader of Profile.protected_keywords"
    )
