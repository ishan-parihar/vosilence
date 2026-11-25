"""`vosilence doctor` answers every environment question at once.

Before this, `check` answered one (is Resolve up) and everything else -- ffmpeg
on PATH, a plan that parses, a timeline that verifies, a transcript that parses
-- had to be discovered by running the command that needs it and reading the
traceback.
"""

import json

from vosilence import doctor


class TestChecksReportRatherThanRaise:
    def test_a_missing_plan_is_a_failed_check_not_an_exception(self, tmp_path):
        check = doctor.check_plan(tmp_path / "nope.json")
        assert check.ok is False
        assert "does not exist" in check.detail
        assert check.remedy, "a failure without a remedy is not actionable"

    def test_a_corrupt_plan_names_the_problem(self, tmp_path):
        bad = tmp_path / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        check = doctor.check_plan(bad)
        assert check.ok is False
        assert check.remedy

    def test_a_missing_transcript_is_reported(self, tmp_path):
        check = doctor.check_transcript(tmp_path / "nope.srt")
        assert check.ok is False

    def test_no_transcript_is_not_a_failure(self):
        """Filler cuts are opt-in, so not asking is not a broken install."""
        check = doctor.check_transcript(None)
        assert check.ok is True
        assert check.required is False

    def test_a_bad_transcript_names_the_cause(self, tmp_path):
        bad = tmp_path / "bad.srt"
        bad.write_text("this is not srt at all\n", encoding="utf-8")
        check = doctor.check_transcript(bad)
        assert check.ok is False


class TestTheVerdictOnlyCountsRequiredChecks:
    def test_an_optional_failure_does_not_fail_the_report(self):
        report = doctor.Report(
            checks=[
                doctor.Check("ffmpeg", True, "ok"),
                doctor.Check("plan", False, "missing", required=False),
            ]
        )
        assert report.ok is True, "a missing optional plan is a limitation"

    def test_a_required_failure_fails_the_report(self):
        report = doctor.Report(
            checks=[
                doctor.Check("ffmpeg", True, "ok"),
                doctor.Check("resolve", False, "down"),
            ]
        )
        assert report.ok is False
        assert report.to_dict()["failed"] == ["resolve"]


class TestTheCommand:
    def test_json_output_names_every_failure(self, monkeypatch, capsys):
        """The payload names the failure, whatever the real environment is.

        This test used to assume Resolve was down. Resolve is up on the dev
        host, so the assertion inverted and the test failed for the wrong
        reason. Pinning the environment is the only way it means anything.
        """
        from vosilence import cli

        monkeypatch.setattr(
            "vosilence.doctor.check_resolve",
            lambda: doctor.Check("resolve", False, "down", "start Resolve"),
        )
        assert cli.main(["doctor", "--json", "--no-timeline"]) == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload["ok"] is False
        assert "resolve" in payload["failed"]
        assert payload["next"]["step"] == "checked"

    def test_a_healthy_environment_exits_zero(self, monkeypatch, capsys):
        from vosilence import cli

        monkeypatch.setattr(
            "vosilence.doctor.check_resolve",
            lambda: doctor.Check("resolve", True, "up"),
        )
        assert cli.main(["doctor", "--no-timeline"]) == 0
        assert "OK" in capsys.readouterr().out

    def test_a_broken_environment_exits_nonzero(self, monkeypatch, capsys):
        from vosilence import cli

        monkeypatch.setattr(
            "vosilence.doctor.check_resolve",
            lambda: doctor.Check("resolve", False, "down"),
        )
        assert cli.main(["doctor", "--no-timeline"]) == 1

    def test_the_plan_check_runs_when_asked(self, tmp_path, capsys):
        from vosilence import cli
        from vosilence.build import plan_from_cuts

        plan = plan_from_cuts([(1.0, 2.0)], 10.0)
        p = tmp_path / "cutplan.json"
        p.write_text(json.dumps(plan.to_dict()), encoding="utf-8")

        cli.main(["doctor", "--json", "--no-timeline", "--plan", str(p)])
        payload = json.loads(capsys.readouterr().out)
        names = {c["name"] for c in payload["checks"]}
        assert "plan" in names, "the plan was not checked"

    def test_a_bad_plan_is_reported_not_raised(self, tmp_path, capsys):
        from vosilence import cli

        bad = tmp_path / "bad.json"
        bad.write_text("{oops", encoding="utf-8")
        cli.main(["doctor", "--json", "--no-timeline", "--plan", str(bad)])
        payload = json.loads(capsys.readouterr().out)
        plan_check = next(c for c in payload["checks"] if c["name"] == "plan")
        assert plan_check["ok"] is False
