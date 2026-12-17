---
name: game-standee-creator
description: >-
  Theme-agnostic end-to-end production pipeline for static 2D game standees:
  unit cards (兵牌, derived from single-figure idle sprites with continuous
  power-law S0-S3 adaptive softness, framing math, and grounding shadows) and
  character bust portraits / half-body standees (武将/人物半身立绘, with
  two-step 6-pilot workflow, era/style forbidden-term linting, cutout keying
  protecting white collars & beards, seamless top backdrop extension, and
  quantitative eye-line / face-scale alignment). Use whenever creating,
  resyncing, batch-repainting, framing, keying, softening, era-auditing, or
  QA-gating unit cards or character portraits for any 2D game.
---

# Game Standee Creator (Unit Cards & Character Portraits)

> **Pipeline Repo**: `game_standee_creator`
> - **Sync-before-use**: Sync from upstream `game_standee_creator` (or install via `install.py`) before running unit card or portrait production in any downstream game repo.
> - **Upstream-only iteration**: All generic pipeline upgrades, framing/softening/keying fixes, review benches, and QA improvements MUST land in `game_standee_creator` first — never fork ad-hoc copies in downstream game repos.

Self-contained AI Agent Skill + deterministic Python CLI + standalone HTML5 A/B review benches for **static 2D standee assets**: **Unit Cards (兵牌)** and **Character Bust Portraits / Standees (武将/人物半身立绘)**.

> **Scope Boundary vs Sibling Skills**
> - **`game-standee-creator` (this skill)**: static/framed **unit cards** (`cards/*.webp`) and **character bust portraits / standees** (`portraits/*.webp` or RGBA cutouts).
> - **`game-sprite-animation-creator`**: **animated** multi-frame sprite sheets (map tokens, 8-clip FSMs, combat action strips, morphs, wheel-spin vehicles).
> - **`game-map-creator`**: multi-LOD `z0–z3` hand-painted strategic world maps and in-place city patches.
> - **`game-preview-tools`**: general preview gate, no-cache HTTP/206 server, audio audition, and 2.5D perspective tuners.

> **Deep-Dive References (read on demand):**
> - Unit Cards full SOP & framing/softness math: [`references/unit_cards_playbook.md`](./references/unit_cards_playbook.md)
> - Character Portraits full SOP & alignment/keying math: [`references/character_portraits_playbook.md`](./references/character_portraits_playbook.md)
> - Verified production pitfalls & quantitative metrics: [`references/pitfalls_and_rework_lessons.md`](./references/pitfalls_and_rework_lessons.md)
> - Pre-generation era audit table template: [`templates/era_audit_checklist.md`](./templates/era_audit_checklist.md)

---

## 0. Six Non-Negotiable Iron Laws

1. **SSOT Equipment Parity & Eye-Level Card Source Rule**: Keep unit card weapons, armor, shields, and handedness strictly synced with shipped combat units — **and keep card source masters at eye-level / 3/4 view**. Eye-level standee cards read dramatically better than 35° oblique top-down combat sprite cutouts (which squash torsos, shrink faces, and foreshorten mounts/vehicles). When combat sprites use an oblique top-down angle, decouple `--sprites-dir` into a dedicated eye-level `card_sources/` directory (with explicit opt-in for oblique combat cuts) and re-sync matching `card_sources/` masters whenever combat gear changes. Verify upstream commit/mtime before cutting so stale worktrees never re-introduce retired versions.
2. **Strict Visual Preference Isolation**: Any painterly/soft-focus/atmospheric-bloom preset (`S1`–`S3`) applied to **unit cards** stays **strictly inside `cards/`**. Never leak it onto world maps, UI icons, city panoramas, combat sprites, or character portraits.
3. **Two-Step Rule for Character Portraits**: Never blind-generate a full roster (e.g. 20–60+ characters) in one shot. **Step 1**: pick **6 diverse cross-faction pilots** (covering roles, genders, ages, tall crowns/helmets vs bare heads, and severe/moderate/style-only audit grades) → run generate → frame/key → audit → HTML bench approval. **Step 2**: batch the remainder at `--concurrency <= 2` (prevents HTTP 429 & host load).
4. **Lint Specs Before Burning Quota**: Run `lint_portrait_spec.py` before generating a single image to purge era anachronisms, style-drift triggers (`ligne-claire`, `cel-shading`, `glossy`), duplicate names/keys, and roster role drift.
5. **Eye-Line Registration, Never Whole-Box Cropping**: Align bust portraits using measured `(eye_y, face_size)` — never raw image bounding boxes, which make tall crowns/helmets jump downward and bare heads float upward.
6. **Fail-Closed, Deterministic & Atomic**: Reject unknown IDs/presets and missing files with non-zero exit codes. Always seed procedural textures from asset IDs (`crc32` / `sha256`), write sorted JSON, backup old images with `cp -p` (`shutil.copy2`) before overwrite, and write via `<file>.tmp.<pid>` → `os.replace`.

