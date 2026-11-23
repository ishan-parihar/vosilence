# CONTEXT PACK — context-pack-2026-11-23-vosilence-automation

## READING CONTRACT

One message, one file: every input this round needs is below. Do not open repository files to re-read
what is already quoted here — that spends your tool calls and adds nothing.

- Cite by anchor: `# SECTION <NAME>` or `# FILE: <path> (lines a,b)`. A finding that rests on a figure
  must name its anchor and keep the figure's evidence class (`[LIVE]`, `[CERT]`, `[IN-SAMPLE]`,
  `[PRIOR]`, `[UNCONFIRMED]`). A figure with no anchor is an assumption: label it one.
- Lens families, where the pack carries them, are instruments, not vocabulary. Naming a lens earns
  nothing; the move the lens forces is the finding.
- If a number you need is absent, say which one and continue under a stated assumption. The report is
  judged on structure, arithmetic and falsifiers, not on filling gaps with plausible values.


# SECTION A-STATE

# FILE: research/audits/context-pack-2026-11-23-vosilence-automation/A-STATE.md (lines 1,63)

# A-STATE: what vosilence is, in its own words

## Purpose

Detect silence in a long-form video recording and place cut markers on a DaVinci
Resolve timeline, so a human can review and render.

## Why

Law of One India study session recordings: 72-minute Google Meet files. Removing
dead air by hand is tedious. The corpus is speech-only today; interview sessions
with prayers and meditations are planned, which is why the profile system exists.

## Parts

- `detect.py` (326 lines) - wraps ffmpeg `silencedetect`, builds Interval/Intervals
  dataclasses, merges and stretches
- `refine.py` (178 lines) - profile-aware padding, micro-silence filtering,
  protected ranges
- `export.py` (108 lines) - JSON, table, Resolve marker dicts
- `config.py` (143 lines) - profiles: speech active, interview reserved with
  `active=False`
- `resolve.py` (473 lines) - the DaVinci Resolve Python API bridge
- `cli.py` (222 lines) - detect / resolve / check

## The claim the project makes about itself

From README.md: "A Python CLI that detects silence in long-form video recordings
and places cut markers on a DaVinci Resolve timeline for review and render."

That sentence is accurate and it is also the whole limitation. The system places
markers. It does not cut.

## What was measured about its behaviour

- Detection: 2.3s for a 72-minute file
- Marker placement: 210 markers, 3-4s
- Idempotency: re-running on the same timeline name clears and replaces, does not
  duplicate
- `--active` marks whichever timeline Resolve is showing
- `--timeline-name` names a timeline for side-by-side profile comparison

## What it cannot do

- Perform an edit
- Render a file
- Transcribe
- Express a cut that is not a silence range

## Where the code has been wrong

Three API facts were each gotten wrong by assumption and corrected by measurement:

1. `GetMarkerCount()` does not exist on a Timeline in Resolve 21. It raises
   TypeError. The real accessor is `GetMarkers()`, which returns a dict.
2. A duplicate timeline name does not return an error. It raises a MODAL DIALOG
   that a scripted call cannot see or dismiss; the call blocks and returns None.
3. `AddMarker` accepts any frame id with no validation. A marker 108000 frames
   before the timeline start is accepted, stored, and invisible.

Each produced a plausible-looking success. The pattern is the same in all three:
an API contract assumed from a docstring or a reference implementation, not
measured against the live object.

# SECTION B-ASK

# FILE: research/audits/context-pack-2026-11-23-vosilence-automation/C-ASK.md (lines 1,49)

# C-ASK: the decisions that are open

Four questions, each of which a proposal must answer.

## Q1. What is the deliverable surface?

(a) Resolve timeline with markers, human does the edit by hand.
(b) Resolve timeline with actual cuts performed, human reviews and renders.
(c) A rendered file, produced automatically, with a Resolve timeline as provenance.

The operator asked for (b) or (c): "fix this bug towards automated editing". L1
permits (b) and (c) and rules out (a) as terminal. But (b) and (c) are different
builds: (b) needs Resolve-side segment assembly, (c) needs an ffmpeg render.

## Q2. If Resolve-side (b): how are segments assembled, given no split API?

Mechanism A (SetMarkInOut + AppendToTimeline) measures as functional but the
resulting timeline cannot be enumerated by the API, so the system cannot verify
its own output. That is a correctness hole: the tool would report success and be
unable to prove it.

Alternatives not yet measured:

