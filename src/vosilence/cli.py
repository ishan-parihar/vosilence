"""CLI entry point for vosilence.

Usage:
    vosilence detect <file> [options]     Detect silence and print cut plan
    vosilence resolve <file> [options]    Detect silence and send to DaVinci Resolve
    vosilence unsilence <file> [options]  Detect, plan and render a file (no Resolve)
    vosilence check                        Check if DaVinci Resolve is available

Options:
    --threshold DB         Silence threshold in dB (default: -35)
    --min-silence SEC      Minimum silence duration to cut (default: 0.5)
    --padding SEC          Padding around speech in seconds (default: 0.3)
    --profile NAME         Session profile: speech|interview (default: speech)
    --json                 Output as JSON instead of table
    --config PATH          Path to config file (YAML/JSON)
    --fps FPS              Frame rate for Resolve markers (default: 30)
"""

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from vosilence import asr, wordtime
from vosilence.config import get_profile
from vosilence.detect import detect_silence
from vosilence.export import to_table
from vosilence.plan import Reason, Source
from vosilence.refine import refine_intervals
from vosilence.resolve import check_resolve_available


def _add_filler_args(parser: argparse.ArgumentParser) -> None:
    """Add the transcript-driven filler options.

    Off by default on purpose: which speech categories are cuts is the
    operator's decision, not a default the tool makes silently. Passing a
    transcript opts in.
    """
    parser.add_argument(
        "--topic-spans",
        default=None,
        metavar="JSON",
        help=(
            "JSON of [[start, end], ...] keep spans in source seconds: "
            "everything outside them is cut, marked Reason.OBJECTIVE. This "
            "is how an agent cuts by topic rather than by silence. "
            "Inverted or empty spans are refused, not clamped, because a "
            "swapped pair would keep the opposite of what was asked."
        ),
    )
    parser.add_argument(
        "--filler-transcript",
        default=None,
        metavar="SRT",
        help=(
            "Cut filler words found in this SRT transcript, in addition to "
            "silence. Word-level SRT gives each filler its own span; "
            "sentence-level SRT marks the whole sentence."
        ),
    )
    parser.add_argument(
        "--filler-word",
        action="append",
        default=None,
        dest="filler_words",
        metavar="WORD",
        help=(
            "Extra word to treat as a filler. Repeatable. The built-in list "
            "covers unambiguous disfluencies; context-dependent words like "
            "'so' and 'like' are opt-in."
        ),
    )


def _add_encode_args(parser: argparse.ArgumentParser) -> None:
    """Add the ffmpeg encode options shared by `render` and `unsilence`.

    One definition, two subcommands: the encode flags decide what the file
    sounds like, and a drift between the two commands would make the same
    plan render differently depending on which door it came through.
    """
    parser.add_argument(
        "--preset",
        default="veryfast",
        help="ffmpeg video preset (default: veryfast)",
    )
    parser.add_argument(
        "--crf",
        type=int,
        default=23,
        help="ffmpeg constant rate factor (default: 23, lower is better)",
    )
    parser.add_argument(
        "--audio-codec",
        default="pcm_s16le",
        metavar="CODEC",
        help=(
            "ffmpeg audio encoder (default: pcm_s16le). Resolve on this host "
            "cannot read AAC audio, so a lossy codec is warned about rather "
            "than refused -- the warning is only reachable because this flag "
            "exists."
        ),
    )
    parser.add_argument(
        "--audio-bitrate",
        default="128k",
        metavar="RATE",
        help=(
            "Audio bitrate, e.g. 192k (default: 128k). Ignored by the lossless "
            "codecs the default uses, so it only matters with "
            "--audio-codec set to something lossy."
        ),
    )


def _add_common_args(parser: argparse.ArgumentParser) -> None:
    """Add the arguments shared by detect and resolve.

    One definition, two subcommands: previously these flags were declared
    twice and had to be kept in sync by hand.
    """
    parser.add_argument("file", help="Input media file (video or audio)")
    parser.add_argument(
        "--threshold", type=float, default=None, help="Silence threshold in dB"
    )
    parser.add_argument(
        "--min-silence",
        type=float,
        default=None,
        help="Minimum silence duration to cut (seconds)",
    )
    parser.add_argument(
        "--padding", type=float, default=None, help="Padding around speech (seconds)"
    )
    parser.add_argument(
        "--profile",
        type=str,
        default="speech",
        help="Session profile: speech|interview (default: speech)",
    )
    parser.add_argument(
        "--json", action="store_true", help="Output as JSON instead of table"
    )
    parser.add_argument(
        "--config", type=str, default=None, help="Path to config file (YAML/JSON)"
    )
    parser.add_argument(
        "--fps",
        type=int,
        default=30,
        help="Frame rate for Resolve markers (default: 30)",
    )


