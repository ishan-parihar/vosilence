"""An agent can complete the chain from `--json` alone.

This is the operationalization claim, stated as a test rather than a hope. The
driver below is the same one used against the live 72-minute sample: it reads
`next.commands[].argv` and runs it, with no runbook and no source reading.

Two defects were found this way and would not have been found otherwise:
a suggested `plan` argv without `--json` made step 2 go quiet, and a suggested
`broll` argv naming a cues file that did not exist stopped the chain dead.
"""

import argparse
import json
import subprocess
import sys

import pytest


def _run(argv, cwd):
    return subprocess.run(
        argv, cwd=cwd, capture_output=True, text=True, timeout=120
    )


def _chain(monkeypatch, tmp_path, media):
    """Drive detect -> plan using only the argv each step suggests."""
    monkeypatch.chdir(tmp_path)
    seen = []

    first = _run(
        [sys.executable, "-m", "vosilence.cli", "detect", media,
         "--min-silence", "0.5", "--json"],
        cwd=tmp_path,
    )
    assert first.returncode == 0, first.stderr
    payload = json.loads(first.stdout)
    seen.append(payload["next"]["step"])

    # Stop before the steps that need a live Resolve timeline: this test is
    # about the argv being runnable and readable, not about the edit landing.
    needs_resolve = {"cut", "resolve", "broll"}
    for _ in range(3):
        commands = payload["next"]["commands"]
        if not commands or commands[0]["argv"][1] in needs_resolve:
            break
        argv = commands[0]["argv"]
        # The suggested argv must be runnable as-is, and must stay readable.
        assert "--json" in argv, (
            f"suggested argv drops --json, so the next step goes quiet: {argv}"
        )
        result = _run(argv, cwd=tmp_path)
        assert result.returncode == 0, (
            f"suggested argv failed: {argv}\n{result.stderr[:300]}"
        )
        payload = json.loads(result.stdout)
        seen.append(payload["next"]["step"])

    return seen, payload


class TestTheSuggestedArgvIsRunnable:
    def test_every_suggested_command_carries_json(self, tmp_path, monkeypatch):
        """A hint that drops --json ends the machine-readable chain."""
        from vosilence import nextstep

        monkeypatch.chdir(tmp_path)
        blocks = [
            nextstep.after_detect("x.mov", options=["--min-silence", "0.5"]),
            nextstep.after_plan("p.json", "x.mov"),
            nextstep.after_cut("p.json", True),
            nextstep.after_render("cut.mov"),
            nextstep.after_check(True),
        ]
        for block in blocks:
            for command in block["commands"]:
                if command["argv"][1] in ("cut", "render", "plan", "resolve",
                                          "broll", "detect"):
                    assert "--json" in command["argv"], command["argv"]

    def test_detection_options_ride_along(self):
        """A hint without the caller's flags re-detects with defaults.

        On the 72-minute sample `--min-silence 0.5` gives 211 cuts and the
        default 1.0 gives 105, so dropping the flag silently cuts the wrong
        amount.
        """
        from vosilence import nextstep

        block = nextstep.after_detect(
            "x.mov", options=["--min-silence", "0.5", "--fps", "30"]
        )
        plan_argv = next(
            c["argv"] for c in block["commands"] if c["argv"][1] == "plan"
        )
        assert "--min-silence" in plan_argv and "0.5" in plan_argv
        assert "--fps" in plan_argv

    def test_broll_is_not_suggested_without_cues(self, tmp_path, monkeypatch):
        from vosilence import nextstep

        monkeypatch.chdir(tmp_path)
        block = nextstep.after_cut("p.json", True)
        assert all(c["argv"][1] != "broll" for c in block["commands"]), (
            "offering b-roll with no cues file stops the chain"
        )

    def test_broll_is_suggested_once_cues_exist(self, tmp_path, monkeypatch):
        from vosilence import nextstep

        monkeypatch.chdir(tmp_path)
        (tmp_path / "cues.json").write_text("[]")
        block = nextstep.after_cut("p.json", True)
        assert any(c["argv"][1] == "broll" for c in block["commands"])


class TestTheChainOnRealMedia:
    def test_detect_then_plan_from_json_alone(self, tmp_path, monkeypatch):
        """The first two links, on a real file, driven by argv only."""
        import shutil

        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            pytest.skip("ffmpeg not on PATH")
        media = tmp_path / "m.wav"
        subprocess.run(
            [ffmpeg, "-y", "-f", "lavfi", "-i",
             "sine=frequency=440:duration=1",
             "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:duration=2",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
             "-filter_complex", "[0][1][2]concat=n=3:v=0:a=1",
             str(media)],
            capture_output=True, check=True,
        )
        seen, payload = _chain(monkeypatch, tmp_path, str(media))
        assert seen[0] == "detected"
        assert "planned" in seen
        assert payload["cuts"] >= 1

    def test_words_hint_is_an_actual_command(self):
        """The words -> plan hint must be runnable, not just well-formed.

        Measured: the hint was `vosilence plan --filler-transcript w.srt`, which
        exits 2 because `plan` requires a file positional. An agent following
        next.argv verbatim dead-ends at exactly the step that produced the
        timings.
        """
        from vosilence import nextstep

        block = nextstep.after_words("w.srt", "rec.mov")
        argv = block["commands"][0]["argv"]
        assert argv[:3] == ["vosilence", "plan", "rec.mov"], argv
        assert "--json" in argv
        assert argv.index("rec.mov") < argv.index("--filler-transcript"), (
            "the media must be the positional, not another flag"
        )

    def test_words_hint_never_names_the_transcript_as_media(self):
        """The derived path has no audio argument, so it must not guess one."""
        from vosilence import nextstep

        block = nextstep.after_words("w.srt", "")
        argv = block["commands"][0]["argv"]
        assert "w.srt" not in argv[:3], argv


