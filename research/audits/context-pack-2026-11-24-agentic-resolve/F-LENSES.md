# F-LENSES — instruments, each required to name one finding

Each lens is a way of looking that the subject's own words cannot express. A
lens that produces no finding has failed and should be reported as such.

**Lens 1 — The file/in-place boundary.**
openscript is file-shaped: load JSON, mutate, save, render with ffmpeg.
vosilence is in-place on a live Resolve timeline. Draw the line: which openscript
capability is *representable* as an operation on the active timeline, and which
is *inherently* file-shaped? Name one capability that cannot cross the boundary
without becoming the second pipeline L1 forbids.

**Lens 2 — The timestamp supply chain.**
Filler removal needs per-word `start_ms`/`end_ms`. handy returns `text` only.
openscript's filler detector *consumes* timings and its only caller is Tauri.
Resolve 21.1 could supply them but this host is 21.0.4. Name the one link in
this chain that is actually broken, and whether it is broken by a missing
capability or by a missing *call*.

**Lens 3 — The padding exemption.**
A 0.3s filler cut is erased by a 0.3s-per-side padding pass. Name the minimal
change to `_apply_padding` that lets a sub-0.6s cut survive without weakening
the breath-around-speech rule for ordinary silence. Say what it costs.

**Lens 4 — The second media item.**
Every `clipInfo` in `incut.py` carries the same `mediaPoolItem` and one
`trackIndex`. B-roll needs a different item on a different track at a chosen
`recordFrame`. Name what is genuinely missing versus what is already
parameterised and merely unused.

**Lens 5 — The redundancy audit.**
Two ffmpeg renderers (vosilence `render.py`, openscript `openscript-ffmpeg`).
Two marker systems (vosilence `resolve.py`, the Resolve MCP). Two silence
rippers (vosilence `incut.py`, the MCP's `edit_engine`). 108 openscript tools
versus 20 MCP tools. For each pair, say whether it is genuine duplication to
delete or a false equivalence, and name the one deletion that is safe today.

**Lens 6 — The autonomous-operation gap.**
L10 demands "autonomously, perfectly, all the time". This session found two
defects that passed 195 tests and failed on the first live run, both in the path
no test covered. Name the class of defect that a test suite cannot catch here,
and the one structural change that would make the autonomous claim checkable
rather than asserted.