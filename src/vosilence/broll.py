"""Place b-roll over the active timeline without rebuilding it.

This is the second thing the operator asked for: "adding videos/photos, at
certain places for auto-editing". The constraint is L1 -- the in-place edit on
the active timeline is the product, so b-roll is an *overlay* on a higher video
track, never a replacement timeline.

What was measured on Resolve Studio 21.0.4.5 before this module was written:

- `MediaPool.AppendToTimeline` with `trackIndex: 2` on a timeline that has one
  video track returns `[None]`, places nothing, and raises no error. That is a
  silent no-op, and it is the failure this module exists to catch.
- `Timeline.AddTrack("video")` returns True and the track count goes 1 -> 2.
- With the track present, the same append places the clip at the requested
  absolute `recordFrame`, and track 1 is untouched.

So the sequence is: ensure the track exists, append, then **re-read the track**
and assert the item is where it was asked to be. Trusting the append's return
value is exactly the mistake the Resolve MCP's own `_snapshot_track_item_counts`
comment warns about, and the same rule as L4.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from vosilence.incut import VIDEO_MEDIA_TYPE, CutError


@dataclass(frozen=True)
class BrollCue:
    """One b-roll placement, in source-media seconds.

    `at_source` is where the cue sits in the *source* media, before any cut.
    The caller maps it to an output frame with `CutPlan.output_offset`, because
    after the silence cut every source instant after the first cut sits earlier
    in the timeline by the total length of the cuts before it.
    """

    media_path: str
    at_source: float
    duration: float = 2.0
    track_index: int = 2


@dataclass
class BrollResult:
    """What was placed, and the evidence."""

    timeline_name: str
    placed: int = 0
    failed: list[str] = field(default_factory=list)
    # The track the b-roll actually landed on. Defaulted because a run that
    # placed nothing on any track has nothing to report, and a caller reading a
    # default back must treat it as "unknown" rather than "track 2" -- it is not
    # the answer to a question that was asked.
    track_index: int | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def verified(self) -> bool:
        """True only if every cue landed and nothing failed."""
        return self.placed > 0 and not self.failed


def ensure_video_track(timeline, track_index: int) -> bool:
    """Make sure `track_index` exists. True if it already did.

    Resolve silently ignores an append to a track that does not exist, so this
    is not an optimisation -- without it the append is a no-op that reports
    nothing.
    """
    existing = timeline.GetTrackCount("video")
    if existing >= track_index:
        return True
    added = timeline.AddTrack("video")
    if not added:
        raise CutError(
            f"could not add video track {track_index}: the timeline has "
            f"{existing} and AddTrack refused"
        )
    if timeline.GetTrackCount("video") < track_index:
        raise CutError(
            f"AddTrack reported success but the timeline still has "
            f"{timeline.GetTrackCount('video')} video tracks, need {track_index}"
        )
    return False


def place_broll(
    cues: list[BrollCue],
    output_frames: list[int],
    resolve=None,
    timeline=None,
    media_pool=None,
    fps: float = 30.0,
) -> BrollResult:
    """Overlay b-roll on the active timeline at the given output frames.

    Args:
        cues: The b-roll to place. `cues[i]` is placed at `output_frames[i]`.
        output_frames: Absolute timeline frames, already mapped out of source
            time by the caller (see `BrollCue.at_source`).
        resolve: Resolve handle. Defaults to a fresh connection.
        timeline: Timeline to place on. Defaults to the active one.
        media_pool: Media pool. Defaults to the current project's.
        fps: Frame rate of that timeline. The clip's own length is converted
            with it, so a caller building a 24fps edit gets 24 frames per
            second of b-roll rather than 30.

    Returns:
        A `BrollResult`. `verified` is True only if every cue landed.

    Raises:
        CutError: If Resolve is unreachable, the track cannot be created, or a
            cue's media cannot be imported.
    """
    from vosilence.resolve import get_current_timeline, get_media_pool, get_resolve

    if len(cues) != len(output_frames):
        raise CutError(
            f"{len(cues)} cue(s) but {len(output_frames)} frame(s): every cue "
            "needs exactly one position"
        )

    # The connection is only needed for the pieces that were not injected.
    # Connecting first would make a caller that supplies its own timeline and
    # media pool (every test, and any embedding) depend on Resolve running
    # even though it passes everything the function uses.
    if timeline is None or media_pool is None:
        try:
            resolve = get_resolve() if resolve is None else resolve
        except (RuntimeError, ConnectionError) as exc:
            raise CutError(f"Resolve is not reachable: {exc}") from exc

    if timeline is None:
        timeline = get_current_timeline(resolve)
    if not timeline:
        raise CutError("no active timeline: open the timeline to place b-roll on")

    if media_pool is None:
        media_pool = get_media_pool(resolve)
    if not media_pool:
        raise CutError("no media pool")

    result = BrollResult(timeline_name=timeline.GetName())
    tracks_used: list[int] = []

    # Group cues by track so each track is ensured once.
    by_track: dict[int, list[tuple[BrollCue, int]]] = {}
    for cue, frame in zip(cues, output_frames, strict=True):
        by_track.setdefault(cue.track_index, []).append((cue, frame))

    for track_index, items in by_track.items():
        ensure_video_track(timeline, track_index)

        infos = []
        for cue, frame in items:
            path = Path(cue.media_path)
            if not path.exists():
                raise CutError(f"b-roll media not found: {path}")
            imported = media_pool.ImportMedia(str(path))
            if not imported:
                raise CutError(f"could not import b-roll media: {path}")
            item = imported[0] if isinstance(imported, list) else imported

            frames = int(item.GetClipProperty("Frames") or 0)
            if frames <= 0:
                raise CutError(
                    f"{path} reports {frames} frames; refusing to place a clip "
                    "with no duration"
                )
            # A still has no audio stream. Asking for one is what makes the
            # append fail silently, so only video is requested here.
            # The clip's length goes through the timeline's own rate: 30 was
            # hard-coded while every other frame in this module came from
            # `plan.fps`, so a 24fps edit asked for 30 frames per second of
            # b-roll and then verified against its own wrong request.
            infos.append({
                "mediaPoolItem": item,
                "startFrame": 0,
                "endFrame": min(int(cue.duration * fps), frames),
                "recordFrame": int(frame),
                "trackIndex": track_index,
                "mediaType": VIDEO_MEDIA_TYPE,
            })

        placed = media_pool.AppendToTimeline(infos)
        # Resolve returns one entry per info. A None means that clip was not
        # placed. This is the silent no-op measured on 21.0.4, and it must be
        # loud here.
        missing = sum(1 for entry in (placed or []) if entry is None)
        if placed is None or missing:
            result.failed.append(
                f"track {track_index}: {missing or len(infos)} of {len(infos)} "
                "clip(s) were not placed (AppendToTimeline returned no item)"
            )
            continue

        # Verify by re-reading the track, not by trusting the append.
        # A start-frame match alone is a weak check: a clip whose end is wrong
        # plays for the wrong duration while the count still agrees. So the end
        # is compared to the length actually requested.
        on_track = timeline.GetItemListInTrack("video", track_index) or []
        before = len(on_track) - len(infos)
        for (cue, frame), info in zip(items, infos, strict=True):
            requested = info["endFrame"]
            hit = any(
                it.GetStart() == frame and it.GetEnd() == frame + requested
                for it in on_track
            )
            if not hit:
                result.failed.append(
                    f"{Path(cue.media_path).name} at frame {frame} is not on "
                    f"track {track_index} at length {requested}; the cue did "
                    "not land as asked"
                )
            else:
                result.placed += 1

        tracks_used.append(track_index)

        if before < 0:
            result.warnings.append(
                f"track {track_index} holds fewer items than were placed; "
                "something else may have been removed"
            )

    # One track is the case `broll` is used for; more than one means the cues
    # asked for several, and the single field cannot name them all. It is then
    # reported as None rather than as the last one visited, which would read as
    # if every cue had landed there.
    result.track_index = (
        tracks_used[0] if len(set(tracks_used)) == 1 else None
    )

    return result


def frames_for_cues(cues: list[BrollCue], cut_plan) -> list[int]:
    """Map each cue's source time to an output frame on the cut timeline.

    A cue's `at_source` is in source-media seconds, but b-roll is placed on the
    timeline the cut produced. Every source instant after the first cut sits
    earlier in the output by the total length of the cuts before it, so the cue
    has to go through `CutPlan.output_offset` rather than being multiplied by
    the frame rate directly.

    Args:
        cues: The cues to place.
        cut_plan: The plan the timeline was cut from. Supplies the offset and
            the frame rate.

    Returns:
        One absolute output frame per cue, in cue order.

    Raises:
        CutError: If a cue maps outside the cut timeline, which would place
            b-roll past the end where nothing can see it.
    """
    fps = cut_plan.fps
    out_duration = cut_plan.output_duration
    frames: list[int] = []
    for cue in cues:
        if cue.at_source < 0 or cue.at_source > cut_plan.source_duration + 1e-6:
            raise CutError(
                f"cue at {cue.at_source}s falls outside the source media "
                f"[0, {cut_plan.source_duration:.3f}]"
            )
        output_seconds = cut_plan.output_offset(cue.at_source)
        frame = round(output_seconds * fps)
        if output_seconds > out_duration + 1e-6:
            raise CutError(
                f"cue at {cue.at_source}s maps to {output_seconds:.3f}s in the "
                f"output, past the {out_duration:.3f}s the cut produces"
            )
        frames.append(frame)
    return frames