class TestResolveJsonIsNotSilent:
    """`resolve` declared `--json` and then never read it.

    `nextstep.after_detect` hands an agent `["vosilence", "resolve", file,
    *opts, "--json"]` as the second suggested command, and AGENT_INTERFACE.md
    promises every command that emits `--json` also emits a `next` block. An
    agent following the tool's own suggestion got empty stdout and exit 0.
    """

    def test_resolve_json_emits_parseable_json(self, monkeypatch, capsys, tmp_path):
        """The whole defect, in one assertion: stdout must be JSON."""
        import argparse

        import vosilence.cli as cli
        from vosilence.cli import cmd_resolve
        from vosilence.incut import CutResult

        wav = tmp_path / "a.wav"
        wav.write_bytes(b"\x00" * 16)

        result = CutResult(
            timeline_name="T",
            segments_placed=1,
            video_clips=2,
            audio_clips=2,
            span_frames=60,
            expected_frames=60,
            markers_added=1,
            markers_expected=1,
        )
        # `cmd_resolve` imports these at call time, from their own modules.
        import vosilence.export as export
        import vosilence.incut as incut
        from vosilence.build import plan_from_cuts

        plan = plan_from_cuts([(0.0, 1.0)], 2.0, fps=30)
        monkeypatch.setattr(cli, "_build", lambda a, **k: (plan, None, None))
        monkeypatch.setattr(incut, "cut_active_timeline", lambda *a, **k: result)
        monkeypatch.setattr(
            export, "markers_from_output_plan", lambda *a, **k: []
        )

        args = argparse.Namespace(
            file=str(wav), json=True, fps=30, plan="", no_markers=False,
            replace=False, topic_spans=None, filler_transcript=None,
            filler_words=None, threshold=None, min_silence=None, padding=None,
            profile="speech", config=None,
        )
        assert cmd_resolve(args) == 0
        out = capsys.readouterr().out
        payload = json.loads(out)  # raises if stdout is not JSON
        assert payload["verified"] is True
        assert "next" not in payload, (
            "no plan file exists after a fresh detect, so a next step naming "
            "one hands the agent an argv that fails"
        )


class TestDetectResolveDetectsOnce:
    """`detect --resolve` ran ffmpeg twice for one command.

    `cmd_detect` built the plan to print it, then called `cmd_resolve`, which
    built it again to cut it. Detection is a full `silencedetect` pass over the
    recording -- about 2.3s a minute on this host -- so the 72-minute sample
    paid an extra three minutes for a plan it had already computed. The visible
    symptom was the duplicated "Detecting silence in:" block.
    """

    def _args(self, wav):
        return argparse.Namespace(
            file=str(wav), json=True, fps=30, plan="", no_markers=False,
            replace=False, topic_spans=None, filler_transcript=None,
            filler_words=None, threshold=None, min_silence=None, padding=None,
            profile="speech", config=None,
        )

    def test_one_detection_per_invocation(self, tmp_path, monkeypatch, capsys):
        import vosilence.cli as cli
        import vosilence.export as export
        import vosilence.incut as incut
        from vosilence.build import plan_from_cuts
        from vosilence.incut import CutResult

        wav = tmp_path / "a.wav"
        wav.write_bytes(b"\x00" * 16)

        result = CutResult(
            timeline_name="T",
            segments_placed=1,
            video_clips=2,
            audio_clips=2,
            span_frames=60,
            expected_frames=60,
            markers_added=1,
            markers_expected=1,
        )
        plan = plan_from_cuts([(0.0, 1.0)], 2.0, fps=30)

        builds: list[object] = []
        monkeypatch.setattr(
            cli, "_build",
            lambda a, **k: (builds.append(object) or (plan, None, None)),
        )
        monkeypatch.setattr(
            incut, "cut_active_timeline", lambda *a, **k: result
        )
        monkeypatch.setattr(
            export, "markers_from_output_plan", lambda *a, **k: []
        )

        args = self._args(wav)
        # `detect --resolve`, which is the only path that built twice.
        args.resolve = True
        assert cli.cmd_detect(args) == 0

        assert len(builds) == 1, (
            f"detection ran {len(builds)} times for one command; the plan "
            "cmd_detect computed is the one cmd_resolve must cut from"
        )

        # The banner belongs to the run that detected. `detect --resolve`
        # shares one detection, and `_build` prints it, so it appears exactly
        # once -- the duplicated block was the visible half of the same defect.
        progress = capsys.readouterr().err
        assert progress.count("Detecting silence") <= 1, (
            f"the detection banner appeared {progress.count('Detecting silence')} "
            "times: {progress!r}"
        )
