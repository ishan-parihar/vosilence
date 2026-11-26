"""Silence detection via ffmpeg silencedetect.

Wraps ffmpeg's silencedetect filter to produce a list of Interval objects
(start, end, is_silent), then optimizes them with interval merging and
edge-stretching to produce clean cut ranges.
"""

import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Interval:
    """A time interval in the media file.

    is_silent=True means this interval is silence (a candidate for cutting).
    is_silent=False means this interval contains audible content (keep it).

    `reason` records why a silent interval is silent, when the answer is not
    "the detector heard nothing". It is `None` for ordinary detected silence
    and `Reason.FILLER` / `Reason.OBJECTIVE` for a span some other layer marked
    for removal. `_apply_padding` exempts a non-silence reason from shrinking,
    because a 0.3s filler cut would otherwise be erased by 0.3s of padding on
    each side.
    """

    start: float
    end: float
    is_silent: bool = False
    reason: object | None = None

    @property
    def duration(self) -> float:
        return self.end - self.start

    def __repr__(self) -> str:
        kind = "SILENCE" if self.is_silent else "AUDIBLE"
        return f"Interval({self.start:.2f}-{self.end:.2f} {kind} {self.duration:.2f}s)"


@dataclass
class Intervals:
    """A collection of Interval objects covering a media file's full duration."""

    intervals: list[Interval] = field(default_factory=list)

    @property
    def duration(self) -> float:
        if not self.intervals:
            return 0.0
        return self.intervals[-1].end

    @property
    def audible_intervals(self) -> list[Interval]:
        """Return only the non-silent (audible) intervals."""
        return [iv for iv in self.intervals if not iv.is_silent]

    @property
    def silent_intervals(self) -> list[Interval]:
        """Return only the silent intervals (cut candidates)."""
        return [iv for iv in self.intervals if iv.is_silent]

    def optimize(
        self,
        short_interval_threshold: float = 0.3,
        stretch_time: float = 0.25,
    ) -> "Intervals":
        """Merge tiny intervals and stretch audible edges.

        - Combines intervals shorter than *short_interval_threshold* into
          their neighbors so we don't get flickering cut points.
        - Expands audible intervals by *stretch_time* seconds on each side
          (shrink silence), so speech gets a natural breath around it.

        Note on the stretch magnitude: unsilence (the upstream engine whose
        detection this ports) stretches by ``stretch_time / 2`` on each side.
        We use the full ``stretch_time`` per side. This is deliberate: it
        gives roughly twice the breathing room, which reads as less clipped
        on multi-speaker recordings. Do not "fix" this to match unsilence
        without re-listening to the result.
        """
        if not self.intervals:
            return self

        # Phase 1: combine short intervals
        combined: list[Interval] = []
        current = Interval(start=0, end=0, is_silent=False)

        for interval in self.intervals:
            if interval.duration <= short_interval_threshold:
                # Too short: merge into current
                current.end = interval.end
            elif current.is_silent == interval.is_silent and current.duration > 0:
                # Same type as current: merge
                current.end = interval.end
            else:
                if current.duration > 0:
                    combined.append(current)
                current = interval
                # Don't copy — we own it now

        if current.duration > 0:
            combined.append(current)

        # Phase 2: stretch audible intervals (expand keep regions)
        if not combined:
            return self

        stretched: list[Interval] = []
        for i, interval in enumerate(combined):
            if not interval.is_silent:
                # Audible: expand by stretch_time on each side
                new_start = interval.start
                new_end = interval.end

                # Expand start boundary into preceding silence
                if i > 0 and combined[i - 1].is_silent:
                    new_start = max(
                        combined[i - 1].start,
                        interval.start - stretch_time,
                    )

                # Expand end boundary into following silence
                if i < len(combined) - 1 and combined[i + 1].is_silent:
                    new_end = min(
                        combined[i + 1].end,
                        interval.end + stretch_time,
                    )

                stretched.append(Interval(new_start, new_end, is_silent=False))
            else:
                # Silence: shrink by stretch_time on each side (don't cut
                # right at the speech boundary)
                new_start = interval.start
                new_end = interval.end

                if i > 0:
                    new_start = min(interval.end, interval.start + stretch_time)
                if i < len(combined) - 1:
                    new_end = max(interval.start, interval.end - stretch_time)

                if new_end > new_start:
                    stretched.append(Interval(new_start, new_end, is_silent=True))

        self.intervals = stretched

        # Post-stretch merge: the stretch can make adjacent audible intervals
        # overlap when a short silence between them was dropped. Merge them.
        if len(self.intervals) > 1:
            merged = [self.intervals[0]]
            for iv in self.intervals[1:]:
                if merged[-1].is_silent == iv.is_silent:
                    merged[-1].end = iv.end
                elif not iv.is_silent and not merged[-1].is_silent and iv.start <= merged[-1].end:
                    # Two adjacent audible intervals overlap (silence between them was dropped)
                    merged[-1].end = iv.end
                else:
                    merged.append(iv)
            self.intervals = merged

        return self

    def to_cut_plan(self) -> dict:
        """Report the plan in the legacy display schema.

        This is a read-only view for callers that want the short names
        (`silences`, `kept`, `cut_seconds`, `new_duration`). It delegates to
        `CutPlan.to_dict`, which owns those names, so a change to the cut
        arithmetic cannot drift between two definitions.
        """
        from vosilence.build import build_plan

        # An empty interval list has no plan to report, and `build_plan` says
        # so. "Nothing was detected" must read as that, not as a crash in a
        # display path.
        if not self.intervals:
            return {
                "duration": round(self.duration, 3),
                "silences": [],
                "kept": [],
                "cut_seconds": 0.0,
                "new_duration": round(self.duration, 3),
            }

        return build_plan(self).to_dict()