- `Timeline.CreateCompoundClip` then edit inside it
- `Timeline.DetectSceneCuts` to get split points, then DeleteClips
- Importing the file once per segment as a separate MediaPoolItem

## Q3. What is the single source of truth for cut boundaries?

Currently the cut plan is computed twice by two code paths that disagree:
`detect_silence(min_duration=1.0)` gives 198 silent regions, and
`refine_intervals(profile)` re-filters at `profile.min_silence_sec` (0.5s) giving
151. The CLI reports 105. Three different numbers for one question.

A proposal must name which is authoritative and delete the others, or the STT
layer will inherit the same ambiguity.

## Q4. Where does STT fit, and does it change the cut model?

The operator's stated next step: transcribe with timestamps, then use the text to
remove filler words and unwanted sequences based on the objective.

Filler-word removal cannot be done by silence detection alone, because "um" is
speech, not silence. It needs a different unit of edit: a WORD range, not a
silence range. That means the cut plan's data model must express "cut from word
N to word M", which silence intervals cannot represent.

Question: does the cut model need redesigning now, or can words be mapped onto
the existing interval model later?

# SECTION C-LAW

# FILE: research/audits/context-pack-2026-11-23-vosilence-automation/B-LAW.md (lines 1,50)

# B-LAW: the rules any proposal must survive

## L1. The operator reviews in Resolve before any render

Set by the operator, stated in the first session. The pipeline must produce a
timeline a human opens and scrubs. A tool that writes a file directly and skips
the review surface is out of scope.

Consequence: whatever cuts the media must be visible and correctable in Resolve.
A black-box ffmpeg file with no Resolve counterpart fails this rule even if the
bytes are right.

## L2. Speech-only now, interview-ready by construction

No prayers or meditations in the current corpus. The architecture must accept an
interview session later without a redesign. Activation is a config change
(`config.py` already carries `active=False` for the interview profile), not a code
change. Any proposal that hard-codes the speech case fails.

## L3. Every decision is recorded as a decision record with the measurement that forced it

AD-001 (port unsilence detection, discard its renderer), AD-002 (Resolve API
paths and measured behaviours), AD-003 (speech-only, interview reserved) already
exist. The pattern is: name the decision, cite the measurement, state the
alternative rejected.

## L4. Marker placement is a REVIEW surface, not the deliverable

The operator's words: markers coagulated in one zone and the timeline looked
empty. Markers tell a human where to cut. They are not the cut. A system whose
terminal state is "markers placed" has not delivered the edit.

## L5. The agent must be able to run the whole job without a human in the loop

The infrastructure exists so agents perform tedious work at high token and
tool-call efficiency. A step that requires a human to notice a modal dialog, click
a button, or read a warning is a step that will silently not happen.

## L6. Failure must be loud

Measured failures that were silent: AddMarker accepts any frame id with no
validation; a duplicate timeline name shows a modal dialog and returns None;
GetMarkerCount raises TypeError rather than returning 0; a timeline reports a
length with no enumerable items. Each of these produced a plausible-looking
success. Any proposal must convert these into explicit failures.

## L7. One operator, one process, one Resolve instance

The load is a single recording at a time on one machine. Concurrency is not a
requirement and adding it is a finding, not a feature.

# SECTION D-EVIDENCE

# FILE: research/audits/context-pack-2026-11-23-vosilence-automation/C-MEASURED.md (lines 1,90)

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

# SECTION E-ANALYSIS

# FILE: src/vosilence/resolve.py (lines 1,473)

"""DaVinci Resolve Python API integration.

Connects to a running DaVinci Resolve instance and performs operations:
- Import media into the media pool
- Create a new timeline
- Add markers at cut points
- Place clips on the timeline

API structure (verified against Resolve Studio 21.0.4.5):
  resolve.GetProjectManager().GetCurrentProject().GetMediaPool()
  resolve.GetProjectManager().GetCurrentProject().GetCurrentTimeline()

The Resolve scripting API is at /opt/resolve/Developer/Scripting/Modules/
and requires the RESOLVE_SCRIPT_API and RESOLVE_SCRIPT_LIB environment variables
to be set (or the module to be on PYTHONPATH).

This module is designed to be optional: if Resolve is not running or the API
is not available, it fails gracefully with a clear error message.
"""

import os
import sys
from pathlib import Path

