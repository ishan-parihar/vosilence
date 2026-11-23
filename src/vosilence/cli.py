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
import json
import subprocess
import sys
from pathlib import Path

from vosilence.config import get_profile, load_profiles
from vosilence.detect import detect_silence
from vosilence.export import to_json, to_table
from vosilence.refine import refine_intervals
from vosilence.resolve import check_resolve_available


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

    # Override profile settings with CLI args if provided
    threshold = args.threshold if args.threshold is not None else profile.threshold_db
    min_silence = (
        args.min_silence if args.min_silence is not None else profile.min_silence_sec
    )
    padding = args.padding if args.padding is not None else profile.padding_sec

    # Create a modified profile with CLI overrides
    from dataclasses import replace
    profile = replace(
        profile,
        threshold_db=threshold,
        min_silence_sec=min_silence,
        padding_sec=padding,
    )

    # Detect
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
    except subprocess.TimeoutExpired:
        print(f"Error: Detection timed out on {args.file}", file=sys.stderr)
        return 1

    # Refine
    intervals = refine_intervals(intervals, profile)

    # Output
    if args.json:
        print(to_json(intervals))
    else:
        print(to_table(intervals))

    # If --resolve flag, also send to Resolve
    if args.resolve:
        print("\nSending to DaVinci Resolve...", file=sys.stderr)
        from vosilence.resolve import apply_cut_plan_to_resolve
        result = apply_cut_plan_to_resolve(args.file, intervals)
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


def cmd_resolve(args: argparse.Namespace) -> int:
    """Detect silence and send to DaVinci Resolve."""
    args.resolve = True
    return cmd_detect(args)


def cmd_check(args: argparse.Namespace) -> int:
    """Check if DaVinci Resolve is available."""
    available, message = check_resolve_available()
    if available:
        print(f"✓ {message}")
        return 0
    else:
        print(f"✗ {message}")
        return 1


def main():
    parser = argparse.ArgumentParser(
        prog="vosilence",
        description="Silence clipping for DaVinci Resolve",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # detect subcommand
    detect_parser = subparsers.add_parser(
        "detect", help="Detect silence and print cut plan"
    )
    detect_parser.add_argument("file", help="Input media file (video or audio)")
    detect_parser.add_argument(
        "--threshold", type=float, default=None, help="Silence threshold in dB"
    )
    detect_parser.add_argument(
        "--min-silence",
        type=float,
        default=None,
        help="Minimum silence duration to cut (seconds)",
    )
    detect_parser.add_argument(
        "--padding", type=float, default=None, help="Padding around speech (seconds)"
    )
    detect_parser.add_argument(
        "--profile",
        type=str,
        default="speech",
        help="Session profile: speech|interview (default: speech)",
    )
    detect_parser.add_argument(
        "--json", action="store_true", help="Output as JSON instead of table"
    )
    detect_parser.add_argument(
        "--config", type=str, default=None, help="Path to config file (YAML/JSON)"
    )
    detect_parser.add_argument(
        "--resolve",
        action="store_true",
        help="Send cuts to DaVinci Resolve (requires Resolve running)",
    )
    detect_parser.add_argument(
        "--fps",
        type=int,
        default=30,
        help="Frame rate for Resolve markers (default: 30)",
    )

    # resolve subcommand (alias for detect --resolve)
    resolve_parser = subparsers.add_parser(
        "resolve", help="Detect silence and send to DaVinci Resolve"
    )
    resolve_parser.add_argument("file", help="Input media file (video or audio)")
    resolve_parser.add_argument(
        "--threshold", type=float, default=None, help="Silence threshold in dB"
    )
    resolve_parser.add_argument(
        "--min-silence",
        type=float,
        default=None,
        help="Minimum silence duration to cut (seconds)",
    )
    resolve_parser.add_argument(
        "--padding", type=float, default=None, help="Padding around speech (seconds)"
    )
    resolve_parser.add_argument(
        "--profile",
        type=str,
        default="speech",
        help="Session profile: speech|interview (default: speech)",
    )
    resolve_parser.add_argument(
        "--json", action="store_true", help="Output as JSON instead of table"
    )
    resolve_parser.add_argument(
        "--config", type=str, default=None, help="Path to config file (YAML/JSON)"
    )
    resolve_parser.add_argument(
        "--fps",
        type=int,
        default=30,
        help="Frame rate for Resolve markers (default: 30)",
    )

    # check subcommand
    check_parser = subparsers.add_parser(
        "check", help="Check if DaVinci Resolve is available"
    )

    args = parser.parse_args()

    if args.command == "detect":
        return cmd_detect(args)
    elif args.command == "resolve":
        return cmd_resolve(args)
    elif args.command == "check":
        return cmd_check(args)
    else:
        parser.print_help()
        return 0


if __name__ == "__main__":
    sys.exit(main())