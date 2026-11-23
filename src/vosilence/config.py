"""Session profiles and configuration for vosilence.

Profiles define how silence is detected and refined for different session types:
- speech (default): General speech content, moderate silence removal
- interview (reserved): Prayer, meditation, Q&A with segment protection

Profiles are loaded from a YAML/JSON config file. The system is designed so
new session types can be added as config, not code changes.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import json

# Try to import yaml, fall back gracefully
try:
    import yaml
    HAS_YAML = True
except ImportError:
    HAS_YAML = False


@dataclass
class Profile:
    """A session profile defining detection and refinement parameters."""

    name: str
    # Detection parameters
    threshold_db: float = -35.0
    min_silence_sec: float = 0.5
    # Refinement parameters
    padding_sec: float = 0.3
    # Protection: time ranges (in seconds) where silence should NOT be cut.
    # Each entry is (start, end). Used for prayers, meditations, etc.
    protected_ranges: List[tuple] = field(default_factory=list)
    # Protection: keyword-based (for future ASR integration)
    protected_keywords: List[str] = field(default_factory=list)
    # Whether this profile is active or reserved for future use
    active: bool = True


# Built-in profiles
BUILTIN_PROFILES: Dict[str, Profile] = {
    "speech": Profile(
        name="speech",
        threshold_db=-35.0,
        min_silence_sec=0.5,
        padding_sec=0.3,
        protected_ranges=[],
        protected_keywords=[],
        active=True,
    ),
    "interview": Profile(
        name="interview",
        threshold_db=-35.0,
        min_silence_sec=0.8,   # Longer min silence for interview pauses
        padding_sec=0.5,        # More generous padding
        protected_ranges=[],    # Filled at runtime based on session structure
        protected_keywords=["prayer", "meditation", "invocation", "closing"],
        active=False,           # Reserved — not yet active
    ),
}


def load_profiles(config_path: Optional[str | Path] = None) -> Dict[str, Profile]:
    """Load profiles from a config file, falling back to builtins.

    Config file format (YAML or JSON):
        profiles:
          speech:
            threshold_db: -35.0
            min_silence_sec: 0.5
            padding_sec: 0.3
          interview:
            threshold_db: -40.0
            min_silence_sec: 1.0
            padding_sec: 0.5
            protected_keywords: [prayer, meditation]
    """
    profiles = dict(BUILTIN_PROFILES)  # Start with builtins

    if config_path is None:
        # Try default locations
        for candidate in [
            Path("vosilence.yaml"),
            Path("vosilence.json"),
            Path.home() / ".config" / "vosilence" / "config.yaml",
            Path.home() / ".config" / "vosilence" / "config.json",
        ]:
            if candidate.exists():
                config_path = candidate
                break

    if config_path is not None and Path(config_path).exists():
        user_profiles = _load_config_file(config_path)
        for name, data in user_profiles.items():
            profiles[name] = Profile(
                name=name,
                threshold_db=data.get("threshold_db", -35.0),
                min_silence_sec=data.get("min_silence_sec", 0.5),
                padding_sec=data.get("padding_sec", 0.3),
                protected_ranges=[
                    tuple(r) for r in data.get("protected_ranges", [])
                ],
                protected_keywords=data.get("protected_keywords", []),
                active=data.get("active", True),
            )

    return profiles


def _load_config_file(path: Path) -> Dict:
    """Load a YAML or JSON config file."""
    path = Path(path)
    text = path.read_text()

    if path.suffix in (".yaml", ".yml"):
        if not HAS_YAML:
            raise ImportError(
                "PyYAML is required to load YAML config files. "
                "Install with: pip install pyyaml"
            )
        data = yaml.safe_load(text)
    else:
        data = json.loads(text)

    if not isinstance(data, dict) or "profiles" not in data:
        raise ValueError(f"Config file {path} must contain a 'profiles' section")

    return data["profiles"]


def get_profile(
    name: str = "speech",
    config_path: Optional[str | Path] = None,
) -> Profile:
    """Get a profile by name."""
    profiles = load_profiles(config_path)
    if name not in profiles:
        raise ValueError(
            f"Unknown profile '{name}'. Available: {list(profiles.keys())}"
        )
    return profiles[name]