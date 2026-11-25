### Audit of Pack Claims (Before Recommendations)

The pack itself contains claims that contradict its quoted artefacts or lack evidence:

1. **False claim — `C-ASK Q3` says `Segment(source, action, reason)` cannot express `"cut this word"` without adding a third `Source` value or a separate `CutReason` axis (`# SECTION C-ASK`, `# SECTION E-ANALYSIS` E1).**
   - *Your finding, verified against the artefact:* **`plan.py` already has this schema** (`E-ANALYSIS` E1 `[IN-SAMPLE]`). It defines `Source.SPEECH`, `Action.CUT`, and an orthogonal `Reason` enum (`SILENCE`, `FILLER`, `OBJECTIVE`, `PROTECTED`), with the docstring explicitly stating `"a filler word is speech that we cut"`.
   - *Your finding, verified against the artefact:* For the same reason, `A-STATE`'s claim (`# SECTION A-STATE`) that `Interval.is_silent` and `Segment`'s field are `"the same field under another name"` is **false** for `plan.py` (`E-ANALYSIS` E1), and **true only** for `refine.py`'s `_apply_padding` (`E-ANALYSIS` E2 `[IN-SAMPLE]`).

2. **False claim — `D-EVIDENCE` Note on `S8` says `"the synthetic sentence's filler words ('um', 'you know', 'basically') were transcribed and survived into the text"` (`# SECTION D-EVIDENCE` S8, `# SECTION E-ANALYSIS` E6).**
   - *My finding, prompted by yours:* **Proven false by `S8` and `E-ANALYSIS` E6 (`[LIVE]`).** Input was `"hello this is a test of the transcription system, um, you know, basically"`. Actual stdout was `"The load is in a test on the transcription system, you know, basically."` **`"um"` was silently dropped** (and `"hello this is"` became `"The load is"`). Even if forced alignment existed, `canary-180m-flash-Q8_0.gguf` cannot align filler words it deletes.

3. **Arithmetic / unconfirmed bounds in `handy` and timeline figures (`# SECTION A-STATE`, `# SECTION D-EVIDENCE` E2–E5, S3).**
   - *My finding, prompted by yours:* `D-EVIDENCE` S3 (`[LIVE]`) computes `4.558s / 0.709s = 6.5x`, whereas `E-ANALYSIS` E6 gives `4.5580625 / 0.709 = 6.43x` (and `4.88x` including `load_ms: 226`); the `"4-"` lower bound in `A-STATE` (`4-6.5x`) has no second measurement (`[UNCONFIRMED]`).
   - *My finding, prompted by yours:* `D-EVIDENCE` E5 (`117,116 frames = 3903.867s` `[LIVE]`) establishes 30 fps. Initial timeline E2 (`128,164 frames`) minus E5 (`117,116 frames`) is `11,048 frames` (`368.3s`), which disagrees with E4's `"439.7s removed"` (`[LIVE]`) by `71.4s`. Because source clip duration is absent from `E3`, whether `Timeline 1` was already trimmed or E4 reports raw pre-padding silence is *not in evidence*.
   - *My finding, prompted by yours:* `D-EVIDENCE` R7 reports `196 pass` (`[LIVE]`), while `F-LENSES` Lens 6 reports `195 tests` (exact test suite contents *not in evidence*).

4. **Unquoted / contradicted claims on `openscript` and Resolve MCP (`# SECTION A-STATE`, `# SECTION E-ANALYSIS` E4–E5).**
   - *Not in evidence:* The body of `detect_filler_words` is unquoted after its signature in `E-ANALYSIS` E4 (`[UNCONFIRMED]`), so the `"end_ms = start_ms + 500"` / phrase-`contains` claim cannot be verified from the artefact. Moreover, the pack's note that `"accurate ones come from the phrase-level contains branch"` is contradicted by `E4`'s signature: cutting a whole phrase because it `contains` `"so"` or `"like"` (both in `FILLER_WORDS`, `E4`) deletes surrounding non-filler speech.
   - *Not in evidence:* `openscript`'s `HinglishGgml` Python sidecar (`A-STATE`; `E-ANALYSIS` E5 only quotes `TranscribeResult` with `word_srt_path: Option<String>`), Resolve MCP's marker tooling (`C-ASK Q5`), `resolve-advanced`'s `~60 modules` (`A-STATE`), `vosilence/render.py`, `build.py`, `cli.py`, and `tests/`.

