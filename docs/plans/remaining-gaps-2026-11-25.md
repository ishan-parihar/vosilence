# Plan: remaining implementation gaps — consolidation, then automation

Status: written after investigation, not assumption. The gate was "only continue if
gaps exist". Gaps exist, and the largest one is not a missing feature: three
capabilities built this session cannot be reached from the command line.

Every row below names the artefact it rests on. Claims marked *measured* were run
on this host today.

## The finding that decides the session

`vosilence plan`, `detect`, `cut` and `render` are the whole CLI surface
(*measured*: `grep add_parser` → 6 commands, none mention filler or b-roll).
`build_plan()` takes no filler argument, so **`vosilence plan` cannot emit a plan
containing a filler cut**. C2 (`filler.py`), C3 (filler cuts via `plan_from_cuts`)
and C4 (`broll.py`) are reachable only by writing Python against the library.

That is the real gap, and it is an *automation* gap, which is what the objective
asks about: the capability works, the operator cannot invoke it, and an agent
driving the CLI cannot discover it.

## G1 — the CLI cannot express what the library can do (highest value)

| capability | library | CLI | evidence |
|---|---|---|---|
| silence detect + cut | `detect.py`, `incut.py` | `detect`, `resolve`, `cut` | *measured* |
| filler detection | `filler.detect_filler_words` | **none** | *measured*, 0 hits |
| filler cuts in a plan | `build.plan_from_cuts` | **none** | *measured* |
| b-roll placement | `broll.place_broll` | **none** | *measured*, 0 CLI refs |
| live verification | `verify.verify_timeline` | implicit in `cut` | wired `25a2056` |

**Work:** add `--filler-transcript PATH` to `plan` (and `detect`), add a
`broll` subcommand taking `--at/--duration/--track` pairs, and have `plan`
record `Source.TRANSCRIPT` in the plan when a transcript is supplied.

**Acceptance:** a transcript-driven plan written by `vosilence plan` and fed to
`vosilence cut` places the filler cut; an agent can complete the whole chain
with exit codes alone.

## G2 — redundancy: a second marker authority with no production caller — **DONE**

`to_resolve_markers` is gone from `src/` (only the historical note at `export.py:76`
names it), the `resolve.py` docstring no longer points at it, and
`test_marker_agreement.py` tests `markers_from_output_plan` directly. Measured on the
artefact: 105 cuts, 105 keeps, 104 markers, one per join.

`export.to_resolve_markers` has **zero** non-test callers (*measured*:
`grep -rn` over `src/` finds only its own def and a docstring reference).
`markers_from_output_plan` is the authority and the only one used. The stale
`resolve.add_markers_to_timeline` docstring still tells readers markers come
from the dead function (*measured*: `resolve.py:376`).

This is the exact defect class the audit already paid for once: two paths that
compute the same thing differently. `test_marker_agreement.py` exists *because*
they disagreed, and it now guards a function nothing calls.

**Work:** delete `to_resolve_markers` and its tests, fix the docstring. Keep
`test_marker_agreement.py`'s invariant as a direct test of
`markers_from_output_plan`.

**Acceptance:** one marker authority, one test file, no docstring naming a
deleted function.

## G3 — redundancy: `assert_timeline_matches` is dead code I wrote — **DONE, the other way**

The plan said "either use it in `incut` or delete it. Prefer using it" -- it was the
second option, not the first: `incut.cut_active_timeline` calls it on the report from
`verify_timeline` and converts its `RuntimeError` to a `CutError`. So `verified` is
defined once, in `verify.assert_timeline_matches`, which is the acceptance criterion
as written. The audit's later claim that it was dead was measured against a version
older than the one that wired it.

*Measured*: zero callers in `src/` and zero in `tests/`. `verify_timeline`
returns a report and `incut` raises on the specific failures it cares about;
the generic assert wrapper is unused surface.

**Work:** either use it in `incut` in place of the three bespoke raises, or
delete it. Prefer using it — one place decides what "verified" means.

**Acceptance:** `verified` is defined once.

## G4 — automation contract: nothing tells an agent what to do next

*Measured*: no command emits a next-step hint; `--json` exists on 5 commands but
the shapes differ (`detect` emits a plan, `cut` emits a result).

