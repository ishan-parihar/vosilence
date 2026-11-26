"""Filler cuts reachable from the CLI, carrying their own reason.

The gap this closes: `filler.py`, the filler cuts in `build.plan_from_cuts`
and the plan's `Reason.FILLER` all existed, and no command line could reach
any of them. `build_plan` takes no filler argument, so `vosilence plan` could
not emit a plan containing a filler cut.
"""

import json
from pathlib import Path

import pytest

from vosilence.plan import Reason

SRT = """1
00:00:00,200 --> 00:00:00,500
um

2
00:00:03,200 --> 00:00:03,500
uh
"""


@pytest.fixture
def transcript(tmp_path):
    p = tmp_path / "transcript.srt"
    p.write_text(SRT, encoding="utf-8")
    return p


class TestTheFlagExists:
    def test_plan_accepts_a_filler_transcript(self):
        """The flag is the whole point of G1a."""
        from vosilence.cli import main

        code = main(["plan", "/nonexistent.mov",
                     "--filler-transcript", "/x.srt"])
        # It fails on the missing media, not on an unknown flag: argparse
        # exits 2 for an unrecognised flag, and SystemExit/code-vs-exception
        # differ, so assert via the parser instead.
        assert code in (0, 1)

    def test_the_flag_is_off_by_default(self):
        import argparse

        parser = argparse.ArgumentParser()
        from vosilence.cli import _add_filler_args

        _add_filler_args(parser)
        args = parser.parse_args([])
        assert args.filler_transcript is None, (
            "filler cuts must be opt-in: which speech categories are cuts is "
            "the operator's decision"
        )

    def test_extra_words_are_repeatable(self):
        import argparse

        from vosilence.cli import _add_filler_args

        parser = argparse.ArgumentParser()
        _add_filler_args(parser)
        args = parser.parse_args(["--filler-word", "so", "--filler-word", "like"])
        assert args.filler_words == ["so", "like"]


class TestAFillerPlanKeepsItsReasons:
    def test_filler_and_silence_are_distinct(self):
        """A silence cut and a filler cut must not look identical downstream.

        `plan_from_cuts` applies one reason to every cut, which is why
        `plan_from_reasons` exists.
        """
        from vosilence.build import plan_from_reasons
        from vosilence.plan import CutPlan, Source

        plan = plan_from_reasons(
            [(1.0, 1.5, Reason.FILLER, Source.SPEECH),
             (3.0, 4.0, Reason.SILENCE, Source.SILENCE)],
            10.0,
        )
        reasons = {s.reason for s in plan.segments if s.is_cut} if False else {
            s.reason for s in plan.segments if s.action.value == "cut"
        }
        assert reasons == {Reason.FILLER, Reason.SILENCE}
        # And the round trip survives, because that is what the CLI reads back.
        restored = CutPlan.from_dict(json.loads(json.dumps(plan.to_dict())))
        assert {s.reason for s in restored.segments} == reasons

    def test_overlapping_filler_inside_silence_merges(self):
        """A long pause containing \"um\" is both, and must be cut once.

        Cutting the same audio twice is a zero-frame sliver that breaks the
        tiling guarantee, and `plan_from_reasons` rejects it.
        """
        from vosilence.cli import _merge_cut_spans
        from vosilence.plan import Source

        merged = _merge_cut_spans(
            [(1.5, 2.5, Reason.SILENCE, Source.SILENCE),
             (1.6, 2.0, Reason.FILLER, Source.SPEECH)]
        )
        assert len(merged) == 1
        start, end, reason, source = merged[0]
        assert (start, end) == (1.5, 2.5)
        assert reason is Reason.FILLER, "the audible thing wins the label"
        assert source is Source.SPEECH


def _write_transcript(tmp_path, start, end):
    """A one-cue SRT holding a filler word at the given seconds."""
    p = Path(tmp_path) / f"filler_{start}_{end}.srt"
    p.write_text(
        "1\n"
        f"{_stamp(start)} --> {_stamp(end)}\n"
        "um\n",
        encoding="utf-8",
    )
    return str(p)


def _stamp(seconds):
    ms = int(seconds * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    sec, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"


class TestProtectionBeatsFiller:
    """A protected range must stop a filler word as well as a silence.

    `refine_intervals` honours it, and `_filler_cuts` reads the transcript with
    no knowledge of it, so a filler inside a protected range was cut while the
    silence either side of it was kept. Measured before this: ranges of 25-35s
    and fillers at 10s and 30s produced cuts at both, losing the one the
    operator had explicitly protected.
    """

    def test_a_filler_inside_a_protected_range_is_kept(self, tmp_path):
        import argparse

        from vosilence.cli import _filler_cuts
        from vosilence.config import Profile

        srt = _write_transcript(tmp_path, 4.0, 240.0)
        args = argparse.Namespace(
            filler_transcript=srt, filler_words=None
        )
        profile = Profile(
            name="p", min_silence_sec=0.5, padding_sec=0.3,
            protected_ranges=[(200.0, 300.0)],
        )
        cuts = _filler_cuts(args, None, profile)
        assert not cuts, (
            f"a filler inside a protected range was cut: {cuts}"
        )

    def test_a_filler_outside_protection_is_still_cut(self, tmp_path):
        import argparse

        from vosilence.cli import _filler_cuts
        from vosilence.config import Profile

        srt = _write_transcript(tmp_path, 4.0, 60.0)
        args = argparse.Namespace(filler_transcript=srt, filler_words=None)
        profile = Profile(
            name="p", min_silence_sec=0.5, padding_sec=0.3,
            protected_ranges=[(200.0, 300.0)],
        )
        assert _filler_cuts(args, None, profile), (
            "protection must not swallow a filler outside its ranges"
        )

    def test_a_partial_overlap_is_also_protected(self, tmp_path):
        """A range that touches half the word still covers it: protect all."""
        import argparse

        from vosilence.cli import _filler_cuts
        from vosilence.config import Profile

        srt = _write_transcript(tmp_path, 240.0, 240.3)
        args = argparse.Namespace(filler_transcript=srt, filler_words=None)
        profile = Profile(
            name="p", min_silence_sec=0.5, padding_sec=0.3,
            protected_ranges=[(240.2, 300.0)],
        )
        assert not _filler_cuts(args, None, profile)
