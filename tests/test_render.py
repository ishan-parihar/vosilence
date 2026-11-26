"""Tests for the ffmpeg render backend.

The render is the deliverable, so the tests that matter are the ones proving a
bad plan cannot produce a file. ffmpeg returns 0 for a short or corrupt output,
so `render_plan` verifies duration and decodability itself; these tests check
both that it verifies and that it refuses before writing when the plan is wrong.
"""

import subprocess

import pytest

from vosilence.plan import Action, CutPlan, Reason, Segment, Source
from vosilence.render import (
    RenderError,
    _stream_kinds,
    build_filter_graph,
    probe_duration,
    render_plan,
    verify_decode,
)


def _plan(cuts, duration, source_path):
    segs = []
    cursor = 0.0
    for a, b in cuts:
        if a > cursor:
            segs.append(Segment(cursor, a, Action.KEEP, Source.SPEECH, Reason.SILENCE))
        segs.append(Segment(a, b, Action.CUT, Source.SILENCE, Reason.SILENCE))
        cursor = b
    if cursor < duration:
        segs.append(Segment(cursor, duration, Action.KEEP, Source.SPEECH, Reason.SILENCE))
    return CutPlan.from_segments(segs, source_duration=duration, source_path=source_path)


@pytest.fixture(scope="module")
def av_source(tmp_path_factory):
    """A short source with both video and audio, built once."""
    out = tmp_path_factory.mktemp("media") / "src.mp4"
    proc = subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc=size=160x120:rate=30:duration=6",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
            "-c:v", "libx264", "-preset", "ultrafast",
            "-c:a", "aac", "-shortest",
            str(out),
        ],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        pytest.skip(f"ffmpeg could not build the test source: {proc.stderr[:200]}")
    return str(out)


@pytest.fixture(scope="module")
def video_only_source(tmp_path_factory):
    """A short source with no audio, to prove the graph adapts."""
    out = tmp_path_factory.mktemp("media") / "vonly.mp4"
    proc = subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc=size=160x120:rate=30:duration=6",
            "-c:v", "libx264", "-preset", "ultrafast", "-an",
            str(out),
        ],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        pytest.skip(f"ffmpeg could not build the test source: {proc.stderr[:200]}")
    return str(out)


class TestStreamKinds:
    def test_reports_video_and_audio(self, av_source):
        assert _stream_kinds(av_source) == {"video", "audio"}

    def test_reports_video_only(self, video_only_source):
        assert _stream_kinds(video_only_source) == {"video"}


class TestFilterGraph:
    def test_graph_references_audio_when_present(self, av_source):
        plan = _plan([(2.0, 3.0)], 6.0, av_source)
        graph, labels = build_filter_graph(plan)
        assert labels == ["[vout]", "[aout]"]
        assert "[0:a]atrim" in graph
        assert "concat=n=2:v=1:a=1" in graph

    def test_graph_omits_audio_when_absent(self, video_only_source):
        """A video-only source must not get an audio filter, or ffmpeg rejects
        the whole graph with 'matches no streams'."""
        plan = _plan([(2.0, 3.0)], 6.0, video_only_source)
        graph, labels = build_filter_graph(plan)
        assert labels == ["[vout]"]
        assert "[0:a]" not in graph
        assert "concat=n=2:v=1:a=0" in graph

    def test_every_kept_segment_gets_a_trim_pair(self, av_source):
        plan = _plan([(2.0, 3.0)], 6.0, av_source)
        graph, _ = build_filter_graph(plan)
        assert graph.count("[0:v]trim") == len(plan.keeps)
        assert graph.count("[0:a]atrim") == len(plan.keeps)

    def test_refuses_a_plan_that_keeps_nothing(self, av_source):
        plan = _plan([(0.0, 6.0)], 6.0, av_source)
        with pytest.raises(RenderError, match="keeps no segments"):
            build_filter_graph(plan)

    def test_refuses_a_plan_with_no_source_path(self):
        plan = CutPlan.from_segments(
            [Segment(0.0, 5.0, Action.KEEP, Source.SPEECH, Reason.SILENCE)], 5.0
        )
        with pytest.raises(RenderError, match="no source_path"):
            build_filter_graph(plan)


