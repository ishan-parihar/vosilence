"""The `broll` subcommand: cues in, verified overlay out.

Before this, `broll.place_broll` was reachable only from Python. The operator's
request was "adding videos/photos, at certain places for auto-editing", which is
a command, not a library call.
"""

import json

import pytest

from vosilence import cli


@pytest.fixture
def plan_file(tmp_path):
    """A plan with one cut, so the source-to-output mapping is non-trivial."""
    from vosilence.build import plan_from_cuts

    plan = plan_from_cuts([(2.0, 4.0)], 10.0, source_path="x.mov", fps=30)
    p = tmp_path / "cutplan.json"
    p.write_text(json.dumps(plan.to_dict()), encoding="utf-8")
    return p


@pytest.fixture
def cues_file(tmp_path):
    p = tmp_path / "cues.json"
    p.write_text(
        json.dumps([{"media": "/tmp/shot.mov", "at": 1.0, "duration": 2.0}]),
        encoding="utf-8",
    )
    return p


class TestSourceSecondsBecomeOutputFrames:
    def test_a_cue_after_a_cut_shifts_earlier(self):
        """B-roll lands on the cut timeline, so source time must be mapped.

        Multiplying source seconds by the frame rate would put a cue at 5s on a
        frame that, after a 2s cut, holds content from 7s.
        """
        from vosilence.broll import BrollCue, frames_for_cues
        from vosilence.build import plan_from_cuts

        plan = plan_from_cuts([(2.0, 4.0)], 10.0, fps=30)
        before = frames_for_cues([BrollCue("a.mov", 1.0)], plan)
        after = frames_for_cues([BrollCue("a.mov", 5.0)], plan)
        assert before == [30], "before the cut, source and output agree"
        assert after == [90], "5s source is 3s output after a 2s cut"

    def test_a_cue_past_the_source_is_refused(self):
        from vosilence.broll import BrollCue, frames_for_cues
        from vosilence.build import plan_from_cuts
        from vosilence.incut import CutError

        plan = plan_from_cuts([(2.0, 4.0)], 10.0, fps=30)
        with pytest.raises(CutError, match="outside the source media"):
            frames_for_cues([BrollCue("a.mov", 99.0)], plan)


class TestTheCommandFailsLoudly:
    def test_missing_cues_file(self, plan_file, tmp_path, capsys):
        code = cli.main(
            ["broll", str(plan_file), "--cues", str(tmp_path / "nope.json")]
        )
        assert code == 1
        assert "not found" in capsys.readouterr().err

    def test_unreadable_cues_json(self, plan_file, tmp_path, capsys):
        bad = tmp_path / "bad.json"
        bad.write_text("not json", encoding="utf-8")
        code = cli.main(["broll", str(plan_file), "--cues", str(bad)])
        assert code == 1
        assert "not readable JSON" in capsys.readouterr().err

    def test_empty_cue_list(self, plan_file, tmp_path, capsys):
        empty = tmp_path / "empty.json"
        empty.write_text("[]", encoding="utf-8")
        code = cli.main(["broll", str(plan_file), "--cues", str(empty)])
        assert code == 1
        assert "non-empty" in capsys.readouterr().err

    def test_a_cue_missing_its_media_key(self, plan_file, tmp_path, capsys):
        bad = tmp_path / "badcue.json"
        bad.write_text('[{"at": 1.0}]', encoding="utf-8")
        code = cli.main(["broll", str(plan_file), "--cues", str(bad)])
        assert code == 1
        assert "not usable" in capsys.readouterr().err

    def test_an_unreachable_resolve_is_reported_not_swallowed(
        self, plan_file, cues_file, capsys, monkeypatch
    ):
        """A silent no-op here is the exact failure b-roll exists to catch."""
        from vosilence.incut import CutError

        def boom(*_a, **_k):
            raise CutError("Resolve is not reachable")

        monkeypatch.setattr("vosilence.broll.place_broll", boom)
        code = cli.main(["broll", str(plan_file), "--cues", str(cues_file)])
        assert code == 1
        assert "not reachable" in capsys.readouterr().err

    def test_a_failed_verification_exits_nonzero(
        self, plan_file, cues_file, capsys, monkeypatch
    ):
        """`verified` is the exit code, so a partial placement is a failure."""
        from vosilence.broll import BrollResult

        result = BrollResult(timeline_name="T", placed=0)
        result.failed.append("clip did not land")
        monkeypatch.setattr(
            "vosilence.broll.place_broll", lambda *a, **k: result
        )
        code = cli.main(["broll", str(plan_file), "--cues", str(cues_file)])
        assert code == 1

    def test_a_clean_placement_exits_zero(
        self, plan_file, cues_file, monkeypatch
    ):
        from vosilence.broll import BrollResult

        monkeypatch.setattr(
            "vosilence.broll.place_broll",
            lambda *a, **k: BrollResult(timeline_name="T", placed=1),
        )
        assert cli.main(["broll", str(plan_file), "--cues", str(cues_file)]) == 0


class TestPlanLoadingIsShared:
    def test_a_missing_plan_is_one_message(self, tmp_path, capsys):
        """render, cut and broll all read a plan; they must agree on the error."""
        code = cli.main(
            ["broll", str(tmp_path / "nope.json"), "--cues", "/x.json"]
        )
        assert code == 1
        assert "plan file not found" in capsys.readouterr().err
