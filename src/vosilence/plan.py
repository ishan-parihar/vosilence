"""The cut plan: the single authority for what gets cut and why.

Every layer upstream produces candidates. Exactly one layer decides. This
module is that layer, and `CutPlan` is the only object the Resolve backend and
the render backend both consume.

Why a plan object and not a list of intervals:

1. `Interval.is_silent` was doing two jobs at once: "is this acoustic silence"
   and "should this be cut". `refine._apply_padding` expands every
   `is_silent=False` interval by `padding_sec` on each side, which means a
   filler-word cut marked silent and shorter than `2 * padding_sec` would be
   erased by the padding pass. The STT layer cuts speech, not silence, so the
   boolean cannot carry it.

2. Two code paths computed boundaries and disagreed: raw detection reported one
   count, refinement another, and the CLI a third. A plan is computed once and
   every consumer reads the same numbers.

`Segment` therefore separates the acoustic fact (`source: silence | speech`)
from the editorial decision (`action: keep | cut`) from the reason the decision
was made (`reason: silence | filler | objective | protected`). The STT layer adds
segments with `source="speech"` and `reason="filler"` without touching the
padding logic that would have deleted them.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class Action(str, Enum):
    """What happens to this segment in the output."""

    KEEP = "keep"
    CUT = "cut"


class Reason(str, Enum):
    """Why the decision was made.

    `SILENCE` is the only reason silence detection can produce. `FILLER` and
    `OBJECTIVE` belong to the STT layer; `PROTECTED` marks a region the profile
    forbids cutting even though it is silent.
    """

    SILENCE = "silence"
    FILLER = "filler"
    OBJECTIVE = "objective"
    PROTECTED = "protected"


class Source(str, Enum):
    """What the audio in this range actually is, as measured.

    Kept separate from `action` because a filler word is speech that we cut,
    and a protected prayer is silence that we keep. Collapsing the two is the
    bug this module exists to prevent.
    """

    SILENCE = "silence"
    SPEECH = "speech"


@dataclass
class Segment:
    """One span of the media with a decision attached.

    Attributes:
        start: Seconds from the start of the media.
        end: Seconds from the start of the media, exclusive.
        action: keep or cut.
        source: what the audio is, as measured.
        reason: why the action was chosen.
        meta: Free-form payload. The STT layer stores word indices here so a
            cut can be traced back to the transcript that justified it. It is
            not written to the plan artefact while it is empty: that was 210
            `"meta": {}` objects on every plan for a field nothing read. A
            caller that fills it gets it back through `from_dict`; a caller
            that does not gets a plan file without the noise.
    """

    start: float
    end: float
    action: Action = Action.KEEP
    source: Source = Source.SILENCE
    reason: Reason = Reason.SILENCE
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def is_cut(self) -> bool:
        return self.action is Action.CUT

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        # asdict leaves Enum members as Enum instances; JSON wants their values.
        d["action"] = self.action.value
        d["source"] = self.source.value
        d["reason"] = self.reason.value
        # `meta` is the one field nothing in this repo writes. Emitting it empty
        # put an object per segment in every plan file -- 210 of them -- for a
        # reader that does not exist yet. It is dropped when empty and kept
        # when a caller (the STT layer) puts something in it, so the field is
        # still available without costing every reader a branch.
        if not self.meta:
            del d["meta"]
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Segment:
        return cls(
            start=float(d["start"]),
            end=float(d["end"]),
            action=Action(d.get("action", "keep")),
            source=Source(d.get("source", "silence")),
            reason=Reason(d.get("reason", "silence")),
            meta=dict(d.get("meta") or {}),
        )

    def __repr__(self) -> str:
        return (
            f"Segment({self.start:.2f}-{self.end:.2f} "
            f"{self.action.value.upper()} {self.reason.value} "
            f"src={self.source.value} {self.duration:.2f}s)"
        )


class PlanError(RuntimeError):
    """The cut plan is not usable, and the reason must be seen."""


@dataclass
class CutPlan:
    """The authoritative answer to "what gets cut, and what is left".

    Invariants, checked by `validate()` and asserted at construction time by
    every caller that matters:

    - Segments are ordered, non-overlapping, and contiguous from 0.
    - The last segment ends at `source_duration`.
    - Every second of the media is in exactly one segment, so a render can
      never silently drop audio.
    """

    segments: list[Segment] = field(default_factory=list)
    source_duration: float = 0.0
    source_path: str = ""
    fps: int = 30
    profile: str = "speech"
    params: dict[str, Any] = field(default_factory=dict)

    # ---- derived views -------------------------------------------------

    @property
    def cuts(self) -> list[Segment]:
        return [s for s in self.segments if s.is_cut]

    @property
    def keeps(self) -> list[Segment]:
        return [s for s in self.segments if not s.is_cut]

    @property
    def cut_seconds(self) -> float:
        return sum(s.duration for s in self.cuts)

    @property
    def output_duration(self) -> float:
        """What the rendered file will last, in seconds."""
        return sum(s.duration for s in self.keeps)

    @property
    def kept_fraction(self) -> float:
        if self.source_duration <= 0:
            return 0.0
        return self.output_duration / self.source_duration

    # ---- construction --------------------------------------------------

    @classmethod
    def from_segments(
        cls,
        segments: list[Segment],
        source_duration: float,
        **meta: Any,
    ) -> CutPlan:
        """Build a plan and refuse one that does not tile the source.

        Refusing here rather than at render time is the point: a plan with a
        hole produces a short file that looks like a successful render.
        """
        plan = cls(
            segments=sorted(segments, key=lambda s: s.start),
            source_duration=source_duration,
            **meta,
        )
        problems = plan.validate()
        if problems:
            raise PlanError(
                "cut plan is not contiguous: " + "; ".join(problems[:5])
            )
        return plan

    def validate(self) -> list[str]:
        """Return every structural problem with the plan, empty when sound."""
        problems: list[str] = []
        if not self.segments:
            return ["plan has no segments"]

        cursor = 0.0
        for i, seg in enumerate(self.segments):
            if seg.end <= seg.start:
                problems.append(
                    f"segment {i} is empty or inverted "
                    f"({seg.start:.3f}-{seg.end:.3f})"
                )
            if seg.start < cursor - 1e-6:
                problems.append(
                    f"segment {i} overlaps the previous one "
                    f"(starts {seg.start:.3f}, expected >= {cursor:.3f})"
                )
            elif seg.start > cursor + 1e-6:
                problems.append(
                    f"gap before segment {i}: {cursor:.3f} -> {seg.start:.3f} "
                    f"({seg.start - cursor:.3f}s of media unaccounted for)"
                )
            cursor = max(cursor, seg.end)

        if abs(cursor - self.source_duration) > 1e-3:
            problems.append(
                f"plan covers {cursor:.3f}s but the media is "
                f"{self.source_duration:.3f}s"
            )
        return problems

    # ---- serialisation -------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "source_path": self.source_path,
            "source_duration": self.source_duration,
            "fps": self.fps,
            "profile": self.profile,
            "params": self.params,
            "summary": {
                "segments": len(self.segments),
                "cuts": len(self.cuts),
                "keeps": len(self.keeps),
                "cut_seconds": round(self.cut_seconds, 3),
                "output_seconds": round(self.output_duration, 3),
                "kept_fraction": round(self.kept_fraction, 4),
            },
            "segments": [s.to_dict() for s in self.segments],
            # Legacy aliases. `detect --json` callers and the original export
            # format used these names, and a plan is a superset of that shape.
            # Keeping them means one schema change did not break every reader.
            "duration": self.source_duration,
            "new_duration": round(self.output_duration, 3),
            "cut_seconds": round(self.cut_seconds, 3),
            "silences": [
                {"start": s.start, "end": s.end} for s in self.cuts
            ],
            "kept": [
                {"start": s.start, "end": s.end} for s in self.keeps
            ],
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> CutPlan:
        """Rebuild a plan from JSON without re-validating contiguity.

        A plan on disk is a record of a decision. If the file is corrupt the
        render step's own checks will catch it, and refusing to load would
        destroy the evidence needed to see why.
        """
        return cls(
            segments=[Segment.from_dict(s) for s in d.get("segments", [])],
            source_duration=float(d.get("source_duration", 0.0)),
            source_path=d.get("source_path", ""),
            fps=int(d.get("fps", 30)),
            profile=d.get("profile", "speech"),
            params=dict(d.get("params") or {}),
        )

    # ---- frame maths ---------------------------------------------------

    def cut_frames(self) -> list[tuple[int, int]]:
        """Cut ranges as (start_frame, end_frame), inclusive start, exclusive end.

        Frames are relative to the media, not to a timeline. Resolve timelines
        anchor at a nonzero absolute frame (108000 on an hour-start 30fps
        timeline), so the Resolve backend adds the timeline's own start frame
        before calling AddMarker. Mixing the two spaces is what put every
        marker out of view once already.
        """
        return [
            (round(s.start * self.fps), round(s.end * self.fps))
            for s in self.cuts
        ]

    def marker_frame_ids(self) -> list[int]:
        """Frame ids for the cut markers, relative to the media start."""
        return [start for start, _ in self.cut_frames()]

    def output_offset(self, source_time: float) -> float:
        """Map a time in the source to the same instant in the rendered output.

        A marker placed on the source media uses source time. A marker placed
        on the *rendered file* cannot: the render has already removed the cuts,
        so every source instant after the first cut sits earlier in the output
        by the total length of the cuts before it. This is that shift.

        Marks the review timeline built on the edited file, where a marker at
        the source time would drift further out of place the longer the
        recording runs. On the real recording the last cut would be off by
        388 seconds, which is to say pointing at a completely different part
        of the talk.
        """
        removed = 0.0
        for seg in self.segments:
            if seg.end <= source_time:
                if seg.is_cut:
                    removed += seg.duration
            elif seg.start < source_time < seg.end:
                if seg.is_cut:
                    removed += source_time - seg.start
                break
            else:
                break
        return source_time - removed

    def output_cut_frames(self) -> list[tuple[int, int]]:
        """Cut ranges in the rendered output's frame space.

        These are the joins: the instant in the output where two kept spans
        meet. A cut range in the output is degenerate by definition (the cut
        is gone), so what a reviewer needs marked is the boundary, not a span.

        A cut at the very end of the media has no span after it, so there is
        nothing to join: its boundary is the timeline's last frame, not a cut
        between two things. Emitting it produces one marker per cut rather
        than one per join, and the extra marker sits at the end of the timeline
        where it looks like the file simply ends there. On the real recording
        that made 211 markers for 210 joins.

        The running position accumulates **rounded frame counts**, not float
        seconds. Accumulating floats and rounding only when a cut is emitted
        drifts against what was actually placed: on the real plan the last
        boundary came out at 118670 while the timeline ends at 118667, so the
        final marker fell outside the range and was dropped, leaving a cut that
        reported 104 of 105 markers with no visible cause.
        """
        frames: list[tuple[int, int]] = []
        position = 0
        for seg in self.segments:
            if seg.is_cut:
                # A trailing cut ends at the media's last frame. Its boundary is
                # the end of the timeline, so it marks nothing to review.
                if seg.end < self.source_duration:
                    frames.append((position, position))
            else:
                position += round(seg.end * self.fps) - round(seg.start * self.fps)
        return frames

    def output_boundary_frames(self) -> list[int]:
        """Frame ids in the rendered output where a cut used to be.

        This is what the review timeline on the edited file is marked with:
        one marker per join, in output time.
        """
        return [start for start, _ in self.output_cut_frames()]
