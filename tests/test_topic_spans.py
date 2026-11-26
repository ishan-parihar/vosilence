"""Topic spans reachable from the CLI, cutting everything outside them.

The gap this closes: `build.plan_from_reasons` carried `Reason.OBJECTIVE` and
nothing in `src/` ever produced it, so an agent wanting "keep the four minutes
about healing" inverted spans by hand or did not get the cut at all. Two defects
lived on that path and are covered here:

  - `_build` routed only *filler* cuts through `_plan_with_filler`, so topic
    spans fell through to the silent plan and were ignored without a word.
  - A swapped pair `(30, 20)` inverts into overlapping cuts `[(0,30),(20,50)]`
    which merge into one, deleting a topic the agent meant to keep. Spans are
    therefore validated as keep-spans before the inversion.
"""

import json
import math
import struct
import wave

import pytest

from vosilence.plan import Reason, Source


@pytest.fixture
def write(tmp_path):
    def write_spans(spans, name="topics.json"):
        p = tmp_path / name
        p.write_text(json.dumps(spans), encoding="utf-8")
        return str(p)

    return write_spans


@pytest.fixture
def audio(tmp_path):
    """A PCM WAV of tones separated by pauses, in seconds."

    Written by hand rather than through ffmpeg: the suite must stay fast, and
    the detectors only need honest samples.
    """

    def make(segs, rate=8000):
        p = tmp_path / "clip.wav"
        with wave.open(str(p), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(rate)
            for level, seconds in segs:
                n = int(seconds * rate)
                if level:
                    frames = b"".join(
                        struct.pack("<h", int(12000 * math.sin(2 * math.pi * 500 * i / rate)))
                        for i in range(n)
                    )
                else:
                    frames = b"\x00\x00" * n
                f.writeframes(frames)
        return str(p)

    return make


class TestTheFlagExists:
    def test_plan_accepts_topic_spans(self):
        from vosilence.cli import main

        code = main(["plan", "/nonexistent.mov", "--topic-spans", "/x.json"])
        # Missing media, not an unknown flag: argparse exits 2 on a bad flag.
        assert code in (0, 1)

    def test_the_flag_is_off_by_default(self):
        import argparse

        from vosilence.cli import _add_filler_args

        parser = argparse.ArgumentParser()
        _add_filler_args(parser)
        args = parser.parse_args([])
        assert args.topic_spans is None


class TestTheNextStepCarriesIt:
    """`next.argv` must reproduce the topic cut it describes.

    `_detection_options` answered "which flags did the caller use", and a topic
    span was not one of them, so it was left out. Following the argv re-planned
    the same file without it: a topic cut silently reverted to a silence-only
    plan, every exit code 0, and nothing in the output said it happened.
    """

    def test_the_next_step_keeps_the_topic_spans(self):
        import argparse

        from vosilence.cli import _add_filler_args, _detection_options

        parser = argparse.ArgumentParser()
        _add_filler_args(parser)
        args = parser.parse_args(["--topic-spans", "topics.json"])
        opts = _detection_options(args)
        assert "--topic-spans" in opts and "topics.json" in opts, (
            f"the next step drops the topic span and re-plans: {opts}"
        )

    def test_it_is_omitted_when_absent(self):
        import argparse

        from vosilence.cli import _add_filler_args, _detection_options

        parser = argparse.ArgumentParser()
        _add_filler_args(parser)
        assert _detection_options(parser.parse_args([])) == []

    def test_it_travels_with_the_other_flags(self):
        """Adding it must not displace the flags already carried."""
        import argparse

        from vosilence.cli import _add_filler_args, _detection_options

        parser = argparse.ArgumentParser()
        _add_filler_args(parser)
        opts = _detection_options(parser.parse_args([
            "--topic-spans", "t.json", "--filler-transcript", "t.srt",
        ]))
        assert "--filler-transcript" in opts, opts
        assert "--topic-spans" in opts, opts


class TestTheInversion:
    def test_the_named_spans_survive_and_the_rest_is_cut(self, write):
        """Keep 30-50 of a 100s recording: those 20s survive, 70s is cut."""
        from vosilence.cli import _topic_cuts

        spans = _topic_cuts(write([[30.0, 50.0]]), 100.0, [])

        kept = _complement(spans, 100.0)
        assert kept == [(30.0, 50.0)], (
            f"expected exactly the named span to survive, got {kept}"
        )
        reasons = {r.name for _, _, r, _ in spans}
        assert reasons == {Reason.OBJECTIVE.name}, (
            f"everything outside the topic is editorial, not a silence: {reasons}"
        )

    def test_several_spans_are_all_kept(self, write):
        from vosilence.cli import _topic_cuts

        spans = _topic_cuts(write([[0.0, 20.0], [50.0, 60.0]]), 100.0, [])
        assert _complement(spans, 100.0) == [(0.0, 20.0), (50.0, 60.0)]

    def test_silence_inside_the_topic_is_still_cut_as_silence(self, write):
        """Topic spans decide speech; they do not carry a mute through speech."""
        from vosilence.cli import _topic_cuts

        spans = _topic_cuts(write([[30.0, 50.0]]), 100.0, [(40.0, 42.0)])
        inside = [s for s in spans if s[0] >= 40.0 and s[1] <= 42.0]
        assert inside == [(40.0, 42.0, Reason.SILENCE, Source.SILENCE)], (
            f"the pause inside the topic must be cut as silence: {inside}"
        )

    def test_an_empty_list_would_cut_everything(self, write):
        from vosilence.cli import _topic_cuts

        with pytest.raises(SystemExit):
            _topic_cuts(write([]), 100.0, [])

    def test_a_span_past_the_end_is_clamped_not_refused(self, write):
        from vosilence.cli import _topic_cuts

        spans = _topic_cuts(write([[90.0, 500.0]]), 100.0, [])
        assert _complement(spans, 100.0) == [(90.0, 100.0)]


class TestReachingThePlan:
    """The routing defect: topic spans fell through to the silent plan.

    `_build` sent only filler cuts through `_plan_with_filler`, so a topic span
    produced a plan of silences and nothing else, and the agent's request was
    ignored without a word. Guards in `_topic_cuts` cannot catch this, so it is
    run through the real command.
    """

    def test_the_named_span_reaches_the_plan(self, tmp_path, audio, write):
        """Keep the second of three excerpts; the first and last must be cut.
        """
        from vosilence.cli import main

        clip = audio([(True, 4.0), (False, 1.0), (True, 4.0), (False, 1.0),
                      (True, 4.0)])
        out = tmp_path / "topic.json"
        code = main([
            "plan", clip, "--topic-spans", write([[5.0, 9.0]]),
            "-o", str(out), "--json",
        ])

        assert code == 0, "the command refused: see stderr"
        plan = json.loads(out.read_text(encoding="utf-8"))
        reasons = {s["reason"] for s in plan["segments"] if s["action"] == "cut"}
        assert "objective" in reasons, (
            "topic spans never reached the plan: every cut was a silence, so "
            "the named topic was ignored. "
            f"reasons={sorted(reasons)}"
        )

    def test_the_named_span_is_what_survives(self, tmp_path, audio, write):
        from vosilence.cli import main

        clip = audio([(True, 4.0), (False, 1.0), (True, 4.0), (False, 1.0),
                      (True, 4.0)])
        out = tmp_path / "topic2.json"
        main(["plan", clip, "--topic-spans", write([[5.0, 9.0]]),
              "-o", str(out), "--json"])
        plan = json.loads(out.read_text(encoding="utf-8"))
        kept = [s for s in plan["segments"] if s["action"] == "keep"]
        starts = [round(s["start"]) for s in kept if s["end"] - s["start"] > 1]
        assert starts and all(4 <= s <= 9 for s in starts), (
            f"the kept excerpts are not the named topic: {starts}"
        )


class TestTheDefects:
    def test_an_inverted_span_is_refused(self, write):
        """`(30, 20)` must not silently keep the opposite region."""
        from vosilence.cli import _topic_cuts

        with pytest.raises(SystemExit):
            _topic_cuts(write([[30.0, 20.0]]), 100.0, [])

    def test_a_negative_start_is_refused(self, write):
        from vosilence.cli import _topic_cuts

        with pytest.raises(SystemExit):
            _topic_cuts(write([[-5.0, 20.0]]), 100.0, [])

    def test_a_span_starting_past_the_media_is_refused(self, write):
        from vosilence.cli import _topic_cuts

        with pytest.raises(SystemExit):
            _topic_cuts(write([[200.0, 300.0]]), 100.0, [])

    def test_a_malformed_entry_names_itself(self, write):
        """A raw unpacking error gives the agent no way to find the entry."""
        from vosilence.cli import _topic_cuts

        with pytest.raises(SystemExit):
            _topic_cuts(write([[30.0]]), 100.0, [])


def _complement(spans, total):
    """Which seconds survive: the parts of [0, total] no cut covers."""
    kept, cursor = [], 0.0
    for start, end, _, _ in sorted(spans):
        if start > cursor + 1e-6:
            kept.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < total - 1e-6:
        kept.append((cursor, total))
    return kept
