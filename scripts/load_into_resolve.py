#!/usr/bin/env python3
"""Load the rendered cut into DaVinci Resolve and mark every join.

This is the last step of the delivery: the edited file becomes a timeline in
Resolve so a human can scrub the result, with one marker at each place a cut
was removed.

Why the markers are not the ones from the source plan: the render has already
removed the cuts, so a source-time marker would drift by the cumulative length
of every earlier cut. On the 72-minute recording the last marker would land
388 seconds out. `markers_from_output_plan` emits them in output time instead.

Usage:
    python3 scripts/load_into_resolve.py deliverable/edited_72min.mp4 \
        --plan deliverable/cutplan.json [--name vosilence_final]

Exits 0 only when the timeline exists, spans the whole file, and every marker
landed. Anything short of that is a failure with a message saying which part
did not happen.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("media", help="Rendered media file to load")
    ap.add_argument("--plan", default="deliverable/cutplan.json",
                    help="Cut plan the file was rendered from")
    ap.add_argument("--name", default="vosilence_final",
                    help="Timeline name")
    ap.add_argument("--fps", type=int, default=30)
    args = ap.parse_args()

    media_path = Path(args.media).resolve()
    if not media_path.exists():
        print(f"Error: no such file: {media_path}", file=sys.stderr)
        return 1

    plan_path = Path(args.plan)
    if not plan_path.exists():
        print(f"Error: no such plan: {plan_path}", file=sys.stderr)
        return 1

    from vosilence.export import markers_from_output_plan
    from vosilence.plan import CutPlan
    from vosilence.resolve import (
        add_markers_to_timeline,
        clear_markers,
        create_timeline,
        get_media_pool,
        get_resolve,
        import_media,
    )

    cut_plan = CutPlan.from_dict(json.loads(plan_path.read_text()))
    markers = markers_from_output_plan(cut_plan, fps=args.fps)

    print(f"Loading {media_path.name}")
    print(f"  plan: {len(cut_plan.cuts)} cut(s), "
          f"{cut_plan.cut_seconds:.1f}s removed, "
          f"{cut_plan.output_duration:.1f}s kept")

    try:
        resolve = get_resolve()
    except (RuntimeError, ConnectionError) as exc:
        print(f"Error: Resolve is not reachable: {exc}", file=sys.stderr)
        return 1

    pool = get_media_pool(resolve)
    if not pool:
        print("Error: no media pool", file=sys.stderr)
        return 1

    item = import_media(resolve, str(media_path))
    if not item:
        print(f"Error: could not import {media_path}", file=sys.stderr)
        return 1
    print(f"  imported as {item.GetName()!r}")

    timeline = create_timeline(resolve, args.name, media_items=[item])
    if not timeline:
        print(f"Error: could not create timeline {args.name!r}",
              file=sys.stderr)
        return 1

    name = timeline.GetName()
    start = timeline.GetStartFrame()
    end = timeline.GetEndFrame()
    span = end - start

    # A timeline that does not span the file cannot hold the markers, and
    # Resolve accepts markers outside its range without complaint. Check the
    # span against the plan before placing anything.
    expected = round(cut_plan.output_duration * args.fps)
    tolerance = args.fps  # one second
    print(f"  timeline {name!r} spans {span} frames ({span / args.fps:.3f}s)")
    if abs(span - expected) > tolerance:
        print(
            f"Error: timeline spans {span} frames but the plan implies "
            f"{expected} (tolerance {tolerance}). Not marking a timeline "
            "that does not match the file.",
            file=sys.stderr,
        )
        return 1

    clear_markers(timeline)
    added = add_markers_to_timeline(timeline, markers, fps=args.fps)
    print(f"  markers: {added}/{len(markers)} landed")

    if added != len(markers):
        print(
            f"Error: only {added} of {len(markers)} markers landed.",
            file=sys.stderr,
        )
        return 1

    print(f"  timeline: {name}")
    print(f"  output:   {media_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
