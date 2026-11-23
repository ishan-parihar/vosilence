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


class TestTimelineNameWiring:
    """`--timeline-name` must reach the Resolve layer, not just parse.

    A flag that parses but is dropped on the way to the API is the exact bug
    that hid `--fps` for a full release, so these assert on behaviour.
    """

    def test_flag_is_documented_by_both_subcommands(self, capsys):
        for command in ("detect", "resolve"):
            with pytest.raises(SystemExit) as excinfo:
                main([command, "--help"])
            assert excinfo.value.code == 0
            assert "--timeline-name" in capsys.readouterr().out

    def test_flag_reaches_the_resolve_layer(self, monkeypatch, capsys):
        """The name handed to the CLI must be the name passed to Resolve."""
        seen = {}

        def fake_apply(
            file_path, intervals, timeline_name=None, fps=30, use_active=False
        ):
            seen["timeline_name"] = timeline_name
            seen["use_active"] = use_active
            return {
                "success": True,
                "timeline_name": timeline_name,
                "markers_added": 0,
            }

        import vosilence.resolve as resolve_mod

        monkeypatch.setattr(resolve_mod, "apply_cut_plan_to_resolve", fake_apply)
        path = _make_wav(3.0, 7.0)
        try:
            main(["resolve", path, "--json", "--timeline-name", "my_named_timeline"])
        finally:
            os.unlink(path)

        assert seen["timeline_name"] == "my_named_timeline", (
            "--timeline-name did not reach apply_cut_plan_to_resolve"
        )

    def test_default_name_is_left_to_the_resolve_layer(self, monkeypatch, capsys):
        """Omitting the flag must not invent a name; the layer owns the default."""
        seen = {}

        def fake_apply(
            file_path, intervals, timeline_name=None, fps=30, use_active=False
        ):
            seen["timeline_name"] = timeline_name
            seen["use_active"] = use_active
            return {
                "success": True,
                "timeline_name": timeline_name,
                "markers_added": 0,
            }

        import vosilence.resolve as resolve_mod

        monkeypatch.setattr(resolve_mod, "apply_cut_plan_to_resolve", fake_apply)
        path = _make_wav(3.0, 7.0)
        try:
            main(["resolve", path, "--json"])
        finally:
            os.unlink(path)

        assert seen["timeline_name"] is None
