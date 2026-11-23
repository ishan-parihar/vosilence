---
ID: "AD-005"
Title: "Cut inside Resolve by placing kept segments with MediaPool.AppendToTimeline, not by rendering"
Status: "Active"
Date: "2026-11-23"
Description: "Cut inside Resolve by placing kept segments with MediaPool.AppendToTimeline, not by rendering"
---

# AD-005: Cut inside Resolve by placing kept segments with MediaPool.AppendToTimeline, not by rendering

Immutable once numbered: a correction is a new record that supersedes this one.

Supersedes AD-004, whose central claim — that Resolve cannot cut — was wrong.

## What AD-004 got wrong

AD-004 concluded that Resolve has no editing API and that the cut must therefore
happen in ffmpeg. The conclusion was drawn from enumerating `TimelineItem` and
`Timeline` by hand and finding no split, no blade, and no delete on
`TimelineItem`. All of that was true. The inference was not: the absence of a
*split* does not mean the absence of an *edit*.

`MediaPool.AppendToTimeline` places clips onto a timeline from a list of
clipInfo dicts, each naming a source in/out and a record frame. Listing the kept
segments instead of the whole clip produces an edit with no holes. This was
found in <https://github.com/samuelgursky/davinci-resolve-mcp>
(`src/granular/common.py`), not by enumeration.

Two further claims in AD-004 were also false:

- "Resolve 21.0.4.5's Python surface has no way to delete or enumerate a
  timeline." `MediaPool.DeleteTimelines([timeline])` exists and works. The
  mistaken belief left 13 probe timelines in the operator's project until they
  were removed.
- "Cut inside Resolve with re-imported clips reduces to the append path, which
  cannot be verified." The append path is verifiable: the resulting timeline's
  span is compared against the plan's kept total, exactly as the ffmpeg render
  is.

## The mechanism, measured

Kept spans of 150 and 210 frames appended as video (`mediaType` 1) and audio
(`mediaType` 2) produced a timeline of exactly 360 frames, with both streams
present and paired at `108000..108150` and `108150..108360`.

```python
record = timeline.GetStartFrame()
for start, end in kept_segments:
    sf, ef = round(start * fps), round(end * fps)
    for media_type in (1, 2):            # 1 = video, 2 = audio
        infos.append({
            "mediaPoolItem": mp_item,
            "startFrame": sf,
            "endFrame": ef,
            "recordFrame": record,
            "trackIndex": 1,
            "mediaType": media_type,
        })
    record += ef - sf
media_pool.AppendToTimeline(infos)
```

## Why this replaces rendering rather than supplementing it

The operator's instruction is to edit the timeline that is already open, in
place. Rendering to a new file and building a second timeline does not satisfy
that: it leaves the original untouched and creates a parallel artifact. That is
what AD-004 produced, and it was rejected.

`AppendToTimeline` edits the active timeline directly. No intermediate file, no
second timeline, no A/V drift from a second encode, and the operation runs in
seconds rather than the ~30 minutes a full re-encode costs.

The ffmpeg render backend stays. It is the right tool when a **file** is the
deliverable — for upload, for a different machine, or for an archive. It is no
longer the only way to produce a cut.

## Consequences

- **The cut plan is unchanged as the single authority.** `plan.py` still decides
  the boundaries. What changes is the backend that consumes it: kept segments
  are placed on the timeline instead of trimmed into a file.
- **The plan's kept segments map directly onto clipInfo.** `Segment.start` and
  `Segment.end` become `startFrame`/`endFrame`; a running record frame replaces
  the ffmpeg concat.
- **Audio must be requested explicitly.** `mediaType` 1 is video only and 2 is
  audio only. A clipInfo list carrying only type 1 yields a timeline with
  picture and no sound, and nothing reports a problem. `DeleteClips` has the
  same shape: deleting a video item returns True and leaves its audio orphaned,
  because the two are linked in the UI but not in the API.
- **Resolve must be running.** The render path works headless; this path does
  not. That is acceptable because the operator is reviewing in Resolve anyway.
- **Source media must be PCM in a MOV.** Resolve on this host will not read AAC
  audio; `dr-import` produces the working format.

## Reference

- `docs/RESOLVE_API.md` — the full measured surface, including what does not
  work and why
- `src/vosilence/resolve.py` — `apply_cut_plan_to_resolve` and the append path
- Upstream mechanism: <https://github.com/samuelgursky/davinci-resolve-mcp>

## Revisions

- 2026-11-24: absorbed AD-004 — AD-004 claimed Resolve cannot cut. MediaPool.AppendToTimeline places kept segments and produces a real edit; MediaPool.DeleteTimelines also exists, contrary to AD-004. Verified live on Studio 21.0.4.5.
