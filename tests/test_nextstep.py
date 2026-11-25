"""An agent can run the whole pipeline from `--json` alone.

The objective's requirement is that the agent knows "when it needs to do work,
and how". Before this, the chain `detect -> plan -> cut` existed only in the
runbook, and no output said which step the caller was on.
"""

import json

import pytest

from vosilence import nextstep


class TestEveryStepNamesARealCommand:
    """A next step that cannot be run is prose, not a next step."""

    def _commands(self, block):
        return [c["argv"] for c in block["commands"]]

    def test_after_plan_offers_cut_and_render(self):
        block = nextstep.after_plan("cutplan.json", "x.mov")
        argv = self._commands(block)
        assert ["vosilence", "cut", "cutplan.json"] in argv
        assert any("render" in c for c in argv)
        # B-roll is offered only when the plan came from a file, so the caller
        # does not get told to overlay media it cannot locate.
        assert any(a[1] == "broll" for a in argv)

    def test_after_detect_offers_plan_and_resolve(self):
        block = nextstep.after_detect("x.mov")
        argv = self._commands(block)
        assert any(a[1] == "plan" for a in argv)
        assert any(a[1] == "resolve" for a in argv)
        # The suggested plan path matches what `plan` will actually write.
        plan = next(a for a in argv if a[1] == "plan")
        assert plan[plan.index("-o") + 1] == "cutplan.json"

    def test_a_failed_cut_points_at_doctor_not_at_the_next_stage(self):
        """The next step after a failure is diagnosis, not continuation.

        A caller that chains blindly after a failed cut would render a timeline
        that was never cut.
        """
        block = nextstep.after_cut("cutplan.json", verified=False)
        assert block["verified"] is False
        argv = self._commands(block)
        assert all(a[1] == "doctor" for a in argv)
        assert all(a[1] != "render" for a in argv)

    def test_a_clean_cut_offers_broll_and_render(self):
        block = nextstep.after_cut("cutplan.json", verified=True)
        argv = self._commands(block)
        assert any(a[1] == "broll" for a in argv)
        assert any(a[1] == "render" for a in argv)
        assert all(a[1] != "doctor" for a in argv)

    def test_a_failed_check_points_back_at_detection(self):
        block = nextstep.after_check(False)
        argv = self._commands(block)
        assert argv[0][1] == "detect", (
            "with Resolve down, the useful work is still detection"
        )

    def test_every_step_name_is_declared(self):
        """The step vocabulary is closed, so a caller can switch on it."""
        blocks = [
            nextstep.after_detect("x.mov"),
            nextstep.after_plan("p.json", "x.mov"),
            nextstep.after_cut("p.json", True),
            nextstep.after_render("cut.mov"),
            nextstep.after_broll(True),
            nextstep.after_check(True),
        ]
        for block in blocks:
            assert block["step"] in nextstep.STEPS, block["step"]


class TestTheCommandsCarryAReason:
    def test_every_suggestion_says_why(self):
        blocks = [
            nextstep.after_detect("x.mov"),
            nextstep.after_plan("p.json", "x.mov"),
            nextstep.after_cut("p.json", True),
            nextstep.after_render("cut.mov"),
            nextstep.after_check(False),
        ]
        for block in blocks:
            for command in block["commands"]:
                assert command["why"].strip(), (
                    f"{command['argv']} has no reason, so a caller cannot "
                    "decide whether to run it"
                )


class TestTheJsonOutputCarriesNext:
    def test_a_plan_payload_round_trips_with_its_next_block(self):
        """The shape `plan --json` emits, checked without needing a media file."""
        payload = {
            "plan": "cutplan.json",
            "cuts": 3,
            "next": nextstep.after_plan("cutplan.json", "x.mov"),
        }
        assert json.loads(json.dumps(payload))["next"]["step"] == "planned"

    def test_check_json_is_parseable(self):
        from vosilence import cli

        import io
        import contextlib

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli.main(["check", "--json"])
        payload = json.loads(buf.getvalue())
        assert payload["next"]["step"] == "checked"
        assert "ok" in payload
