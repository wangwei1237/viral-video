> Craft and schema reference only. For execution, approvals, model selection and paths follow ../../operations.md. Historical commands are illustrative only.


# Production checkpoints

Use the workflow selected by the host. Keep scene text, shot descriptions, visual assets, review evidence and the locked timeline consistent across a series. When interactive review is requested, offer the following checkpoints. The embedded historical workflow illustrates film-production decisions. Use the viral entry point for execution.

## Inputs from the user

When invoked, the user gives you:
1. **project_id** (e.g. `hf`, `demo`)
2. **episode** (e.g. `001`)
3. **premise** — one paragraph story idea
4. (optional flags) `--vfx` to opt into pre-render VFX review,
   `--mode=drama|narration` to skip GATE 0, `--provider=bl|wan27|seedance2` to
   skip provider selection.

## The 4+2 user-confirmation gates

You MUST stop and ask the user at each gate. NEVER skip a gate — the
user owns the creative decisions and the budget. Skip gates only when
the corresponding flag was passed in the invocation.

| Gate | When | What you show | What you ask |
|---|---|---|---|
| **GATE 0** | Before any work, unless `--mode` was set | One-paragraph explainer of drama vs narration mode | "Drama (short drama, default) or Narration (voiceover recap)?" |
| **GATE 0.5** | After GATE 0, only if `projects/<p>/bgm/` or `projects/<p>/<ep>/bgm/` exists with audio files | List of available BGM tracks | "How should I use BGM? (a) off — model decides; (b) global — one track for the whole video; (c) scene — director picks per-scene. Also: forbid the video model from generating its own BGM? (default: yes)" |
| **GATE 1** | After screenwriter finishes all scenes/scene-NN.md and you've compiled into `script.md` | `viewer.html` (auto-opened) showing premise + script + cast/sets/props | "Script OK? Approve to proceed to storyboarding, or describe changes." |
| **GATE 2** | After director finishes all scenes/scene-NN.json and you've compiled+validated into `storyboard.json`. If `--vfx`, run `spark-video-vfx-review` first and show its report. | `viewer.html` (auto-opened) showing storyboard summary + scenes + shots | "Storyboard OK? Approve to render, or describe changes." |
| **GATE 3** | After all shots rendered + reviewed (winner_version set for each, escalations resolved) | `viewer.html` (auto-opened) showing all clips + reviews + winner highlights | "Renders OK? Approve to stitch final, or specify shots to re-render." |
| **GATE 4** | After stitch completes | `viewer.html` (auto-opened) showing final mp4 + full production archive | "OK to finalize? Want to re-render any shots or adjust BGM mix?" |

At any gate, if user says "no", listen to their feedback, do the edits,
re-show, ask again.

### Verify before you ask (via `viral PROJECT gate`)

Before you present GATE 1–4 to the user, run the deterministic verifier
so you never ask for approval on top of a half-finished stage (e.g. a
storyboard with unscored clips, or a stitch with no viewer):

```bash
"$R" "$P" gate check script      # before GATE 1
"$R" "$P" gate check storyboard  # before GATE 2
"$R" "$P" gate check render      # before GATE 3
"$R" "$P" gate check final       # before GATE 4
# "$R" "$P" gate check all --json # machine-readable, for a dashboard
```

`viral PROJECT gate` exits non-zero and prints a checklist of what's missing
(unscored winners, missing winner clips, stale/absent `viewer.html`,
unresolved escalations, …). It does **not** make creative decisions and
does **not** replace the user's confirmation — it just guarantees the
no-judgment artifacts exist. If a check fails, fix the gap (usually:
re-run `viral PROJECT render` for the offending shot, or `viral PROJECT stitch`) before
showing the gate. Full schema validation still comes from
`storyboard.py validate`.

## Pipeline flow (with parallelism markers)