def _build(args, *, verbose: bool = True):
    """Run detection and refinement, returning (plan, profile, intervals).

    The single path every subcommand goes through, so detect, resolve, plan and
    render cannot drift into computing different boundaries. Before this, two
    code paths produced different cut counts for the same file and the CLI
    reported whichever one it happened to call.
    """
    from vosilence.build import build_plan

    try:
        profile = get_profile(args.profile, config_path=args.config)
    except ValueError as e:
        raise SystemExit(f"Error: {e}") from e

    if not profile.active:
        raise SystemExit(
            f"Error: Profile '{args.profile}' is reserved and not yet active. "
            f"Use 'speech' or check the profile config."
        )

    # CLI flags override the profile. min_silence is applied ONCE, here: the
    # profile carries it into refine, and nothing downstream re-filters.
    threshold = (
        args.threshold if args.threshold is not None else profile.threshold_db
    )
    min_silence = (
        args.min_silence
        if args.min_silence is not None
        else profile.min_silence_sec
    )
    padding = args.padding if args.padding is not None else profile.padding_sec

    # A cut shorter than the padding on both sides would be erased by the
    # padding pass. Warn rather than refuse: refusing broke legitimate low
    # threshold runs, and a warning still tells the operator the plan will be
    # smaller than they asked for.
    if min_silence <= 2 * padding:
        print(
            f"  Warning: --min-silence {min_silence}s is not above "
            f"2 x --padding {padding}s = {2 * padding}s, so cuts near that "
            f"length will be erased by the padding pass. Lower --padding to "
            f"keep them.",
            file=sys.stderr,
        )

    profile = replace(
        profile,
        threshold_db=threshold,
        min_silence_sec=min_silence,
        padding_sec=padding,
    )

    if verbose:
        print(f"Detecting silence in: {args.file}", file=sys.stderr)
        print(
            f"  threshold={threshold}dB, min_silence={min_silence}s, "
            f"padding={padding}s",
            file=sys.stderr,
        )

    try:
        intervals = detect_silence(
            args.file,
            silence_level=threshold,
            min_duration=min_silence,
        )
    except FileNotFoundError as e:
        raise SystemExit(f"Error: {e}") from e
    except ValueError as e:
        # A file with no audio stream says so as a ValueError, which is the
        # same shape the plan builder uses for an unorderable cut.
        raise SystemExit(f"Error: {e}") from e
    except RuntimeError as e:
        raise SystemExit(f"Error: {e}") from e

    intervals = refine_intervals(intervals, profile)

    # Protect by range and by keyword, the two things `Profile` claims. The
    # ranges were honoured inside refine; the keywords had no reader at all,
    # so "protect the prayer by its words" was a comment. Word timings come
    # from the transcript when one was given, which is the same input the
    # keyword sweep needs.
    spans_to_protect = _protected_spans(args, profile)

    filler_cuts = _filler_cuts(args, intervals, profile, spans_to_protect)

    # The keyword guard has to reach the silence cuts too, or protecting the
    # prayer by its words still loses the pause between its phrases. The
    # detection layer only knew about ranges.
    if spans_to_protect:
        intervals = _unprotect(intervals, spans_to_protect)
    # Topic spans and filler cuts both cut *speech*, so they share the one
    # builder that carries a reason other than SILENCE. Routing only on filler
    # left topic spans falling through to the silent plan, which silently
    # ignores them.
    if filler_cuts or getattr(args, "topic_spans", None):
        # A filler cut and a silence cut can overlap: a long pause that
        # contains "um" is both. The union is taken so no span is cut twice,
        # which would produce a zero-frame sliver and a gap in the tiling.
        return (
            _plan_with_filler(args, intervals, profile, filler_cuts),
            profile,
            intervals,
        )

    plan = build_plan(
        intervals,
        source_path=args.file,
        fps=args.fps,
        profile=args.profile,
        params={
            "threshold_db": threshold,
            "min_silence_sec": min_silence,
            "padding_sec": padding,
            # Every plan records what protected it, whether or not anything
            # ended up kept by a protected range this time. A plan is the
            # record of a decision, and "nothing was protected here" is part
            # of that decision rather than the absence of one.
            "protected_ranges": [
                [start, end]
                for start, end in (profile.protected_ranges or [])
            ],
        },
    )
    return plan, profile, intervals


def _detection_options(args) -> list[str]:
    """The detection flags the caller used, as argv a next step can carry.

    A suggested command must reproduce the plan that was just described. If it
    drops `--min-silence`, the follow-up silently produces a different one:
    measured on the 72-minute sample, 0.5s gives 211 cuts and 1.0s gives 105.
    """
    opts: list[str] = []
    if getattr(args, "threshold", None) is not None:
        opts += ["--threshold", str(args.threshold)]
    if getattr(args, "min_silence", None) is not None:
        opts += ["--min-silence", str(args.min_silence)]
    if getattr(args, "padding", None) is not None:
        opts += ["--padding", str(args.padding)]
    if getattr(args, "fps", None) is not None:
        opts += ["--fps", str(args.fps)]
    if getattr(args, "profile", None) not in (None, "speech"):
        opts += ["--profile", str(args.profile)]
    if getattr(args, "filler_transcript", None):
        opts += ["--filler-transcript", str(args.filler_transcript)]
    # A topic span is not a detection setting, but dropping it is worse than a
    # mislabelled field: following this argv re-plans without it, so a topic cut
    # silently reverts to silences and every exit code is 0.
    if getattr(args, "topic_spans", None):
        opts += ["--topic-spans", str(args.topic_spans)]
    for word in getattr(args, "filler_words", None) or []:
        opts += ["--filler-word", word]
    return opts


def _protected_spans(args, profile) -> list[tuple[float, float]]:
    """Ranges and keyword-covered spans that a cut must not cross.

    `protected_keywords` was set in three places and read in none, so the guard
    the field claims was never built. The transcript already carries the cue
    timings a keyword sweep needs, and it is only present when the caller passed
    one -- so no keyword guard without it, rather than a partial one.
    """
    ranges = list(getattr(profile, "protected_ranges", None) or [])
    keywords = list(getattr(profile, "protected_keywords", None) or [])
    if not keywords or not getattr(args, "filler_transcript", None):
        return [(float(a), float(b)) for a, b in ranges]

    from vosilence.filler import parse_srt

    wanted = {k.strip().lower() for k in keywords if k and k.strip()}
    spans: list[tuple[float, float]] = list(ranges)
    try:
        text = Path(args.filler_transcript).read_text(encoding="utf-8")
    except OSError:
        return spans
    try:
        segments = parse_srt(text)
    except ValueError:
        return spans

    for _sid, start_ms, end_ms, cue_text in segments:
        # Whole words only: "amen" must not match "symptoms", because a
        # substring sweep protects the wrong material.
        said = {w.strip(".,!?;:").lower() for w in cue_text.split()}
        if said & wanted:
            spans.append((start_ms / 1000.0, end_ms / 1000.0))
    return [(float(a), float(b)) for a, b in spans if b > a]


def _unprotect(intervals, protected):
    """Convert any silent span overlapping a protected one back to audible.

    The same rule `refine._apply_protection` applies to ranges, applied to the
    keyword-derived spans as well. A keyword that protected only its own cue
    would leave the pause between the phrases of the same prayer cut.
    """
    from vosilence.detect import Interval, Intervals

    out = []
    for iv in intervals.intervals:
        covered = any(
            iv.start < end and iv.end > start for start, end in protected
        )
        if iv.is_silent and covered:
            out.append(
                Interval(iv.start, iv.end, is_silent=False, reason=iv.reason)
            )
        else:
            out.append(iv)
    return Intervals(out) if out else intervals


def _filler_cuts(
    args, intervals, profile, protected=None
) -> list[tuple[float, float]]:
    """Filler spans from `--filler-transcript`, or [] when not asked for.

    Returns second pairs. The transcript is word-level SRT when the caller has
    it; sentence-level SRT gives every filler in a sentence the whole sentence,
    so the parser's output is used as given rather than guessed at.
    """
    path = getattr(args, "filler_transcript", None)
    if not path:
        return []
    from vosilence.filler import (
        detect_filler_words,
        fillers_to_cuts,
        parse_srt,
    )

    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        raise SystemExit(f"Error: cannot read transcript {path}: {e}") from e
    try:
        segments = parse_srt(text)
    except ValueError as e:
        raise SystemExit(f"Error: {path}: {e}") from e


    extra = getattr(args, "filler_words", None) or None
    fillers = detect_filler_words(segments, extra_words=extra)

    # The protected ranges the detection layer honoured must also honour here.
    # A filler cut found by reading the transcript alone would cut a word the
    # operator explicitly protected, and nothing downstream re-checks it.
    if protected is None:
        protected = getattr(profile, "protected_ranges", None) or []
    if protected:
        fillers = [
            f
            for f in fillers
            if not any(
                f.start_ms / 1000.0 < end and f.end_ms / 1000.0 > start
                for start, end in protected
            )
        ]
    return fillers_to_cuts(fillers)


