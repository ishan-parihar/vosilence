"""Cut a timeline in place by placing the kept segments.

This is the backend AD-005 describes. It does not render anything and it does
not create a parallel timeline: it rebuilds the *active* timeline from the
plan's kept segments, so the timeline the operator is looking at becomes the
edit.

How it works, and why this shape:

`MediaPool.AppendToTimeline` takes a list of clipInfo dicts, each naming a
source in/out and a record frame. Passing the kept segments instead of the whole
clip produces an edit with no holes. This is the mechanism; `Timeline` has no
split and `TimelineItem` has no delete, so "delete the silence" is not
expressible, but "place what survives" is.

Measured on Studio 21.0.4.5: kept spans of 150 and 210 frames appended as video
and audio produced a 360-frame timeline with both streams present and paired.

Two failure modes this module is built around, both silent in Resolve:

- `mediaType` 1 is video only. A clipInfo list carrying only type 1 yields a
  timeline with picture and no sound, and nothing reports a problem.
- `AddMarker` accepts any frame id, including ones outside the timeline. A
  marker in the wrong frame space is accepted and stored out of view.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from vosilence.verify import timeline_span_frames

VIDEO_MEDIA_TYPE = 1
AUDIO_MEDIA_TYPE = 2


class CutError(RuntimeError):
    """The cut could not be performed, or could not be verified."""


@dataclass
class CutResult:
    """What happened, and the evidence that it happened."""

    timeline_name: str
    segments_placed: int
    video_clips: int
    audio_clips: int
    span_frames: int
    expected_frames: int
    markers_added: int = 0
    markers_expected: int = 0
    # What the timeline held before this run cleared it. A name would be
    # useless -- there is one timeline and it is the one just cut -- so this
    # is the manifest: one line per clip, in the shape `verify.py` reads. It
    # exists so a failure mid-cut leaves something to rebuild from; it is only
    # populated when the run actually cleared something.
    previous_contents: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def verified(self) -> bool:
        """True only if the timeline matches the plan and every marker landed.

        Span equality is the check that matters: `DeleteClips` leaves the span
        unchanged when it removes a clip, so a span that still matches the
        source would mean the cut did nothing while reporting success.
        """
        return (
            self.span_frames == self.expected_frames
            and self.video_clips > 0
            and self.audio_clips > 0
            and self.markers_added == self.markers_expected
        )

    def to_dict(self) -> dict:
        return {
            "timeline": self.timeline_name,
            "previous_contents": list(self.previous_contents),
            "segments_placed": self.segments_placed,
            "video_clips": self.video_clips,
            "audio_clips": self.audio_clips,
            "span_frames": self.span_frames,
            "expected_frames": self.expected_frames,
            "markers_added": self.markers_added,
            "markers_expected": self.markers_expected,
            "verified": self.verified,
            "warnings": list(self.warnings),
        }


def kept_frame_ranges(cut_plan) -> list[tuple[int, int]]:
    """The plan's kept segments as (source_start_frame, source_end_frame).

    Frames are relative to the media start, which is the space `AppendToTimeline`
    wants for `startFrame`/`endFrame`. The timeline's own start frame is added
    only to `recordFrame`, because that is timeline space.

    Boundaries are rounded once, from absolute seconds, rather than rounding
    each segment's duration. Rounding durations independently does not sum to
    the rounded total: on the real 105-segment plan it lost 3 frames against
    the plan's own output duration, and a 3-frame shortfall is a cut that does
    not match the plan with nothing to show why.
    """
    fps = cut_plan.fps
    return [
        (round(seg.start * fps), round(seg.end * fps))
        for seg in cut_plan.keeps
    ]


def build_clip_infos(
    cut_plan,
    media_pool_item,
    track_index: int = 1,
    timeline_start_frame: int = 0,
) -> list[dict]:
    """Build the `AppendToTimeline` clipInfo list for a plan.

    Each kept segment is emitted twice: once as video, once as audio. Emitting
    only the video entry is the silent failure this guards, so the audio entry
    is not optional.

    `recordFrame` accumulates the placed durations, which is what makes the kept
    segments land back to back rather than at their original source positions.

    `recordFrame` is in **absolute timeline frames**, not relative to the
    timeline start. Passing 0 for a timeline whose start frame is 108000 puts
    every clip 108000 frames before the timeline begins: all 105 clips report
    present, the span comes out 108000 short, and nothing errors. So the
    timeline's own start frame is the base here.
    """
    if timeline_start_frame <= 0:
        raise CutError(
            f"timeline_start_frame must be positive, got "
            f"{timeline_start_frame}; Resolve anchors timelines at a nonzero "
            "absolute frame and placing at 0 puts every clip before the start"
        )

    infos: list[dict] = []
    record = timeline_start_frame
    for start, end in kept_frame_ranges(cut_plan):
        duration = end - start
        if duration <= 0:
            raise CutError(
                f"kept segment {start}-{end} is empty; refusing to place it"
            )
        for media_type in (VIDEO_MEDIA_TYPE, AUDIO_MEDIA_TYPE):
            infos.append({
                "mediaPoolItem": media_pool_item,
                "startFrame": start,
                "endFrame": end,
                "recordFrame": record,
                "trackIndex": track_index,
                "mediaType": media_type,
            })
        record += duration
    if not infos:
        raise CutError("the plan keeps nothing, so there is nothing to place")
    return infos


def expected_span_frames(cut_plan) -> int:
    """Frames the timeline should span after the cut.

    This sums the *rounded boundaries*, so it is the frame count the timeline
    will actually get, not the plan's float output duration re-rounded.
    """
    return sum(end - start for start, end in kept_frame_ranges(cut_plan))



def _count_track(timeline, kind: str, track: int) -> int:
    items = timeline.GetItemListInTrack(kind, track)
    return len(items) if items else 0


def _clear_timeline(timeline) -> None:
    """Remove every clip from every track, video and audio.

    `DeleteClips` does not ripple and does not care about the video/audio link,
    so both kinds are collected and removed together. Passing only the video
    items leaves the audio behind on its track.
    """
    doomed: list = []
    for kind in ("video", "audio"):
        for track in range(1, 9):
            for item in (timeline.GetItemListInTrack(kind, track) or []):
                doomed.append(item)
    if doomed:
        timeline.DeleteClips(doomed)


def _timeline_snapshot(timeline, track_index: int) -> list[str]:
    """What is on the timeline right now, as a human-readable manifest.

    Taken immediately before `_clear_timeline` and used only when the run fails
    afterwards, so it costs nothing on the path that works. The fields are the
    four `verify.py` already reads, because those are what a rebuild needs:
    which media, on which track, from which frame to which.
    """
    lines: list[str] = []
    for kind in ("video", "audio"):
        for item in timeline.GetItemListInTrack(kind, track_index) or []:
            try:
                path = media_item_path(item.GetMediaPoolItem()) or "?"
                start, end = int(item.GetStart()), int(item.GetEnd())
            except Exception:
                # A partial read is still worth having: it names the media.
                lines.append(f"    {kind}: (could not be read in full)")
                continue
            lines.append(f"    {kind}: {path} [{start}, {end})")
    return lines


def _format_snapshot(snapshot: list[str]) -> str:
    """The manifest for an error message, or a plain statement of nothing."""
    if not snapshot:
        return "    (the timeline held no clips on the tracks this cut uses)"
    return "\n".join(snapshot)


def cut_active_timeline(
    cut_plan,
    resolve=None,
    media_pool_item=None,
    markers: list[dict] | None = None,
    track_index: int = 1,
    replace: bool = False,
) -> CutResult:
    """Rebuild the active timeline from the plan's kept segments.

    This edits the timeline Resolve is currently showing. It does not create a
    new one, and it does not touch the source media.

    Args:
        cut_plan: The validated plan. Its kept segments become the timeline.
        resolve: Resolve object. Defaults to a fresh connection.
        media_pool_item: The pool item to place. Defaults to the one backing
            the active timeline's existing clip, so the common case needs no
            arguments.
        markers: Markers to place afterwards, in timeline-relative frames.
        track_index: Track to place on.

    Returns:
        A `CutResult` whose `verified` is True only if the span matches the
        plan and every marker landed.

    Raises:
        CutError: If Resolve is unreachable, the active timeline has no media,
            the append fails, or the resulting span does not match the plan.
    """
    from vosilence.resolve import (
        add_markers_to_timeline,
        clear_markers,
        get_current_timeline,
        get_media_pool,
        get_resolve,
    )

    if resolve is None:
        try:
            resolve = get_resolve()
        except (RuntimeError, ConnectionError) as exc:
            raise CutError(f"Resolve is not reachable: {exc}") from exc

    timeline = get_current_timeline(resolve)
    if not timeline:
        raise CutError(
            "no active timeline: open the timeline to cut before running this"
        )

    pool = get_media_pool(resolve)
    if not pool:
        raise CutError("no media pool")

    if media_pool_item is None:
        media_pool_item = _media_item_of(timeline)
    if media_pool_item is None:
        raise CutError(
            "the active timeline has no clip to take media from; pass "
            "media_pool_item explicitly"
        )

    # A marked clip would make the placement honour the mark rather than the
    # plan's ranges.
    try:
        if any((media_pool_item.GetMarkInOut() or {}).get(k)
               for k in ("video", "audio")):
            media_pool_item.ClearMarkInOut()
    except Exception:
        pass

    # R1: refuse media the plan was not computed from. Resolve clamps clips
    # that read past the end of a file instead of rejecting them, so cutting a
    # 72-minute plan onto a 20-second clip yields a 3955-second timeline of
    # frozen frames that passes every span check.
    length_checked = verify_media_matches_plan(cut_plan, media_pool_item)

    # R4: the plan's frames are only meaningful at the timeline's own rate.
    # 29.97 against a 30 plan is legitimate NTSC drop-frame territory, so it is
    # tolerated rather than refused; anything further apart is a real speed
    # error (a 24fps timeline playing a 30fps plan runs 25% fast).
    tl_fps = timeline_fps(timeline)
    notes: list[str] = []
    if tl_fps is None:
        # A skipped guard is not a passed guard. Resolve may decline to report
        # the rate, and the cut goes in either way, so say which check did not
        # run rather than leaving an unverified edit looking like a clean one.
        notes.append(
            "could not read the timeline's frame rate: the plan's rate was "
            "used unchecked, so the result may play at the wrong speed"
        )
    elif abs(tl_fps - cut_plan.fps) > 0.01:
        if abs(tl_fps - cut_plan.fps) < 0.1:
            notes.append(
                f"timeline runs at {tl_fps:g}fps against a {cut_plan.fps}fps "
                "plan; close enough to be the same rate (NTSC), continuing"
            )
        else:
            raise CutError(
                f"the timeline runs at {tl_fps:g}fps but the plan was computed "
                f"at {cut_plan.fps}fps; cutting would play the result at the "
                "wrong speed. Re-plan the source at the timeline's rate."
            )

    if not length_checked:
        notes.append(
            "could not read the media's length: the clips were not checked "
            "against the end of the file, so Resolve may clamp them to a "
            "frozen frame"
        )

    name = timeline.GetName()
    expected = expected_span_frames(cut_plan)

    infos = build_clip_infos(
        cut_plan,
        media_pool_item,
        track_index,
        timeline_start_frame=int(timeline.GetStartFrame()),
    )
    segments = len(infos) // 2  # video + audio per segment

    # R2: a timeline holding something other than the plan's source is
    # someone's work, not our input. Clearing it silently would destroy that
    # work and report success, so refuse unless the caller says otherwise.
    existing = _media_item_of(timeline)
    existing_path = media_item_path(existing) if existing else None
    plan_path = (cut_plan.source_path or "").strip()
    already_ours = (
        existing_path is not None
        and plan_path
        and Path(existing_path).resolve() == Path(plan_path).resolve()
    )
    if not already_ours and not replace:
        raise CutError(
            f"timeline {name!r} holds media the plan was not computed from "
            f"({existing_path or 'nothing'}), so cutting it would replace "
            "someone else's edit. Open the timeline built from the plan's "
            "source, or pass replace=True to overwrite this one."
        )

    # The destructive window. Once `_clear_timeline` runs, the previous
    # contents exist nowhere the tool can reach: not in a file, and not in an
    # undo history the API exposes. So what was there is recorded first, in the
    # shape `verify.py` already reads, and handed back on the way out. A
    # mid-`AppendToTimeline` failure (bridge restarting, a modal dialog, Resolve
    # being killed) then leaves the operator with something to rebuild from
    # instead of an empty timeline and a traceback.
    snapshot = _timeline_snapshot(timeline, track_index)
    _clear_timeline(timeline)
    # Markers are per-cut annotations, so a re-run must not stack a second
    # set on top of the first. Leaving them made a correct re-run report
    # failure: 0 of 105 markers "landed" because they were already there.
    removed_markers = clear_markers(timeline)
    if removed_markers:
        notes.append(
            f"removed {removed_markers} pre-existing marker(s) from "
            f"{name!r} that were not this run's; the operator's own "
            "annotations are indistinguishable from ours on this API"
        )
    try:
        placed = pool.AppendToTimeline(infos)
    except Exception as exc:
        # Any failure inside the append leaves the timeline cleared and the
        # previous contents gone, so the snapshot is what makes the failure
        # recoverable rather than merely loud.
        raise CutError(
            f"AppendToTimeline failed on {name!r} ({exc}); the timeline was "
            "already cleared, so it holds no cut. What it held before this run "
            "was:\n" + _format_snapshot(snapshot)
        ) from exc
    if not placed:
        raise CutError(
            f"AppendToTimeline placed nothing on {name!r}: the timeline runs "
            "to frame "
            f"{int(timeline.GetEndFrame())} with {_count_track(timeline, 'video', track_index)} "
            "clip(s) and no cut is on it. The previous contents, before this run "
            "cleared the timeline, were:\n"
            + _format_snapshot(snapshot)
        )

    span = timeline_span_frames(timeline)
    video_clips = _count_track(timeline, "video", track_index)
    audio_clips = _count_track(timeline, "audio", track_index)

    result = CutResult(
        timeline_name=name,
        segments_placed=segments,
        video_clips=video_clips,
        audio_clips=audio_clips,
        span_frames=span,
        expected_frames=expected,
        previous_contents=snapshot,
    )

    result.warnings.extend(notes)

    if audio_clips == 0:
        result.warnings.append(
            "no audio on the timeline: mediaType 2 entries were not placed, "
            "so the edit has picture and no sound"
        )

    # Read the whole timeline back and check every invariant, not just the span.
    # A count that is short is dropped material; a gap is a hole that plays as
    # black. Neither is visible in the span, and both are silent in Resolve.
    # `assert_timeline_matches` is the single definition of "verified": it
    # raises with every problem named, rather than one at a time.
    from vosilence.verify import assert_timeline_matches, verify_timeline

    report = verify_timeline(
        timeline,
        expected_frames=expected,
        expected_video_clips=segments,
        expected_audio_clips=segments,
        video_track=track_index,
        audio_track=track_index,
    )
    try:
        assert_timeline_matches(report)
    except RuntimeError as exc:
        raise CutError(str(exc)) from exc

    if markers:
        # Markers are cleared before the append (see above), so anything added
        # here is this run's work. Without that clear, a correct re-run placed
        # 0 of 105 markers -- they were already there -- and reported failure.
        result.markers_expected = len(markers)
        result.markers_added = add_markers_to_timeline(
            timeline, markers, fps=cut_plan.fps
        )

    return result


def _media_item_of(timeline):
    """The media pool item behind the timeline's first video clip."""
    for track in range(1, 9):
        for item in (timeline.GetItemListInTrack("video", track) or []):
            try:
                pool_item = item.GetMediaPoolItem()
                if pool_item:
                    return pool_item
            except Exception:
                continue
    return None