class TestProbeDuration:
    def test_reads_a_real_duration(self, av_source):
        assert probe_duration(av_source) == pytest.approx(6.0, abs=0.2)


class TestVerifyDecode:
    def test_clean_file_has_no_errors(self, av_source):
        assert verify_decode(av_source) == []

    def test_missing_file_reports_an_error(self, tmp_path):
        errors = verify_decode(tmp_path / "nope.mp4")
        assert errors, "a missing file must not decode cleanly"


class TestRenderPlan:
    def test_renders_and_verifies_a_cut(self, av_source, tmp_path):
        out = tmp_path / "cut.mp4"
        plan = _plan([(2.0, 4.0)], 6.0, av_source)
        assert plan.output_duration == pytest.approx(4.0)

        result = render_plan(plan, out)

        assert result.verified
        assert result.duration_delta < 1 / 30
        assert result.actual_seconds == pytest.approx(4.0, abs=0.2)
        assert out.exists()
        assert result.size_bytes > 0
        assert result.cut_segments == 1

    def test_result_reports_what_it_did(self, av_source, tmp_path):
        result = render_plan(_plan([(1.0, 2.0)], 6.0, av_source), tmp_path / "c.mp4")
        d = result.to_dict()
        for key in ("output_path", "planned_seconds", "actual_seconds",
                    "duration_delta", "cut_segments", "encode_seconds",
                    "size_bytes", "verified"):
            assert key in d, f"missing {key}"
        assert d["verified"] is True

    def test_refuses_an_invalid_plan_before_writing(self, av_source, tmp_path):
        """A plan with a hole would render short and look successful, so the
        render must refuse rather than emit the file."""
        bad = CutPlan(
            segments=[
                Segment(0.0, 2.0, Action.KEEP, Source.SPEECH, Reason.SILENCE),
                Segment(3.0, 6.0, Action.KEEP, Source.SPEECH, Reason.SILENCE),
            ],
            source_duration=6.0,
            source_path=av_source,
        )
        out = tmp_path / "bad.mp4"
        with pytest.raises(RenderError, match="invalid plan"):
            render_plan(bad, out)
        assert not out.exists(), "a refused plan must not leave a file behind"

    def test_refuses_when_the_source_is_missing(self, tmp_path):
        plan = _plan([(1.0, 2.0)], 6.0, str(tmp_path / "absent.mp4"))
        with pytest.raises(RenderError, match="source media not found"):
            render_plan(plan, tmp_path / "o.mp4")

    def test_refuses_to_overwrite_when_told_not_to(self, av_source, tmp_path):
        out = tmp_path / "exists.mp4"
        out.write_bytes(b"existing")
        plan = _plan([(1.0, 2.0)], 6.0, av_source)
        with pytest.raises(RenderError, match="already exists"):
            render_plan(plan, out, overwrite=False)
        assert out.read_bytes() == b"existing", "the existing file was touched"

    def test_creates_parent_directories(self, av_source, tmp_path):
        out = tmp_path / "nested" / "deep" / "cut.mp4"
        result = render_plan(_plan([(1.0, 2.0)], 6.0, av_source), out)
        assert result.verified
        assert out.exists()