def _merge_cut_spans(
    spans: list[tuple[float, float, Reason, Source]],
) -> list[tuple[float, float, Reason, Source]]:
    """Union overlapping cut spans, keeping the filler reason on a collision.

    A filler inside a long pause is both silent and a filler. Cutting it twice
    would be a zero-frame sliver that breaks the tiling guarantee, so the spans
    are unioned and the audible label wins: "this was a filler word" is more
    use to a reviewer scrubbing the timeline than "this was quiet".

    The geometry is not done here. `build.merge_cut_ranges` is the one union in
    this package -- it already merges touching spans, which is what a zero-frame
    keep between two adjacent cuts would otherwise leave -- and this adds the
    reason bookkeeping on top of its answer. Two unions meant two chances to
    disagree about a boundary, which is exactly what happened: this one used
    `start < merged[-1][1] - 1e-6` and left touching cuts apart.

    Args:
        spans: `(start, end, reason, source)` tuples, any order.

    Returns:
        Sorted, non-overlapping spans.
    """
    from vosilence.build import merge_cut_ranges

    if not spans:
        return []

    ordered = sorted(spans)
    merged: list[tuple[float, float, Reason, Source]] = []
    for start, end in merge_cut_ranges(
        [(s, e) for s, e, _, _ in ordered]
    ):
        # Every span whose start falls inside this union bucket belongs to it:
        # a span starting before the bucket would have widened it. So this
        # needs no epsilon -- the bucket boundaries are the spans' own starts.
        bucket = [
            (reason, source)
            for span_start, _, reason, source in ordered
            if start <= span_start < end
        ]
        if any(reason is Reason.FILLER for reason, _ in bucket):
            merged.append((start, end, Reason.FILLER, Source.SPEECH))
        else:
            merged.append((start, end, *bucket[0]))
    return merged


def _plan_with_filler(args, intervals, profile, filler_cuts):
    """One plan holding both silence and filler cuts, each with its reason.

    `plan_from_cuts` applies a single reason to every cut, which would label a
    silence cut as a filler cut or the reverse. `plan_from_reasons` keeps them
    distinct, which is the whole point of `Reason` existing.
    """
    from vosilence.build import plan_from_reasons

    silence = [
        (iv.start, iv.end, Reason.SILENCE, Source.SILENCE)
        for iv in intervals.intervals
        if iv.is_silent
    ]
    filler = [
        (start, end, Reason.FILLER, Source.SPEECH)
        for start, end in filler_cuts
    ]

    topic = getattr(args, "topic_spans", None)
    if topic:
        spans = _topic_cuts(
            topic,
            intervals.duration,
            [(iv.start, iv.end) for iv in intervals.intervals if iv.is_silent],
        )
    else:
        spans = _merge_cut_spans(silence + filler)

    return plan_from_reasons(
        spans,
        intervals.duration,
        source_path=args.file,
        fps=args.fps,
        profile=args.profile,
        params={
            "filler_transcript": getattr(args, "filler_transcript", None),
            "filler_cuts": len(filler_cuts),
            # The plan must be reproducible from its own artefact. Without the
            # protected ranges recorded here, a plan that kept a word inside
            # 25-35s cannot be explained by re-reading it later.
            "protected_ranges": [
                [start, end]
                for start, end in (
                    getattr(profile, "protected_ranges", None) or []
                )
            ],
        },
    )


def _topic_cuts(
    topic_spans_path: str,
    total: float,
    durations: list[tuple[float, float]],
) -> list[tuple[float, float, Reason, Source]]:
    """Turn keep-spans into the complement cut spans, marked editorial.

    The agent says which spans to KEEP; everything else is cut. This is the
    inverse of what `plan_from_reasons` takes, and the inversion is where a typo
    becomes silent corruption: an inverted span `(30, 20)` produces overlapping
    cuts `[(0,30), (20,50)]` which merge into one, so the topic disappears and
    the kept region is the opposite of what was asked.

    So spans are validated as keep-spans BEFORE the inversion, and repaired
    loudly rather than silently: `end <= start` or `start < 0` is refused, only
    `end > duration` is clamped.
    """
    raw = json.loads(Path(topic_spans_path).read_text(encoding="utf-8"))
    raw = raw.get("spans", raw) if isinstance(raw, dict) else raw

    spans: list[tuple[float, float]] = []
    for entry in raw:
        try:
            start, end = float(entry[0]), float(entry[1])
        except (TypeError, ValueError, IndexError):
            raise SystemExit(
                f"Error: topic span {entry!r} is not [start, end]. "
                "Each span is a pair of seconds in source time."
            ) from None
        if start < 0 or end <= start:
            raise SystemExit(
                f"Error: topic span {start}-{end} is empty or inverted. "
                "A keep span runs forward; swap the ends, or drop it."
            )
        if start >= total:
            raise SystemExit(
                f"Error: topic span {start}-{end} starts past the "
                f"{total:.3f}s the recording holds"
            )
        spans.append((start, min(end, total)))

    if not spans:
        raise SystemExit(
            "Error: --topic-spans is empty, which would cut everything"
        )

    # Everything outside the kept spans is the cut.
    silences: list[tuple[float, float]] = []
    cursor = 0.0
    for start, end in sorted(spans):
        if start > cursor:
            silences.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < total - 1e-6:
        silences.append((cursor, total))

    return _merge_cut_spans(
        [(s, e, Reason.OBJECTIVE, Source.SPEECH) for s, e in silences]
        + [(s, e, Reason.SILENCE, Source.SILENCE) for s, e in durations]
    )


def _write_json(path: str, payload) -> None:
    """Write JSON, or exit with the reason instead of a traceback.

    `AGENT_INTERFACE.md` says a command that cannot do the work exits non-zero
    with the reason on stderr and prints no traceback. Every write path used to
    handle only `FileNotFoundError` on the read side, so an unwritable output --
    a directory that does not exist, a path under /root -- printed a
    `PermissionError` traceback and exited 1. Four commands did this.
    """
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
            fh.write("\n")
    except OSError as e:
        raise SystemExit(f"Error: cannot write {path}: {e}") from e


def _write_text(path: str, text: str) -> None:
    """The same contract for plain text: the reason, not a traceback."""
    try:
        Path(path).write_text(text, encoding="utf-8")
    except OSError as e:
        raise SystemExit(f"Error: cannot write {path}: {e}") from e


