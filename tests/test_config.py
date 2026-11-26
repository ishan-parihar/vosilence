"""Tests for vosilence.config — profile loading and management."""

import json
import tempfile
from pathlib import Path

import pytest

from vosilence.config import (
    BUILTIN_PROFILES,
    Profile,
    get_profile,
    load_profiles,
)


class TestBuiltinProfiles:
    """Tests for the built-in profiles."""

    def test_speech_profile_exists(self):
        assert "speech" in BUILTIN_PROFILES
        profile = BUILTIN_PROFILES["speech"]
        assert profile.name == "speech"
        assert profile.active is True
        assert profile.threshold_db == -35.0
        assert profile.min_silence_sec == 0.5

    def test_interview_profile_exists_but_reserved(self):
        assert "interview" in BUILTIN_PROFILES
        profile = BUILTIN_PROFILES["interview"]
        assert profile.name == "interview"
        assert profile.active is False  # Reserved
        assert profile.min_silence_sec > BUILTIN_PROFILES["speech"].min_silence_sec
        assert len(profile.protected_keywords) > 0

    def test_interview_has_longer_padding(self):
        interview = BUILTIN_PROFILES["interview"]
        speech = BUILTIN_PROFILES["speech"]
        assert interview.padding_sec > speech.padding_sec


class TestLoadProfiles:
    """Tests for loading profiles from config files."""

    def test_load_builtins_when_no_config(self):
        profiles = load_profiles()
        assert "speech" in profiles
        assert "interview" in profiles

    def test_load_from_json_config(self):
        config = {
            "profiles": {
                "custom": {
                    "threshold_db": -40.0,
                    "min_silence_sec": 1.0,
                    "padding_sec": 0.5,
                    "active": True,
                },
            }
        }
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False
        ) as f:
            json.dump(config, f)
            config_path = f.name

        try:
            profiles = load_profiles(config_path)
            assert "speech" in profiles  # Builtins still present
            assert "custom" in profiles
            assert profiles["custom"].threshold_db == -40.0
            assert profiles["custom"].min_silence_sec == 1.0
        finally:
            Path(config_path).unlink()

    def test_load_from_yaml_config(self):
        pytest.importorskip("yaml")
        import yaml

        config = {
            "profiles": {
                "meditation": {
                    "threshold_db": -45.0,
                    "min_silence_sec": 2.0,
                    "padding_sec": 1.0,
                    "protected_keywords": ["om", "shanti", "peace"],
                },
            }
        }
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".yaml", delete=False
        ) as f:
            yaml.dump(config, f)
            config_path = f.name

        try:
            profiles = load_profiles(config_path)
            assert "meditation" in profiles
            assert profiles["meditation"].threshold_db == -45.0
            assert profiles["meditation"].min_silence_sec == 2.0
            assert "om" in profiles["meditation"].protected_keywords
        finally:
            Path(config_path).unlink()


class TestGetProfile:
    """Tests for get_profile()."""

    def test_get_speech_profile(self):
        profile = get_profile("speech")
        assert profile.name == "speech"
        assert profile.active is True

    def test_get_interview_profile(self):
        profile = get_profile("interview")
        assert profile.name == "interview"
        assert profile.active is False

    def test_get_unknown_profile_raises(self):
        with pytest.raises(ValueError, match="Unknown profile"):
            get_profile("nonexistent")


class TestProfileDataclass:
    """Tests for the Profile dataclass."""

    def test_defaults(self):
        p = Profile(name="default")
        assert p.threshold_db == -35.0
        assert p.min_silence_sec == 0.5
        assert p.padding_sec == 0.3
        assert p.protected_ranges == []
        assert p.protected_keywords == []
        assert p.active is True

    def test_protected_ranges(self):
        p = Profile(
            name="protected",
            protected_ranges=[(10.0, 60.0), (120.0, 180.0)],
        )
        assert len(p.protected_ranges) == 2
        assert p.protected_ranges[0] == (10.0, 60.0)


def test_the_documented_library_surface_imports():
    """Every module the ARCHITECTURE Library row names, as it names them.

    The row claims `from vosilence import detect, refine, export, plan, build,
    incut, verify, filler, broll` and cites "Python import test" -- a test that
    did not exist. A documented surface with no test is documentation of an
    intention, so this is it: import each name in the row's own form.
    """
    from vosilence import (  # noqa: F401
        broll,
        build,
        detect,
        export,
        filler,
        incut,
        plan,
        refine,
        verify,
    )

    # And the names the row promises each one carries, since an import proves
    # the module exists and nothing about its surface.
    for module, names in (
        (detect, ("detect_silence", "Interval", "Intervals")),
        (refine, ("refine_intervals",)),
        (export, ("markers_from_output_plan", "to_table")),
        (plan, ("CutPlan", "Segment")),
        (build, ("build_plan", "merge_cut_ranges", "plan_from_reasons")),
        (incut, ("cut_active_timeline",)),
        (verify, ("verify_timeline", "assert_timeline_matches")),
        (filler, ("detect_filler_words", "fillers_to_cuts")),
        (broll, ("place_broll", "BrollCue")),
    ):
        for name in names:
            assert hasattr(module, name), (
                f"{module.__name__} lost {name}, which ARCHITECTURE.md "
                "documents as library surface"
            )