# Resolve scripting API locations (Linux)
RESOLVE_SCRIPT_API = "/opt/resolve/Developer/Scripting"
RESOLVE_SCRIPT_MODULES = f"{RESOLVE_SCRIPT_API}/Modules"
RESOLVE_SCRIPT_LIB = "/opt/resolve/libs/Fusion"

# Add the modules directory to sys.path so we can import DaVinciResolveScript
_resolve_modules_added = False


def _ensure_resolve_path() -> bool:
    """Add Resolve scripting modules to sys.path if not already there.

    Returns True if the path exists, False otherwise.
    """
    global _resolve_modules_added
    if _resolve_modules_added:
        return True

    if not Path(RESOLVE_SCRIPT_MODULES).exists():
        return False

    if RESOLVE_SCRIPT_MODULES not in sys.path:
        sys.path.insert(0, RESOLVE_SCRIPT_MODULES)

    # Also set env vars that the DaVinciResolveScript module checks
    os.environ.setdefault("RESOLVE_SCRIPT_API", RESOLVE_SCRIPT_API)
    os.environ.setdefault("RESOLVE_SCRIPT_LIB", f"{RESOLVE_SCRIPT_LIB}/fusionscript.so")
    os.environ.setdefault(
        "PYTHONPATH",
        f"{sys.path[0]}:{RESOLVE_SCRIPT_MODULES}"
        if sys.path
        else RESOLVE_SCRIPT_MODULES,
    )

    _resolve_modules_added = True
    return True


def get_resolve():
    """Connect to a running DaVinci Resolve instance.

    Returns:
        A DaVinciResolveScript resolve object.

    Raises:
        RuntimeError: If the scripting API is not found.
        ConnectionError: If Resolve is not running.
    """
    if not _ensure_resolve_path():
        raise RuntimeError(
            f"DaVinci Resolve scripting API not found at {RESOLVE_SCRIPT_MODULES}. "
            "Is DaVinci Resolve installed?"
        )

    try:
        import DaVinciResolveScript as dvr
    except ImportError as e:
        raise RuntimeError(
            f"Could not import DaVinciResolveScript: {e}. "
            "Ensure DaVinci Resolve is installed and the scripting API is available."
        ) from e

    try:
        resolve = dvr.scriptapp("Resolve")
    except Exception as e:
        raise ConnectionError(
            f"Could not connect to DaVinci Resolve: {e}. "
            "Is DaVinci Resolve running?"
        ) from e

    if resolve is None:
        raise ConnectionError(
            "DaVinci Resolve is not running. Start Resolve first, then retry."
        )

    return resolve


def get_media_pool(resolve):
    """Get the media pool from the current project.

    The media pool is accessed through the project, not directly on the
    resolve object. Returns None if no project is open.
    """
    project_manager = resolve.GetProjectManager()
    if not project_manager:
        return None
    project = project_manager.GetCurrentProject()
    if not project:
        return None
    return project.GetMediaPool()


def get_current_timeline(resolve):
    """Get the current timeline from the current project.

    Returns None if no project or timeline is open.
    """
    project_manager = resolve.GetProjectManager()
    if not project_manager:
        return None
    project = project_manager.GetCurrentProject()
    if not project:
        return None
    return project.GetCurrentTimeline()


def check_resolve_available() -> tuple[bool, str]:
    """Check if Resolve is available without raising.

    Returns:
        (is_available, message) tuple.
    """
    try:
        resolve = get_resolve()
        if resolve:
            return (True, f"DaVinci Resolve {'.'.join(map(str, resolve.GetVersion()[:3]))} connected.")
        else:
            return (False, "DaVinci Resolve is not running.")
    except RuntimeError as e:
        return (False, str(e))
    except ConnectionError as e:
        return (False, str(e))
    except Exception as e:
        return (False, f"Unexpected error: {e}")


def import_media(resolve, file_path: str) -> object | None:
    """Import a media file into the Resolve media pool.

    Args:
        resolve: The DaVinciResolveScript resolve object
        file_path: Path to the media file to import

    Returns:
        MediaPoolItem object, or None on failure.
    """
    media_pool = get_media_pool(resolve)
    if not media_pool:
        return None

    media_items = media_pool.ImportMedia([file_path])
    if media_items and len(media_items) > 0:
        return media_items[0]
    return None