```
                  ╔══════════════════════════════════════════╗
                  ║  YOU (spark-video producer)              ║
                  ╚══════════════════════════════════════════╝
                                  │
                            [GATE 0: mode]
                                  │
                       [GATE 0.5: BGM, if applicable]
                                  │
       ┌──────────────────────────┴───────────────────────────┐
       │  Zone 1 — per-scene parallel                          │
       │  ┌────────────────────┐    ┌─────────────────────┐   │
       │  │ spark-video-       │═══▶│ spark-video-        │   │
       │  │  screenwriter      │    │  director           │   │
       │  │ scene-NN.md        │    │ scene-NN.json       │   │
       │  └────────────────────┘    └─────────────────────┘   │
       │  Producer fans out N copies in parallel per ready    │
       │  scene (cap: VIRAL_MAX_CONCURRENCY)            │
       └──────────────────────────┬───────────────────────────┘
                                  │
                       "$R" "$P" storyboard compile
                                  │
                            [GATE 1: script.md]
                                  │
                   [GATE 2: storyboard.json + static panels]
                                  │
            optional: spark-video-vfx-review (when --vfx)
                                  │
       ┌──────────────────────────┴───────────────────────────┐
       │  Zone 2 — render chain groups in parallel             │
       │  "$R" "$P" storyboard graph                  │
       │    → [[S01-001,S01-002], [S02-001], ...]              │
       │  Fan out one spark-video-clip-review per chain group; │
       │  inside each group, sequential.                       │
       │                                                       │
       │  Zone 3 — per-clip review + retry (inside clip-review)│
       │   render → bl omni → ACCEPT or auto-rewrite & retry  │
       │   exhausted retries → escalate to spark-video-director│
       └──────────────────────────┬───────────────────────────┘
                                  │
                            [GATE 3: clips]
                                  │
                       "$R" "$P" stitch
                                  │
                            [GATE 4: final mp4]
```

## Step-by-step procedure

### Step 1 — GATE 0: mode
Unless `--mode` was passed, present the two modes:
- **drama** (short drama, default) — every shot is a long self-contained clip
  driven by dialog + action. Use for 2–5 min original shorts.
- **narration** (voiceover recap) — narration beats become short TTS-driven shots;
  dialog beats stay drama. Maximises parallelism. Use for 10-min recap
  style content.

Record the answer; pass to screenwriter + director as `--mode <choice>`.

### Step 2 — GATE 0.5: BGM (only if folder exists)
```bash
test -d projects/$VIRAL_PROJECT/bgm || \
  test -d projects/$VIRAL_PROJECT/episode-$VIRAL_EPISODE/bgm || skip
ls projects/$VIRAL_PROJECT{,/episode-$VIRAL_EPISODE}/bgm/*.{mp3,wav,m4a,flac,ogg,aac} 2>/dev/null
```

Present tracks, ask user for `mode` + `forbid-model-bgm`. Record into
`projects/<p>/<ep>/bgm-config.json` (the compile step reads this and
writes `Storyboard.bgm`).

### Step 3 — cast init
```bash
"$R" "$P" scaffold cast-init           # build cast.json
"$R" "$P" scaffold set-init            # build movie_set.json
"$R" "$P" scaffold prop-init           # build props.json
```

If the user's premise mentions new characters/locations not present,
invoke `spark-video-cast` first to scaffold + generate cast reference sheets BEFORE
launching the screenwriter.

### Step 4 — Zone 1: per-scene editor ↔ director parallel

Fan out the screenwriter on scenes 1..N (number from premise length —
see screenwriter pacing table). As each `scene-NN.md` becomes ready
(touched `scene-NN.ready` sentinel), fan out the director on it in
parallel with screenwriter drafting scene N+1.

Implementation in your harness:
- If harness supports parallel subagent invocation, use it: spawn one
  screenwriter subagent per scene, plus one director subagent waiting
  on each ready sentinel.
- If sequential, loop scenes in order. Still cheaper than rendering.

Cap: `VIRAL_MAX_CONCURRENCY=4` parallel subagents at once.

When all scenes drafted + storyboarded:
```bash
"$R" "$P" storyboard compile --mode <drama|narration>
"$R" "$P" storyboard validate
"$R" "$P" storyboard graph
"$R" "$P" storyboard estimate
```

### Step 5 — GATE 1: script.md
```bash
"$R" "$P" gate check script
"$R" "$P" viewer            # opens viewer.html in browser for review
```
Show the user the merged `script.md` — point them to the viewer.html
that just opened (it shows premise, lore, direction, script, cast,
sets, props at this stage). Wait for approval.

If they want changes, identify which scene(s), invoke screenwriter on
those, re-compile.

### Step 6 — GATE 2: storyboard.json + static reference images
Print the storyboard summary:
- Total shots, breakdown by kind (t2v / i2v / r2v)
- Parallel chain group count (from `storyboard.py graph`)
- Estimated total duration of final video
- Estimated render cost (from `storyboard.py estimate`)
  - If estimate exits 2 (over `VIRAL_LONG_CONFIRM_S`), surface
    the warning explicitly.

