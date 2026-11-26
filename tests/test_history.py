"""The run history: the investigation that makes a failure recoverable.

A `cut` left the operator with a timeline, some markers and a stderr line.
Nothing said which plan produced it or when, so half an hour later "which plan
made this" was unanswerable, and the diagnostics the cut already knew -- skipped
guards, destroyed markers, the pre-clear snapshot -- had nowhere to be read.

This is not undo. The Resolve API has `MediaPool.DeleteTimelines` and nothing
that duplicates one, so a true backup timeline is not available through this
bridge. It is one JSON line per run, appended, so the record outlives the
process that wrote it.
"""

import json

from vosilence.history import RunRecord, append, history_path, read


class TestTheRecord:
    def test_it_answers_which_plan_and_when(self, tmp_path):
        record = RunRecord(
            command="cut",
            plan_path="/tmp/cutplan.json",
            timeline="Main",
            verified=True,
            span_frames=117116,
            expected_frames=117116,
        )
        stored = read(_append(tmp_path, record))[0]

        assert stored["plan_path"] == "/tmp/cutplan.json"
        assert stored["timeline"] == "Main"
        assert stored["verified"] is True
        # A span that matches is what a later investigation needs, so the pair
        # is written rather than only the live one.
        assert stored["span_frames"] == stored["expected_frames"]
        assert stored["iso"], "a timestamp a human can read, not only a float"

    def test_it_appends_rather_than_overwrites(self, tmp_path):
        """The whole point: the record outlives the run that wrote it."""
        path = tmp_path / "history.jsonl"
        for i in range(3):
            append(RunRecord(command=f"cut {i}"), path=path)
        records = read(path)
        assert [r["command"] for r in records] == [
            "cut 0", "cut 1", "cut 2"
        ], "each run must appear exactly once, in order"

    def test_a_missing_history_is_empty_not_an_error(self, tmp_path):
        assert read(tmp_path / "never-written.jsonl") == []

    def test_a_truncated_last_line_is_skipped(self, tmp_path):
        """What a killed process leaves, and the record most likely wanted."""
        path = tmp_path / "history.jsonl"
        path.write_text(
            json.dumps({"command": "good one"}) + "\n" + '{"command": "tr',
            encoding="utf-8",
        )
        assert [r["command"] for r in read(path)] == ["good one"]


class TestItMustNotFailTheRun:
    def test_an_unwritable_history_warns_and_returns_false(self, tmp_path, capsys):
        blocked = tmp_path / "a-file-not-a-dir"
        blocked.write_text("x", encoding="utf-8")
        target = blocked / "history.jsonl"

        assert append(RunRecord(command="cut"), path=target) is False
        err = capsys.readouterr().err
        assert "Warning" in err and str(target) in err, err

    def test_the_warning_is_never_silent(self, tmp_path, capsys):
        """Silent failure is worse: the operator should know to look elsewhere."""
        blocked = tmp_path / "a-file-not-a-dir"
        blocked.write_text("x", encoding="utf-8")
        append(RunRecord(command="cut"), path=blocked / "history.jsonl")
        assert capsys.readouterr().err.strip() != ""


class TestTheLocation:
    def test_it_is_a_single_well_known_path(self, monkeypatch, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        assert history_path() == tmp_path / ".vosilence" / "history.jsonl"


def _append(tmp_path, record):
    path = tmp_path / "history.jsonl"
    append(record, path=path)
    return path


class TestTheDestroyedContents:
    """The pre-clear manifest was computed and thrown away.

    `cut_active_timeline` takes a snapshot immediately before it clears the
    timeline, because the Resolve API has no undo and a failure after the clear
    leaves nothing to rebuild from. It was used for the error message and then
    dropped, so `CutResult.previous_timeline` -- the field that promised to
    carry it -- was always null on a success and absent on a failure, which is
    the one case that wanted it.
    """

    def test_a_successful_run_records_what_it_destroyed(self, tmp_path):
        record = RunRecord(
            command="cut",
            timeline="Main",
            verified=True,
            previous_contents=[
                "    video: /tmp/a.mov [0, 2500)",
                "    audio: /tmp/a.mov [0, 2500)",
            ],
        )
        stored = read(_append(tmp_path, record))[0]

        assert stored["previous_contents"], (
            "a successful run wiped the timeline and said nothing about what "
            "was there; only the failed case needs that, and that is the one "
            "an operator investigates"
        )
        assert "/tmp/a.mov" in stored["previous_contents"][0]

    def test_a_run_that_destroyed_nothing_records_that(self, tmp_path):
        record = RunRecord(command="cut", verified=True, previous_contents=[])
        stored = read(_append(tmp_path, record))[0]
        assert stored["previous_contents"] == [], (
            "an empty manifest is not the same as a missing field: it says "
            "the timeline held nothing, which is the timeline just built"
        )