---

## C-ASK Answers (Driven by F-LENSES 1–6)

### Q1. Is "port all of openscript" the right shape, or is it a category error? *(Lens 1 — The file/in-place boundary)*

**Recommendation:** **Reject porting all of `openscript`; it is a category error.** Extract only its pure transcript/cue-analysis logic to feed `vosilence`'s `plan.py` (cuts) and a sparse `AppendToTimeline` overlay pass (b-roll).

- **Cost of porting all of `openscript`:** `openscript` is 108 MCP tools mutating a `timeline.json` and rendering with ffmpeg (`# SECTION A-STATE`, `D-EVIDENCE` R1 `[IN-SAMPLE]`). Porting its `timeline.*` / `edl.build` / `srt.apply_edit` / `openscript-ffmpeg` tools creates a second file-based timeline state beside Resolve's live timeline, directly violating **B-LAW L1**, splitting cut authority (**L2**), and forcing dual-state sync or `CreateTimelineFromClips` replacement timelines.
- **Lens 1 boundary:**
  - *Representable in-place (`vosilence` / Resolve):* Temporal cut decisions (`Action.CUT` with `Reason.FILLER` / `Reason.OBJECTIVE` in `E-ANALYSIS` E1 `[IN-SAMPLE]`), timeline markers (`resolve.py`, `D-EVIDENCE` E6 `[LIVE]`), and—*only if verified on 21.0.4*—video-track B-roll/photo overlays via `AppendToTimeline(..., trackIndex=2)` (`E-ANALYSIS` E3).
  - *Inherently file-shaped (cannot cross the boundary):* `openscript`'s **`timeline.json` + `openscript-ffmpeg` render loop (`timeline.build` / `timeline.add_segment` / `srt.apply_edit` / render backend)** (`A-STATE` `[IN-SAMPLE]`). Likewise, `tts.*`, `voice.*`, `character.*`, `asset.*`, `music.*`, `sfx.*`, `background.*`, `sticker.*`, `script.*` (`A-STATE`) produce external files/assets; Resolve `21.0.4` has no generative TTS or asset-download primitive. `directives{ducking, transitions, mix, captions}` are JSON/ffmpeg render instructions, not `AppendToTimeline` inputs (`E-ANALYSIS` E3).
- *Verdicts:* `openscript` file-timeline shape verified (`A-STATE`, `R1`); uncrossable `timeline.*`+`openscript-ffmpeg` boundary prompted by Lens 1; exact module boundaries of `resolve-advanced` (`~60 modules`) not in evidence.

---

### Q2. Where do word-level timestamps come from, given `handy` returns text only? *(Lens 2 — The timestamp supply chain)*

**Recommendation:** **Do NOT use `handy --transcribe-file --json` for filler cuts, and do NOT build a custom forced-alignment harness (L5, L6).**
- If staying on **Resolve 21.0.4**: authorize and test `openscript`'s existing `whisper.cpp` path (`openscript-transcribe`, `E-ANALYSIS` E5 `[IN-SAMPLE]`) for `word_srt_path` / `phrase_srt_path`.
- If native Resolve transcription is preferred: **this cannot be done on Resolve 21.0.4** (`D-EVIDENCE` E1 `[LIVE]`); **DaVinci Resolve Studio must be upgraded to `>= 21.1`** to access `MediaPoolItem.GetTranscription` (`# SECTION A-STATE`).
- **Honest fallback if `word_srt_path` is `None` (`E-ANALYSIS` E5) or drops disfluencies:** Run **phrase-level unwanted-sequence removal (`Reason.OBJECTIVE`) only** on `phrase_srt_path`, and disable sub-second word filler removal (`Reason.FILLER`) until word timings + verbatim disfluency recall are verified.