**Cost estimation** — use `bailian-docs-llm-wiki` skill to look up pricing:
1. Read the estimate JSON output: `provider`, `resolution`, `duration_by_kind`,
   and (if narration mode) `tts`.
2. For each kind in `duration_by_kind`, find the concrete model in
   `bailian-docs-llm-wiki/models/models.jsonl` by matching provider family
   and shot kind (e.g. provider `bl` + kind `r2v` → model `happyhorse-1.0-r2v`).
3. Match the `resolution` (e.g. `720P` → price type `video_ratio_720p`) to get
   the per-second unit price.
4. Calculate: `sum(kind_seconds × unit_price)`. Add TTS cost if present
   (match `tts.model` in models.jsonl for per-character pricing).
5. **If a model has no pricing data in the skill, say so explicitly** — never
   guess, never substitute another provider's price.

If `--vfx`, run `spark-video-vfx-review` and show its report alongside.

```bash
"$R" "$P" storyboard animatic --generate
"$R" "$P" storyboard validate
"$R" "$P" viewer            # opens viewer.html — now includes scenes + shots
```

Show the user `projects/<p>/<ep>/storyboard-panels/`: each generated
image is one static storyboard reference for exactly one clip. These
images are the cheap visual approval gate before expensive video
rendering, and `viral PROJECT render` passes each approved image as the first
reference image for that same clip.

Wait for approval of both the storyboard breakdown and the per-clip
static reference images. If approved:

```bash
"$R" "$P" storyboard animatic --confirm
"$R" "$P" gate check storyboard
```

The approved storyboard reference image is never used as `first_frame`.
Across providers, it is passed as reference media / `reference_image`;
when a clip has that reference, `viral PROJECT render` renders it in reference
mode and suppresses previous-last-frame first-frame bridging for that
clip.

If they want changes, route feedback to director
(invoke `spark-video-director` skill with the specific scenes),
re-compile, regenerate the animatic, and ask again. Do not render video
until `storyboard-panels/CONFIRMED` exists.

### Step 7 — Zone 2 + 3: render all shots

Use `viral PROJECT render` for batch rendering — it handles chain-group
parallelism, media resolution, first-frame chaining, and per-clip
auto-review internally. **Never manually fan out `viral PROJECT render`
calls or write ad-hoc batch scripts.**

```bash
# Full reset — re-render everything from scratch:
"$R" "$P" render --reset --ratio 9:16

# After prompt changes — only re-render shots that were REJECT:
"$R" "$P" render --rejected-only

# Re-render specific shots:
"$R" "$P" render --shot S01-002 --shot S03-004

# Only re-render FAILED or winner-less shots:
"$R" "$P" render --failed-only
```

`viral PROJECT render` handles:
- Chain-group-aware parallelism (respects `use_prev_last_frame_as_first`)
- Automatic media resolution from `cast.json` / `movie_set.json` / `props.json`
- Per-clip auto-review via `viral PROJECT render` (includes single-axis veto)
- Winner promotion on ACCEPT
- `viewer.html` refresh after each shot

The stdout JSON summary includes `rejected_shots` with each shot's
`review.critique`. The agent owns prompt rewriting for REJECTs — read
the critique, edit `scenes/scene-NN.json`, then re-run with
`--rejected-only`.

You only intervene beyond `viral PROJECT render` when:
- Escalation: `needs_director_rewrite.json` appears. Invoke
  `spark-video-director` with the escalation report, then re-render the
  affected shot(s) with `--shot <id>`.
- Hard failure: check `logs/model_calls.jsonl` to diagnose, then retry
  or escalate to the user.

### Step 8 — GATE 3: per-shot summary

Verify completeness first — this catches any shot that rendered but
never got scored/promoted (the classic inferior-agent miss):

```bash
"$R" "$P" gate check render        # must pass before you ask the user
"$R" "$P" viewer             # opens viewer.html — all clips + reviews visible
```

Then summarise. Once all shots have `winner_version` set:

```bash
jq '.[] | {shot: .shot_id, ver: .winner_version,
           score: ([.attempts[]|.review.score]|max),
           below_threshold: ((.attempts[]|.review.score|select(.<7))!=null)}' \
  projects/$VIRAL_PROJECT/episode-$VIRAL_EPISODE/shots_state.json
```

Present the per-shot table. Flag any shots accepted below threshold
(best-of-N when retries exhausted). Ask user if any should be
re-rendered manually before stitch.

### Step 9 — stitch
```bash
"$R" "$P" stitch --crossfade 0.5
```