---

## 1. Track A — Unit Cards Workflow (兵牌)

Invoke via repo root `python3 gsc.py <cmd>` or directly via `scripts/*.py` inside this skill folder.

```text
1. Backup old cards (cp -p) & confirm upstream idle sprites are at latest commit
2. Configure framing + backing + presets (start from examples/unit_cards_config.*.json)
3. Build default preset (S2) + optional all-presets matrix (S0/S1/S2/S3)
4. Run audit_unit_cards.py (MAE sync, Laplacian spread <= 3x, top blank %, slot crop)
5. Build interactive HTML5 bench (make_card_bench.py) + contact sheets & 1:1 macro
6. Present dual-track preview -> obtain user approval -> verify `--check` SHA-256
```

### Core Commands

```sh
# Generate active preset (S2) + all presets for interactive comparison
python3 scripts/build_unit_cards.py \
  --config examples/unit_cards_config.historical_ink.json \
  --units data/units.json --sprites-dir sprites/idle --out-dir out/cards \
  --preset S2 --all-presets out/presets --sheet out/cards_sheet.jpg --metadata-out out/cards_meta.json

# Verify byte-for-byte determinism without modifying files (CI gate)
python3 scripts/build_unit_cards.py \
  --config examples/unit_cards_config.historical_ink.json \
  --units data/units.json --sprites-dir sprites/idle --out-dir out/cards --preset S2 --check

# Audit sync MAE, Laplacian sharpness ratio, top whitespace %, edge clip & top-aligned slot crop
python3 scripts/audit_unit_cards.py \
  --config examples/unit_cards_config.historical_ink.json \
  --cards-dir out/cards --sprites-dir sprites/idle --units data/units.json \
  --before-dir backup/cards_old --presets-dir out/presets \
  --slot-crop 80.8x76:top --max-lap-ratio 3.0 --max-top-blank 32.0 \
  --sheet-out out/sheet_grouped.jpg --macro-out out/sheet_1x1.png \
  --compare-sheet out/sheet_before_after.jpg --presets-sheet out/sheet_presets.jpg \
  --json-out out/audit_cards.json --md-out out/audit_cards.md

# Build zero-dependency HTML5 S0-S3 review bench
python3 scripts/make_card_bench.py \
  --cards-dir out/cards --presets-dir out/presets --before-dir backup/cards_old \
  --report out/audit_cards.json --slot-crop 80.8x76:top --out out/card_bench.html
```

### Preset Quick Reference (Continuous Single-Power-Law Softening)

Formula: `sigma = min(max_sigma, base_sigma * (max(400, lap_fg) / ref_lap) ** gamma)` — replaces legacy `UnsharpMask + FIND_EDGES` black-edge ringing and avoids arbitrary stepped brackets.

| Preset | `base_sigma` / `max_sigma` | `bilat_mix` | `bloom_mix` | `clarity_amt` | Typical Use |
| :---: | :---: | :---: | :---: | :---: | :--- |
| **S0** | `0.00 / 0.00` | `0.00` | `0.00` | `0.00` | Raw downsample + backing baseline (sharpness comparison) |
| **S1** | `0.35 / 0.55` | `0.14` | `0.10` | `0.13` | Crisp satin relief (good default for sci-fi / clean fantasy) |
| **S2** | `0.47 / 0.65` | `0.19` | `0.17` | `0.18` | **Recommended default** for hand-painted historical ink cards |
| **S3** | `0.68 / 0.92` | `0.28` | `0.24` | `0.21` | Heavy painterly haze & stronger antique vignette |