def _add_cut_options(parser: argparse.ArgumentParser) -> None:
    """Add the options shared by `cut` and `resolve`.

    Both commands drive the same in-place edit, so they share one definition
    of what an edit can be told to do.
    """
    parser.add_argument(
        "--no-markers",
        action="store_true",
        help="Cut without placing join markers on the result",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help=(
            "Cut a timeline holding different media than the plan was "
            "computed from, replacing what is on it"
        ),
    )


def _plan_summary(plan, stream=sys.stderr) -> None:
    """Print the one-line summary every subcommand agrees on."""
    print(
        f"  {len(plan.cuts)} cut(s), {plan.cut_seconds:.1f}s removed, "
        f"{plan.output_duration:.1f}s kept "
        f"({plan.kept_fraction * 100:.1f}% of {plan.source_duration:.1f}s)",
        file=stream,
    )


def cmd_detect(args: argparse.Namespace) -> int:
    """Detect silence and report the plan. Touches Resolve only on request."""
    plan, _profile, intervals = _build(args)

    if args.json:
        from vosilence.nextstep import after_detect

        payload = plan.to_dict()
        payload["next"] = after_detect(
            args.file, options=_detection_options(args)
        )
        print(json.dumps(payload, indent=2))
    else:
        print(to_table(intervals))
        _plan_summary(plan)

    if getattr(args, "resolve", False):
        # The plan this command just built is handed to `cmd_resolve` rather
        # than rebuilt. Detection is a full ffmpeg pass over the recording
        # (~2.3s a minute on this host) and the same plan is what the cut
        # needs, so recomputing it here bought nothing but a second pass and a
        # duplicated progress block.
        return cmd_resolve(args, plan=plan, _intervals=intervals)
    return 0


def cmd_resolve(args, *, plan=None, _intervals=None) -> int:
    """Cut the active timeline from freshly detected silence, and mark it.

    This is the AD-005 path, same as ``cut`` but running detection first so the
    whole thing is one command. It edits the timeline Resolve is showing; it
    does not import media, it does not build a new timeline, and it does not
    leave one behind.

    The old behaviour -- import the media, build a separate timeline, mark that
    -- was removed. Building a timeline through the media pool makes the new
    one current, so the command stole the operator away from the timeline they
    were reviewing and left an uncut one in the project.

    Args:
        plan: A plan already computed by ``cmd_detect --resolve``, so the
            caller does not pay for a second ``silencedetect`` pass over the
            recording. Detection is the expensive part of this command -- a
            full ffmpeg pass, ~2.3s per minute of media on this host -- and
            ``detect --resolve`` used to run it twice in one invocation.
    """
    from vosilence.export import markers_from_output_plan
    from vosilence.incut import CutError, cut_active_timeline

    if plan is None:
        print("Detecting silence...", file=sys.stderr)
        plan, _profile, _intervals = _build(args)
    _plan_summary(plan)

    markers = None
    if not getattr(args, "no_markers", False):
        # The cut is applied first in the same run, so the timeline this marks
        # is the *edited* one, not the source media. Marker positions must
        # therefore be in output time: a source-time frame drifts by the
        # cumulative length of every earlier cut, and on this recording that
        # put 38 of 422 markers past the end of the shortened timeline, where
        # they were dropped and the run reported failure.
        markers = markers_from_output_plan(plan)

    try:
        result = cut_active_timeline(
            plan,
            markers=markers,
            replace=getattr(args, "replace", False),
        )
    except CutError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    if getattr(args, "json", False):
        payload = result.to_dict()
        payload["plan_path"] = getattr(args, "plan", "") or ""
        # `resolve` detects fresh, so there is no plan file to name and the
        # generic next-step would hand an agent `render ""` -- an argv that
        # fails. It only makes sense where a plan exists.
        if payload["plan_path"]:
            from vosilence.nextstep import after_cut

            payload["next"] = after_cut(payload["plan_path"], result.verified)
        print(json.dumps(payload, indent=2))
    else:
        print(
            f"  Timeline: {result.timeline_name}, "
            f"Markers added: {result.markers_added}",
            file=sys.stderr,
        )

    if not result.verified:
        print(
            f"Error: only {result.markers_added} of {result.markers_expected} "
            "markers landed.",
            file=sys.stderr,
        )
        return 1
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    """Write the cut plan to a file without touching Resolve or rendering.

    The plan is the artefact every other command reads. Writing it explicitly
    makes the cut decision inspectable and reproducible before anything acts
    on it.
    """
    plan, _profile, _intervals = _build(args)
    _write_json(args.output, plan.to_dict())

    if getattr(args, "json", False):
        # The plan itself goes to the file; stdout carries the status and the
        # next step, so a caller can chain without reading the plan back.
        from vosilence.nextstep import after_plan

        print(
            json.dumps(
                {
                    "plan": args.output,
                    "cuts": len(plan.cuts),
                    "removed_seconds": round(plan.cut_seconds, 3),
                    "kept_seconds": round(plan.output_duration, 3),
                    "next": after_plan(args.output, args.file),
                },
                indent=2,
            )
        )
        return 0

    _plan_summary(plan)
    print(f"  plan written to {args.output}", file=sys.stderr)
    return 0


def _load_plan(path: str, *, validate: bool = True):
    """Read a plan file, or raise SystemExit naming what is wrong with it.

    Three commands read a plan and each had its own copy of this error
    handling, which is how a message drifts out of agreement with the others.

    The plan is validated, which `from_dict` deliberately does not do: a plan on
    disk is a record of a decision, and re-deriving contiguity there would make
    it impossible to load a plan built by a different version of this tool. But
    *using* a plan that does not tile its media is different from reading it.
    `render_plan` has always refused; `cut`, `broll` and `render --dry-run` did
    not, so a plan with a hole would rebuild a live timeline and report verified
    while 50 seconds of the recording were silently absent.
    """
    from vosilence.plan import CutPlan

    try:
        with open(path, encoding="utf-8") as fh:
            plan = CutPlan.from_dict(json.load(fh))
    except FileNotFoundError:
        raise SystemExit(f"Error: plan file not found: {path}") from None
    except (json.JSONDecodeError, KeyError, ValueError) as e:
        raise SystemExit(f"Error: {path} is not a readable plan: {e}") from None

    if validate:
        problems = plan.validate()
        if problems:
            raise SystemExit(
                f"Error: {path} is not a usable plan: " + "; ".join(problems[:5])
            )
        if not plan.fps or plan.fps <= 0:
            raise SystemExit(
                f"Error: {path} has no frame rate, so no frame position in it "
                "means anything"
            )
    return plan