def create_timeline(resolve, name: str, media_items=None) -> object | None:
    """Create a timeline in Resolve.

    With ``media_items`` given, the timeline is built *from those clips*, so it
    has real duration and markers can be placed against it. Without them an
    empty timeline is created, which is degenerate: measured on Studio 21.0.4.5,
    a freshly created empty timeline reports start frame 108000 and end frame
    108000, i.e. a single-frame range that rejects every marker.

    Args:
        resolve: The DaVinciResolveScript resolve object
        name: Name for the new timeline
        media_items: Optional list of MediaPoolItems to build the timeline from

    Returns:
        Timeline object, or None on failure.
    """
    media_pool = get_media_pool(resolve)
    if not media_pool:
        return None

    # Resolve refuses to create a timeline whose name already exists. It
    # does not return an error: it shows a MODAL DIALOG, which a scripted
    # call cannot see or dismiss. The call blocks until the dialog goes away
    # and then returns None, so the fall-through path below would hang the
    # same way. Re-running is the normal case for an automated tool, so when
    # the name is taken we reuse the existing timeline and never call a create.
    existing = find_timeline(resolve, name)
    if existing:
        clear_markers(existing)
        return existing

    if media_items:
        # CreateTimelineFromClips(name, clips) gives a timeline spanning the
        # clips. It only returns None when the name was taken between the
        # lookup above and this call, or when the clips are unusable.
        timeline = media_pool.CreateTimelineFromClips(name, media_items)
        if timeline:
            return timeline
        # A None here is not the duplicate-name dialog (we just checked), so
        # do NOT retry with the same name, which would trigger it.
        new_name = _unique_timeline_name(resolve, name)
        retry = media_pool.CreateTimelineFromClips(new_name, media_items)
        if retry:
            print(
                f"Warning: timeline '{name}' could not be used; created '{new_name}'",
                file=sys.stderr,
            )
            return retry
        return None

    return media_pool.CreateEmptyTimeline(name)


def _unique_timeline_name(resolve, base: str) -> str:
    """Return ``base``, suffixed until no timeline uses that name."""
    candidate = base
    suffix = 2
    while find_timeline(resolve, candidate) is not None:
        candidate = f"{base}_{suffix}"
        suffix += 1
    return candidate


def clear_markers(timeline) -> int:
    """Delete every marker on ``timeline``. Returns how many were removed.

    Re-running the same cut plan against an existing timeline would otherwise
    pile a second set of markers on top of the first, so reuse always starts
    from a clean timeline.
    """
    removed = 0
    # GetMarkerCount() does NOT exist on a Timeline in Resolve 21: it raises
    # TypeError because the attribute resolves to None. GetMarkers() is the
    # real accessor and returns {frame: {...}}, so derive the count from it.
    try:
        markers = timeline.GetMarkers() or {}
    except Exception:
        return 0
    for frame in list(markers.keys()):
        try:
            if timeline.DeleteMarkerAtFrame(frame):
                removed += 1
        except Exception:
            continue
    return removed


def find_timeline(resolve, name: str) -> object | None:
    """Return the timeline named ``name`` in the current project, or None.

    Three independent lookups, because Resolve 21 is inconsistent about
    which one works:

    1. ``GetCurrentTimeline()`` — a just-created timeline becomes current
       immediately and by name. This is the only lookup that sees a timeline
       created in the same process.
    2. ``GetTimelineByIndex()`` enumeration — works for timelines created
       earlier, but index 0 is a permanently null slot, and the newest
       timeline is one step behind.

    Every accessor is guarded: Resolve returns None or raises TypeError for
    slots and methods that are not real, and a frame of a stalled dialog must
    not abort the lookup.
    """
    try:
        project = resolve.GetProjectManager().GetCurrentProject()
    except Exception:
        return None
    if not project:
        return None

    # 1. The current timeline, when it is the one we are after. This covers the
    #    case that enumeration misses: a timeline created moments ago.
    try:
        current = project.GetCurrentTimeline()
    except Exception:
        current = None
    if current is not None:
        try:
            if current.GetName() == name:
                return current
        except Exception:
            pass

    # 2. Enumerate by index, skipping null and stale slots.
    try:
        count = project.GetTimelineCount()
    except Exception:
        return None
    if not isinstance(count, int):
        return None
    for i in range(count):
        try:
            timeline = project.GetTimelineByIndex(i)
        except Exception:
            continue
        if timeline is None:
            continue
        try:
            if timeline.GetName() == name:
                return timeline
        except Exception:
            continue
    return None


