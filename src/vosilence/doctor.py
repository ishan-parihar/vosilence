"""Report whether the environment can do the work, and what is missing.

`vosilence check` answers one question: is Resolve up. Everything else an agent
needs before it starts -- ffmpeg on PATH, a plan that parses, a timeline that
verifies, a transcript that parses -- has to be discovered by running the
command that needs it and reading the error.

That is backwards. A caller should be able to ask once, get every check with a
pass/fail and a remedy, and decide.

Each check returns a `Check` rather than raising, because a doctor that stops at
the first failure tells you less than one that reports all of them.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Check:
    """One thing that can be wrong, and what to do about it."""

    name: str
    ok: bool
    detail: str
    remedy: str = ""
    required: bool = True

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "ok": self.ok,
            "detail": self.detail,
            "remedy": self.remedy,
            "required": self.required,
        }


@dataclass
class Report:
    """Every check, and the verdict."""

    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True only if every *required* check passes.

        An optional check that fails is a limitation, not a broken install:
        b-roll needs a second video track, but a silence cut does not.
        """
        return all(c.ok for c in self.checks if c.required)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "checks": [c.to_dict() for c in self.checks],
            "failed": [c.name for c in self.checks if c.required and not c.ok],
        }


def check_ffmpeg() -> Check:
    """ffmpeg is how silence is detected; without it nothing else runs."""
    import shutil

    path = shutil.which("ffmpeg")
    if path:
        return Check("ffmpeg", True, path)
    return Check(
        "ffmpeg",
        False,
        "not on PATH",
        "install ffmpeg (pacman -S ffmpeg on Arch)",
    )


def check_resolve() -> Check:
    """Resolve is needed for the in-place cut, which is the product."""
    from vosilence.resolve import check_resolve_available

    available, message = check_resolve_available()
    return Check(
        "resolve",
        available,
        message,
        "" if available else "start DaVinci Resolve with scripting enabled",
    )


def check_plan(path: str | Path) -> Check:
    """A plan the other commands can read.

    Parsing it here rather than in each command means a corrupt plan is one
    clear failure instead of three different tracebacks.
    """
    from vosilence.plan import CutPlan

    p = Path(path)
    if not p.exists():
        return Check(
            "plan",
            False,
            f"{p} does not exist",
            "run: vosilence plan <file> -o cutplan.json",
            required=False,
        )
    try:
        plan = CutPlan.from_dict(json.loads(p.read_text()))
    except Exception as e:  # noqa: BLE001 - any parse failure is the finding
        return Check(
            "plan",
            False,
            f"{p} is not a readable plan: {e}",
            "re-run: vosilence plan <file> -o cutplan.json",
            required=False,
        )
    # Validate the way `_load_plan` does rather than trusting that parsing
    # succeeded. `from_dict` deliberately does not check that the segments tile
    # the source, so a holed plan read fine here and reported ok while `cut`,
    # `broll` and `render` had already learned to refuse it -- the one check
    # that would have caught it said it was fine.
    problems = plan.validate()
    if problems:
        return Check(
            "plan",
            False,
            f"{p} is not a usable plan: " + "; ".join(problems[:5]),
            "re-run: vosilence plan <file> -o cutplan.json",
            required=False,
        )
    if not plan.fps or plan.fps <= 0:
        return Check(
            "plan",
            False,
            f"{p} has no frame rate, so no frame position in it means anything",
            "re-run with --fps",
            required=False,
        )
    return Check(
        "plan",
        True,
        f"{p}: {len(plan.cuts)} cut(s), {plan.output_duration:.1f}s kept",
        required=False,
    )


