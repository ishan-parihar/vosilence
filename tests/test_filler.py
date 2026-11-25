"""Tests for filler-word detection.

The two that matter most are the regressions against openscript's behaviour:
the fixed 500ms word end, and the phrase `contains` branch that deletes
surrounding speech.
"""

from vosilence.filler import (
    BASE_FILLER_PHRASES,
    BASE_FILLER_WORDS,
    CONTEXT_DEPENDENT_FILLER_WORDS,
    detect_filler_words,
    filler_ratio,
)


def test_finds_single_word_filler():
    segs = [("s1", 1000, 1300, "hello um world")]
    found = detect_filler_words(segs)
    assert len(found) == 1
    assert found[0].text == "um"
    assert found[0].start_ms == 1000
    assert found[0].end_ms == 1300
    assert found[0].phrase is False


def test_filler_end_is_the_segment_end_not_a_fixed_guess():
    """openscript assigns start_ms + 500 to every filler.

    That is a guess. Here the end is the segment's own end, so a caller with
    word-level segments gets a real duration.
    """
    segs = [("s1", 5000, 5120, "um")]
    (found,) = detect_filler_words(segs)
    assert found.end_ms == 5120
    assert found.end_ms - found.start_ms == 120


def test_phrase_filler_matches_whole_tokens_only():
    """The data-loss regression.

    openscript lowercases the whole segment and flags it if it *contains* a
    multi-word filler. "I think so" contains "so"... but "so" is not a phrase.
    The real case is a segment containing "kind of": openscript would flag the
    whole segment. Here only the phrase span is reported, and the surrounding
    words are untouched.
    """
    segs = [("s1", 0, 2000, "this is kind of important")]
    found = detect_filler_words(segs)
    phrases = [f for f in found if f.phrase]
    assert len(phrases) == 1
    assert phrases[0].text == "kind of"


def test_context_dependent_words_are_off_by_default():
    """"I think so" and "like this" are ordinary English.

    openscript's list contains "so", "like", "well", "right" and "actually",
    so it would cut them. They are opt-in here.
    """
    segs = [("s1", 0, 2000, "I think so and this is like that")]
    assert detect_filler_words(segs) == []

    opted_in = detect_filler_words(segs, extra_words={"so", "like"})
    assert {f.text for f in opted_in} == {"so", "like"}


def test_unambiguous_fillers_are_on_by_default():
    for word in ("um", "uh", "erm", "hmm"):
        assert word in BASE_FILLER_WORDS
    for word in ("like", "so", "well", "right"):
        assert word in CONTEXT_DEPENDENT_FILLER_WORDS
        assert word not in BASE_FILLER_WORDS


def test_no_fillers_in_clean_speech():
    segs = [("s1", 0, 3000, "the results were consistent across all trials")]
    assert detect_filler_words(segs) == []


def test_results_are_in_transcript_order():
    segs = [
        ("s1", 0, 1000, "um"),
        ("s2", 1000, 2000, "uh"),
        ("s3", 2000, 3000, "erm"),
    ]
    found = detect_filler_words(segs)
    assert [f.text for f in found] == ["um", "uh", "erm"]
    assert [f.start_ms for f in found] == [0, 1000, 2000]


def test_empty_and_whitespace_segments_are_skipped():
    segs = [("s1", 0, 100, ""), ("s2", 100, 200, "   "), ("s3", 200, 300, "um")]
    found = detect_filler_words(segs)
    assert len(found) == 1
    assert found[0].segment_id == "s3"


def test_punctuation_is_stripped_before_matching():
    segs = [("s1", 0, 500, "Um, uh...")]
    found = detect_filler_words(segs)
    assert {f.text for f in found} == {"um", "uh"}


def test_filler_ratio():
    words = detect_filler_words([("s1", 0, 1000, "um hello uh")])
    assert filler_ratio(words, 3) == 2 / 3
    assert filler_ratio(words, 0) == 0.0


def test_extra_phrases_are_matched():
    segs = [("s1", 0, 1000, "this is basically it")]
    found = detect_filler_words(segs, extra_phrases=("basically it",))
    assert any(f.phrase and f.text == "basically it" for f in found)


def test_the_base_phrase_list_is_not_empty():
    """A guard: an empty phrase list would silently disable phrase matching."""
    assert "you know" in BASE_FILLER_PHRASES
    assert len(BASE_FILLER_PHRASES) > 0