def add_markers_to_timeline(
    timeline,
    markers: list[dict],
    fps: int = 30,
) -> int:
    """Add markers to a Resolve timeline.

    Resolve's AddMarker does NOT validate the frame id: measured on Studio
    21.0.4.5, a marker at frame 0 on a timeline whose start frame is 108000
    is accepted and persisted, with no error. So markers computed from
    media-relative time 0 would land 108000 frames before the timeline.

    This function therefore anchors media-relative frame ids onto the
    timeline's own start frame and refuses anything that falls outside
    [start, end]. When the timeline has no usable range (start == end, as on
    a freshly created empty timeline) the range check is skipped rather than
    silently rejecting every marker.

    Args:
        timeline: The Resolve timeline object
        markers: List of marker dicts from export.to_resolve_markers()
        fps: Frame rate the frame_ids were computed at

    Returns:
        Number of markers successfully added.
    """
    # Resolve timelines anchor their first frame at a nonzero absolute frame
    # (108000 for an hour-start timeline at 30fps), and both AddMarker and the
    # timeline view use ABSOLUTE frames: the clip occupies [GetStartFrame,
    # GetEndFrame]. A marker for media time 0 therefore belongs at GetStartFrame,
    # not at frame 0. Verified against the TimelineItem for the clip, whose
    # GetStart/GetEnd match the timeline's own start/end exactly.
    tl_start = 0
    tl_end = None
    try:
        tl_start = int(timeline.GetStartFrame())
        candidate_end = int(timeline.GetEndFrame())
        # An empty timeline reports start == end; that is not a usable range.
        if candidate_end > tl_start:
            tl_end = candidate_end
    except Exception:
        pass

    added = 0
    skipped = 0
    for marker in markers:
        # marker["frame_id"] is media-relative (0 = first frame of the clip),
        # so lift it onto the timeline's absolute frame space.
        frame_id = int(marker["frame_id"]) + tl_start

        # Range-check in absolute space: the marker must land where the viewer
        # can see it. Skipping is deliberate: Resolve accepts any frame id
        # without complaint, so a silent write off the end would look like
        # success while putting every marker out of view.
        if tl_end is not None and not (tl_start <= frame_id <= tl_end):
            skipped += 1
            continue

        try:
            timeline.AddMarker(
                frame_id,
                marker["color"],
                marker["name"],
                marker["note"],
                fps,
                "",
                False,  # not a duration marker
            )
            added += 1
        except Exception:
            skipped += 1

    if skipped > 0:
        print(
            f"  Warning: {skipped} marker(s) skipped "
            f"(outside timeline range {tl_start}-{tl_end})",
            file=sys.stderr,
        )
    return added


def apply_cut_plan_to_resolve(
    file_path: str,
    intervals,
    timeline_name: str | None = None,
    fps: int = 30,
    use_active: bool = False,
) -> dict:
    """Full pipeline: import media, create timeline, add markers.

    Args:
        file_path: Path to the media file
        intervals: Intervals object from detection
        timeline_name: Optional timeline name (default: "vosilence_auto")
        fps: Frame rate used to place marker frames
        use_active: When True, write markers onto the timeline Resolve is
            currently showing instead of creating one. This is the "mark the
            timeline I am looking at" workflow, and it needs no timeline name.

    Returns:
        Dict with status info: {success, timeline_name, markers_added, error}
    """
    result = {
        "success": False,
        "timeline_name": timeline_name or "vosilence_auto",
        "markers_added": 0,
        "error": None,
    }

    try:
        resolve = get_resolve()
    except (RuntimeError, ConnectionError) as e:
        result["error"] = str(e)
        return result

    if use_active:
        # Mark whatever the user is looking at. Markers are frame numbers
        # relative to the timeline start, and Resolve anchors every timeline at
        # frame 108000 by default, so frame 0 of the cut plan maps onto the
        # active timeline's own start frame.
        timeline = get_current_timeline(resolve)
        if not timeline:
            result["error"] = (
                "No active timeline. Open the timeline you want marked, "
                "or drop --active and pass --timeline-name."
            )
            return result
        result["timeline_name"] = timeline.GetName()
        result["start_frame"] = timeline.GetStartFrame()
    else:
        # Import the media
        media_item = import_media(resolve, file_path)
        if not media_item:
            result["error"] = f"Failed to import media: {file_path}"
            return result

        # Build the timeline FROM the imported clip, so it has real duration.
        # An empty timeline has a degenerate one-frame range and rejects markers.
        timeline = create_timeline(
            resolve, result["timeline_name"], media_items=[media_item]
        )
        if not timeline:
            result["error"] = "Failed to create timeline"
            return result

    # Start clean, so re-running never stacks a second set of markers.
    clear_markers(timeline)

    # Add markers to the timeline
    from vosilence.export import to_resolve_markers
    markers = to_resolve_markers(intervals, fps=fps)
    result["markers_added"] = add_markers_to_timeline(timeline, markers, fps=fps)

    result["success"] = True
    return result

