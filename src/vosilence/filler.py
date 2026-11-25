"""Filler-word detection over a transcript.

Ported in concept from openscript's `openscript-core/src/transcript/analysis.rs`,
which is a pure function over `(segment_id, start_ms, end_ms, text)` and is
reachable only from the Tauri desktop app -- its 108-tool MCP server exposes no
filler tool at all (measured: `grep -rn detect_filler_words crates/` finds one
caller, in `openscript-tauri`).

Two things are deliberately NOT copied from openscript:

1. **The fixed 500ms word end.** openscript's word branch assigns
   `end_ms = start_ms + 500` for every filler, which is a guess, not a
   measurement. Here a filler's end is the end of the segment it was found in,
   and the caller is expected to pass word-level segments when it has them.

2. **The phrase `contains` branch.** openscript lowercases the whole segment and
   flags it if it `contains` any multi-word filler. `"so"`, `"like"` and
   `"well"` are in its list, so a segment reading "I think so" is flagged as a
   filler phrase and its entire span is marked for removal -- deleting the
   surrounding non-filler speech. That is a data-loss bug, not a heuristic, so
   the phrase branch here matches whole tokens only.

The word list is openscript's, minus the entries that are ordinary English in
this domain. `"so"`, `"like"`, `"well"`, `"right"` and `"actually"` are
context-dependent: "I think so", "like this", "well done" and "the right one"
are not fillers. Cutting them by default would remove real content, so they are
opt-in through `EXTRA_FILLER_WORDS` rather than on by default.
"""

from __future__ import annotations

from dataclasses import dataclass

# Unambiguous disfluencies. These are fillers in essentially every context.
BASE_FILLER_WORDS: frozenset[str] = frozenset({
    "um",
    "umm",
    "uh",
    "uhh",
    "er",
    "erm",
    "hmm",
    "mm",
    "mhm",
    "uh-huh",
    "mm-hmm",
})

# Multi-word fillers, matched as whole token sequences.
BASE_FILLER_PHRASES: tuple[str, ...] = (
    "you know",
    "i mean",
    "sort of",
    "kind of",
    "or something",
    "and stuff",
    "whatever",
)

# Context-dependent words. Off by default: each is ordinary English in some
# construction. A caller that wants them opts in explicitly.
CONTEXT_DEPENDENT_FILLER_WORDS: frozenset[str] = frozenset({
    "like",
    "so",
    "well",
    "right",
    "actually",
    "basically",
    "literally",
    "honestly",
    "obviously",
    "anyway",
})


@dataclass(frozen=True)
class FillerWord:
    """One filler occurrence, in milliseconds from the start of the media."""

    text: str
    start_ms: int
    end_ms: int
    segment_id: str
    phrase: bool = False


def _tokens(text: str) -> list[str]:
    """Lowercased word tokens, punctuation stripped."""
    out: list[str] = []
    for raw in text.split():
        tok = "".join(c for c in raw.lower() if c.isalnum() or c == "-")
        if tok:
            out.append(tok)
    return out


def detect_filler_words(
    segments: list[tuple[str, int, int, str]],
    extra_words: frozenset[str] | set[str] | None = None,
    extra_phrases: tuple[str, ...] | None = None,
) -> list[FillerWord]:
    """Find filler words in a transcript.

    Args:
        segments: `(segment_id, start_ms, end_ms, text)` tuples. Pass
            word-level segments when timings are available; a segment spanning
            several words gives every filler in it the whole span, which is
            correct only for phrase-level input.
        extra_words: additional single-word fillers to treat as cuttable.
        extra_phrases: additional multi-word fillers.

    Returns:
        Fillers in transcript order. A filler's `end_ms` is its segment's end,
        never a fixed guess.
    """
    words = set(BASE_FILLER_WORDS)
    if extra_words:
        words |= {w.lower() for w in extra_words}
    phrases = list(BASE_FILLER_PHRASES)
    if extra_phrases:
        phrases += [p.lower() for p in extra_phrases]

    found: list[FillerWord] = []
    for segment_id, start_ms, end_ms, text in segments:
        toks = _tokens(text)
        if not toks:
            continue

        # Single-word fillers, matched per token.
        for tok in toks:
            if tok in words:
                found.append(FillerWord(
                    text=tok,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    segment_id=segment_id,
                ))

        # Multi-word fillers, matched as whole token runs. openscript uses a
        # substring test over the whole segment; that marks "I think so" as a
        # filler phrase and takes the surrounding speech with it.
        for phrase in phrases:
            pt = _tokens(phrase)
            if not pt:
                continue
            for i in range(len(toks) - len(pt) + 1):
                if toks[i:i + len(pt)] == pt:
                    found.append(FillerWord(
                        text=phrase,
                        start_ms=start_ms,
                        end_ms=end_ms,
                        segment_id=segment_id,
                        phrase=True,
                    ))

    found.sort(key=lambda f: (f.start_ms, f.end_ms, f.text))
    return found


def filler_ratio(words: list[FillerWord], total_words: int) -> float:
    """Fillers as a fraction of all words. 0.0 when there are no words."""
    if total_words <= 0:
        return 0.0
    return len(words) / total_words