def _audio_stream_kinds(path: Path) -> set[str]:
    """The stream kinds a media file has, from ffprobe.

    `render._stream_kinds` solves the same problem for the encode side: a filter
    graph that names a stream the source lacks is rejected wholesale. Here the
    ask is the narrower "does it have audio at all".

    Deliberately permissive on failure: an unreadable probe returns an empty
    set only when the file is genuinely empty, and a probe that errors must not
    stop a detection that would otherwise have worked. The stream check is a
    courtesy, not a gate.
    """
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {"?"}
    try:
        proc = subprocess.run(
            [
                ffprobe, "-v", "error",
                "-show_entries", "stream=codec_type",
                "-of", "json", str(path),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        return {"?"}
    if proc.returncode != 0:
        return {"?"}
    try:
        data = json.loads(proc.stdout)
        return {s.get("codec_type") for s in data.get("streams", [])}
    except (json.JSONDecodeError, AttributeError, TypeError):
        return {"?"}


def detect_silence(
    input_file: str | Path,
    silence_level: float = -35.0,
    min_duration: float = 0.5,
) -> Intervals:
    """Detect silence in a media file using ffmpeg silencedetect.

    Args:
        input_file: Path to the media file (video or audio).
        silence_level: Threshold in dB below which audio is considered silent.
        min_duration: Minimum duration of silence (in seconds) to detect.

    Returns:
        An Intervals object covering the full duration of the file.
    """
    input_path = Path(input_file)
    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_file}")

    # Silence is an audio property, so refuse a file with no audio stream before
    # spending ffmpeg on it. Without this the failure is exit code 234 and
    # "Output file does not contain any stream", which names ffmpeg's confusion
    # rather than the cause or the remedy. The probe returns "?" when it could
    # not tell, and "?" is not a refusal: only a positive answer is acted on.
    kinds = _audio_stream_kinds(input_path)
    if kinds != {"?"} and "audio" not in kinds:
        raise ValueError(
            f"{input_file} has no audio stream, so there is no silence to "
            "detect. vosilence cuts silence from recordings, not shot "
            "boundaries from video."
        )

    # Stream ffmpeg stderr line by line. For a 72-minute file this keeps
    # memory flat instead of buffering hundreds of KB of silence markers.
    # unsilence does the same, for the same reason.
    command = [
        "ffmpeg",
        "-nostats",
        "-i", str(input_path),
        "-vn",
        "-af", f"silencedetect=noise={silence_level}dB:d={min_duration}",
        "-f", "null",
        "-",
    ]

    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        universal_newlines=True,
    )
    if process.stdout is None:  # pragma: no cover - defensive
        raise RuntimeError("ffmpeg produced no output stream")
    stderr_lines = process.stdout.readlines()
    try:
        process.wait(timeout=600)
    except subprocess.TimeoutExpired as e:
        # TimeoutExpired subclasses SubprocessError, not RuntimeError, so the
        # CLI's `except RuntimeError` did not catch it and a 120-minute
        # recording on a slow or network filesystem produced a traceback
        # instead of a reason. Raising RuntimeError keeps one error vocabulary
        # for every caller of this module.
        process.kill()
        raise RuntimeError(
            f"ffmpeg did not finish within 600s on {input_path}; a recording "
            "this long on a slow filesystem can exceed it. Detecting on a "
            "shorter excerpt, or raising this limit, avoids it."
        ) from e
    if process.returncode != 0:
        raise RuntimeError(
            f"ffmpeg failed with exit code {process.returncode} on {input_path}"
        )

    intervals = _parse_silencedetect_output("".join(stderr_lines))
    intervals.optimize(
        short_interval_threshold=min_duration,
        stretch_time=min(0.3, min_duration * 0.5),
    )
    return intervals


