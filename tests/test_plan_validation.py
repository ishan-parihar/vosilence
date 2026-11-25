"""A plan that does not tile its media must not reach a live timeline.

Measured: a plan with a 50-second hole loaded through `from_dict`, and
`render --dry-run` printed a filter graph for it and exited 0. `cut` and `broll`
would have rebuilt the active timeline from it and reported verified while those
50 seconds were silently absent. `render_plan` proper was the only caller of
`validate()`.
"""

import json

import pytest

HOLED = {
    "segments": [
        {"start": 0.0, "end": 400.0, "action": "keep",
         "source": "silence", "reason": "silence"},
        {"start": 450.0, "end": 2119.56, "action": "keep",
         "source": "silence", "reason": "silence"},
    ],
    "source_duration": 2119.56,
    "fps": 30,
    "source_path": "rec.mov",
}

NO_FPS = {
    "segments": [
        {"start": 0.0, "end": 50.0, "action": "keep",
         "source": "silence", "reason": "silence"},
    ],
    "source_duration": 50.0,
    "fps": 0,
}


def _write(tmp_path, payload, name="p.json"):
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


class TestTheLoaderRefuses:
    @pytest.mark.parametrize("argv", [
        ["cut", "PLAN"],
        ["broll", "PLAN", "--cues", "cues.json"],
        ["render", "PLAN", "-o", "out.mov"],
        ["render", "PLAN", "-o", "out.mov", "--dry-run"],
    ], ids=["cut", "broll", "render", "render-dry-run"])
    def test_a_holed_plan_is_refused_by_every_command(self, tmp_path, capsys, argv):
        from vosilence.cli import main

        (tmp_path / "cues.json").write_text("[]", encoding="utf-8")
        real = [_write(tmp_path, HOLED) if a == "PLAN" else a for a in argv]
        code = main(real)
        captured = capsys.readouterr()
        assert code == 1
        assert "not a usable plan" in captured.err, captured
        assert "50.000s of media unaccounted" in captured.err, captured

    def test_a_plan_with_no_frame_rate_is_refused(self, tmp_path, capsys):
        """validate() accepts fps 0, which silently produces no frames at all."""
        from vosilence.cli import main

        real = ["cut", _write(tmp_path, NO_FPS)]
        code = main(real)
        assert code == 1
        assert "no frame rate" in capsys.readouterr().err

    def test_a_sound_plan_still_loads(self, tmp_path, capsys):
        """The guard must not reject good plans, or every cut breaks."""
        from vosilence.cli import main

        good = {
            "segments": [
                {"start": 0.0, "end": 50.0, "action": "keep",
                 "source": "silence", "reason": "silence"},
            ],
            "source_duration": 50.0, "fps": 30,
        }
        code = main(["cut", _write(tmp_path, good)])
        # Resolve is down in test, so it fails there and not at the loader.
        assert "not a usable plan" not in capsys.readouterr().err
        assert "no frame rate" not in capsys.readouterr().err