### Framing Rules Summary (Infantry & Non-Infantry Scale Alignment)
- **Infantry**: `crop_h`, `head_pad` (~`0.07`), `cx_bias` (positive shifts framing forward toward weapon).
- **Tall Polearms**: When a vertical shaft leaves `>80–110 px` blank above the helmet, **never blindly shrink the soldier** — check secondary top-aligned UI slots (`object-position: center top`, e.g. `80.8×76`), build a **dual-composition spotlight** (`--alt-framing`), and let the user pick.
- **Cavalry (`horse: true`)**: Enforce explicit `(head_x, nose_x)` with `head_x >= 0.28` (clearing top-left class badges). Use `nose_x <= 0.95` for full-mount baseline, or **infantry-scale zoomed bust** (`crop_h ~ 0.58`, `head_x = 0.28–0.29`, `nose_x ~ 1.02` up to `1.05` keeping muzzle intact, `fade ~ 0.38`, `fade_end ~ 0.96` chest-level fade hiding lower/hind legs).
- **Large War Beasts (`crop_w_frac` + `fade_end`)**: Tight upper bust crop (`crop_w_frac ~ [0.36, 1.005]`, `crop_y0_frac ~ -0.10`, `fade ~ 0.22`, `fade_end ~ 0.89`, `ground: 0.0`) framing head, tusks/armor, and rider/crew while fading out bulky legs.
- **Wagons / Chariots / Drawn Vehicles**: Crop strictly to the **vehicle body** (`crop_w_frac ~ [-0.01, 0.49–0.50]`, `crop_y0_frac ~ -0.04..-0.18`, `ground ~ 0.16–0.20`), excluding draft animals and long empty shafts; clean trapped opaque pixels between wheel spokes in source masters.
- **Artillery & Siege Engines**: Crop artillery/trebuchets to the **core timber frame & ropes** (`crop_w_frac ~ [0.175, 0.708]`, `crop_y0_frac ~ -0.16`, ~1.9× larger than full-crew wide view) and battering rams to the **ram head, front wheel, roof & front crew** (`crop_w_frac ~ [0.46–0.48, 1.01]`, `crop_y0_frac ~ -0.09`). Or use `fit_w` + `use_alpha_box: true`, `top_frac: 0.22..0.24`, `ground: 0.18..0.26` for symmetric full-engine layouts.
- **Scaling Ladders & Tall Deployable Props**: Never cut flat ground-resting idle poses (they collapse into thin sticks). Source a **raised diagonal deploy/clash pose** and crop lower-mid rungs + bracing soldiers via `crop_w_frac ~ [0.34–0.35, 0.70–0.71]`, `crop_y0_frac ~ 0.39–0.44`.
- **Per-Variant Framing & `body_mass` Lock**: `kind_of()` resolves `sprite_id` first, then `unit_id`, then class rules so faction variants sharing one `unit_id` can carry distinct `crop_w_frac` bounds. Pin `body_mass.kernel_size` explicitly when mixing legacy `1×`/`2×` cuts.

---

## 2. Track B — Character Portraits / Standees Workflow (武将/人物立绘)

```text
1. Fill templates/era_audit_checklist.md (Grade A severe / B moderate / C style-only)
2. Lint spec.json (schema, sorted keys, forbidden era/style terms, roster drift)
3. Sample 6 diverse cross-faction pilots (`--sample-pilot 6`)
4. Step 1: Generate/inspect 6 pilots -> process (frame / optional cutout) -> audit -> bench -> USER APPROVAL
5. Step 2: Generate remaining roster in small batches (`--concurrency <= 2`, `--resume`)
6. Measure/solve eye_y & face_size -> export primary + extra sizes + sorted manifest.json
7. Run audit_portraits.py (100% PASS) + make_portrait_bench.py (Spacebar A/B + horizontal rulers)
```

### Core Commands

```sh
# 1. Lint spec, detect roster drift & sample 6 diverse cross-faction pilots
python3 scripts/lint_portrait_spec.py \
  --spec examples/portraits_spec.example.json --check-sorted --sample-pilot 6

# 2. Preview deterministic prompts (or run optional Gemini API batch with GEMINI_API_KEY)
python3 scripts/process_portraits.py --spec portraits_spec.json --prompt pilot --bg cloud
python3 scripts/process_portraits.py --spec portraits_spec.json --raw-dir raw/ \
  --generate --backend dry-run --resume --concurrency 2

# 3a. Process OPAQUE framed bust portraits (seamless top extension + multi-size + manifest)
python3 scripts/process_portraits.py \
  --spec portraits_spec.json --raw-dir raw/ --out-dir out/portraits \
  --size 300x400 --extra-sizes 150x200 --format webp --auto-frame \
  --write-framing-spec out/portraits_spec.aligned.json --sheet out/sheet_portraits.jpg

# 3b. Process TRANSPARENT RGBA cutout standees (magenta / green / border-flood keying)
python3 scripts/process_portraits.py \
  --spec portraits_spec.json --raw-dir raw_chroma/ --out-dir out/standees \
  --cutout auto --size 300x400 --format webp --no-polish --auto-frame

# 4. Run quantitative alignment & pixel QA gate + ruler contact sheet
python3 scripts/audit_portraits.py \
  --spec out/portraits_spec.aligned.json --portraits-dir out/portraits \
  --mode auto --size 300x400 --sheet-out out/sheet_rulers.jpg \
  --json-out out/audit_portraits.json --md-out out/audit_portraits.md

# 5. Build standalone HTML5 Spacebar flip + horizontal ruler bench
python3 scripts/make_portrait_bench.py \
  --after-dir out/portraits --before-dir backup/portraits_old \
  --spec out/portraits_spec.aligned.json --report out/audit_portraits.json \
  --out out/portrait_bench.html
```