- **Cost of the alternatives:**
  - *Option (b) other `handy` models:* `handy --list-models --json` panics headless on GTK (`D-EVIDENCE` S6 `[LIVE]`), and `S5`/`E6` (`[LIVE]`) proves `handy`'s JSON schema has no `words`/`segments` field at all.
  - *Option (c) forced alignment on `handy` text:* Fails even if built—`E-ANALYSIS` E6 (`[LIVE]`) proves `canary-180m-flash-Q8_0.gguf` dropped `"um"`, leaving nothing to align—and violates L5/L6 by adding a custom alignment stack.
  - *Option (a) `openscript` `HinglishGgml`:* Low implementation cost if its `transcribe` MCP/CLI already runs on host, **but unverified** (`word_srt_path` is `Option<String>` in `E-ANALYSIS` E5 `[IN-SAMPLE]`, and whether `HinglishGgml` runs on this host and transcribes `"um"`/`"uh"` verbatim is *not in evidence*).
- **Lens 2 finding (where the chain is actually broken):**
  - The primary break is a **missing capability** in both `handy`'s active CLI/model (`S5` no timings + `E6` drops `"um"` `[LIVE]`) and Resolve `21.0.4` (`E1` lacks `GetTranscription` `[LIVE]`). No missing internal call can conjure timings from `E6` or `21.0.4`.
  - The secondary break in `openscript` (`detect_filler_words`, `E-ANALYSIS` E4) is a **missing call** (`D-EVIDENCE` R2 `[IN-SAMPLE]`: Tauri-only, 0 MCP callers), though `detect_filler_words` only consumes timings—it does not produce them (`E4`).
- *Verdicts:* `handy` text-only verified (`S5`, `E6`); `"um"` drop in `E6` + Resolve 21.1 requirement + `Option<String>` caveat prompted by artefacts; `HinglishGgml` runtime/recall on host not in evidence.

---

### Q3. Does the filler cut belong in the same plan as the silence cut? *(Lens 3 — The padding exemption)*

**Recommendation:** **Yes — emit filler (`Reason.FILLER`) and objective (`Reason.OBJECTIVE`) cuts into the single `CutPlan` in `plan.py` (`E-ANALYSIS` E1 `[IN-SAMPLE]`, L2).** Add **neither** a third `Source` value **nor** a new axis (`E-ANALYSIS` E1 already has `Source.SPEECH`, `Action.CUT`, `Reason.FILLER`, `Reason.OBJECTIVE`).

- **Cost of a separate plan or third `Source`:** A separate filler plan breaks **L2** (two cut authorities) and breaks frame placement (`incut.py`, `E-ANALYSIS` E3) because silence cuts shift every downstream `recordFrame`. Adding `Source.FILLER` corrupts the acoustic truth invariant documented in `plan.py` (`E-ANALYSIS` E1).
- **Lens 3 finding (minimal change to `_apply_padding` and its cost):**
  - In `refine.py` (`E-ANALYSIS` E2 `[IN-SAMPLE]`), `_apply_padding` currently only knows `Interval(..., is_silent=...)` and shrinks every `is_silent=True` span by `2 * padding_sec` (`0.6s`), dropping filler cuts `<= 0.6s` (H9 `[PRIOR]`).
  - **Minimal change:** Keep `_apply_padding` exclusively on acoustic silence (`Reason.SILENCE`), or attach `reason: Reason` to the interval and bypass shrinking whenever `reason is not Reason.SILENCE`. Merge `Reason.FILLER` / `Reason.OBJECTIVE` speech-cut intervals *after* silence padding via `merge_cut_ranges` / `plan_from_cuts` (`# SECTION B-LAW` L6 `[IN-SAMPLE]`).
  - **What it costs:**
    1. *Adjacent breath-pad orphans:* If a `0.3s` pre-speech silence pad precedes `"um"` and `"um"` is cut unpadded, that `0.3s` silence pad abuts the post-filler word directly unless adjacent `CUT` / padded-silence boundaries are reconciled.
    2. *30 fps quantization & tight cuts:* At 30 fps (`D-EVIDENCE` E5 `[LIVE]`), a `0.2s` filler is 6 frames; zero padding can clip adjacent consonants or create 0-frame kept slivers between close fillers—which raises `CutError` in `incut.py` (`if duration <= 0: raise CutError(...)`, `E-ANALYSIS` E3 `[IN-SAMPLE]`) unless `build.py`/`plan.py` coalesces 0-frame kept gaps.
- *Verdicts:* `E2` padding erasure verified; `C-ASK Q3` misconception falsified by `E1` + `CutError` edge case in `E3` prompted by artefacts; `build.py` and non-padding parts of `refine.py` not in evidence.