def media_item_path(media_pool_item) -> str | None:
    """Absolute path of the file behind a media pool item, if it reports one.

    `GetClipProperty("File Path")` is the only identity Resolve exposes that a
    plan can be compared against: the clip name is whatever the file was called
    when imported, so two different files can share it, and there is no stable
    id (no `GetClipId` on this build).
    """
    try:
        raw = media_pool_item.GetClipProperty("File Path")
    except Exception:
        return None
    if not raw:
        return None
    return str(raw)


def media_item_frames(media_pool_item) -> int | None:
    """Frame count Resolve reports for a media pool item, if it reports one."""
    try:
        raw = media_pool_item.GetClipProperty("Frames")
        return int(raw) if raw else None
    except Exception:
        return None


def timeline_fps(timeline) -> float | None:
    """The timeline's playback rate, read from Resolve rather than assumed.

    `GetSetting("timelineFrameRate")` returns a float (30.0). Without this the
    cut would place frames computed at the plan's rate onto a timeline running
    at another, which is a silent speed error: a 30fps plan cut onto a 24fps
    timeline plays 25% fast.
    """
    try:
        raw = timeline.GetSetting("timelineFrameRate")
        return float(raw) if raw else None
    except Exception:
        return None


def verify_media_matches_plan(cut_plan, media_pool_item) -> None:
    """Refuse to cut media the plan was not computed from.

    This is the guard that matters most. Resolve does not reject a placement
    that reads past the end of a clip: it clamps the segment to the clip's last
    frame and reports success. Measured, cutting a 72-minute plan onto a 20-second
    clip produced a 3955-second timeline whose segments were all `599..599` --
    zero-length, frozen on one frame -- and the span check passed, because the
    span is the plan's arithmetic and not the media's content.

    The check compares the file path, and the frame count when Resolve reports
    one. Both are read from the item rather than assumed from its name.

    Raises:
        CutError: If the item has no path, points somewhere else, is too
            short to satisfy the plan.

    Returns:
        True if the length was checked, False if Resolve would not report it
        and the caller should say so. False never means "passed": a skipped
        guard and a passed guard must not look the same to an agent.
    """
    actual_path = media_item_path(media_pool_item)
    if not actual_path:
        raise CutError(
            "the active timeline's media does not report a file path, so it "
            "cannot be checked against the plan's source; pass media_pool_item "
            "explicitly if you know this is the right media"
        )
    plan_path = (cut_plan.source_path or "").strip()
    if not plan_path:
        raise CutError("the plan has no source_path to verify against")

    if Path(actual_path).resolve() != Path(plan_path).resolve():
        raise CutError(
            "the active timeline holds different media than the plan was "
            f"computed from:\n  timeline: {actual_path}\n  plan    : {plan_path}"
        )

    frames = media_item_frames(media_pool_item)
    if frames is None:
        # Resolve declining to report the length is not the same as the media
        # being long enough. The cut proceeds either way, so the caller has to
        # be told the check did not run: an unverified cut in the JSON reads
        # exactly like a verified one.
        return False
    needed = max((end for _, end in kept_frame_ranges(cut_plan)), default=0)
    if needed > frames:
        raise CutError(
            f"the media has {frames} frames but the plan needs up to "
            f"{needed}; cutting anyway would place clips past the end of "
            "the file, which Resolve clamps to a frozen frame"
        )
    return True