# FILE: src/vosilence/refine.py (lines 1,178)

"""Session-type-aware refinement rules for cut plans.

Takes the raw Intervals from detection and applies profile-specific rules:
- Speech profile: moderate cutting with natural padding
- Interview profile (reserved): segment protection for prayers, meditations, Q&A
- Custom protection ranges (time-based)

The output is always a refined Intervals object that can be converted to a cut plan.
"""


from vosilence.config import Profile
from vosilence.detect import Interval, Intervals


def refine_intervals(
    intervals: Intervals,
    profile: Profile,
) -> Intervals:
    """Apply profile-specific refinement rules to detected intervals.

    Args:
        intervals: Raw detected intervals from detect_silence()
        profile: Session profile with thresholds and protection rules

    Returns:
        Refined Intervals with protection rules applied.
    """
    if not intervals.intervals:
        return intervals

    # Filter out micro-silences that are too short to be worth cutting
    intervals = _filter_short_silences(intervals, profile.min_silence_sec)

    # Apply padding: expand audible intervals by padding_sec on each side
    refined = _apply_padding(intervals, profile.padding_sec)

    # Apply protection ranges: merge silent intervals that overlap with
    # protected ranges back into audible
    if profile.protected_ranges:
        refined = _apply_protection(refined, profile.protected_ranges)

    return refined


def _filter_short_silences(
    intervals: Intervals,
    min_silence_sec: float,
) -> Intervals:
    """Merge silent intervals shorter than min_silence_sec into adjacent audible.

    Very short silences (0.04s, 0.11s) are detection artifacts or natural
    speech gaps. They should not be cut.
    """
    if not intervals.intervals or min_silence_sec <= 0:
        return intervals

    new_intervals: list[Interval] = []
    for iv in intervals.intervals:
        if iv.is_silent and iv.duration < min_silence_sec:
            # Too short to cut: merge into previous audible (or next if first)
            if new_intervals and not new_intervals[-1].is_silent:
                new_intervals[-1].end = iv.end
            elif len(intervals.intervals) > 0:
                # Will be handled when the next audible interval is processed
                # For now, just extend this silence's end to meet the next
                pass  # Skip: the next audible will absorb it
            else:
                new_intervals.append(iv)
        else:
            new_intervals.append(iv)

    # Merge adjacent same-type intervals
    if new_intervals:
        merged = [new_intervals[0]]
        for iv in new_intervals[1:]:
            if merged[-1].is_silent == iv.is_silent:
                merged[-1].end = iv.end
            else:
                merged.append(iv)
        new_intervals = merged

    return Intervals(new_intervals)


def _apply_padding(intervals: Intervals, padding_sec: float) -> Intervals:
    """Expand audible intervals by padding_sec, shrinking adjacent silence.

    This gives speech a natural breath around it and prevents cuts that
    feel too tight.
    """
    if not intervals.intervals or padding_sec <= 0:
        return intervals

    new_intervals: list[Interval] = []
    for i, iv in enumerate(intervals.intervals):
        if not iv.is_silent:
            # Audible: expand by padding_sec on each side
            new_start = iv.start
            new_end = iv.end

            # Expand into preceding silence
            if i > 0 and intervals.intervals[i - 1].is_silent:
                prev = intervals.intervals[i - 1]
                new_start = max(prev.start, iv.start - padding_sec)

            # Expand into following silence
            if i < len(intervals.intervals) - 1:
                nxt = intervals.intervals[i + 1]
                if nxt.is_silent:
                    new_end = min(nxt.end, iv.end + padding_sec)

            new_intervals.append(Interval(new_start, new_end, is_silent=False))
        else:
            # Silence: shrink by padding_sec on each side
            new_start = iv.start
            new_end = iv.end

            if i > 0:
                new_start = min(iv.end, iv.start + padding_sec)
            if i < len(intervals.intervals) - 1:
                new_end = max(iv.start, iv.end - padding_sec)

            # Only keep silence if it's still meaningful after padding
            if new_end > new_start:
                new_intervals.append(Interval(new_start, new_end, is_silent=True))

    # Merge adjacent same-type intervals
    if new_intervals:
        merged = [new_intervals[0]]
        for iv in new_intervals[1:]:
            if merged[-1].is_silent == iv.is_silent:
                merged[-1].end = iv.end
            else:
                merged.append(iv)
        new_intervals = merged

    return Intervals(new_intervals)