### Prompt & Framing Guardrails
- **Clean top border clause**: Always instruct `bg_variants` to leave the upper top border clean and empty so `extend_top_backdrop()` (`y_top < 0`) never exposes a flat-clipped dark cloud or ornament seam. If a raw image already has a clipped edge cloud, patch it via normalized `framing.heal_top_poly` (`>= 3` `[x, y]` vertices).
- **Cutout white-collar & beard protection**: Use `--cutout magenta` / `green` (neutral-saturation guard keeps white collars, gray beards, warm skin, and dark ink opaque) or `--cutout border` (exterior-only flood fill leaves interior white garments 100% untouched).
- **VN / RPG Expression Packs & Multi-Mask Safe Zones (`gsc.py audit-expressions`)**: Generate emotion variants (`neutral`, `angry`, `sad`, `happy`) via **localized face-only mask inpainting** over the locked neutral master (never from scratch!). Run `python3 gsc.py audit-expressions --neutral hero_neutral.webp --variants hero_angry.webp hero_happy.webp` to guarantee identical canvas anchors (`outside_rgb_mae <= 3.0`), genuine facial delta (`face_rgb_mae >= 2.5`), circular/hex avatar survival, bottom-30% VN dialogue-box clearance, and silhouette luminance separation.
- **Steam 2026 AI Disclosure**: Log model & prompt provenance for player-facing AI-generated portraits/standees in your release ledger.
- **UI integration**: Serve portraits via the sorted `manifest.json` using fail-closed ID validation (unknown IDs fall back cleanly to emblem/glyph with zero 404s) and CSS `object-fit: cover; object-position: center 14%` across all frame sizes.

---

## 3. Acceptance Thresholds & Ship Checklist

| Check | Target Threshold | Tool |
| :--- | :--- | :--- |
| Unit card sprite sync MAE | `<= 2.5` RGB (0..255) & mtime `>=` source idle | `audit_unit_cards.py` |
| Unit card byte determinism | Exact SHA-256 match (`--check` exit `0`) | `build_unit_cards.py --check` |
| Unit card sharpness spread | Laplacian `max / min <= 3.0×` (production `S2`: `1.90×`) | `audit_unit_cards.py` |
| Unit card top whitespace | `<= 32%` (siege target: `22%–24%`) | `audit_unit_cards.py` |
| Cavalry horse nose clip | `nose_x <= 0.95` (full) or `<= 1.02–1.05` (zoomed bust), right-edge contact clean | `build_unit_cards.py` + `audit_unit_cards.py` |
| Portrait spec integrity | `0` duplicate keys, sorted keys, `0` forbidden terms | `lint_portrait_spec.py` |
| Portrait eye-line span | `<= 0.020` (production solved: `0.0000`) | `audit_portraits.py` |
| Portrait face-size ratio | `max / min <= 1.42×` (production: `1.09×`), `[0.130, 0.192]` | `audit_portraits.py` |
| Opaque top-pad seam | Row luminance jump `<= 3.5`, clipped dark cols `<= 12` | `audit_portraits.py` |
| Cutout alpha integrity | 4-corner alpha `<= 10/255`, mean fringe spill `<= 0.14` | `audit_portraits.py` |
| Visual review gate | Side-by-side contact sheet + 1:1 native macro + HTML bench | `make_*_bench.py` |

- [ ] Old assets backed up (`cp -p` / `shutil.copy2`) before replacing
- [ ] Upstream idle sprites / `spec.json` verified at latest commit
- [ ] All automated audit commands exit `0`
- [ ] Visually inspected **real rendered screenshots** (including 1:1 native crop & smallest in-game UI slot)
- [ ] User explicitly approved dual-track preview before pushing to `main`
