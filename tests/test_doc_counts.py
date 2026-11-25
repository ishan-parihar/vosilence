"""The doc-count emitter must actually catch a stale number.

A typed count is stale the moment a test is added. The emitter exists so that
cannot happen, which means the emitter itself needs a test: one that silently
matches nothing would leave every doc unguarded while reporting success.
"""



from scripts import doc_counts


class TestThePatternMatchesBothForms:
    """Both forms appear in the docs, and an optional group silently skips.

    With `(?P<close>-->)?` the engine prefers not to match the group, so the
    match ends before the closing marker and a rewrite leaves a stray `-->`.
    Two patterns, closed form first, is unambiguous.
    """

    def test_the_closed_form(self):
        text = "<!-- derived:tests -->230<!-- --> tests"
        out = doc_counts._replace(text, {"tests": 231})
        assert out == "<!-- derived:tests -->231<!-- --> tests", out

    def test_the_bare_form(self):
        text = "exposes <!-- derived:commands -->6 subcommands"
        out = doc_counts._replace(text, {"commands": 8})
        assert out == "exposes <!-- derived:commands -->8 subcommands", out

    def test_a_closed_marker_keeps_its_closer(self):
        """The regression: a bare pattern eating half of a closed marker."""
        text = "<!-- derived:tests -->1<!-- -->"
        assert doc_counts._replace(text, {"tests": 2}) == "<!-- derived:tests -->2<!-- -->"

    def test_a_count_is_rewritten(self):
        text = "<!-- derived:tests -->1<!-- --> tests"
        out = doc_counts._replace(text, {"tests": 999})
        assert "999" in out
        assert "1 tests" not in out

    def test_an_unknown_key_is_left_alone(self):
        text = "<!-- derived:tests -->1<!-- -->"
        assert doc_counts._replace(text, {}) == text


class TestTheMeasurementsAreReal:
    def test_tests_are_counted_from_pytest(self):
        """A hard-coded number here would be the bug this file exists to fix."""
        assert doc_counts.measure_tests() > 200

    def test_modules_match_the_package(self):
        from pathlib import Path

        expected = len(list(Path("src/vosilence").glob("*.py")))
        assert doc_counts.measure_modules() == expected

    def test_commands_match_the_parser(self):
        assert doc_counts.measure_commands() >= 7


class TestCheckModeFailsOnDrift:
    def test_a_stale_doc_is_detected(self, tmp_path, monkeypatch):
        """--check is what lint runs, so it must exit nonzero on drift."""
        stale = tmp_path / "DOC.md"
        stale.write_text("<!-- derived:tests -->1<!-- --> tests\n")

        monkeypatch.setattr(doc_counts, "ROOT", tmp_path)
        (tmp_path / "docs").mkdir()
        (tmp_path / "docs" / "DOC.md").write_text(
            "<!-- derived:tests -->1<!-- --> tests\n"
        )
        monkeypatch.setattr(doc_counts, "measure_tests", lambda: 5)
        monkeypatch.setattr(doc_counts, "measure_modules", lambda: 1)
        monkeypatch.setattr(doc_counts, "measure_commands", lambda: 1)

        assert doc_counts.rewrite(check_only=True) == 1

    def test_a_current_doc_passes(self, tmp_path, monkeypatch):
        (tmp_path / "docs").mkdir()
        (tmp_path / "docs" / "DOC.md").write_text(
            "<!-- derived:tests -->5<!-- --> tests\n"
        )
        monkeypatch.setattr(doc_counts, "ROOT", tmp_path)
        monkeypatch.setattr(doc_counts, "measure_tests", lambda: 5)
        monkeypatch.setattr(doc_counts, "measure_modules", lambda: 1)
        monkeypatch.setattr(doc_counts, "measure_commands", lambda: 1)

        assert doc_counts.rewrite(check_only=True) == 0
