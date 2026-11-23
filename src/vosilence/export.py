"""Export cut plans to various formats.

Supported formats:
- JSON: machine-readable cut plan for pipelines and automation
- Table: human-readable summary with cut ranges and statistics
- Resolve: DaVinci Resolve timeline markers (via vosilence.resolve)
"""

import json
import sys
from pathlib import Path
from typing import List

from vosilence.detect import Intervals


def to_json(intervals: Intervals, indent: int = 2) -> str:
    """Convert intervals to a JSON cut plan string."""
    plan = intervals.to_cut_plan()
    return json.dumps(plan, indent=indent)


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


def to_resolve_markers(intervals: Intervals) -> List[dict]:
    """Convert intervals to DaVinci Resolve marker data.

    Each marker has:
    - frame_id: frame number (assuming 30fps)
    - color: marker color
    - name: marker name
    - note: marker note

    Returns a list of marker dicts ready for Resolve's AddMarker API.
    """
    markers = []
    for iv in intervals.intervals:
        if iv.is_silent:
            # Red marker at silence start = cut point
            markers.append({
                "frame_id": int(iv.start * 30),  # 30fps
                "color": "Red",
                "name": f"CUT {iv.start:.1f}s-{iv.end:.1f}s",
                "note": f"Silence: {iv.duration:.1f}s (cut)",
            })
        else:
            # Green marker at audible start = keep point
            markers.append({
                "frame_id": int(iv.start * 30),
                "color": "Green",
                "name": f"KEEP {iv.start:.1f}s-{iv.end:.1f}s",
                "note": f"Audible: {iv.duration:.1f}s (keep)",
            })
    return markers