def _parse_silencedetect_output(stderr: str) -> Intervals:
    """Parse ffmpeg silencedetect stderr output into Intervals."""
    intervals: list[Interval] = []
    current_silence_start: float | None = None
    duration: float = 0.0

    for line in stderr.splitlines():
        # Match duration line: "Duration: 01:12:23.67" or "Duration: 00:00:10"
        # The fractional part is optional: some containers report whole seconds.
        dur_match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)", line)
        if dur_match:
            h, m, s = dur_match.groups()
            duration = int(h) * 3600 + int(m) * 60 + float(s)
            continue

        # Match silence start: "[silencedetect @ ...] silence_start: 3.9"
        start_match = re.search(r"silence_start:\s*(-?\d+\.?\d*)", line)
        if start_match:
            current_silence_start = float(start_match.group(1))
            continue

        # Match silence end: "[silencedetect @ ...] silence_end: 5.9 | silence_duration: 2.0"
        end_match = re.search(
            r"silence_end:\s*(-?\d+\.?\d*)\s*\|\s*silence_duration:\s*(\d+\.?\d*)",
            line,
        )
        if end_match and current_silence_start is not None:
            silence_end = float(end_match.group(1))
            silence_start = current_silence_start

            # Add audible interval before this silence (from the end of the
            # last interval to the start of this silence)
            audible_start = intervals[-1].end if intervals else 0.0
            if silence_start > audible_start:
                intervals.append(
                    Interval(start=audible_start, end=silence_start, is_silent=False)
                )

            # Add the silence itself
            intervals.append(
                Interval(start=silence_start, end=silence_end, is_silent=True)
            )

            current_silence_start = None
            continue

    # Handle trailing silence (no silence_end marker = silence to end of file)
    if current_silence_start is not None and duration > 0:
        # The audible gap before the trailing silence starts where the last
        # interval ends (not where the last audible interval ends, which may
        # not exist if the file starts with silence)
        audible_start = intervals[-1].end if intervals else 0.0
        if audible_start < current_silence_start:
            intervals.append(
                Interval(start=audible_start, end=current_silence_start, is_silent=False)
            )
        intervals.append(
            Interval(start=current_silence_start, end=duration, is_silent=True)
        )

    # If no silences found at all, the whole file is audible
    if not intervals and duration > 0:
        intervals.append(Interval(start=0, end=duration, is_silent=False))

    # Fill any gap between last interval end and duration
    if intervals and duration > intervals[-1].end:
        intervals.append(
            Interval(
                start=intervals[-1].end,
                end=duration,
                is_silent=False,
            )
        )

    # Merge adjacent intervals of the same type
    if intervals:
        merged = [intervals[0]]
        for iv in intervals[1:]:
            if merged[-1].is_silent == iv.is_silent:
                merged[-1].end = iv.end
            else:
                merged.append(iv)
        intervals = merged

    return Intervals(intervals)