def cmd_render(args: argparse.Namespace) -> int:
    """Render a cut plan to a media file, then verify the result."""
    from vosilence.render import RenderError, render_plan

    plan = _load_plan(args.plan_file)

    if args.file:
        plan.source_path = args.file

    if args.dry_run:
        from vosilence.render import build_filter_graph
        try:
            graph, _labels = build_filter_graph(plan)
        except RenderError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
        print(f"would render {len(plan.keeps)} segment(s) -> {args.output}")
        print(f"plan says output is {plan.output_duration:.2f}s")
        print("filter graph:")
        for part in graph.split(";"):
            print(f"  {part}")
        return 0

    try:
        result = render_plan(
            plan,
            args.output,
            video_preset=args.preset,
            crf=args.crf,
            audio_codec=args.audio_codec,
            audio_bitrate=args.audio_bitrate,
        )
    except RenderError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    return _report_render(result, args)


_VIDEO_CONTAINERS = {".mov", ".mp4", ".mkv"}


def _default_output_path(source: str) -> str:
    """Derive the `unsilence` output path from the input.

    `<stem>-unsilenced<ext>`: video containers keep their suffix because the
    encoder choices are already right for them; anything else -- mp3, m4a,
    wav, an unknown extension -- lands in `.mov`, which carries the default
    pcm_s16le audio for every player without a muxer negotiation.
    """
    p = Path(source)
    suffix = p.suffix.lower()
    out_suffix = suffix if suffix in _VIDEO_CONTAINERS else ".mov"
    return str(p.with_name(f"{p.stem}-unsilenced{out_suffix}"))


def _report_render(result, args: argparse.Namespace) -> int:
    """Print or emit a RenderResult the way both render commands agree on."""
    for warning in result.warnings:
        print(f"  Warning: {warning}", file=sys.stderr)

    if args.json:
        from vosilence.nextstep import after_render

        payload = result.to_dict()
        payload["next"] = after_render(result.output_path)
        print(json.dumps(payload, indent=2))
    else:
        print(
            f"Rendered {result.output_path}\n"
            f"  planned {result.planned_seconds:.3f}s, "
            f"actual {result.actual_seconds:.3f}s, "
            f"delta {result.duration_delta:.4f}s\n"
            f"  {result.cut_segments} cut(s) removed, "
            f"{result.size_bytes / 1e6:.1f} MB, "
            f"encoded in {result.encode_seconds:.1f}s\n"
            f"  verified: {result.verified}"
        )
    return 0


def cmd_unsilence(args: argparse.Namespace) -> int:
    """Detect silence and render the unsilenced file in one step.

    The file-shaped path with Resolve nowhere in it: detect, plan, render,
    verify -- the same pipeline `plan` + `render` run as two commands, for
    when the deliverable is a file rather than a timeline. Works on video
    and on audio-only input; `render_plan` builds the graph from the
    streams the source actually has.
    """
    from vosilence.render import RenderError, build_filter_graph, render_plan

    plan, _profile, _intervals = _build(args)

    if getattr(args, "plan_out", None):
        _write_json(args.plan_out, plan.to_dict())
        print(f"  plan written to {args.plan_out}", file=sys.stderr)

    output = args.output or _default_output_path(args.file)

    if args.dry_run:
        try:
            graph, _labels = build_filter_graph(plan)
        except RenderError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
        _plan_summary(plan)
        print(f"would render {len(plan.keeps)} segment(s) -> {output}")
        print(f"plan says output is {plan.output_duration:.2f}s")
        print("filter graph:")
        for part in graph.split(";"):
            print(f"  {part}")
        return 0

    try:
        result = render_plan(
            plan,
            output,
            video_preset=args.preset,
            crf=args.crf,
            audio_codec=args.audio_codec,
            audio_bitrate=args.audio_bitrate,
        )
    except RenderError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    return _report_render(result, args)


def cmd_check(args: argparse.Namespace) -> int:
    """Check if DaVinci Resolve is available."""
    available, message = check_resolve_available()
    if getattr(args, "json", False):
        from vosilence.nextstep import after_check

        print(
            json.dumps(
                {"ok": available, "message": message,
                 "next": after_check(available)},
                indent=2,
            )
        )
        return 0 if available else 1
    if available:
        print(f"OK  {message}")
    else:
        print(f"ERR {message}")
    return 0 if available else 1


def _record_run(args, result, plan, cut_error=None) -> None:
    """Append one line to the run history, or warn and carry on.

    A `cut` used to leave the operator with the timeline, the markers and a
    stderr line. Nothing said which plan produced it or when, so half an hour
    later "which plan made this" was unanswerable, and the diagnostics the cut
    already knew -- skipped guards, destroyed markers, the pre-clear snapshot --
    had nowhere to be read from. This is not undo; the Resolve API cannot
    duplicate a timeline. It is the investigation that makes a failure
    recoverable.

    Best effort by design: a history that cannot be written must not fail the
    cut that produced it.
    """
    from vosilence.history import RunRecord, append

    record = RunRecord(
        command="cut" if not cut_error else "cut (failed)",
        plan_path=str(getattr(args, "plan_file", "") or ""),
        timeline=result.timeline_name if result else "",
        previous_contents=list(result.previous_contents) if result else [],
        verified=result.verified if result else None,
        span_frames=result.span_frames if result else None,
        expected_frames=result.expected_frames if result else None,
        warnings=[str(w) for w in (result.warnings if result else [])]
        + ([cut_error] if cut_error else []),
    )
    append(record)


def cmd_cut(args: argparse.Namespace) -> int:
    """Cut the active Resolve timeline in place from a plan.

    This is the AD-005 path: the timeline the operator is looking at is rebuilt
    from the plan's kept segments. No render, no new timeline.
    """
    from vosilence.incut import CutError, cut_active_timeline

    cut_plan = _load_plan(args.plan_file)

    markers = None
    if not args.no_markers:
        from vosilence.export import markers_from_output_plan

        # The timeline now holds the edited content, so a position on it is an
        # output position. Marking it with source frames would drift by the
        # cumulative length of every earlier cut: on this recording the last
        # marker would land 388 seconds out.
        markers = markers_from_output_plan(cut_plan)

    try:
        result = cut_active_timeline(
            cut_plan, markers=markers, replace=args.replace
        )
    except CutError as e:
        print(f"Error: {e}", file=sys.stderr)
        _record_run(args, None, cut_plan, cut_error=str(e))
        return 1

    # The record is written for a failure too: a run that raised has the most
    # to explain later, and it is the one whose diagnostics are otherwise only
    # on stderr.
    _record_run(args, result, cut_plan)

    if args.json:
        from vosilence.nextstep import after_cut

        payload = result.to_dict()
        payload["next"] = after_cut(args.plan_file, result.verified)
        print(json.dumps(payload, indent=2))
    else:
        print(
            f"Cut {result.timeline_name}\n"
            f"  {result.segments_placed} segment(s) placed, "
            f"{result.video_clips} video + {result.audio_clips} audio clip(s)\n"
            f"  timeline {result.span_frames} frames "
            f"({result.span_frames / cut_plan.fps:.3f}s), "
            f"plan kept {result.expected_frames}\n"
            f"  markers {result.markers_added}/{result.markers_expected}\n"
            f"  verified: {result.verified}"
        )
        for warning in result.warnings:
            print(f"  Warning: {warning}", file=sys.stderr)

    # A cut that did not verify is a failure, not a warning.
    return 0 if result.verified else 1


