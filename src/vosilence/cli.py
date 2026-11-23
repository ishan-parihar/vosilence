"""CLI entry point for vosilence.

Usage:
    vosilence detect <file> [options]     Detect silence and print cut plan
    vosilence resolve <file> [options]    Detect silence and send to DaVinci Resolve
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
import sys
from dataclasses import replace

from vosilence.config import get_profile
from vosilence.detect import detect_silence
from vosilence.export import to_json, to_table
from vosilence.refine import refine_intervals
from vosilence.resolve import check_resolve_available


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


def cmd_detect(args: argparse.Namespace) -> int:
    """Detect silence in a file and print the cut plan."""
    # Load profile
    try:
        profile = get_profile(args.profile, config_path=args.config)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    if not profile.active:
        print(
            f"Error: Profile '{args.profile}' is reserved and not yet active. "
            f"Use 'speech' or check the profile config.",
            file=sys.stderr,
        )
        return 1

    # Override profile settings with CLI args where given
    threshold = args.threshold if args.threshold is not None else profile.threshold_db
    min_silence = (
        args.min_silence if args.min_silence is not None else profile.min_silence_sec
    )
    padding = args.padding if args.padding is not None else profile.padding_sec

    profile = replace(
        profile,
        threshold_db=threshold,
        min_silence_sec=min_silence,
        padding_sec=padding,
    )

    print(f"Detecting silence in: {args.file}", file=sys.stderr)
    print(
        f"  threshold={threshold}dB, min_silence={min_silence}s, padding={padding}s",
        file=sys.stderr,
    )

    try:
        intervals = detect_silence(
            args.file,
            silence_level=threshold,
            min_duration=min_silence,
        )
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    intervals = refine_intervals(intervals, profile)

    if args.json:
        print(to_json(intervals))
    else:
        print(to_table(intervals))

    if getattr(args, "resolve", False):
        print("\nSending to DaVinci Resolve...", file=sys.stderr)
        from vosilence.resolve import apply_cut_plan_to_resolve

        result = apply_cut_plan_to_resolve(
            args.file, intervals, fps=args.fps,
            timeline_name=getattr(args, "timeline_name", None),
            use_active=getattr(args, "active", False),
        )
        if result["success"]:
            print(
                f"  Timeline: {result['timeline_name']}, "
                f"Markers added: {result['markers_added']}",
                file=sys.stderr,
            )
        else:
            print(f"  Error: {result['error']}", file=sys.stderr)
            return 1

    return 0


def cmd_check(args: argparse.Namespace) -> int:
    """Check if DaVinci Resolve is available."""
    available, message = check_resolve_available()
    if available:
        print(f"OK  {message}")
    else:
        print(f"ERR {message}")
    return 0 if available else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="vosilence",
        description="Silence clipping for DaVinci Resolve",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    detect_parser = subparsers.add_parser(
        "detect", help="Detect silence and print cut plan"
    )
    _add_common_args(detect_parser)
    detect_parser.add_argument(
        "--resolve",
        action="store_true",
        help="Send cuts to DaVinci Resolve (requires Resolve running)",
    )
    detect_parser.add_argument(
        "--timeline-name",
        default=None,
        metavar="NAME",
        help="Timeline name in Resolve (default: vosilence_auto). "
        "Name variants to compare profiles side by side.",
    )
    detect_parser.add_argument(
        "--active",
        action="store_true",
        help="Mark the timeline currently open in Resolve instead of "
        "creating one. Use this on the timeline you are reviewing.",
    )

    resolve_parser = subparsers.add_parser(
        "resolve", help="Detect silence and send to DaVinci Resolve"
    )
    _add_common_args(resolve_parser)
    # `resolve` always sends to Resolve; set the flag the shared handler reads.
    resolve_parser.set_defaults(resolve=True)
    resolve_parser.add_argument(
        "--timeline-name",
        default=None,
        metavar="NAME",
        help="Timeline name in Resolve (default: vosilence_auto)",
    )
    resolve_parser.add_argument(
        "--active",
        action="store_true",
        help="Mark the timeline currently open in Resolve instead of "
        "creating one.",
    )

    subparsers.add_parser("check", help="Check if DaVinci Resolve is available")

    args = parser.parse_args(argv)

    if args.command == "detect":
        return cmd_detect(args)
    elif args.command == "resolve":
        return cmd_detect(args)
    elif args.command == "check":
        return cmd_check(args)
    else:
        parser.print_help()
        return 0


if __name__ == "__main__":
    sys.exit(main())