---

### Q4. What is the b-roll insertion primitive on a live timeline? *(Lens 4 — The second media item)*

**Recommendation:** **Do NOT use `CreateTimelineFromClips` (violates L1).** The minimum viable primitive for *"add a photo at 12.4s"* on the active timeline is: ensure V2 exists (`timeline.AddTrack("video")` if needed) -> locate/import the photo in `MediaPool` -> map source timestamp `12.4s` through `cut_plan` to post-cut `recordFrame` -> call `MediaPool.AppendToTimeline` with `trackIndex=2`, `mediaType=VIDEO_MEDIA_TYPE` only (no audio dict), and read back V2 items to verify (**L3, L4**).
**Critical caveat:** **B-roll insertion on Resolve 21.0.4 is unmeasured (`# SECTION D-EVIDENCE`, "Bounded, not measured").** Run a 15-line live spike on `21.0.4` before building around it; if `21.0.4`'s `AppendToTimeline` ignores `recordFrame` over an existing track or mis-clamps still durations, no pure `incut.py` change fixes it without changing the Resolve placement primitive or upgrading Resolve.

- **Cost of `CreateTimelineFromClips`:** Creates a replacement timeline (`L1` violation), discarding existing markers, color grades, and live timeline identity.
- **Lens 4 finding (`incut.py` `E-ANALYSIS` E3 `[IN-SAMPLE]`):**
  - *Already parameterised, merely unused:* `trackIndex` (single scalar, default 1), `mediaType` (`VIDEO_MEDIA_TYPE` vs `AUDIO_MEDIA_TYPE`), `startFrame`, `endFrame`, `recordFrame`.
  - *Genuinely missing:* (1) Per-event `mediaPoolItem` (currently one `media_pool_item` for the whole loop); (2) arbitrary non-sequential `recordFrame` placement (currently `record += duration` across `kept_frame_ranges(cut_plan)`); (3) video-only placement branch (current loop forces both `VIDEO_MEDIA_TYPE` and `AUDIO_MEDIA_TYPE`, which fails/pollutes on still photos or muted B-roll over V1 dialogue); (4) source-time-to-post-cut-`recordFrame` mapping (otherwise cutting `439.7s` of silence, `D-EVIDENCE` E4 `[LIVE]`, shifts every B-roll cue out of sync with speech); (5) track creation (`AddTrack("video")`, since `Timeline 1` had 1 video + 1 audio track, `D-EVIDENCE` E2 `[LIVE]`) and L7 PCM enforcement for B-roll video audio.
- *Verdicts:* `E3` single-item/dual-mediatype structure verified; source-to-record drift after silence cuts + video-only branch + `AddTrack` gap prompted by `E3`/`E2`; Resolve `21.0.4` `AppendToTimeline` V2 behavior and `timeline_edit_workflow` internals (`A-STATE`) not in evidence.

---

### Q5. What is the smallest set of `openscript` tools worth porting, and what is the redundancy to delete? *(Lens 5 — The redundancy audit)*

