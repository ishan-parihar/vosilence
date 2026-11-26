"""Export cut plans to various formats.

Supported formats:
- JSON: machine-readable cut plan for pipelines and automation
- Table: human-readable summary with cut ranges and statistics
- Resolve: DaVinci Resolve timeline markers (via vosilence.resolve)
"""


from vosilence.detect import Intervals


def to_table(intervals: Intervals, max_rows: int = 50) -> str:
    """Convert intervals to a human-readable table.

    Args:
        intervals: The intervals to display
        max_rows: Maximum number of silence rows to show (rest truncated)
    """
    plan = intervals.to_cut_plan()
    silences = plan["silences"]
    kept = plan["kept"]
    duration = plan["duration"]
    cut_seconds = plan["cut_seconds"]
    new_duration = plan["new_duration"]
    cut_pct = (cut_seconds / duration * 100) if duration > 0 else 0

    lines = []
    lines.append(f"Cut plan: {len(silences)} silence region(s)")
    lines.append(
        f"Duration: {_format_time(duration)} -> "
        f"{_format_time(new_duration)} "
        f"(cut {_format_time(cut_seconds)}, {cut_pct:.1f}%)"
    )
    lines.append("")

    # Show kept segments
    lines.append(f"  Kept segments: {len(kept)}")
    for i, seg in enumerate(kept):
        lines.append(
            f"    {i + 1}. {_format_time(seg['start'])} - {_format_time(seg['end'])}"
        )

    lines.append("")

    # Show silence ranges to cut
    lines.append(f"  Silence to cut: {len(silences)}")
    shown = silences[:max_rows]
    for i, seg in enumerate(shown):
        lines.append(
            f"    {i + 1}. {_format_time(seg['start'])} - {_format_time(seg['end'])}"
        )
    if len(silences) > max_rows:
        lines.append(f"    ... and {len(silences) - max_rows} more")

    return "\n".join(lines)


def _format_time(seconds: float) -> str:
    """Format seconds as HH:MM:SS.mmm."""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:06.3f}"
    elif m > 0:
        return f"{m:02d}:{s:06.3f}"
    else:
        return f"{s:06.3f}s"


def markers_from_output_plan(cut_plan) -> list[dict]:
    """Markers for a timeline built on the *rendered* file.

    This is the only marker authority. Two older functions
    (`to_resolve_markers`, `markers_from_cut_plan`) marked the *source* media,
    where a cut is a span; both were deleted on 2026-11-25 because nothing in
    `src/` called them and their frame arithmetic disagreed with the plan.
    Once the file is rendered the cut is gone, so what a reviewer needs is the
    join: one marker where two kept spans now meet. Those positions are in
    output time (see `CutPlan.output_offset`), not source time; using source
    time would drift by the cumulative length of every earlier cut and put the
    last marker 388 seconds out on the real recording.

    The frame rate is read off the plan, never taken as an argument. The plan
    already knows it and it is the plan the timeline was cut from, so an `fps`
    parameter could only disagree with it: `cmd_detect --resolve` used to pass
    `args.fps`, so `--fps 24` against a 30fps plan produced 30fps markers and no
    error. A caller cannot express that any more.

    Every marker is Red. There is no keep/cut distinction left in an edited
    file: every remaining frame is kept by definition, so a green marker would
    assert something that is not true.
    """
    markers: list[dict] = []
    for frame in cut_plan.output_boundary_frames():
        seconds = frame / cut_plan.fps
        markers.append({
            "frame_id": frame,
            "color": "Red",
            "name": f"JOIN {seconds:.1f}s",
            "note": (
                f"Cut removed here: {cut_plan.cut_seconds:.1f}s taken out "
                f"across {len(cut_plan.cuts)} cut(s)"
            ),
        })
    return markers