class TestDurationTolerance:
    """The tolerance scales with concat boundaries, not a fixed frame.

    A 12-segment render of the real recording came out 0.034s long against a
    fixed 1/30s tolerance, and the guard rejected a file that was correct to
    within a frame per boundary. Each concat rounds its segment end, so the
    allowance has to grow with the number of joins.
    """

    def test_more_segments_get_more_slack(self, av_source):
        few = _plan([(1.0, 2.0)], 6.0, av_source)
        many = _plan([(1.0, 2.0), (3.0, 4.0), (5.0, 5.5)], 6.0, av_source)
        from vosilence.render import _duration_tolerance

        assert _duration_tolerance(many) > _duration_tolerance(few)

    def test_tolerance_is_one_frame_per_kept_segment(self, av_source):
        from vosilence.render import _duration_tolerance

        plan = _plan([(1.0, 2.0), (3.0, 4.0)], 6.0, av_source)
        assert _duration_tolerance(plan) == pytest.approx(len(plan.keeps) / 30.0)

    def test_verified_uses_the_recorded_tolerance(self):
        from vosilence.render import RenderResult

        # Out by 0.034s: inside a 0.4s allowance, outside a 0.033s one.
        result = RenderResult(
            output_path="x.mp4",
            planned_seconds=233.366,
            actual_seconds=233.400,
            cut_segments=11,
            tolerance_seconds=12 / 30.0,
        )
        assert result.verified


class TestAudioOnlySources:
    """An audio-only source must render.

    `build_filter_graph` always emitted a `[0:v]trim` for every segment. On a
    WAV or MP3 there is no video stream, so ffmpeg failed with "Stream specifier
    ':v' ... matches no streams" and the render could never succeed. The graph
    has to be built from what the file actually contains.
    """

    def _plan(self, tmp_path, suffix):
        from vosilence.build import plan_from_cuts

        src = tmp_path / f"src{suffix}"
        src.write_bytes(b"\x00" * 16)
        return plan_from_cuts([(1.0, 2.0)], 10.0, source_path=str(src), fps=30)

    def test_no_video_label_when_there_is_no_video(self, tmp_path, monkeypatch):
        import vosilence.render as render

        monkeypatch.setattr(render, "_stream_kinds", lambda p: {"audio"})
        plan = self._plan(tmp_path, ".wav")
        graph, labels = render.build_filter_graph(plan)
        assert "[0:v]" not in graph, "asking for a video stream that is absent"
        assert labels == ["[aout]"]
        assert ":v=0:a=1" in graph

    def test_both_labels_when_both_exist(self, tmp_path, monkeypatch):
        import vosilence.render as render

        monkeypatch.setattr(render, "_stream_kinds", lambda p: {"video", "audio"})
        plan = self._plan(tmp_path, ".mov")
        graph, labels = render.build_filter_graph(plan)
        assert labels == ["[vout]", "[aout]"]
        assert ":v=1:a=1" in graph
        # One concat input per segment, not two.
        assert graph.count("[v0][a0]") == 1

    def test_video_only_still_works(self, tmp_path, monkeypatch):
        import vosilence.render as render

        monkeypatch.setattr(render, "_stream_kinds", lambda p: {"video"})
        plan = self._plan(tmp_path, ".mov")
        graph, labels = render.build_filter_graph(plan)
        assert labels == ["[vout]"]
        assert ":v=1:a=0" in graph

    def test_a_file_with_neither_is_refused(self, tmp_path, monkeypatch):
        import vosilence.render as render
        from vosilence.render import RenderError

        monkeypatch.setattr(render, "_stream_kinds", lambda p: set())
        plan = self._plan(tmp_path, ".bin")
        with pytest.raises(RenderError, match="neither a video nor an audio"):
            render.build_filter_graph(plan)


def _argv_of_render(plan, out, monkeypatch, **kwargs):
    """The ffmpeg command `render_plan` would run, without running it.

    The ffprobe and ffmpeg calls are both captured: the ffprobe one because a
    source of `b"\x00" * 16` has no streams to report, and the render one so
    the command can be read without encoding anything.
    """
    import vosilence.render as render

    captured = {}

    class FakeCompleted:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(cmd, **kw):
        captured.setdefault("cmds", []).append(cmd)
        return FakeCompleted()

    monkeypatch.setattr(render.subprocess, "run", fake_run)
    try:
        render.render_plan(plan, out, overwrite=True, **kwargs)
    except Exception:
        pass  # the command was built before the failure; that is what we read
    # ffprobe probes bracket the render, so pick the ffmpeg command itself.
    renders = [c for c in captured.get("cmds", []) if "ffmpeg" in str(c[0])]
    return renders[0] if renders else None