def _apply_protection(
    intervals: Intervals,
    protected_ranges: list[tuple],
) -> Intervals:
    """Merge silent intervals that overlap with protected ranges into audible.

    If a protected range (e.g., a prayer) overlaps with a detected silence,
    that silence is converted to audible (keep) so it doesn't get cut.
    """
    if not protected_ranges or not intervals.intervals:
        return intervals

    new_intervals: list[Interval] = []
    for iv in intervals.intervals:
        is_protected = False
        for p_start, p_end in protected_ranges:
            # Check overlap
            if iv.start < p_end and iv.end > p_start:
                is_protected = True
                break

        if iv.is_silent and is_protected:
            # Convert silent to audible (protect it)
            new_intervals.append(Interval(iv.start, iv.end, is_silent=False))
        else:
            new_intervals.append(iv)

    # Merge adjacent same-type intervals again
    if new_intervals:
        merged = [new_intervals[0]]
        for iv in new_intervals[1:]:
            if merged[-1].is_silent == iv.is_silent:
                merged[-1].end = iv.end
            else:
                merged.append(iv)
        new_intervals = merged

    return Intervals(new_intervals)

# SECTION F-LENSES

# FILE: research/audits/context-pack-2026-11-23-vosilence-automation/D-LENSES.md (lines 1,70)

# D-LENSES: the instruments this round requires the reviewer to apply

Each lens must produce at least one finding, and must say when the subject's own
words cannot answer it.

## Lens 1 - Bottleneck census

Name the single slowest or most blocking step in the proposed pipeline, and say
whether it is inherent or an artefact of the current design.

Measured inputs to reason from: detection is 1.7s for 72 minutes; marker
placement is ~3-4s for 210 markers; ffmpeg encoding 20 segments took 15.2s. The
Resolve API is a synchronous single-threaded bridge, so every call is a round
trip. `clear_markers` on 210 markers measured 3.4s, which is ~16ms per marker.

Question this lens must answer: at what point does the Resolve round-trip cost
dominate, and is there a batching or local alternative?

## Lens 2 - Fragmentation map

The system has three layers that each compute or transform cut boundaries:
`detect.py` (ffmpeg silence), `refine.py` (profile filtering), `export.py`
(marker conversion). Each has its own notion of what an interval is.

Question this lens must answer: where does a boundary change meaning between
layers, and which layer owns the truth?

## Lens 3 - Verification gap

Every mechanism the system depends on must have a reader that proves it worked.
List each mechanism and its reader. Where a mechanism has no reader, that is the
finding.

Known readers that exist: `TestMarkerSpread` asserts markers land in range and
reach 60% of the timeline. `vosilence check` proves Resolve is reachable.

Known readers that do NOT exist: nothing verifies that appended segments contain
the correct frames. Nothing verifies that a rendered file has the expected
duration for the general case. Nothing verifies audio sync across 151 concat
boundaries.

## Lens 4 - Silent-failure inventory

List every place where the code can report success while doing the wrong thing.
The project has a track record here: three API contracts were assumed and each
produced a plausible-looking success.

Candidates to check: a marker outside the range, a timeline that exists but cannot
be enumerated, an interval filtered by a threshold nobody set, an ffmpeg exit code
ignored.

## Lens 5 - Lean pass

What should be deleted, merged, or simplified?

Known redundancy: `refine.py` `_filter_short_silences` applies a second threshold
at `profile.min_silence_sec` that silently overrides the user's `--min-silence`.
That is both a redundancy and a correctness defect.

Known dead ends to check: the `interview` profile with `active=False` has no
activating path. The protected-range machinery in `refine.py` has no caller.

## Lens 6 - STT readiness

The next layer is word-level transcription with timestamps, to remove filler
words and unwanted sequences. Judge the current data model against it.

Question this lens must answer: can `Interval(start, end, is_silent)` express
"cut from word 412 to word 419"? If not, what is the smallest change that makes it
able to, and is that change better made now or later?