def check_timeline(plan_path: str | Path | None = None) -> Check:
    """The active timeline, verified against the plan it should hold.

    This is the only check that proves the edit landed, and it is the one an
    agent cannot get any other way without running the cut again.
    """
    from vosilence.incut import CutError, expected_span_frames
    from vosilence.resolve import get_current_timeline, get_resolve
    from vosilence.verify import verify_timeline

    try:
        resolve = get_resolve()
        timeline = get_current_timeline(resolve)
    except (RuntimeError, ConnectionError) as e:
        return Check(
            "timeline",
            False,
            f"cannot reach Resolve: {e}",
            "start DaVinci Resolve",
            required=False,
        )
    if not timeline:
        return Check(
            "timeline",
            False,
            "no active timeline",
            "open the timeline you want to check",
            required=False,
        )

    if plan_path is None:
        items = timeline.GetItemListInTrack("video", 1) or []
        span = int(timeline.GetEndFrame()) - int(timeline.GetStartFrame())
        return Check(
            "timeline",
            True,
            f"{timeline.GetName()}: {len(items)} clip(s), {span} frames",
            required=False,
        )

    from vosilence.plan import CutPlan

    try:
        plan = CutPlan.from_dict(json.loads(Path(plan_path).read_text()))
    except Exception as e:  # noqa: BLE001
        return Check(
            "timeline",
            False,
            f"cannot read {plan_path}: {e}",
            "re-run: vosilence plan <file> -o cutplan.json",
            required=False,
        )

    try:
        report = verify_timeline(
            timeline,
            expected_frames=expected_span_frames(plan),
            expected_video_clips=len(plan.keeps),
            expected_audio_clips=len(plan.keeps),
            video_track=1,
            audio_track=1,
        )
    except (CutError, AttributeError) as e:
        return Check("timeline", False, f"verification failed: {e}", required=False)

    if report.verified:
        return Check(
            "timeline",
            True,
            f"{report.timeline_name}: verified, {report.video_clips} clip(s)",
            # Required when a plan was supplied: the caller asked to be told
            # whether this timeline matches that plan, and "no it does not" is
            # the answer, not an optional finding.
            required=True,
        )
    return Check(
        "timeline",
        False,
        "; ".join(report.problems),
        "re-run: vosilence cut <plan>",
        required=True,
    )


def check_transcript(path: str | Path | None) -> Check:
    """A filler transcript, if one was named."""
    if path is None:
        return Check(
            "transcript",
            True,
            "not requested (filler cuts are opt-in)",
            required=False,
        )
    from vosilence.filler import parse_srt

    p = Path(path)
    if not p.exists():
        return Check(
            "transcript",
            False,
            f"{p} does not exist",
            "point --filler-transcript at an SRT file",
            required=False,
        )
    try:
        segments = parse_srt(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return Check(
            "transcript",
            False,
            f"{p}: {e}",
            "check the file is SRT with 'HH:MM:SS,mmm --> HH:MM:SS,mmm' cues",
            required=False,
        )
    return Check("transcript", True, f"{p}: {len(segments)} cue(s)", required=False)


def check_asr() -> Check:
    """Whether measured word timings are available at all.

    `words --transcribe` needs faster-whisper to import and ffmpeg on PATH.
    Without it the command fails at runtime with a RuntimeError, so an agent
    finds out only by running it. The check is optional: derived timings work
    everywhere, and a host without faster-whisper is limited, not broken.
    """
    from vosilence import asr

    if asr.available():
        return Check(
            "asr", True, "faster-whisper imports and ffmpeg is on PATH",
            required=False,
        )
    # Name the one that is actually missing, because the remedy differs.
    try:
        import faster_whisper  # noqa: F401

        missing = "ffmpeg"
    except ImportError:
        missing = "faster-whisper"
    return Check(
        "asr",
        False,
        f"{missing} unavailable: only derived word timings work",
        "pip install faster-whisper" if missing == "faster-whisper"
        else "install ffmpeg (pacman -S ffmpeg on Arch)",
        required=False,
    )


def run(
    plan_path: str | Path | None = None,
    transcript: str | Path | None = None,
    check_timeline_too: bool = True,
) -> Report:
    """Run every check and return the whole report.

    Args:
        plan_path: A plan to validate and, if given, to verify the timeline
            against.
        transcript: A filler transcript to parse, if the caller uses one.
        check_timeline_too: Whether to ask Resolve about the active timeline.
            Off when the caller only wants the cheap checks.

    Returns:
        A `Report`. `ok` is False only when a *required* check failed.
    """
    report = Report()
    report.checks.append(check_ffmpeg())
    report.checks.append(check_resolve())
    report.checks.append(check_asr())
    if plan_path is not None:
        report.checks.append(check_plan(plan_path))
        if check_timeline_too:
            report.checks.append(check_timeline(plan_path))
    # Outside the plan branch: `doctor --transcript x.srt` with no plan was
    # accepted and then dropped, so a transcript that would not parse was
    # never reported. The flag the caller passed is the check they asked for.
    report.checks.append(check_transcript(transcript))
    return report

