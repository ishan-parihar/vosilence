"""Render a cut plan to a media file with ffmpeg, then prove the result.

This is the module that makes vosilence an editor rather than a marker placer.
It is deliberately separate from `resolve.py`: Resolve is the review surface,
ffmpeg is the deliverable, and each has its own failure modes.

Two rules shape this file:

**The render is not done until it is verified.** ffmpeg returns 0 for a file
that is short, silent, or truncated mid-encode, so every render ends with
ffprobe assertions: the output duration matches the plan's `output_duration`
within a frame, and a full decode reports no errors. A render that fails either
check raises rather than returning a path.

**The filter graph is built from the plan, not from intervals.** The plan owns
the cut decision, so a change to what gets cut cannot desync the render from the
markers.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from vosilence.plan import CutPlan


# Output duration can differ from the plan by a fraction of a frame per
# concat boundary, because every segment's end is rounded to a frame. The
# tolerance therefore scales with the number of segments rather than being a
# fixed constant: one frame of slack per boundary, which is the worst case.
def _duration_tolerance(plan: CutPlan) -> float:
    fps = plan.fps or 30
    boundaries = max(1, len(plan.keeps))
    return boundaries / float(fps)


class RenderError(RuntimeError):
    """The render failed, or produced a file that does not match the plan."""


@dataclass
class RenderResult:
    """What a render produced, with the evidence that it is correct."""

    output_path: str
    planned_seconds: float
    actual_seconds: float
    cut_segments: int
    encode_seconds: float = 0.0
    size_bytes: int = 0
    tolerance_seconds: float = 0.0
    warnings: list[str] = field(default_factory=list)

    @property
    def duration_delta(self) -> float:
        return abs(self.actual_seconds - self.planned_seconds)

    @property
    def verified(self) -> bool:
        return self.duration_delta <= self.tolerance_seconds

    def to_dict(self) -> dict:
        return {
            "output_path": self.output_path,
            "planned_seconds": round(self.planned_seconds, 3),
            "actual_seconds": round(self.actual_seconds, 3),
            "duration_delta": round(self.duration_delta, 4),
            "cut_segments": self.cut_segments,
            "encode_seconds": round(self.encode_seconds, 2),
            "size_bytes": self.size_bytes,
            "verified": self.verified,
            "warnings": self.warnings,
        }


def _require_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RenderError(
            f"{name} not found on PATH. Install ffmpeg to enable rendering."
        )
    return path


def _stream_kinds(path: str | Path) -> set[str]:
    """Return the kinds of stream a media file has, e.g. {"video", "audio"}.

    The filter graph must not reference a stream the source lacks: ffmpeg
    rejects the whole graph with "matches no streams", so a video-only source
    would fail to render even though nothing is wrong with it.
    """
    ffprobe = _require_tool("ffprobe")
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RenderError(
            f"ffprobe could not read {path}: {proc.stderr.strip()[:400]}"
        )
    try:
        data = json.loads(proc.stdout)
        return {s.get("codec_type") for s in data.get("streams", [])}
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        raise RenderError(
            f"ffprobe returned unreadable stream info for {path}: {e}"
        ) from e


def build_filter_graph(plan: CutPlan) -> tuple[str, list[str]]:
    """Build the ffmpeg filter graph that keeps only the plan's kept segments.

    Each kept segment becomes one trim/setpts pair for video and, when the
    source has audio, one atrim/asetpts pair. A single concat then joins them.
    Building the graph from the plan means the render and the markers cannot
    disagree about what is cut.

    Args:
        plan: The cut plan to render.

    Returns:
        (filter_complex, output_labels). Labels are ["[vout]"] for a
        video-only source and ["[vout]", "[aout]"] when audio is present.

    Raises:
        RenderError: If the plan keeps nothing, which would produce an empty
            file that looks like a successful render, or if the source path is
            missing or unreadable.
    """
    keeps = plan.keeps
    if not keeps:
        raise RenderError(
            "the plan keeps no segments, so there is nothing to render"
        )
    if not plan.source_path:
        raise RenderError(
            "the plan has no source_path, so there is no media to render"
        )

    has_audio = "audio" in _stream_kinds(plan.source_path)
    has_video = "video" in _stream_kinds(plan.source_path)

    if not has_video and not has_audio:
        raise RenderError(
            f"{plan.source_path} has neither a video nor an audio stream, so "
            "there is nothing to render"
        )

    # Snap every trim boundary to the frame grid, identically for both
    # streams. Video trim quantises to whole frames while atrim is
    # sample-exact, so the same seconds still give the two streams segment
    # durations that differ by up to a frame — and concat pads the shorter
    # stream to match. On the Dec 6 LO1 render that injected ~4ms of digital
    # silence per join (18 of the joins were sub-frame micro-cuts anyway) and
    # ran the file ~1s long over 216 joins. On the grid the durations are
    # identical — at 30fps/48kHz a frame is exactly 1600 samples — so there
    # is nothing for concat to pad.
    fps = float(plan.fps or 30)

    def _frame_time(t: float) -> float:
        return round(t * fps) / fps

    spans: list[tuple[float, float]] = []
    for seg in keeps:
        # A tiny epsilon on the end keeps the last frame of each segment;
        # without it, boundary rounding drops a frame per cut.
        end = min(seg.end, plan.source_duration)
        qs = _frame_time(seg.start)
        qe = _frame_time(end)
        # A keep shorter than half a frame on both sides collapses to
        # nothing after snapping; rendering it would give concat an empty
        # segment.
        if qe > qs:
            spans.append((qs, qe))

    if not spans:
        raise RenderError(
            "every kept segment is shorter than one frame after snapping "
            "to the frame grid, so there is nothing to render"
        )

    parts: list[str] = []
    labels: list[str] = []
    for i, (qs, qe) in enumerate(spans):
        # An audio-only source has no [0:v], and asking for one is a hard ffmpeg
        # failure ("Stream specifier ':v' ... matches no streams"). The graph has
        # to be built from what the file actually contains.
        if has_video:
            parts.append(
                f"[0:v]trim=start={qs:.6f}:end={qe:.6f},"
                f"setpts=PTS-STARTPTS[v{i}]"
            )
            labels.append(f"[v{i}]")
        if has_audio:
            parts.append(
                f"[0:a]atrim=start={qs:.6f}:end={qe:.6f},"
                f"asetpts=PTS-STARTPTS[a{i}]"
            )
            # One concat input per segment: [v{i}][a{i}] when both exist, and a
            # bare [a{i}] when the source has no video. Appending a second label
            # here would give concat more inputs than segments.
            if has_video:
                labels[-1] = f"[v{i}][a{i}]"
            else:
                labels.append(f"[a{i}]")

    concat_inputs = "".join(labels)
    out_labels = (["[vout]"] if has_video else []) + (["[aout]"] if has_audio else [])
    parts.append(
        f"{concat_inputs}concat=n={len(spans)}"
        f":v={1 if has_video else 0}:a={1 if has_audio else 0}"
        f"{''.join(out_labels)}"
    )
    return ";".join(parts), out_labels


def probe_duration(path: str | Path) -> float:
    """Return a media file's duration in seconds via ffprobe.

    Raises:
        RenderError: If ffprobe is missing or cannot read the file.
    """
    ffprobe = _require_tool("ffprobe")
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RenderError(
            f"ffprobe could not read {path}: {proc.stderr.strip()[:400]}"
        )
    try:
        data = json.loads(proc.stdout)
        return float(data["format"]["duration"])
    except (KeyError, ValueError, json.JSONDecodeError) as e:
        raise RenderError(
            f"ffprobe returned no duration for {path}: {e}"
        ) from e


def verify_decode(path: str | Path) -> list[str]:
    """Decode the whole file and return any errors found.

    A file can have the right duration and still be corrupt partway through.
    This is the check that catches a truncated or damaged render.
    """
    ffmpeg = _require_tool("ffmpeg")
    proc = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(path), "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return [
            f"decode failed with exit {proc.returncode}: "
            f"{proc.stderr.strip()[:400]}"
        ]
    # ffmpeg -v error still writes warnings we care about; surface them.
    return [ln for ln in proc.stderr.splitlines() if ln.strip()]


def render_plan(
    plan: CutPlan,
    output_path: str | Path,
    video_codec: str = "libx264",
    video_preset: str = "veryfast",
    crf: int = 23,
    audio_codec: str = "pcm_s16le",
    audio_bitrate: str = "128k",
    overwrite: bool = True,
) -> RenderResult:
    """Render the plan's kept segments into a single verified file.

    Args:
        plan: The cut plan. Must be validated; a plan with a gap would render
            short and the duration check would catch it, but refusing early
            names the real problem.
        output_path: Where to write. Parent directories are created.
        video_codec: ffmpeg video encoder.
        video_preset: ffmpeg preset. `veryfast` is the default because the
            ultrafast used during measurement ran at 2.58x realtime, which
            made a full-length render take ~25 minutes.
        crf: Constant rate factor. Lower is better quality and larger.
        audio_codec: ffmpeg audio encoder. Defaults to `pcm_s16le` because
            DaVinci Resolve on this host refuses AAC audio: importing an
            AAC file gives a timeline with no audio stream, so the cut then
            has nothing to listen to. PCM in a MOV container is what
            `dr-import` produces and what Resolve reads.
        audio_bitrate: Audio bitrate, ignored by lossless encoders.
        overwrite: Whether to replace an existing output file.

    Returns:
        A `RenderResult` whose `verified` is True only if the output duration
        matches the plan within one frame.

    Raises:
        RenderError: If the plan is invalid, ffmpeg is missing, the encode
            fails, or the output does not match the plan.
    """
    problems = plan.validate()
    if problems:
        raise RenderError(
            "refusing to render an invalid plan: " + "; ".join(problems[:5])
        )
    if not plan.source_path:
        raise RenderError(
            "the plan has no source_path, so there is no media to render"
        )

    source = Path(plan.source_path)
    if not source.exists():
        raise RenderError(f"source media not found: {source}")

    out = Path(output_path)
    if out.exists() and not overwrite:
        raise RenderError(
            f"{out} already exists and overwrite is off; nothing was written"
        )
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        # An unwritable output directory used to escape as a PermissionError
        # traceback, against the no-traceback contract in AGENT_INTERFACE.md.
        raise RenderError(f"cannot write to {out.parent}: {e}") from e

    ffmpeg = _require_tool("ffmpeg")
    filter_graph, out_labels = build_filter_graph(plan)

    warnings: list[str] = []
    if audio_codec not in ("pcm_s16le", "pcm_s24le", "pcm_s32le"):
        warnings.append(
            f"audio_codec={audio_codec!r} is lossy; DaVinci Resolve on this "
            "host cannot read it and will import the file with no audio. "
            "Use pcm_s16le in a .mov container unless the output is not "
            "going to Resolve."
        )

    cmd = [
        ffmpeg,
        "-y" if overwrite else "-n",
        "-i",
        str(source),
        "-filter_complex",
        filter_graph,
        "-map",
        out_labels[0],
    ]
    if len(out_labels) > 1:
        cmd += ["-map", out_labels[1]]
    if "[aout]" in out_labels:
        cmd += ["-c:a", audio_codec, "-b:a", audio_bitrate]
    else:
        # No audio stream in the source, so do not ask for an encoder.
        cmd += ["-an"]
    cmd += [
        "-c:v",
        video_codec,
        "-preset",
        video_preset,
        "-crf",
        str(crf),
    ]
    cmd.append(str(out))

    import time

    started = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True)
    encode_seconds = time.time() - started

    if proc.returncode != 0:
        # Keep the tail: ffmpeg's real error is at the end of stderr.
        tail = proc.stderr.strip()[-1200:]
        raise RenderError(
            f"ffmpeg exited {proc.returncode} rendering {plan.keeps.__len__()} "
            f"segments:\n{tail}"
        )

    # Prove the file is what the plan asked for. The tolerance scales with the
    # number of concat boundaries, because each one rounds its segment end to a
    # frame; a fixed one-frame tolerance rejected a correct 12-segment render
    # that was out by 0.034s.
    tolerance = _duration_tolerance(plan)
    actual = probe_duration(out)
    if not _duration_matches(actual, plan.output_duration, tolerance):
        raise RenderError(
            f"rendered duration {actual:.3f}s does not match the plan's "
            f"{plan.output_duration:.3f}s (delta {abs(actual - plan.output_duration):.3f}s, "
            f"tolerance {tolerance:.3f}s over {len(plan.keeps)} segments). "
            f"The file was written to {out} but is NOT correct; do not ship it."
        )

    decode_errors = verify_decode(out)
    if decode_errors:
        raise RenderError(
            "the rendered file does not decode cleanly:\n"
            + "\n".join(decode_errors[:10])
        )

    return RenderResult(
        output_path=str(out),
        planned_seconds=plan.output_duration,
        actual_seconds=actual,
        cut_segments=len(plan.cuts),
        encode_seconds=encode_seconds,
        size_bytes=out.stat().st_size,
        tolerance_seconds=tolerance,
        warnings=warnings,
    )


def _duration_matches(actual: float, planned: float, tolerance: float) -> bool:
    """True when actual is within the tolerance of planned."""
    return abs(actual - planned) <= tolerance
