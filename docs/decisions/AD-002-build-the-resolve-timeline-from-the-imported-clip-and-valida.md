---
ID: "AD-002"
Title: "Build the Resolve timeline from the imported clip and validate marker frames ourselves, because AddMarker accepts any frame id"
Status: "Active"
Date: "2026-11-24"
Description: "Build the Resolve timeline from the imported clip and validate marker frames ourselves, because AddMarker accepts any frame id"
---

# AD-002: Build the Resolve timeline from the imported clip and validate marker frames ourselves, because AddMarker accepts any frame id

Immutable once numbered: a correction is a new record that supersedes this one.

## Context

The first implementation called `resolve.GetMediaPool()` and
`media_pool.CreateTimeline(name)`. Verified against DaVinci Resolve Studio
21.0.4.5, both are wrong:

- `GetMediaPool` lives on the Project, not the Resolve object. Called on the
  resolve object it returns `None`, so `import_media` failed and the CLI reported
  "Failed to import media" with no hint that the API path was the problem.
- `GetCurrentTimeline` is likewise on the Project.
- The method is `CreateEmptyTimeline`, not `CreateTimeline`.

Two further behaviours were measured, and both are silent:

- A freshly created empty timeline reports start frame 108000 and end frame
  108000: a degenerate single-frame range.
- `Timeline.AddMarker` does not validate the frame id. A marker at frame 0 on a
  timeline starting at 108000 is accepted and persisted. Negative ids are
  silently dropped (4 of 5 survived in a probe).

## Decision

Reach Resolve through the project:
`resolve.GetProjectManager().GetCurrentProject()` then `.GetMediaPool()` /
`.GetCurrentTimeline()`.

Build the timeline FROM the imported clip (`CreateTimelineFromClips`) rather than
creating an empty one, so it has real duration and markers can be placed against
it.

Validate markers ourselves. `add_markers_to_timeline` anchors each media-relative
frame id onto the timeline's own start frame, and refuses any that fall outside
[start, end]. The refusal is counted and printed to stderr, never swallowed.
A timeline with no usable range (start == end) skips the range check rather than
rejecting every marker.

## Consequences

+ Verified against the live API: 210 markers landed on a 130311-frame timeline,
  earliest exactly at the timeline start, none out of range.
+ Misplaced markers are impossible without a visible warning.
+ The measured behaviours are written down, so a future reader does not re-derive
  them the hard way.
- The integration is pinned to Resolve 21.x API shape. A Blackmagic rename of
  these methods breaks it at runtime.
- `CreateTimelineFromClips` builds the timeline from the clip; a future need for
  an empty timeline plus manual clip placement would require a different path.
- Marker validation is ours and could diverge from Resolve's own limits.

## Revisions

- 2026-11-24: created