The objective's requirement is that "the agent would know when it needs to do
work, and how". Today an agent must read the runbook to learn the chain
`detect → plan → cut`. The tool should say so.

**Work:** add a `--next` hint block to the JSON output of `plan` and `cut`
(named fields, not prose), and a `vosilence doctor` that reports: Resolve
reachable, ffmpeg present, plan readable, timeline verifiable.

**Acceptance:** an agent that has never read the runbook can chain the commands
from `--json` alone.

## G5 — documentation is stale in ways that mislead

All five rows below are **resolved**. The counts are now emitted by
`scripts/doc_counts.py` rather than typed, and the prose claims were corrected
against the code on 2026-11-26.

| doc | said | now |
|---|---|---|
| `RUNBOOK.md` | 193 tests, typed | `<!-- derived:tests -->412<!-- -->`, emitted by `doc_counts.py` |
| `RUNBOOK.md` | no `cut`/`plan`/`render` rows | all three documented |
| `RUNBOOK.md` | "creates a vosilence_auto timeline" | `resolve` cuts the active timeline in place, since `133e99a` |
| `RUNBOOK.md` | "No multi-track support" | "No multi-track ***ingest***", with b-roll's V2 as the stated exception |
| `ARCHITECTURE.md` | no filler/broll/verify | all three are in the module table |
| `README.md` | "imports the media, creates a timeline, red/green markers" | in-place cut, red join markers only, no keep marker |
| `RUNBOOK.md` | "210 markers (one per join)" | 104, which is `keeps - 1` for the cited plan, with the arithmetic stated |
| `RUNBOOK.md` / `INTENT.md` | "never re-encodes video" | true of the edit path; `render` does encode, and is named as the exception |
| `ARCHITECTURE.md` | Library row proved by a "Python import test" | that test now exists: `tests/test_config.py::test_the_documented_library_surface_imports` |
| `ARCHITECTURE.md` | a superseded AC-2 a reader meets first | renumbered; the old row stays in history |

Stale rows still open when this was written, and since fixed: G2 and G3 above
described deletions that had already happened and a wiring that had already been
done.

**Acceptance:** met -- `python scripts/doc_counts.py --check` reports
`derived counts current`. A typed count is stale the moment a test is added, so
the number in the README is not typed.

## Explicitly not doing

- **C1 word timings.** Still blocked, unchanged: no installed handy model emits
  words, handy deletes the disfluency, HinglishGgml unverifiable (source tree
  gone). Environment decision, not code. Recorded in `STATE.md`.
- **Deleting `render.py`.** Live, 19 tests, and the file-based path is a
  legitimate alternative to the in-place edit.
- **A custom STT harness.** L6 forbids it without authorisation.
- **Track deletion.** `DeleteTrack` hangs Resolve's script bridge (*measured*
  live). Do not build it.

## Order and size

| # | work | size | risk |
|---|---|---|---|
| 1 | G5 doc regeneration | S | none |
| 2 | G2 delete dead marker path | S | low, tests guard |
| 3 | G3 one `verified` definition | S | low |
| 4 | G1 CLI for filler + b-roll | M | medium, new surface |
| 5 | G4 `--next` + `doctor` | M | low |

G1 and G4 are the ones that answer the objective. G2/G3/G5 are the ponytail
consolidation: the smallest change that removes a way to be wrong.

## Done when

An agent, given only `vosilence --help` and `--json` output, can: detect,
produce a filler-aware plan, cut the active timeline in place, place b-roll, and
verify the result — with no reference to the runbook and no Python.

## The one input I cannot supply (blocks G1's production rules)

`filler.py` ships `BASE_FILLER_PHRASES` and a detector, but **which** categories
this operator wants cut is a decision, not a default. The `speech` profile has
`protected_keywords: []` and the `interview` profile is inactive
(*measured*: `config.py:45-62`).

G1 can be built and tested with the built-in list. Turning it on for real needs
one answer: which of {filler words, false starts, repeated words, long pauses
over N seconds} are cuts, and which are protected. Until then the flag is
opt-in and defaults to off, so nothing changes behaviour silently.