**Recommendation:** **Port 0 of `openscript`'s `timeline.*` / `edl.*` / `openscript-ffmpeg` / `asset.*` / `tts.*` MCP tools.** Reuse **only 3 narrow capabilities** (in ponytail style, feeding `plan.py` / `incut.py`):
1. `openscript-transcribe`'s existing `whisper.cpp` invocation (`E-ANALYSIS` E5) if staying on Resolve `21.0.4` (0 if upgraded to `21.1+`).
2. ~30 lines of Python filler matching (using `E-ANALYSIS` E4's concept, minus content-word false positives like `"like"`/`"so"`/`"well"`) + an LLM objective-cut pass emitting `Reason.FILLER` / `Reason.OBJECTIVE` to `plan.py`. (Do not bridge to `openscript-tauri` for a 20-line matcher, `D-EVIDENCE` R2.)
3. Pure B-roll cue suggestion (`broll.suggest`/`broll.keywords` concept from `A-STATE`) matched against MediaPool clips—omitting `broll.assign`/`broll.plan` JSON mutations.

- **Cost of porting more:** Pulling `openscript`'s MCP surface drags in `timeline.json` state, `openscript-ffmpeg`, and un-routable schemas (no `not_for` / `gate` descriptors unlike `resolve-advanced`, `E-ANALYSIS` E8 `[IN-SAMPLE]`).
- **Lens 5 verdicts on the four pairs:**
  1. `vosilence/render.py` vs `openscript-ffmpeg`: **Genuine duplication of a non-product path (L1).** Neither belongs as a primary path (`L1`), and Resolve MCP already has `delivery_workflow` (`A-STATE`). Exclude `openscript-ffmpeg` completely; `vosilence/render.py` is obsolete legacy from stale invariant #3 (`"Resolve integration is optional"`, `A-STATE` / `E-ANALYSIS` E9 `[IN-SAMPLE]`).
  2. `vosilence/resolve.py` markers vs Resolve MCP markers: **False equivalence / NOT in evidence.** Resolve MCP marker tooling is not in `A-STATE`'s 20-tool list nor measured in `D-EVIDENCE`, whereas `resolve.py` markers are live-verified (`D-EVIDENCE` E6–E7 `[LIVE]`). **Do not delete `resolve.py` markers.**
  3. `vosilence/incut.py` vs Resolve MCP `edit_engine.execute_silence_ripple`: **Genuine assembly-level overlap; do NOT delete `incut.py`.** `incut.py` is live-verified on `21.0.4` (`D-EVIDENCE` E4–E7 `[LIVE]`) and obeys single cut authority `plan.py` (**L2**). `edit_engine.execute_silence_ripple` is unmeasured on `21.0.4` in `D-EVIDENCE` and does not know `Reason.FILLER`/`OBJECTIVE`/`PROTECTED` (`E-ANALYSIS` E1). **Do not call `edit_engine.execute_silence_ripple` alongside `vosilence`** (that creates dual cut authorities, violating **L2**); borrow only its confirm-token gate and `_snapshot_track_item_counts` verification pattern (`E-ANALYSIS` E7 `[IN-SAMPLE]`).
  4. `108 openscript tools` vs `20 Resolve MCP tools`: **Mostly false equivalence.** `timeline.*`/`edl.build` mutate JSON files; Resolve MCP tools mutate Resolve live (`A-STATE`); `tts.*`/`asset.*`/`music.*`/`sfx.*` have no Resolve MCP equivalent at all.
  - **Single safest deletion:** Deleting stale docs claims in `docs/ARCHITECTURE.md` (`E-ANALYSIS` E9) is zero-risk today; in code, **`vosilence/render.py`** is the single safest module deletion because the live Resolve path performs `"No render"` (`A-STATE`, `E-ANALYSIS` E3), though checking `cli.py` and `tests/` for `render` imports (*not in evidence* in the pack) is required right before deletion.

---

### Lens 6 Finding — The Autonomous-Operation Gap (L10)

- *My finding, prompted by `# SECTION B-LAW` (L3, L4, L10), `# SECTION D-EVIDENCE` (R7), and `# SECTION E-ANALYSIS` (E6, E7):*
  - **Class of defect a unit test suite cannot catch:** **Silent external-runtime contract violations**—specifically, DaVinci Resolve `21.0.4` silently clamping out-of-range `endFrame` values instead of throwing (**L4**), `AppendToTimeline` returning non-error replies that diverge from actual track items (`E-ANALYSIS` E7 `[IN-SAMPLE]`), AAC audio failing silently (**L7**), and `handy` silently dropping `"um"` (`E-ANALYSIS` E6 `[LIVE]`). Mocked unit tests (`196 pass`, `D-EVIDENCE` R7 `[LIVE]` / `195 tests`, `F-LENSES` Lens 6) only validate your model of Resolve and STT, never Resolve `21.0.4`'s actual mutations.
  - **The one structural change that makes L10 checkable rather than asserted:** Embed a **mandatory post-action live state-invariant verifier** inside the execution path itself (mirroring Resolve MCP's `_snapshot_track_item_counts` / `verify_timeline_coverage`, `E-ANALYSIS` E7 `[IN-SAMPLE]`), backed by a small **live Resolve `21.0.4` + STT fixture suite**. Every edit run must re-read the Resolve timeline and assert loudly (**L3**) that actual track count, item count, per-item `(GetStart, GetDuration)`, zero gaps, V1/A1 sync, V2 overlays, and marker positions match `CutPlan`'s frame manifest—and run twice to verify idempotency (`D-EVIDENCE` E7 `[LIVE]`).

---

## 1. Remaining Implementation Gaps (Ranked by What Blocks the Objective Soonest)

1. **Block 1 (Immediate Hard Blocker) — No word timestamps or verbatim disfluencies from STT:**
   `handy --transcribe-file --json` returns `text` only (`D-EVIDENCE` S5 `[LIVE]`) and dropped `"um"` (`E-ANALYSIS` E6 `[LIVE]`); `handy --list-models` panics headless (`S6` `[LIVE]`); Resolve `21.0.4` lacks `GetTranscription` (`D-EVIDENCE` E1 `[LIVE]`); and `openscript`'s `word_srt_path` (`E-ANALYSIS` E5 `[IN-SAMPLE]`) is `Option<String>` and unverified on host. **Blocks all filler removal and timestamped sequence cutting.**
2. **Block 2 (Execution Blocker) — Padding pass erases sub-0.6s cuts (H9, `E-ANALYSIS` E2 `[IN-SAMPLE]`):**
   `_apply_padding` uses `Interval.is_silent` and drops any cut `<= 0.6s` (at default `0.3s` padding), erasing `0.2–0.5s` filler cuts. And `build.py` / `plan.py` have no wired producers for `Reason.FILLER` / `Reason.OBJECTIVE` (`E-ANALYSIS` E1 `[IN-SAMPLE]`).
3. **Block 3 (Unmeasured Primitive) — Multi-item / V2 B-roll & photo insertion on Resolve `21.0.4` (`E-ANALYSIS` E3, `# SECTION D-EVIDENCE`):**
   `incut.py` (`E3`) is hard-wired to one `media_pool_item`, sequential `recordFrame`, single `trackIndex`, and mandatory `VIDEO + AUDIO`. Placing distinct clips/photos on V2 at post-cut `recordFrame` (`AddTrack`, still-frame duration, `mediaType=1` only, **L7** PCM check, idempotency interaction) is **unmeasured on 21.0.4**.
4. **Block 4 (Missing Editorial Layer) — Naive filler list, Tauri-only boundary, and zero objective-cut / B-roll-cue logic:**
   `openscript`'s `detect_filler_words` is Tauri-only (`D-EVIDENCE` R2 `[IN-SAMPLE]`), lacks context filtering for words like `"like"`/`"so"`/`"well"` (`E-ANALYSIS` E4 `[IN-SAMPLE]`), and neither codebase has an objective-driven sequence selector (`Reason.OBJECTIVE`) or MediaPool B-roll matcher.
5. **Block 5 (Operational / Verification Gap) — Missing live invariant gate & MCP integration hygiene:**
   `vosilence` unit tests (`D-EVIDENCE` R7) don't catch Resolve silent clamping (**L4**); `vosilence` and `davinci-resolve-mcp` aren't connected with `not_for` / confirm-token guards (`E-ANALYSIS` E7–E8); and `docs/ARCHITECTURE.md` (`E-ANALYSIS` E9) documents obsolete commands/invariants.

---

## 2. Redundancy to Delete

- **Genuine duplication safe to remove / exclude now:**
  1. **`vosilence/render.py`** (and its `render` CLI subcommand) — file-based ffmpeg rendering conflicts with **L1**, duplicates Resolve's own output / `delivery_workflow`, and is unused by `vosilence resolve` (`A-STATE`: `"No render"`). *(Caveat: `render.py`, `cli.py`, and `tests/` are **not in evidence**; inspect `cli.py`/test imports before removing.)*
  2. **Stale claims in `docs/ARCHITECTURE.md` (`E-ANALYSIS` E9)** — delete `"three subcommands"`, stale module ownership, and invariant #3 (`"Resolve integration is optional"`, which contradicts **L1**).
  3. **Exclusion from integration scope (preventing redundancy):** Do **not** port `openscript-ffmpeg`, `openscript`'s `timeline.*` / `edl.build` / `srt.apply_edit` (`A-STATE`, **L1**), or invoke Resolve MCP's `edit_engine.execute_silence_ripple` beside `incut.py` (`E-ANALYSIS` E7, **L2**).
  *(Note: `export.to_table` / `Intervals.to_cut_plan` is already consolidated per `C-ASK Q5`.)*
- **What only looks duplicated (DO NOT delete):**
  1. **`vosilence/resolve.py` markers** — live-verified (`D-EVIDENCE` E6–E7 `[LIVE]`), whereas Resolve MCP marker tooling is *not in evidence*.
  2. **`vosilence/incut.py`** — live-verified on `21.0.4` (`D-EVIDENCE` E4–E7 `[LIVE]`) and enforces `plan.py` single cut authority (**L2**).
  3. **Resolve MCP's 20 tools vs `openscript`'s 108 tools** — operate on disjoint state models (live Resolve vs JSON files vs file generation).
- **Single safest deletion:** **`docs/ARCHITECTURE.md` stale claims (`E-ANALYSIS` E9) for zero runtime risk; in code, `vosilence/render.py`** (once its unquoted `cli.py`/`tests/` references are pruned alongside it), as the live Resolve edit path (`incut.py`, `E-ANALYSIS` E3) never invokes it.

---

## 3. Feature / Operational Upgrades (Ordered to Make L10 Checkable Before Assertive Automation)

1. **Bake the post-assembly Resolve invariant verifier into `incut.py` / `resolve.py` (`L3`, `L4`, `E-ANALYSIS` E7):**
   After every `AppendToTimeline` call, re-read Resolve tracks (`GetItemListInTrack`) and fail loudly (**L3**) if actual item count, per-item `(GetStart, GetDuration)` (catches **L4** clamping), 0-gap invariant, V1/A1 sync lock, or marker positions (`D-EVIDENCE` E5–E6) diverge from `CutPlan`. Add a 2-pass idempotency check (`E7`) in a live fixture test on Resolve `21.0.4`.
2. **Run a 15-line live B-roll `AppendToTimeline` spike on Resolve `21.0.4` (`# SECTION D-EVIDENCE`, `E-ANALYSIS` E3):**
   Verify `timeline.AddTrack("video")` + `AppendToTimeline` with a different `mediaPoolItem` (1 still photo + 1 video), `trackIndex=2`, `mediaType=1` only, at an explicit `recordFrame` over an active V1/A1 timeline, immediately verified by Step 1's V2 read-back.
3. **Fix H9 in `refine.py` / `build.py` and wire `merge_cut_ranges` / `plan_from_cuts` (`E-ANALYSIS` E1–E2, `L2`, `L6`):**
   Restrict `_apply_padding` strictly to `Reason.SILENCE`; pass `Reason.FILLER` / `Reason.OBJECTIVE` ranges unpadded into `plan.py`; coalesce adjacent cuts and 0-frame kept slivers so `incut.py` cannot raise `CutError` (`E3`). Test sub-0.6s cuts both in `pytest` and against Resolve read-back.
4. **Authorize and gate the word-timestamp STT source (`D-EVIDENCE` E1, S5; `E-ANALYSIS` E5–E6):**
   Either run `openscript`'s `whisper.cpp` path (`21.0.4`) or upgrade Resolve to `>= 21.1` for `MediaPoolItem.GetTranscription`. Gate it with a live ground-truth clip containing `"um"`, `"uh"`, `"you know"`, and normal `"like"`/`"so"` sentences: require non-empty word timings and verbatim filler recall before enabling `Reason.FILLER` cuts (falling back to `Reason.OBJECTIVE` phrase cuts if word timings are `None`).
5. **Implement context-aware `Reason.FILLER` + `Reason.OBJECTIVE` producers (`E-ANALYSIS` E1, E4) with confirm-token gates (`E-ANALYSIS` E7):**
   Feed disambiguated word-level fillers and LLM-selected objective cuts (`phrase_srt_path`) into `plan.py` (`L2`). Gate destructive autonomous runs behind dry-run `plan` preview + confirm-token (`E7`) + Step 1's post-read verifier.
6. **Add source-to-record-mapped V2 B-roll/photo placement (`E-ANALYSIS` E3, `L7`, `E8`):**
   Map transcript-time photo/video cues through `cut_plan` to post-cut `recordFrame`, enforce PCM audio (**L7**) or video-only overlay (`mediaType=1`), verify V2 placement with Step 1's verifier, and expose `vosilence` actions using `resolve-advanced`-style descriptors (`when_to_use`, `not_for`, `gate`, `E-ANALYSIS` E8).