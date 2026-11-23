"""DaVinci Resolve Python API integration.

Connects to a running DaVinci Resolve instance and performs operations:
- Import media into the media pool
- Create a new timeline
- Add markers at cut points
- Place clips on the timeline

The Resolve scripting API is at /opt/resolve/Developer/Scripting/Modules/
and requires the RESOLVE_SCRIPT_API and RESOLVE_SCRIPT_LIB environment variables
to be set (or the module to be on PYTHONPATH).

This module is designed to be optional: if Resolve is not running or the API
is not available, it fails gracefully with a clear error message.
"""

import os
import sys
from pathlib import Path
from typing import List, Optional, Tuple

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
        A DaVinciResolveScript resolve object, or None if Resolve is not available.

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
        )

    try:
        resolve = dvr.scriptapp("Resolve")
    except Exception as e:
        raise ConnectionError(
            f"Could not connect to DaVinci Resolve: {e}. "
            "Is DaVinci Resolve running?"
        )

    if resolve is None:
        raise ConnectionError(
            "DaVinci Resolve is not running. Start Resolve first, then retry."
        )

    return resolve


def check_resolve_available() -> Tuple[bool, str]:
    """Check if Resolve is available without raising.

    Returns:
        (is_available, message) tuple.
    """
    try:
        resolve = get_resolve()
        if resolve:
            return (True, "DaVinci Resolve is running and connected.")
        else:
            return (False, "DaVinci Resolve is not running.")
    except RuntimeError as e:
        return (False, str(e))
    except ConnectionError as e:
        return (False, str(e))
    except Exception as e:
        return (False, f"Unexpected error: {e}")


def import_media(resolve, file_path: str) -> Optional[dict]:
    """Import a media file into the Resolve media pool.

    Args:
        resolve: The DaVinciResolveScript resolve object
        file_path: Path to the media file to import

    Returns:
        MediaPoolItem dict, or None on failure.
    """
    media_pool = resolve.GetMediaPool()
    if not media_pool:
        return None

    # Import media
    media_items = media_pool.ImportMedia([file_path])
    if media_items and len(media_items) > 0:
        return media_items[0]
    return None


def create_timeline(resolve, name: str) -> Optional[dict]:
    """Create a new timeline in Resolve.

    Args:
        resolve: The DaVinciResolveScript resolve object
        name: Name for the new timeline

    Returns:
        Timeline dict, or None on failure.
    """
    media_pool = resolve.GetMediaPool()
    if not media_pool:
        return None

    timeline = media_pool.CreateTimeline(name)
    return timeline


def add_markers_to_timeline(
    timeline,
    markers: List[dict],
    fps: int = 30,
) -> int:
    """Add markers to a Resolve timeline.

    Args:
        timeline: The Resolve timeline object
        markers: List of marker dicts from export.to_resolve_markers()
        fps: Frame rate for frame_id conversion

    Returns:
        Number of markers successfully added.
    """
    added = 0
    for marker in markers:
        try:
            timeline.AddMarker(
                marker["frame_id"],
                marker["color"],
                marker["name"],
                marker["note"],
                fps,
                "",
                False,  # not a duration marker
            )
            added += 1
        except Exception:
            # Marker might be out of range or invalid; skip it
            pass
    return added


def place_media_on_timeline(
    timeline,
    media_item: dict,
    start_frame: int = 0,
) -> bool:
    """Place a media item on the timeline at the given start frame.

    Args:
        timeline: The Resolve timeline object
        media_item: MediaPoolItem dict from import_media()
        start_frame: Frame number to start placing at

    Returns:
        True on success, False on failure.
    """
    try:
        timeline.CreateTimelineFromClips(
            "vosilence_auto",  # timeline name
            [media_item],
            start_frame,
        )
        return True
    except Exception:
        return False


def apply_cut_plan_to_resolve(
    file_path: str,
    intervals,
    timeline_name: Optional[str] = None,
) -> dict:
    """Full pipeline: import media, create timeline, add markers.

    Args:
        file_path: Path to the media file
        intervals: Intervals object from detection
        timeline_name: Optional timeline name (default: auto-generated)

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

    # Import the media
    media_item = import_media(resolve, file_path)
    if not media_item:
        result["error"] = f"Failed to import media: {file_path}"
        return result

    # Create a timeline
    timeline = create_timeline(resolve, result["timeline_name"])
    if not timeline:
        result["error"] = "Failed to create timeline"
        return result

    # Add markers
    from vosilence.export import to_resolve_markers
    markers = to_resolve_markers(intervals)
    result["markers_added"] = add_markers_to_timeline(timeline, markers)

    # Place media on timeline
    place_media_on_timeline(timeline, media_item)

    result["success"] = True
    return result