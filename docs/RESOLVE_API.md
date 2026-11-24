# DaVinci Resolve 21.0.4.5 — measured API surface for cutting

Every line here was verified against a live Resolve Studio 21.0.4.5 on Linux,
not read from documentation. Where a method looks plausible but does not work,
that is recorded too, because those are the ones that cost time.

Source of the mechanisms: <https://github.com/samuelgursky/davinci-resolve-mcp>,
`src/granular/common.py` and `src/granular/timeline.py`. The upstream repo is
the reason `AppendToTimeline` was found at all: enumerating the API by hand
missed it twice.

## The one that matters: `MediaPool.AppendToTimeline`

This is how you cut in Resolve. It does not delete anything. It **places kept
segments** onto a timeline, each at its own source in/out and its own record
frame, so the result is an edit with no holes.

```python
infos = []
record = timeline.GetStartFrame()
for start, end in kept_segments:          # seconds -> frames
    sf, ef = round(start * fps), round(end * fps)
    for media_type in (1, 2):             # 1 = video, 2 = audio
        infos.append({
            "mediaPoolItem": mp_item,     # the object, not an id string
            "startFrame": sf,             # source in
            "endFrame": ef,               # source out
            "recordFrame": record,        # where it lands on the timeline
            "trackIndex": 1,
            "mediaType": media_type,
        })
    record += ef - sf

mp.AppendToTimeline(infos)
```

`clipInfo` keys: `mediaPoolItem`, `startFrame`, `endFrame`, `recordFrame`,
`trackIndex`, and optional `mediaType`. `mediaType` 1 is video only and 2 is
audio only; **you need both** or the timeline has picture with no sound.

Measured: kept spans of 150 and 210 frames from a source produced a timeline of
exactly 360 frames, with video and audio both present and paired at
`108000..108150` and `108150..108360`.

Notes that cost time to learn:

- `mediaPoolItem` is the object. `GetClipId()` does not exist on this build,
  and passing an id string does not work.
- `trackIndex` must name a track that already exists. An unknown index is
  silently placed on track 1 and reports success.
- Appending to an **empty** timeline works and is the normal path:
  `CreateEmptyTimeline` then `AppendToTimeline`.

## `MediaPool.DeleteTimelines`

Deletes timelines. Takes a list of timeline objects, returns True.

```python
mp.DeleteTimelines([timeline])
```

This exists. An earlier note in AD-004 claimed Resolve had no delete API at
all, which was wrong, and left 13 probe timelines in the operator's project.

## `Timeline.DeleteClips` — does NOT ripple

Removes clips from tracks. **It leaves the span unchanged**, so the cut becomes
a hole rather than a removal. Measured on three 300-frame clips, deleting the
middle one along with its audio:

```
before: [(108000,108300), (108300,108600), (108600,108900)]   span 900
after : [(108000,108300), (108600,108900)]                     span 900
```

The 300 frames between them are empty. This is why "cut and delete" is not an
editing model in Resolve and `AppendToTimeline` is.

## Video and audio delete separately

`DeleteClips([video_item])` returns True and leaves the audio orphaned on its
track, even though the two are linked (`GetLinkedItems()` reports
`['audio', 1]`). To remove a clip you must pass the video item and its audio
item in the same call.

## `Timeline.CreateTimelineFromClips` honours the clip's marks

If the `MediaPoolItem` carries an in/out mark, the timeline spans only the
marked range. A clip left marked 800-900 produced a 101-frame timeline for a
72-minute recording. Always `ClearMarkInOut()` first.

## `MediaPoolItem` mark methods

`SetMarkInOut(in_frames, out_frames)` and `ClearMarkInOut()`. Both take and
return absolute frame numbers, not seconds. `GetMarkInOut()` returns
`{'video': {'in': .., 'out': ..}, 'audio': {...}}` with empty dicts when
unmarked.

## What is not on this build

Each of these was checked and is absent, or present but unusable:

- **No split / blade.** `TimelineItem` has no delete or split method, and
  `Timeline` has no split. Cutting a span out of a single clip is not possible;
  the model is place-the-kept-segments instead.
- **`Timeline.AppendToTimeline` does not exist.** The append lives on
  `MediaPool`. Calling it on the timeline raises `TypeError: 'NoneType' object
  is not callable`.
- **No `GetTimelineList`.** Enumerate with `GetTimelineCount()` and
  `GetTimelineByIndex(i)`. Index 0 is a permanently null slot, and the newest
  timeline can be one step behind.
- **`TimelineItem.GetProperty()`** returns only transform keys (Pan, Tilt,
  Zoom, Crop, ...). It has no Start/End/Duration, so trim state is not
  reachable that way.
- **Duplicate media items dedupe.** Passing the same item twice to
  `CreateTimelineFromClips` yields one clip, not two.
- **`AddMarker` accepts any frame id.** It validates nothing, so a marker
  computed in the wrong frame space is accepted and stored out of view. The
  range check in `resolve.add_markers_to_timeline` exists for this reason.

## Audio format for Resolve on this host

Resolve on this Linux host reads **PCM s16le in a MOV container**, not AAC.
That is what `~/.local/bin/dr-import` produces (video stream-copied, audio
re-wrapped to PCM) and it is why the operator's working recordings carry a
`_dr.mov` suffix.

`~/.local/bin/dr-export` is the inverse: MOV/PCM from Resolve to MP4/AAC for
Android and Instagram. Do not use it on a file destined for Resolve.

## Frame spaces — the recurring trap

Resolve timelines anchor their first frame at a nonzero absolute value (108000
on an hour-start 30fps timeline). Three distinct spaces exist:

1. **Source time in seconds** — what the cut plan works in.
2. **Source frames** — `round(seconds * fps)`, relative to the media start.
3. **Timeline absolute frames** — source frames plus `timeline.GetStartFrame()`.

`AddMarker` and the timeline view use space 3. Mixing 2 and 3 is what put every
marker out of view once already. `add_markers_to_timeline` adds the timeline's
start frame and range-checks; `CutPlan.output_offset` converts source seconds to
output seconds for marking a *rendered* file.
## Red-team findings against `cut`, and what each guard costs

All four were reproduced against a live Resolve Studio 21.0.4.5 before the
guard existed. They are recorded here because each one reports success.

**R1 — wrong media is accepted and reported `verified: True`.** Resolve does not
reject a placement that reads past the end of a clip; it clamps the segment to
the clip's last frame. Cutting a 72-minute plan onto a 20-second clip produced
a 3955-second timeline whose segments were all `599..599` — frozen on one frame
— and every check passed, because the span is the plan's arithmetic and never
the media's content. Guard: compare `GetClipProperty("File Path")` against
`plan.source_path`, and the frame count against what the plan needs.

**R2 — pre-existing work is destroyed silently.** `_clear_timeline` wipes every
clip on tracks 1-8. A timeline holding three manually placed clips and a human's
marker was emptied and rebuilt with no warning. Guard: refuse when the
timeline's media differs from the plan's source; `replace=True` is the explicit
override.

**R3 — a correct re-run reported failure.** Markers are per-cut annotations, so
a second run placed 0 of 105 because they were already there, and reported
`verified: False`. Guard: clear markers before placing, making a re-run
idempotent.

**R4 — the timeline's rate is never checked.** Frames are placed at whatever
rate the timeline runs, so a 30fps plan on a 24fps timeline plays 25% fast.
Guard: read `GetSetting("timelineFrameRate")` and refuse a mismatch. 29.97
against 30 is NTSC, so it warns rather than blocks.

### What could not be tested end to end

R4's gate cannot be exercised live: Resolve 21.0.4.5 ignores
`SetSetting("timelineFrameRate")` (the value reads back unchanged), and there is
no create-timeline-at-rate call. A genuine 24fps timeline cannot be built from
the API on this build, so the gate is covered by unit tests over the same
comparison rather than by a live mismatch.
