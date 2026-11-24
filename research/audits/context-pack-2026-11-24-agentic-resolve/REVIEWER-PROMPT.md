# REVIEWER PROMPT

You are auditing a system you have no history with. Everything you need is in
the attached pack. Do not open repository files.

**Treat the pack's claims as CLAIMS TO AUDIT, not as ground truth.** Where the
pack asserts a number, a capability, or a limitation, check it against the
artefact quoted beside it. If the pack is wrong, say so and name the artefact
that proves it. If something is not in evidence, say "not in evidence" rather
than inferring it.

## The subject

`vosilence` is a Python CLI that cuts silence out of long-form video by editing
the DaVinci Resolve timeline an operator is looking at, in place. It is
~3,200 lines. It works: a live run this session produced 211 cuts, 117,116
frames, zero gaps, 210/210 markers, and was idempotent on a second run.

The operator now wants to extend it: transcribe with `handy` (installed,
working), use the transcript to remove filler words and unwanted sequences, and
insert b-roll. They believe the whole of `openscript` (a 108-tool Rust
file-based editor) can be ported into the Resolve editor, "in a ponytail
manner" — meaning the smallest change that fully solves the problem, reusing
what exists rather than building new.

## What I want from you

Answer the five questions in section C-ASK, using the six lenses in F-LENSES.
For each, give a **recommendation**, not a survey. Where you recommend against
something, say what it would cost.

Then give me, in this order:

1. **The remaining implementation gaps** — bottlenecks, fragmentations, or
   integration gaps that stand between the current system and the operator's
   objective. Rank them by what blocks the objective soonest.

2. **The redundancy to delete** — what is genuinely duplicated and safe to
   remove now, versus what only looks duplicated. Name the single safest
   deletion.

3. **The feature/operational upgrades** worth doing, in the order that makes
   the autonomous claim checkable rather than asserted.

## Rules for your reply

- Every finding names the artefact it comes from (e.g. "E2", "S5", "R2").
- Distinguish three verdicts and never merge them: *your finding, verified
  against the artefact*; *my finding, prompted by yours*; *not in evidence*.
- If a pack claim is wrong, that is a finding. Say which claim and why.
- Do not re-litigate the prior round's H1-H9. They are settled.
- Do not propose a second file-based pipeline. L1 forbids it: the in-place edit
  on the active timeline is the product.
- Prefer the smallest change that fully solves the problem. A large port is a
  cost, not a benefit.
- If the honest answer to a question is "this cannot be done on Resolve 21.0.4",
  say that plainly and name what would have to change.

## What I already know and do not need told

- The silence cut works and is verified. Do not re-verify it.
- handy returns `text` with no word timings (S5). That is measured, not assumed.
- openscript's filler detector is Tauri-only and not in its 108 MCP tools (R2).
- The padding pass erases cuts shorter than 0.6s (E2). That is the prior round's
  H9 and it is still present.
- vosilence's `docs/ARCHITECTURE.md` is stale (E9).

## Length

Be concrete. A finding I can act on is worth more than a paragraph of framing.
If a lens yields nothing, say so in one line rather than padding it.