# B-LAW — the rules a proposal must survive, stated by the operator

These are the operator's own constraints, carried forward from the prior round
and the current session. A proposal that breaks one is rejected regardless of
its other merits.

**L1. The in-place edit on the active timeline is the product.**
No replacement timelines. No "render then build a second timeline" as the
primary path. The operator is looking at a timeline in Resolve and the tool
edits *that*.

**L2. One cut authority.**
`plan.py` decides every cut boundary. No second module may derive a boundary.
The prior round's H9 (the `is_silent` boolean doing two jobs) is the live
example of what happens when this is violated.

**L3. Loud failure everywhere.**
A silent partial success is worse than a crash. Every count is verified against
the artefact, never against the plan's own arithmetic. Two defects were found
this session exactly because a count was taken from the plan instead of the
timeline.

**L4. Verify against the file, not the plan.**
Resolve clamps out-of-range segments to a clip's last frame instead of
rejecting them, so a plan's arithmetic proves nothing about what landed.

**L5. Reuse before building.**
The operator's stated preference: reuse handy rather than write a custom STT
harness. Reuse the Resolve MCP rather than reimplementing its API surface.

**L6. Do not touch STT architecture without authorisation.**
The operator has a separate architecture in mind for STT. `merge_cut_ranges`
and `plan_from_cuts` exist as groundwork but no STT work is authorised beyond
what this plan states.

**L7. PCM audio only.**
Resolve on this host cannot read AAC. `dr-import` produces PCM s16le in MOV.
Any rendered file must carry PCM.

**L8. Red team and audit before "done".**
Work is not complete until it has been attacked and the findings verified
against the artefact.

**L9. The operator's time is the scarce resource.**
Do not ask questions whose answers are already in the artefacts. Do not
re-ask a settled question — the prior round's VERIFIED.md is the record of what
is settled.

**L10. Everything must run autonomously, correctly, every time.**
The operator's words this session: "so that I can audit if everything works
autonomously, perfectly, and all the time". A capability that works once and
silently fails the second run is not a capability.