def cmd_doctor(args: argparse.Namespace) -> int:
    """Report every environment check at once, with a remedy for each failure.

    `check` answers one question. This answers the rest, so a caller can find
    out what is missing without running the command that needs it and reading
    the traceback.
    """
    from vosilence.doctor import run

    report = run(
        plan_path=args.plan,
        transcript=args.transcript,
        check_timeline_too=not args.no_timeline,
    )

    if args.json:
        from vosilence.nextstep import after_check

        payload = report.to_dict()
        payload["next"] = after_check(report.ok)
        print(json.dumps(payload, indent=2))
        return 0 if report.ok else 1

    for check in report.checks:
        mark = "ok  " if check.ok else "FAIL"
        print(f"{mark} {check.name:11s} {check.detail}")
        if not check.ok and check.remedy:
            print(f"     -> {check.remedy}")
    print(f"\n{'OK' if report.ok else 'NOT READY'}"
          f"{'' if report.ok else ': ' + ', '.join(report.to_dict()['failed'])}")
    return 0 if report.ok else 1


def cmd_broll(args: argparse.Namespace) -> int:
    """Place b-roll on a higher video track of the active timeline.

    The overlay half of the operator's request. The cut stays on track 1; b-roll
    goes above it, so nothing already edited moves.

    Cues come from a JSON file so a placement is inspectable and repeatable
    rather than typed onto a command line:
        [{"media": "shot.mov", "at": 12.5, "duration": 2.0, "track": 2}]
    `at` is in *source* seconds and is mapped through the plan, because b-roll
    lands on the timeline the cut produced.
    """
    from vosilence.broll import BrollCue, frames_for_cues, place_broll
    from vosilence.incut import CutError

    plan = _load_plan(args.plan_file)

    try:
        with open(args.cues, encoding="utf-8") as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        print(f"Error: cues file not found: {args.cues}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as e:
        print(f"Error: {args.cues} is not readable JSON: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        # A directory, or a path that cannot be opened, used to escape as an
        # IsADirectoryError with a traceback.
        print(f"Error: cannot read cues {args.cues}: {e}", file=sys.stderr)
        return 1

    if not isinstance(raw, list) or not raw:
        print(
            f"Error: {args.cues} must hold a non-empty list of cues",
            file=sys.stderr,
        )
        return 1

    cues: list[BrollCue] = []
    for i, entry in enumerate(raw, start=1):
        try:
            cues.append(
                BrollCue(
                    media_path=entry["media"],
                    at_source=float(entry["at"]),
                    duration=float(entry.get("duration", 2.0)),
                    track_index=int(entry.get("track", args.track)),
                )
            )
        except (KeyError, TypeError, ValueError) as e:
            # A bad cue raises NameError here without the index, which prints
            # a traceback instead of naming the cue. The index is the user's
            # only handle on which entry to fix.
            print(
                f"Error: cue {i} in {args.cues} is not usable: {e}",
                file=sys.stderr,
            )
            return 1

    try:
        frames = frames_for_cues(cues, plan)
        result = place_broll(cues, frames, fps=plan.fps)
    except CutError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    if args.json:
        from vosilence.nextstep import after_broll

        payload = dict(result.__dict__)
        payload["next"] = after_broll(result.verified)
        print(json.dumps(payload, indent=2))
    else:
        # `track_index` is None when the cues asked for several tracks, or when
        # nothing landed. Saying "track None" would be noise; say what is
        # actually known.
        where = (
            f"track {result.track_index}"
            if result.track_index is not None
            else "multiple tracks"
        )
        print(
            f"B-roll on {result.timeline_name}\n"
            f"  {result.placed}/{len(cues)} cue(s) placed, "
            f"{where}\n"
            f"  verified: {result.verified}"
        )
        for warning in result.warnings:
            print(f"  Warning: {warning}", file=sys.stderr)
        for failure in result.failed:
            print(f"  Failed: {failure}", file=sys.stderr)

    return 0 if result.verified else 1


def to_word_srt(words: list[wordtime.TimedWord]) -> str:
    """Render timed words as word-level SRT.

    One cue per word, because `filler.parse_srt` gives every filler in a cue the
    whole cue's span: sentence-level SRT would mark an entire sentence for a
    single "um". The timestamps are derived estimates, so they are written to
    the millisecond without implying more precision than the method has.

    Args:
        words: Output of `wordtime.split_window`.

    Returns:
        SRT text, ending with a newline.
    """

    def stamp(seconds: float) -> str:
        ms = max(0, round(seconds * 1000))
        hours, ms = divmod(ms, 3_600_000)
        minutes, ms = divmod(ms, 60_000)
        secs, ms = divmod(ms, 1000)
        return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"

    blocks = [
        f"{i}\n{stamp(w.start)} --> {stamp(w.end)}\n{w.word}\n"
        for i, w in enumerate(words, start=1)
    ]
    return "\n".join(blocks)


def cmd_words(args: argparse.Namespace) -> int:
    """Derive word timings from text plus measured phrase windows.

    The words are distributed across the speech windows in proportion to their
    length, so word N's end is word N+1's start. The window boundaries are
    measured by silencedetect; only the split inside each window is estimated.

    Refuses rather than guessing when the transcript and the audio disagree
    about how much speech there is: a transcript with far more words than the
    audio can hold would stretch every word into the next window.
    """
    transcript_path = getattr(args, "transcript", None)
    measured = None
    if getattr(args, "transcribe", False):
        media = getattr(args, "media", None) or transcript_path
        if not media:
            raise SystemExit("--transcribe needs --media or a media path")
        try:
            measured = asr.transcribe_words(media, getattr(args, "model", "base.en"))
        except RuntimeError as exc:
            raise SystemExit(str(exc)) from exc
        timed = [
            wordtime.TimedWord(w.word, w.start, w.end) for w in measured
        ]
        payload = {
            "words": [
                {"i": i, "start": round(w.start, 3),
                 "end": round(w.end, 3), "word": w.word,
                 "probability": measured[i].probability}
                for i, w in enumerate(timed)
            ],
            "count": len(timed),
            "speech_windows": 0,
            "duration": args.duration,
            "anchored": False,
            "method": "measured",
            "accuracy": "measured against the audio by faster-whisper",
        }
        _write_json(args.out, payload)
        srt_path = getattr(args, "srt", None)
        if srt_path:
            _write_text(srt_path, to_word_srt(timed))
        if getattr(args, "json", False):
            from vosilence.nextstep import after_words

            payload["out"] = str(args.out)
            payload["next"] = after_words(str(srt_path or args.out), media)
            print(json.dumps(payload, indent=2))
        else:
            print(
                f"{len(timed)} words measured from {media}\n"
                f"  {args.out}\n"
                f"  accuracy: {payload['accuracy']}"
            )
        return 0

    if not transcript_path:
        raise SystemExit(
            "nothing to time: pass --transcript, or --transcribe to measure "
            "timings from the audio"
        )

    if not getattr(args, "silences", None):
        raise SystemExit(
            "--silences is required unless --transcribe is given"
        )

    transcript = Path(transcript_path).read_text(encoding="utf-8").strip()
    silences = json.loads(Path(args.silences).read_text(encoding="utf-8"))
    if isinstance(silences, dict):
        silences = silences.get("silences", [])

    # `detect --json` emits {"start": .., "end": ..} objects; hand-written
    # input is usually [[start, end], ...]. Both are accepted so the output of
    # one command feeds the next without a translation step.
    pairs: list[tuple[float, float]] = []
    for item in silences:
        if isinstance(item, dict):
            pairs.append((float(item["start"]), float(item["end"])))
        else:
            pairs.append((float(item[0]), float(item[1])))

    speech = wordtime.speech_windows(pairs, args.duration)
    total_speech = sum(e - s for s, e in speech)

    words = transcript.split()
    if not words:
        raise SystemExit("transcript is empty: nothing to time")
    if total_speech <= 0:
        raise SystemExit(
            "the whole recording is silence: no speech window to place words in"
        )

    # Distribute words across windows by how much speech each holds, so a long
    # window gets more words than a short one.
    timed: list[wordtime.TimedWord] = []
    anchors_path = getattr(args, "anchors", None)
    if anchors_path:
        # Anchors carry their own timing, so the windows are not needed: each
        # anchor pair is one stretch with a measured words-per-second.
        raw = json.loads(Path(anchors_path).read_text(encoding="utf-8"))
        anchors = [
            (float(a[0]), int(a[1]))
            for a in (raw.get("anchors", raw) if isinstance(raw, dict) else raw)
        ]
        timed = wordtime.distribute_by_anchors(words, anchors)
        speech = [(t0, t1) for (t0, _), (t1, _) in zip(
            anchors, anchors[1:], strict=False
        )]
    else:
        cursor = 0
        for i, (start, end) in enumerate(speech):
            if i == len(speech) - 1:
                share = words[cursor:]
            else:
                frac = (end - start) / total_speech
                take = max(1, round(len(words) * frac))
                share = words[cursor : cursor + take]
                cursor += take
            timed.extend(wordtime.split_window(" ".join(share), start, end))

    payload = {
        "words": [
            {"i": i, "start": round(w.start, 3), "end": round(w.end, 3),
             "word": w.word}
            for i, w in enumerate(timed)
        ],
        "count": len(timed),
        "speech_windows": len(speech),
        "duration": args.duration,
        "anchored": bool(anchors_path),
        # An agent reading this file cannot tell the two derived branches
        # apart without reading 'anchored' against 'speech_windows' and
        # inferring. Name the method once, here, so the accuracy claim below
        # is checkable rather than inferred.
        "method": "anchored" if anchors_path else "derived",
        "accuracy": (
            "0.1-0.3s within a chunk; anchored per chunk so drift does not "
            "accumulate"
            if anchors_path
            else "0.1-0.3s within a window, but drifts on long recordings: "
            "pass --anchors"
        ),
    }
    _write_json(args.out, payload)

    srt_path = getattr(args, "srt", None)
    if srt_path:
        _write_text(srt_path, to_word_srt(timed))

    if getattr(args, "json", False):
        from vosilence.nextstep import after_words

        payload["out"] = str(args.out)
        payload["next"] = after_words(
            str(srt_path or args.out),
            getattr(args, "media", None) or transcript_path or "",
        )
        print(json.dumps(payload, indent=2))
    else:
        print(
            f"{len(timed)} words across {len(speech)} speech window(s)\n"
            f"  {args.out}\n"
            f"  accuracy: {payload['accuracy']}"
        )
        if srt_path:
            print(f"  {srt_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return a process exit code.

    `_build` raises SystemExit for user errors so that every subcommand reports
    them the same way, but callers of main() (tests, the console script) expect
    a return code. Converting here keeps both contracts honest: nothing prints
    a traceback, and nothing returns success after a failure.
    """
    parser = argparse.ArgumentParser(
        prog="vosilence",
        description="Silence clipping for DaVinci Resolve",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    detect_parser = subparsers.add_parser(
        "detect", help="Detect silence and print cut plan"
    )
    _add_common_args(detect_parser)
    _add_filler_args(detect_parser)
    detect_parser.add_argument(
        "--resolve",
        action="store_true",
        help="Also cut the active Resolve timeline (requires Resolve running)",
    )

    resolve_parser = subparsers.add_parser(
        "resolve",
        help="Detect silence, then cut the active Resolve timeline in place",
    )
    _add_common_args(resolve_parser)
    _add_filler_args(resolve_parser)
    # `resolve` always cuts; set the flag the shared handler reads.
    resolve_parser.set_defaults(resolve=True)
    _add_cut_options(resolve_parser)

    check_parser = subparsers.add_parser(
        "check", help="Check if DaVinci Resolve is available"
    )
    check_parser.add_argument(
        "--json", action="store_true", help="Emit status and next steps as JSON"
    )

    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Check the whole environment: ffmpeg, Resolve, plan, timeline",
    )
    doctor_parser.add_argument(
        "--plan",
        default=None,
        metavar="PLAN",
        help="Validate this plan and verify the active timeline against it",
    )
    doctor_parser.add_argument(
        "--transcript",
        default=None,
        metavar="SRT",
        help="Also check that this filler transcript parses",
    )
    doctor_parser.add_argument(
        "--no-timeline",
        action="store_true",
        help="Skip the Resolve timeline check (the cheap checks only)",
    )
    doctor_parser.add_argument(
        "--json", action="store_true", help="Emit the report as JSON"
    )

    broll_parser = subparsers.add_parser(
        "broll",
        help="Place b-roll on a higher video track of the active timeline",
    )
    broll_parser.add_argument(
        "plan_file",
        nargs="?",
        default="cutplan.json",
        metavar="PLAN",
        help="Plan the timeline was cut from (default: cutplan.json)",
    )
    broll_parser.add_argument(
        "--cues",
        required=True,
        metavar="JSON",
        help=(
            "JSON list of cues: "
            '[{"media": "shot.mov", "at": 12.5, "duration": 2.0}] '
            "where `at` is source seconds"
        ),
    )
    broll_parser.add_argument(
        "--track",
        type=int,
        default=2,
        help="Video track to place on (default: 2, above the cut)",
    )
    broll_parser.add_argument(
        "--json", action="store_true", help="Emit the result as JSON"
    )

    words_parser = subparsers.add_parser(
        "words",
        help=(
            "Derive word timings from text plus measured phrase windows. "
            "Speech-to-text here gives text and no times, so the words are "
            "split proportionally inside each window: accurate to roughly "
            "0.1-0.3s, which is a sentence boundary, and no better."
        ),
    )
    words_parser.add_argument(
        "--transcript",
        default=None,
        metavar="TXT",
        help=(
            "Plain-text transcript (one continuous stream of words). "
            "Required unless --transcribe is given."
        ),
    )
    words_parser.add_argument(
        "--silences",
        default=None,
        metavar="JSON",
        help=(
            "Silence spans as [[start, end], ...] in seconds, from "
            "`vosilence detect --json`. Inverted into the phrase windows. "
            "Required unless --transcribe is given."
        ),
    )
    words_parser.add_argument(
        "--duration", type=float, required=True, metavar="SECONDS",
        help="Total media length",
    )
    words_parser.add_argument(
        "--out", default="words.json", metavar="JSON",
        help="Where to write the word timings (default: words.json)",
    )
    words_parser.add_argument(
        "--srt", default=None, metavar="SRT",
        help=(
            "Also write word-level SRT, the form `plan --filler-transcript` "
            "reads. One cue per word, so a filler gets its own span instead "
            "of the whole sentence."
        ),
    )
    words_parser.add_argument(
        "--transcribe", action="store_true",
        help=(
            "Measure word timings from the audio with local faster-whisper "
            "instead of deriving them from text. Needs faster-whisper "
            "installed; slower but accurate to the word. `--transcript` is "
            "then not required."
        ),
    )
    words_parser.add_argument(
        "--model", default="base.en", metavar="NAME",
        help="faster-whisper model for --transcribe (default: base.en)",
    )
    words_parser.add_argument(
        "--media", default=None, metavar="FILE",
        help=(
            "The recording these timings describe. Required unless "
            "--transcribe is given (which supplies it). The next-step argv "
            "names it, so omitting it leaves the hint pointing at the "
            "transcript instead of the audio."
        ),
    )
    words_parser.add_argument(
        "--anchors", default=None, metavar="JSON",
        help=(
            "Word-count anchors as [[seconds, words_before], ...], from "
            "transcribing fixed-length chunks. Without them the words are "
            "spread evenly, which drifts by minutes on a long recording "
            "because speech density varies. With them, each stretch gets its "
            "own measured words-per-second."
        ),
    )
    words_parser.add_argument(
        "--json", action="store_true",
        help="Emit the result as JSON, with a `next` block of runnable argv",
    )

    plan_parser = subparsers.add_parser(
        "plan", help="Write the cut plan to a JSON file"
    )
    _add_common_args(plan_parser)
    _add_filler_args(plan_parser)
    plan_parser.add_argument(
        "--output",
        "-o",
        default="cutplan.json",
        metavar="PATH",
        help="Where to write the plan (default: cutplan.json)",
    )

    render_parser = subparsers.add_parser(
        "render", help="Render a cut plan to a media file with ffmpeg"
    )
    render_parser.add_argument(
        "plan_file",
        nargs="?",
        default="cutplan.json",
        metavar="PLAN",
        help="Plan JSON written by 'vosilence plan' (default: cutplan.json)",
    )
    render_parser.add_argument(
        "--output",
        "-o",
        default="cut.mov",
        metavar="PATH",
        help="Output media file (default: cut.mov). PCM audio needs a MOV "
        "container; Resolve on this host cannot read AAC audio.",
    )
    render_parser.add_argument(
        "--file",
        default=None,
        metavar="PATH",
        help="Override the source media path recorded in the plan",
    )
    _add_encode_args(render_parser)
    render_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the filter graph and what would be rendered, write nothing",
    )
    render_parser.add_argument(
        "--json",
        action="store_true",
        help="Output the render result as JSON",
    )

    cut_parser = subparsers.add_parser(
        "cut",
        help="Cut the active Resolve timeline in place (no render)",
    )
    cut_parser.add_argument(
        "plan_file",
        nargs="?",
        default="cutplan.json",
        metavar="PLAN",
        help="Plan JSON written by 'vosilence plan' (default: cutplan.json)",
    )
    # `cut` takes a plan file rather than detecting, so it has no --json from
    # the common args; add it here.
    cut_parser.add_argument(
        "--json",
        action="store_true",
        help="Output the cut result as JSON",
    )
    _add_cut_options(cut_parser)

    unsilence_parser = subparsers.add_parser(
        "unsilence",
        help="Detect silence and render an unsilenced file in one step "
        "(no Resolve)",
    )
    _add_common_args(unsilence_parser)
    _add_filler_args(unsilence_parser)
    unsilence_parser.add_argument(
        "--output",
        "-o",
        default=None,
        metavar="PATH",
        help=(
            "Output media file (default: <name>-unsilenced next to the "
            "input, .mov unless the input is already .mov/.mp4/.mkv)"
        ),
    )
    unsilence_parser.add_argument(
        "--plan-out",
        default=None,
        metavar="PATH",
        help="Also write the cut plan JSON to PATH for later re-render",
    )
    _add_encode_args(unsilence_parser)
    unsilence_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the plan summary and filter graph, render nothing",
    )

    args = parser.parse_args(argv)

    try:
        if args.command == "detect":
            return cmd_detect(args)
        elif args.command == "resolve":
            return cmd_resolve(args)
        elif args.command == "plan":
            return cmd_plan(args)
        elif args.command == "render":
            return cmd_render(args)
        elif args.command == "cut":
            return cmd_cut(args)
        elif args.command == "unsilence":
            return cmd_unsilence(args)
        elif args.command == "broll":
            return cmd_broll(args)
        elif args.command == "words":
            return cmd_words(args)
        elif args.command == "doctor":
            return cmd_doctor(args)
        elif args.command == "check":
            return cmd_check(args)
        else:
            parser.print_help()
            return 0
    except SystemExit as e:
        # A user error raised as SystemExit("message") carries its message in
        # .code, not on stdout. Print it where a user looks, then exit non-zero.
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr)
            return 1
        if e.code is None:
            return 0
        return e.code if isinstance(e.code, int) else 1


if __name__ == "__main__":
    sys.exit(main())
