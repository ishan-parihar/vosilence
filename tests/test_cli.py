"""CLI smoke tests for vosilence.

These drive the real entry point through ``main(argv)`` and through a
subprocess, rather than calling the command functions directly.

Why this shape: the audit's lesson was that a function can be correct in
isolation while the wiring that reaches it is wrong. ``--fps`` was parsed and
never read; ``cmd_resolve`` was a two-line alias that mutated its argument.
Neither is visible to a test that calls ``cmd_detect`` with a hand-built
Namespace. Driving argparse itself is what proves the flags reach the code.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from vosilence.cli import main

SRC = str(Path(__file__).resolve().parent.parent / "src")


def _make_wav(silence_start: float, silence_end: float, total: float = 12.0) -> str:
    """Generate a wav with a known silence gap using ffmpeg."""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        path = f.name

    tone_a = silence_start
    gap = silence_end - silence_start
    tone_b = total - silence_end

    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"sine=frequency=1000:duration={tone_a}:sample_rate=44100",
            "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=mono,atrim=duration={gap}",
            "-f", "lavfi", "-i", f"sine=frequency=1000:duration={tone_b}:sample_rate=44100",
            "-filter_complex", "[0:a][1:a][2:a]concat=n=3:v=0:a=1[out]",
            "-map", "[out]", path,
        ],
        capture_output=True,
        timeout=60,
        check=False,
    )
    return path


class TestHelpAndDispatch:
    """Argument parsing and subcommand dispatch."""

    def test_no_args_prints_help_and_exits_zero(self):
        """With no subcommand we print help rather than traceback."""
        assert main([]) == 0

    def test_help_flag_exits_zero(self, capsys):
        with pytest.raises(SystemExit) as exc:
            main(["--help"])
        assert exc.value.code == 0

    def test_detect_requires_file_argument(self):
        """`detect` with no file is a usage error (exit 2 from argparse)."""
        with pytest.raises(SystemExit) as exc:
            main(["detect"])
        assert exc.value.code == 2

    def test_check_is_a_real_subcommand(self, capsys):
        """`check` runs and reports availability without throwing."""
        code = main(["check"])
        out = capsys.readouterr().out
        assert code in (0, 1)
        assert out.strip()  # always says something


class TestCheckSubcommand:
    """`vosilence check` is the status surface an operator reads first."""

    def test_check_reports_resolve_state_without_throwing(self, capsys):
        """Exit code agrees with what stdout says: OK -> 0, ERR -> 1.

        Named explicitly rather than reached through dispatch alone, so a
        refactor that deletes cmd_check fails here instead of quietly
        dropping the only status command in the tool.
        """
        import argparse

        from vosilence.cli import cmd_check
        from vosilence.resolve import check_resolve_available

        available, _ = check_resolve_available()
        code = cmd_check(argparse.Namespace(command="check"))
        out = capsys.readouterr().out

        assert code == (0 if available else 1)
        assert out.startswith("OK" if available else "ERR"), out

    def test_check_output_is_one_line(self, capsys):
        import argparse

        from vosilence.cli import cmd_check

        cmd_check(argparse.Namespace(command="check"))
        out = capsys.readouterr().out
        assert out.count("\n") == 1, f"expected one line, got {out!r}"


class TestDetectOutput:
    """`detect` produces the advertised output shapes."""

    def test_json_output_is_valid_json_with_expected_keys(self, capsys):
        path = _make_wav(3.0, 7.0)
        try:
            code = main(["detect", path, "--json", "--min-silence", "1.0"])
            assert code == 0
            data = json.loads(capsys.readouterr().out)
            for key in ("duration", "silences", "kept", "cut_seconds", "new_duration"):
                assert key in data, f"missing key: {key}"
            assert data["duration"] > 11.0
            assert len(data["silences"]) >= 1
        finally:
            os.unlink(path)

    def test_table_output_names_the_plan(self, capsys):
        path = _make_wav(3.0, 7.0)
        try:
            code = main(["detect", path, "--min-silence", "1.0"])
            assert code == 0
            out = capsys.readouterr().out
            assert "Cut plan" in out
            assert "Silence to cut" in out
        finally:
            os.unlink(path)

    def test_missing_file_reports_error_not_traceback(self, capsys):
        code = main(["detect", "/nonexistent/nope.mov"])
        assert code == 1
        err = capsys.readouterr().err
        assert "Error" in err
        assert "Traceback" not in err


class TestReservedProfile:
    """The interview profile is reserved and must refuse, not half-work."""

    def test_interview_profile_is_refused_with_a_clear_message(self, capsys):
        path = _make_wav(3.0, 7.0)
        try:
            code = main(["detect", path, "--profile", "interview"])
            assert code == 1
            err = capsys.readouterr().err
            assert "reserved" in err.lower()
        finally:
            os.unlink(path)

    def test_unknown_profile_names_the_alternatives(self, capsys):
        path = _make_wav(3.0, 7.0)
        try:
            code = main(["detect", path, "--profile", "banana"])
            assert code == 1
            err = capsys.readouterr().err
            assert "banana" in err
        finally:
            os.unlink(path)


class TestThresholdOverrides:
    """CLI flags must actually change detection, not just parse."""

    def test_min_silence_changes_the_cut_count(self, capsys):
        """A high min-silence cuts fewer regions than a low one.

        This is the assertion that catches "flag parsed but ignored": if
        --min-silence never reached detect_silence, both runs would agree.
        """
        path = _make_wav(3.0, 7.0)
        try:
            main(["detect", path, "--json", "--min-silence", "0.3"])
            loose = json.loads(capsys.readouterr().out)

            main(["detect", path, "--json", "--min-silence", "8.0"])
            strict = json.loads(capsys.readouterr().out)

            assert len(strict["silences"]) < len(loose["silences"]), (
                "--min-silence did not affect detection: "
                f"{len(loose['silences'])} vs {len(strict['silences'])}"
            )
        finally:
            os.unlink(path)

    def test_padding_shrinks_the_cut(self, capsys):
        """More padding must never increase the amount cut."""
        path = _make_wav(3.0, 7.0)
        try:
            main(["detect", path, "--json", "--min-silence", "1.0", "--padding", "0.1"])
            tight = json.loads(capsys.readouterr().out)

            main(["detect", path, "--json", "--min-silence", "1.0", "--padding", "1.0"])
            loose = json.loads(capsys.readouterr().out)

            assert loose["cut_seconds"] <= tight["cut_seconds"], (
                "padding did not shrink the cut: "
                f"{tight['cut_seconds']} vs {loose['cut_seconds']}"
            )
        finally:
            os.unlink(path)


class TestSubprocessEntryPoint:
    """The module is runnable as `python -m vosilence.cli`.

    This catches import-time breakage that in-process tests mask, because
    importing the module once leaves a broken dependency already loaded.
    """

    def test_module_runs_as_a_subprocess(self):
        env = dict(os.environ, PYTHONPATH=SRC)
        result = subprocess.run(
            [sys.executable, "-m", "vosilence.cli", "check"],
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
        )
        assert result.returncode in (0, 1)
        assert result.stdout.strip()
        assert "Traceback" not in result.stderr

    def test_subprocess_json_detect(self):
        path = _make_wav(3.0, 7.0)
        try:
            env = dict(os.environ, PYTHONPATH=SRC)
            result = subprocess.run(
                [
                    sys.executable, "-m", "vosilence.cli", "detect", path,
                    "--json", "--min-silence", "1.0",
                ],
                capture_output=True,
                text=True,
                env=env,
                timeout=180,
            )
            assert result.returncode == 0, result.stderr
            data = json.loads(result.stdout)
            assert data["duration"] > 11.0
        finally:
            os.unlink(path)


class TestResolveCutsTheActiveTimeline:
    """`resolve` must drive the in-place edit, not build a timeline.

    The old path imported the media and built a new timeline, which made that
    timeline current and left the operator looking at an uncut one. These
    tests pin the route: detect, then `cut_active_timeline` on the live one.
    """

    def test_cut_flags_reach_the_cut_layer(self, monkeypatch):
        seen = {}

        class FakeResult:
            timeline_name = "my_timeline"
            markers_added = 0
            markers_expected = 0
            verified = True

        def fake_cut(plan, markers=None, replace=False):
            seen["markers"] = markers
            seen["replace"] = replace
            return FakeResult()

        monkeypatch.setattr(
            "vosilence.incut.cut_active_timeline", fake_cut
        )
        path = _make_wav(3.0, 7.0)
        try:
            assert main(["resolve", path, "--replace"]) == 0
        finally:
            os.unlink(path)

        assert seen["replace"] is True, "--replace did not reach the cut layer"
        assert seen["markers"] is not None, "markers were not computed"

    def test_markers_can_be_switched_off(self, monkeypatch):
        seen = {}

        class FakeResult:
            timeline_name = "t"
            markers_added = 0
            markers_expected = 0
            verified = True

        monkeypatch.setattr(
            "vosilence.incut.cut_active_timeline",
            lambda plan, markers=None, replace=False: (
                seen.__setitem__("markers", markers) or FakeResult()
            ),
        )
        path = _make_wav(3.0, 7.0)
        try:
            assert main(["resolve", path, "--no-markers"]) == 0
        finally:
            os.unlink(path)

        assert seen["markers"] is None, "--no-markers still sent markers"

    def test_a_cut_error_is_reported_not_raised(self, monkeypatch):
        from vosilence.incut import CutError

        def boom(plan, markers=None, replace=False):
            raise CutError("timeline is locked")

        monkeypatch.setattr("vosilence.incut.cut_active_timeline", boom)
        path = _make_wav(3.0, 7.0)
        try:
            assert main(["resolve", path]) == 1
        finally:
            os.unlink(path)

    def test_marker_frames_land_inside_the_cut_timeline(self):
        """The output markers must fit the timeline the cut produces.

        This is the invariant the source-time break violated, stated directly
        on a plan: every marker frame, once lifted onto the timeline start,
        must sit at or before the plan's own output frame count.
        """
        from vosilence.build import build_plan
        from vosilence.detect import Interval, Intervals
        from vosilence.export import markers_from_output_plan

        intervals = Intervals(
            [
                Interval(0.0, 4.0, is_silent=False),
                Interval(4.0, 7.0, is_silent=True),
                Interval(7.0, 12.0, is_silent=False),
            ]
        )
        plan = build_plan(intervals)
        markers = markers_from_output_plan(plan)
        assert markers, "a plan with cuts should produce markers"

        total = sum(
            end - start
            for start, end in [
                (round(s.start * plan.fps), round(s.end * plan.fps))
                for s in plan.keeps
            ]
        )
        for marker in markers:
            assert 0 <= marker["frame_id"] <= total, (
                f"marker at {marker['frame_id']} falls outside the "
                f"{total}-frame output timeline"
            )


    def test_builds_no_new_timeline(self):
        """Neither edit command may create a timeline.

        `CreateTimelineFromClips` makes the new timeline current, so calling it
        from the edit path steals the operator away from the timeline they were
        reviewing and leaves an uncut one behind. The function still exists for
        the live tests that exercise it directly; what must not happen is the
        edit commands reaching it.
        """
        import inspect

        import vosilence.cli as cli

        for name in ("cmd_resolve", "cmd_cut"):
            source = inspect.getsource(getattr(cli, name))
            assert "create_timeline" not in source, (
                f"{name} reaches a timeline-building call, which would make "
                "that timeline current"
            )
            assert "CreateTimelineFromClips" not in source


class TestDetectStaysReadOnly:
    """`detect` reports a plan and touches nothing without --resolve."""

    def test_detect_does_not_reach_resolve(self, monkeypatch):
        def boom(*a, **k):
            raise AssertionError("detect called the cut layer")

        monkeypatch.setattr("vosilence.incut.cut_active_timeline", boom)
        path = _make_wav(3.0, 7.0)
        try:
            assert main(["detect", path]) == 0
        finally:
            os.unlink(path)


def _tiny_wav(tmp_path) -> str:
    """A short PCM WAV, written by hand so detection has honest samples."""
    import math
    import struct
    import wave

    path = tmp_path / "tiny.wav"
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(8000)
        for level, seconds in ((True, 1.0), (False, 1.0), (True, 1.0)):
            n = int(seconds * 8000)
            if level:
                frames = b"".join(
                    struct.pack("<h", int(12000 * math.sin(2 * math.pi * 500 * i / 8000)))
                    for i in range(n)
                )
            else:
                frames = b"\x00\x00" * n
            f.writeframes(frames)
    return str(path)


class TestNoTracebackOnUnwritableOutput:
    """AGENT_INTERFACE.md: exit non-zero with the reason, print no traceback.

    Every write path handled `FileNotFoundError` on the read side only, so an
    unwritable output printed a `PermissionError` traceback and exited 1. Four
    commands did this, and the traceback is the one thing the contract forbids:
    a caller parsing stderr gets a stack rather than a reason.
    """

    def test_plan_reports_the_reason_not_the_traceback(self, capsys, tmp_path):
        code = main(["plan", str(_tiny_wav(tmp_path)),
                     "--output", "/root/definitely/not/writable.json"])
        err = capsys.readouterr().err
        assert code != 0
        assert "Traceback" not in err, err
        assert "cannot write" in err, err

    def test_render_reports_the_reason_not_the_traceback(self, capsys, tmp_path):
        code = main([
            "render", str(self._plan(tmp_path)),
            "-o", "/root/definitely/not/writable.mov",
        ])
        err = capsys.readouterr().err
        assert code != 0
        assert "Traceback" not in err, err
        assert "cannot write" in err, err

    def test_broll_reports_an_unreadable_cues_file(self, capsys, tmp_path):
        code = main(["broll", str(self._plan(tmp_path)), "--cues", "/root"])
        err = capsys.readouterr().err
        assert code != 0
        assert "Traceback" not in err, err
        assert "cannot read cues" in err, err

    def _plan(self, tmp_path) -> str:
        from vosilence.build import plan_from_cuts

        src = tmp_path / "src.wav"
        src.write_bytes(b"\x00" * 16)
        path = tmp_path / "plan.json"
        plan = plan_from_cuts([], 10.0, source_path=str(src), fps=30)
        path.write_text(json.dumps(plan.to_dict()), encoding="utf-8")
        return str(path)


class TestUnsilence:
    """`unsilence` is detect+plan+render in one command, Resolve nowhere.

    The assertions that matter: it writes a verified file by default (the
    derived `<stem>-unsilenced` path), honours `-o`, and its dry run writes
    nothing. A regression that dropped detection or skipped verification
    would still exit 0, so the file itself is probed.
    """

    def test_renders_a_verified_file_next_to_the_input(self, capsys, tmp_path):
        src = _tiny_wav(tmp_path)
        code = main(["unsilence", src, "--min-silence", "0.5"])
        out = capsys.readouterr().out
        expected = Path(src).with_name("tiny-unsilenced.mov")
        assert code == 0
        assert expected.exists()
        assert "verified: True" in out

    def test_output_flag_redirects_the_render(self, capsys, tmp_path):
        src = _tiny_wav(tmp_path)
        out_path = tmp_path / "elsewhere.mp4"
        code = main(["unsilence", src, "--min-silence", "0.5",
                     "-o", str(out_path)])
        assert code == 0
        assert out_path.exists()

    def test_dry_run_writes_nothing(self, capsys, tmp_path):
        src = _tiny_wav(tmp_path)
        code = main(["unsilence", src, "--min-silence", "0.5", "--dry-run"])
        out = capsys.readouterr().out
        assert code == 0
        assert "would render" in out
        assert not (tmp_path / "tiny-unsilenced.mov").exists()

    def test_plan_out_writes_the_plan(self, capsys, tmp_path):
        src = _tiny_wav(tmp_path)
        plan_path = tmp_path / "plan.json"
        code = main(["unsilence", src, "--min-silence", "0.5",
                     "--plan-out", str(plan_path)])
        assert code == 0
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        assert plan["source_path"] == src

    def test_unwritable_output_reports_reason_not_traceback(self, capsys, tmp_path):
        code = main(["unsilence", _tiny_wav(tmp_path), "--min-silence", "0.5",
                     "-o", "/root/definitely/not/writable.mov"])
        err = capsys.readouterr().err
        assert code != 0
        assert "Traceback" not in err, err
        assert "cannot write" in err, err
