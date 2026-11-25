"""Tell an agent what to do next, in fields rather than prose.

The objective's requirement: "the agent would know when it needs to do work,
and how". Today it has to read the runbook to learn that the chain is
`detect -> plan -> cut`, and nothing in the output says which step it is on.

So every command that emits `--json` also emits a `next` block:

    {"next": {"step": "plan_written",
              "commands": [{"argv": ["vosilence", "cut", "cutplan.json"],
                            "why": "..."}]}}

Fields, not sentences, because a caller has to act on them. `argv` is a real
command line, so an agent can run it without parsing anything.

The step names are the pipeline's own vocabulary (`docs/OUTLINE.md`), so a
caller that has seen one output has seen them all.
"""

from __future__ import annotations

# The pipeline, in order. A command reports the step it just completed and the
# commands that follow it.
STEPS = (
    "detected",
    "planned",
    "cut",
    "rendered",
    "broll_placed",
    "checked",
)


def _cmd(argv: list[str], why: str) -> dict:
    return {"argv": argv, "why": why}


def after_detect(
    file: str,
    plan_path: str | None = None,
    options: list[str] | None = None,
) -> dict:
    """Next steps once silence has been detected but nothing written.

    Args:
        file: The media that was analysed.
        plan_path: Where the plan will be written.
        options: The detection flags the caller actually used, verbatim.

    The options are carried through because a suggested command that drops them
    produces a *different* plan. Measured on the 72-minute sample:
    `--min-silence 0.5` gives 211 cuts and `--min-silence 1.0` gives 105, so an
    agent that follows a hint without its flags silently cuts the wrong amount.
    """
    opts = list(options or [])
    # --json carries through the whole chain: a caller that follows these argv
    # keeps a machine-readable surface at every step. Without it, step 2 goes
    # quiet and the caller has to read a file to find out where it is.
    return {
        "step": "detected",
        "commands": [
            _cmd(
                ["vosilence", "plan", file, *opts, "-o",
                 plan_path or "cutplan.json", "--json"],
                "write the plan so the cut is inspectable before anything acts",
            ),
            _cmd(
                ["vosilence", "resolve", file, *opts, "--json"],
                "skip the plan file and cut the active timeline directly",
            ),
        ],
    }


def _cues_exist() -> bool:
    """Whether a cues file is present to place b-roll from.

    Offering a command whose input file does not exist is worse than offering
    nothing: a caller that follows it gets a failure it cannot act on, and the
    chain stops. Measured: the driver followed `broll --cues cues.json` into
    "cues file not found".
    """
    from pathlib import Path

    return Path("cues.json").exists()


def after_plan(plan_path: str, file: str = "") -> dict:
    """Next steps once a plan file exists."""
    # --json on every step, so a caller that follows the chain keeps a
    # machine-readable surface throughout rather than dropping to prose at the
    # first command that writes a file.
    commands = [
        _cmd(
            ["vosilence", "cut", plan_path, "--json"],
            "cut the active Resolve timeline in place from this plan",
        ),
        _cmd(
            ["vosilence", "render", plan_path, "-o", "cut.mov", "--json"],
            "produce a media file instead of editing Resolve",
        ),
    ]
    if file and _cues_exist():
        commands.append(
            _cmd(
                ["vosilence", "broll", plan_path, "--cues", "cues.json",
                 "--json"],
                "overlay b-roll above the cut once it is placed",
            )
        )
    return {"step": "planned", "commands": commands}


def after_cut(plan_path: str, verified: bool) -> dict:
    """Next steps once the timeline has been cut.

    A failed verification says so, because the next step is to fix it rather
    than to continue as if the edit landed.
    """
    if not verified:
        return {
            "step": "cut",
            "verified": False,
            "commands": [
                _cmd(
                    ["vosilence", "doctor"],
                    "the timeline did not verify; find out which check failed",
                )
            ],
        }
    commands = [
        _cmd(
            ["vosilence", "render", plan_path, "-o", "cut.mov", "--json"],
            "render the edited timeline to a file, if a deliverable is due",
        ),
    ]
    if _cues_exist():
        commands.insert(
            0,
            _cmd(
                ["vosilence", "broll", plan_path, "--cues", "cues.json",
                 "--json"],
                "add b-roll above the cut, if the edit needs it",
            ),
        )
    return {
        "step": "cut",
        "verified": True,
        "commands": commands,
    }


def after_render(output: str) -> dict:
    return {
        "step": "rendered",
        "commands": [
            _cmd(
                ["vosilence", "doctor"],
                "confirm the render decodes and Resolve can read it",
            )
        ],
        "output": output,
    }


def after_broll(verified: bool) -> dict:
    return {
        "step": "broll_placed",
        "verified": verified,
        "commands": [] if verified else [
            _cmd(
                ["vosilence", "doctor"],
                "a cue did not land; find out which",
            )
        ],
    }


def after_words(transcript: str, media: str) -> dict:
    """Next steps once word timings have been written.

    The suggested `plan` needs the media file as a positional and `--json`, because
    an agent runs this argv verbatim: without the positional it exits 2 on a
    missing required argument, and without --json the next hop returns prose the
    caller would then have to parse. Only flags `plan` actually accepts are
    carried over, for the same reason.

    Args:
        transcript: The word-level SRT just written, for --filler-transcript.
        media: The recording the timings describe.
    """
    argv = ["vosilence", "plan", media, "--filler-transcript", transcript, "--json"]
    return {
        "step": "words_written",
        "commands": [_cmd(argv, "cut the filler words using these timings")],
    }


def after_check(ok: bool) -> dict:
    return {
        "step": "checked",
        "ok": ok,
        "commands": [] if ok else [
            _cmd(
                ["vosilence", "detect", "<file>"],
                "Resolve is down; detection and planning still work",
            )
        ],
    }
