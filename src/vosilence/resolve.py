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


def _clear_stale_marks(media_item) -> None:
    """Drop any in/out marks on a media pool item before building a timeline.

    Measured on Studio 21.0.4.5: `CreateTimelineFromClips` honours whatever
    mark the MediaPoolItem is carrying, so a clip left marked from an earlier
    session produced a 101-frame timeline for a 72-minute recording, and
    `GetEndFrame` reported 3.37s with nothing to suggest the timeline was
    wrong. Markers placed against that timeline then all fell outside its
    range and were silently skipped.

    Clearing is safe on an unmarked item: `GetMarkInOut` returns empty dicts
    and `ClearMarkInOut` is a no-op.
    """
    try:
        marks = media_item.GetMarkInOut() or {}
        marked = any(marks.get(k) for k in ("video", "audio"))
        if marked:
            media_item.ClearMarkInOut()
            print(
                "  Cleared in/out marks on the source clip "
                "(a marked clip would produce a timeline of only the marked "
                "range)",
                file=sys.stderr,
            )
    except Exception:
        # A Resolve build that lacks ClearMarkInOut must not abort the import.
        # The timeline it produces will be checked by the caller.
        pass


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
        #
        # Marks are cleared first: a marked clip yields a timeline of only the
        # marked range, which is 101 frames for a clip that someone left marked
        # 800-900. That looks like success and is not.
        for item in media_items:
            _clear_stale_marks(item)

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
        markers: List of marker dicts from export.markers_from_output_plan()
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
            # AddMarker returns bool. Ignoring it let a silent failure read as
            # a success, so count it: a False is a marker that did not land.
            if timeline.AddMarker(
                frame_id,
                marker["color"],
                marker["name"],
                marker["note"],
                fps,
                "",
                False,  # not a duration marker
            ):
                added += 1
            else:
                skipped += 1
        except Exception:
            skipped += 1

    if skipped > 0:
        print(
            f"  Warning: {skipped} marker(s) skipped "
            f"(outside timeline range {tl_start}-{tl_end})",
            file=sys.stderr,
        )
    return added
