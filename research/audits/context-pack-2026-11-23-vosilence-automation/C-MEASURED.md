# C-MEASURED: what this session actually measured, with the command that produced it

Every figure below was produced by a command in this session and is re-runnable.
Evidence class is stated inline.

## The subject's current behaviour

vosilence places MARKERS on a Resolve timeline. It does not perform an edit.
`src/vosilence/resolve.py` `add_markers_to_timeline()` calls `timeline.AddMarker()`
only. No clip is cut, no track is modified, no file is written.

Measured on the real recording:

- Media: `Impromptu Google Meet Meeting - Nov 22 2026_dr.mov`, 72m23.7s, 1280x720, 30fps, mono
- `vosilence detect --min-silence 1.0 --threshold -35`: 105 silence regions [LIVE]
- Raw ffmpeg `silencedetect` at the same settings: 258 regions [LIVE]
- Total cut: 388.0s of 4343.7s = 8.9% [LIVE]
- Longest gap: 28.5s at 1.9min in [LIVE]
- 46% of cut time comes from 11 gaps of >=10s [LIVE]
- Padding (0.3s) preserves speech at every boundary: 0 of 105 padded cuts contain non-silence [LIVE]
- 60 "audio islands" sit inside merged cuts, longest 0.99s, total 20.7s = 0.5% of runtime [LIVE]

## What the Resolve API actually offers for cutting

Enumerate every method, do not assume. Measured on Resolve Studio 21.0.4.5.

`TimelineItem` has NO delete method. The full list of methods that mutate:
AddFlag, AddFusionComp, AddMarker, AddTake, AddVersion, DeleteFusionCompByName,
DeleteMarkerAtFrame, DeleteMarkerByCustomData, DeleteMarkersByColor,
DeleteTakeByIndex, DeleteVersionByName, SetCDL, SetClipColor, SetClipEnabled,
SetColorOutputCache, SetFusionOutputCache, SetLUT, SetName, SetProperty,
SetVoiceIsolationState. [LIVE]

There is NO split/blade API anywhere: not on Timeline, not on MediaPool, not on
TimelineItem. `Timeline` exposes DeleteClips, DeleteTrack, CreateCompoundClip,
DetectSceneCuts, SetMarkInOut, Export. [LIVE]

`MediaPoolItem.SetIn()` / `SetOut()` do NOT exist. The real methods are
`SetMarkInOut(in, out)` and `GetMarkInOut()`, which returns
`{'video': {'in': N, 'out': M}, 'audio': {'in': N, 'out': M}}`. [LIVE]

## The two cut mechanisms, both measured

### Mechanism A: segment append (Resolve-native)

    media.SetMarkInOut(a, b)
    mediaPool.AppendToTimeline([media])

Measured: three segments of 100 frames each (0-100, 300-400, 800-900) appended
to an empty timeline produced a timeline of 108000-108303, i.e. 303 frames. [LIVE]

Three 100-frame segments should be 300 frames; 303 came back. The 3 extra frames
are the inclusive-out convention in SetMarkInOut plus the append's own frame.

Item enumeration is BROKEN on such a timeline: `GetItemListInTrack('video', 1)`
returns 0 items even though `GetEndFrame()-GetStartFrame()` is 303. Checked
tracks 0-5, all return 0. A fresh handle returns 0. [LIVE]

This is the load-bearing unknown: the timeline reports a length that matches the
appends, but the API cannot enumerate what is in it.

### Mechanism B: ffmpeg trim + concat (file-native)

    [0:v]trim=start=A:end=B,setpts=PTS-STARTPTS[vN];
    [0:a]atrim=start=A:end=B,asetpts=PTS-STARTPTS[aN];
    ... concat=n=N:v=1:a=1[v][a]

Measured: 20 keep-segments from the real recording, encoded libx264 ultrafast
crf 28 + aac 64k. Result: 8.2 MB, exactly 120.0s, `ffmpeg -f null -` decode
with zero errors and exit 0. [LIVE]

Full runtime: detection 1.7s + refine 0.1s + encode 15.2s for 20 segments.

## What is NOT measured

- Whether Mechanism A's appended content is the CORRECT frames (no enumeration possible)
- Full-length render of all 151 keep segments (only 20 attempted)
- Audio sync after concat across 151 boundaries
- A/V drift: mono audio at 30fps, 4343s, ~130k frames

## The defect this session already fixed, and why it recurs

Markers were placed at `media_time * fps + tl_start` where the input was already
absolute. 238 of 300 markers landed before frame 108000, invisible. Fixed to use
absolute frames consistently; `TestMarkerSpread` now fails if the offset is removed.

The class of defect: a coordinate space assumed rather than measured. Three
separate API facts were each gotten wrong by assumption before measurement
(GetMarkerCount does not exist on Timeline; duplicate timeline names raise a
MODAL DIALOG rather than an error; AppendToTimeline's frame accounting).