class TestAudioOnlyEncoding:
    """The audio encoder must be asked for whenever audio survives the cut.

    `-c:a` was added only when two output labels were mapped, and an audio-only
    source produces one, so the encoder was left to ffmpeg's default: AAC, which
    this host's Resolve cannot read. Measured against the real command: an
    audio-only render reported verified with an aac stream in the output.
    """

    def _plan(self, tmp_path, monkeypatch):
        import vosilence.render as render
        from vosilence.build import plan_from_cuts

        src = tmp_path / "src.wav"
        src.write_bytes(b"\x00" * 16)
        monkeypatch.setattr(render, "_stream_kinds", lambda p: {"audio"})
        return plan_from_cuts([(1.0, 2.0)], 10.0, source_path=str(src), fps=30)

    def test_audio_only_still_asks_for_the_audio_encoder(
        self, tmp_path, monkeypatch
    ):
        plan = self._plan(tmp_path, monkeypatch)
        cmd = _argv_of_render(plan, str(tmp_path / "ao.mov"), monkeypatch)
        assert cmd is not None and "-c:a" in cmd, (
            f"no audio encoder on the command line, so ffmpeg picks AAC: {cmd}"
        )
        i = cmd.index("-c:a")
        # pcm_s16le is the default the caller never got to see.
        assert cmd[i + 1] == "pcm_s16le", cmd

    def test_video_only_still_asks_for_no_audio_encoder(
        self, tmp_path, monkeypatch
    ):
        import vosilence.render as render
        from vosilence.build import plan_from_cuts

        src = tmp_path / "src.mov"
        src.write_bytes(b"\x00" * 16)
        monkeypatch.setattr(render, "_stream_kinds", lambda p: {"video"})
        plan = plan_from_cuts([(1.0, 2.0)], 10.0, source_path=str(src), fps=30)
        cmd = _argv_of_render(plan, str(tmp_path / "vo.mov"), monkeypatch)
        assert "-an" in cmd, f"a video-only render must not ask for audio: {cmd}"


class TestTheAudioCodecIsReachable:
    """The PCM guard was a warning nothing could trigger.

    `render_plan` warns when `audio_codec` is lossy, because Resolve on this
    host cannot read AAC audio, and the parameter was never passed by anything
    -- so the warning was unreachable and the README described a knob that did
    not exist. `--audio-codec` now reaches it, and the warning is printed.
    """

    def test_a_lossy_codec_is_warned_about(self, av_source, tmp_path):
        from vosilence.render import render_plan

        plan = _plan([(0.0, 2.0)], 4.0, str(av_source))
        out = tmp_path / "aac.mov"
        result = render_plan(plan, out, audio_codec="aac")
        assert any("Resolve" in w for w in result.warnings), (
            f"no warning for a codec Resolve cannot read: {result.warnings}"
        )

    def test_pcm_is_not_warned_about(self, av_source, tmp_path):
        from vosilence.render import render_plan

        plan = _plan([(0.0, 2.0)], 4.0, str(av_source))
        out = tmp_path / "pcm.mov"
        result = render_plan(plan, out, audio_codec="pcm_s16le")
        assert result.warnings == [], result.warnings

    def test_the_cli_flag_reaches_the_render(self, av_source, tmp_path):
        """The whole point: the flag exists, so the parameter is no longer dead."""
        import inspect

        import vosilence.cli as cli

        source = inspect.getsource(cli.cmd_render)
        assert "args.audio_codec" in source, (
            "cmd_render does not pass --audio-codec, so render_plan's codec "
            "parameter is unreachable again and the warning with it"
        )
        assert "args.audio_bitrate" in source, (
            "cmd_render does not pass --audio-bitrate, so that parameter is "
            "still unpassable and -b:a is stuck at 128k"
        )