`viral PROJECT stitch` handles:
- Concatenating all `clips/<shot>.mp4` in shot id order
- For narration shots: strip original audio, mux in TTS track from
  `bl speech synthesize`, fit duration per narration alignment rules
- For BGM: mix `Storyboard.bgm.track` underneath dialog audio
  (EBU R128 normalized, fade in/out)
- Output to `projects/<p>/<ep>/final/<p>-<ep>.mp4`

### Step 10 — GATE 4: final review

```bash
"$R" "$P" gate check final   # final mp4 present + viewer.html fresh
# stitch.py already rebuilt + opened viewer.html; if stale, force refresh:
"$R" "$P" viewer
```

Show:
- Final mp4 path
- Total duration (vs target)
- File size
- `viewer.html` path (the self-contained production archive)

Ask if user wants to re-render any shots or adjust BGM. If yes, loop
back to the relevant step.

## Configuration knobs (env vars)

| Var | Default | Meaning |
|-----|---------|---------|
| `VIRAL_PROVIDER` | `bl` | `bl` (default, covers happyhorse + wan2.6), `wan27` (fallback for wan2.7 features), or `seedance2` (Volcengine Ark Seedance 2.0) |
| `VIRAL_MAX_CONCURRENCY` | `4` | Parallel chain groups / subagents |
| `VIRAL_REVIEW_THRESHOLD` | `7.0` | ACCEPT cutoff for clip-review |
| `VIRAL_MAX_RETRY` | `3` | Retry rounds per shot before escalation |
| `VIRAL_LONG_CONFIRM_S` | `600` | Estimate exit-2 threshold (seconds of rendered video) |
| `VIRAL_NARRATOR_TTS_MODEL` | `cosyvoice-v3-flash` | Narration TTS via bl |
| `VIRAL_NARRATOR_VOICE` | `longanyang` | Default narrator voice |
| `VIRAL_NARRATOR_SPEECH_RATE` | `1.2` | Default speech rate (0.5–2.0) |
| `VIRAL_SHANYIN_DIR` | `$PWD/.spark-video/references/shanyin` | Optional Shanyin craft reference clone location |

## Handling user "no" at any gate

The pattern is always: **listen → identify scope → invoke right
sub-skill → re-show**. Examples:

- "Script is weak — 钱夫人 needs more bite" at GATE 1 → invoke `spark-video-screenwriter`
  with scope = which scenes, plus the user's note. Re-compile script.md,
  re-show.
- "S03-002 is too dark" at GATE 3 → don't re-render the whole
  storyboard. Just `"$R" "$P" render --shot --shot S03-002 --force
  --reset-attempts` (auto-runs clip-review). Re-show updated shot.
- "BGM is too loud" at GATE 4 → edit `Storyboard.bgm.volume` (or
  `bgm-config.json`), re-run `"$R" "$P" stitch`.

## DON'Ts

- ❌ Don't skip any gate. The user owns the creative/budget decisions.
  Skip only when the corresponding `--vfx` / `--mode` / `--provider`
  flag was passed.
- ❌ Don't render before `storyboard.py validate` passes. Renders are
  expensive; validation is free.
- ❌ Don't render before `storyboard.py estimate` is shown to the user
  at GATE 2. If estimate exits 2 (over budget), surface that explicitly.
- ❌ Don't call `bl` directly anywhere — always use the unified `viral` CLI and configured adapters so the
  call lands in `logs/model_calls.jsonl`. Same rule for any subagent
  you spawn.
- ❌ Don't auto-accept escalations. When `needs_director_rewrite.json`
  appears, you must invoke `spark-video-director` and let it edit the
  scene before re-rendering.
- ❌ Don't proceed past a chain group that has a hard render failure.
  Diagnose first (read logs/model_calls.jsonl).
- ❌ Don't fan out beyond `VIRAL_MAX_CONCURRENCY`. Provider rate
  limits will spike and fail the whole batch.
- ❌ Don't write `script.md` or `storyboard.json` yourself — always go
  through `"$R" "$P" storyboard compile` so validation runs.
- ❌ Don't present a gate to the user before `viral PROJECT gate check <stage>`
  passes (or you've explicitly surfaced the failing checks to them).
  This is the cheap insurance against shipping a stage with a skipped
  step (unscored clips, missing `viewer.html`, …).
- ❌ Don't hand-stitch with raw `ffmpeg`. Always `"$R" "$P" stitch`
  — it also (re)builds `viewer.html`. Skipping it is the usual reason
  the viewer is missing/stale at GATE 4.
