# Character Portraits & Standees Production Playbook (武将/人物立绘全流程 SOP)

A complete, theme-agnostic production SOP for **half-body character bust portraits** (opaque framed cards such as `300×400` 3:4) and **transparent RGBA cutout standees** (visual novels, SRPG dialogs, HUD overlays).

---

## 1. The Two-Step Production Iron Law

Large character rosters (20–60+ portraits) suffer catastrophic rework if generated all at once before locking linework density, face rendering, background contrast, and era details.

### Pre-Flight: Per-Character Era & Style Audit
1. Copy [`../templates/era_audit_checklist.md`](../templates/era_audit_checklist.md).
2. If upgrading existing portraits, render a numbered contact sheet covering 100% of the roster.
3. Classify every character into **3 triage grades**:
   - **Grade A (Severe anachronism / wrong trope)**: full redraw from corrected spec.
   - **Grade B (Moderate localized defect)**: wrong helmet construction, belt buckle, weapon curve, lapel direction, or forbidden spec keyword → fix spec + redraw.
   - **Grade C (Style-only drift)**: costume & props already accurate → evaluate constrained img2img touch-up vs full redraw matching approved pilots.
4. Run `gsc.py lint-portraits --spec <spec.json> --roster <roster.json> --check-sorted` to catch duplicate keys, duplicate names, positive forbidden-term matches, and silent role/faction metadata drift.

### Step 1: 6-Pilot Style Lock
Pick **6 diverse characters** using `gsc.py lint-portraits --spec <spec.json> --sample-pilot 6`:
- Cover **all major factions** (e.g. 2 imperial, 1–2 nomad, 2–3 oasis/regional).
- Cover **silhouettes & demographics**: tall crown/plume vs helmet vs bare head/headband, elder/bearded vs youth, male vs female, heavy armor vs diplomat robe.
- Include **all three triage grades** (`A`, `B`, `C`) so reviewers confirm both severe redesigns and subtle style upgrades in one round.
- If choosing between 2 background treatments (e.g. `wash` single-hue halo vs `cloud` sparse scrolling wisps), generate an A/B pilot matrix on 4–6 pilots first and lock one `approved_default`.
- **STOP and present dual-track preview** (comparison sheet + 1:1 native pixel crops + HTML Spacebar flip bench). Do NOT start Step 2 until the user approves brushwork weight, pigment saturation, and background contrast.

### Step 2: Batched Full Roster (`--concurrency <= 2`)
Split remaining portraits into logical batches (highest impact first):
1. **Batch 2A**: Remaining Grade A severe defects (clear worst visual/era regressions first).
2. **Batch 2B / 2C / 2D**: Remaining characters grouped by faction.
- Keep parallel API calls at **`--concurrency <= 2`** to avoid `HTTP 429 RESOURCE_EXHAUSTED` throttling and local CPU/memory spikes.
- Always pass **`--resume`** so interrupted runs skip completed non-empty files; re-run individual rejects by passing positional IDs (`gsc.py portraits --spec ... --force char_foo char_bar`).

---

## 2. Spec Modeling & Prompt Architecture (`spec.json`)

Keep all character art specifications in one **key-sorted JSON file** (`sort_keys=True`):

| Section | Purpose | Critical Guardrail |
| :--- | :--- | :--- |
| `style_anchor` | Shared `linework`, `shading_and_detail`, `palette`, `approved_format_keep`, `avoid_explicit`, `reference_assets` | **Never** leave terms like `ligne-claire`, `cel-shading`, `uniform black ink`, or `glossy` in positive clauses! |
| `bg_variants` | Named backdrop recipes (`prompt_clause` per faction + `layouts` array) | Rotate `layouts[sorted_index % len(layouts)]` so portraits don't clone identical clouds. **Always include**: *"leaving the upper top border completely clean and empty."* |
| `framing_targets` | Global alignment baseline (`target_eye_y`, `target_face_size`, `min_scale`, `max_scale`, `max_eye_y_dev`, `raw_aspect`) | Typical 3:4 bust defaults: `target_eye_y = 0.370`, `target_face_size = 0.156`, `scale ∈ [1.00, 1.25]`, `max_eye_y_dev = 0.016`. |
| `characters.<id>` | `name`, `courtesy`, `faction`, `role`, `age_build`, `face_mood`, `headgear`, `attire`, `prop_pose`, optional `audit_grade`, `tags`, `framing` | Verify easily confused names/romanizations explicitly (e.g. `char_changgui` vs `char_changhui`). |
| `forbidden_terms` | List of `{pattern, regex, category, severity, reason, allow_ids, allow_patterns, fields}` | `lint_portrait_spec.py` strips trailing explicit prohibitions (`NO ...`, `NEVER ...`, `without ...`) by default so guard clauses stay allowed while positive slips fail closed. |

### Reference-Image Hygiene
- Feed only clean, era-accurate master benchmark assets (`reference_assets`).
- **Never** feed retired/anachronistic legacy portraits into img2img.
- Never copy exact cloud coordinates from a style reference image — explicitly instruct varied layout per character.

---

## 3. Generation Backend, Retry & Atomic Saves

`process_portraits.py --generate`:
- Reads `GEMINI_API_KEY` **exclusively** from `os.environ` (never writes or logs secrets).
- Lazy-imports optional `google-genai` only when `--backend gemini` is executed (offline processing & tests work with zero network or SDK installed).
- Use `--backend dry-run` first to verify exact counts and prompt lengths.
- Transient failures (`429`, `RESOURCE_EXHAUSTED`, `quota`, `500`, `503`, `timeout`) retry with exponential backoff + deterministic jitter:
  `wait = base_delay * (2 ** attempt) * jitter`.
- Every written raw/final image uses `<dst>.tmp.<pid>` → `os.replace` so crashed or parallel workers never leave half-written WebP/PNG files or collide on a shared `.tmp` suffix.

---

## 4. Two Output Modes: Opaque Framed Bust vs RGBA Cutout Standee

### Mode A: Opaque Framed Bust Portraits (e.g. Parchment / Silk 3:4)
- **Clean lower grounding**: subject torso/shoulders cleanly fill the bottom edge (`bottom_cov >= 0.35`, no awkward floating cutoffs).
- **Seamless top backdrop extension (`extend_top_backdrop`)**: when lowering an elevated eye-line (`y_top < 0`), do NOT paste a flat solid bar!
  1. Inspect top `48 px` strip, compute global median color, mask out dark ink/cloud outliers (`dist < 16`).
  2. Compute per-column median color and smooth horizontally with OpenCV 1D Gaussian (`sigma = 30`, `BORDER_REPLICATE`).
  3. Estimate residual clean texture grain `std` (clamped to `[1.0, 4.5]`).
  4. Synthesize deterministic fine + coarse Gaussian grain (`sigma = 5.0`) seeded by `sha256(f"{char_id}:top")` (zero batch-order dependency!).
  5. Vertically feather-blend clean pixels across the top `min(12, h, pad_top)` seam rows.
- **Flat-clipped top motif repair (`heal_backdrop_polygon`)**: if an existing raw image already has a dark cloud or motif cut flat against `y = 0`, add normalized polygon vertices `framing.heal_top_poly: [[x0, y0], ...]` (`>= 3` points) to feather-replace it with matched backdrop texture before cropping. (Better yet: prevent flat cuts at prompt time!)

### Mode B: Transparent RGBA Cutout Standees (`--cutout auto|magenta|green|border`)
Protecting **white collars, silver/gray beards, light skin highlights, and detached feather plumes** from aggressive keying:
- **`magenta` (`#FF00FF`) / `green` (`#00FF00`) chroma key**:
  - Neutral & luminance guard (`sat < 40` or `key_chan < 88` or non-dominant key) locks white collars, gray beards, ivory trim, and dark ink at `alpha = 1.0`.
  - Continuous `smoothstep` chroma-excess & border-distance ramps preserve soft anti-aliased hair and fur contours.
  - **O(H×W) connected-component despeckle with single-dilate near-component rescue** drops isolated background noise while rescuing small detached feather tips, hair wisps, and earrings within `rescue_radius`.
  - **Linear color unmixing** (`(observed - (1 - a) * bg) / max(a, 0.22)`) + semi-transparent edge despill eliminates pink/green border halos.
- **`border` exterior-only flood key** (for off-white/parchment/solid non-chroma backdrops):
  - Runs 4-connected labeling on `dist(rgb, border_med) <= border_tol` and removes **only** components touching the outer image frame — **interior white collars & white beards isolated inside the silhouette remain 100% intact**.
- **Premultiplied-alpha LANCZOS resize**: always resize `rgb * alpha` and `alpha` separately, then unpremultiply — never call plain `RGBA.resize(LANCZOS)` directly, which drags transparent zero-RGB colors into bright collars and hair!

---

## 5. Eye-Line & Face-Height Geometric Registration

Why whole-image bounding-box scaling fails: a general in a tall feathered helmet and a bareheaded scholar have vastly different top-to-bottom silhouette heights. Aligning their outer boxes shoves the helmeted general's eyes down while lifting the bareheaded scholar's eyes near the upper edge.

### Closed-Form `solve_framing(eye_y, face_size, targets)`
Given normalized raw measurements `(eye_y, face_size, face_cx)` in `[0, 1]`:
1. $s = \text{clamp}(\text{target\_face\_size} / \text{face\_size},\; s_{\min},\; \min(s_{\max},\; s_{\text{override}}))$
   - For wide horned/plumed headgear or important waist-level props, set a gentle per-character `max_scale_override` (e.g. `1.16–1.24`) instead of cropping off signature gear.
2. $\text{crop\_h} = 1 / s$, $\text{crop\_w} = \min(1,\; \text{crop\_h} \cdot (A_{\text{target}} / A_{\text{raw}}))$.
3. $x_{\text{left}} = \text{clamp}(\text{face\_cx} - \text{crop\_w} / 2,\; 0,\; 1 - \text{crop\_w})$.
4. $y_{\text{top}} = \text{eye\_y} - \text{target\_eye\_y} / s$, clamped so $y_{\text{top}} + \text{crop\_h} \le 1.0$ (never exposes empty space below the torso!).
   - Whenever $y_{\text{top}} < 0$, `apply_framing()` automatically triggers `extend_top_backdrop()` (opaque) or transparent top padding (cutout).
5. Projected verification formulas:
   $$\text{out\_eye\_y} = (\text{eye\_y} - y_{\text{top}}) \cdot s,\qquad \text{out\_face\_size} = \text{face\_size} \cdot s$$

### Landmark Measurement Options
- Production-best accuracy on stylized hand-painted portraits: macOS Apple Vision (`VNDetectFaceLandmarksRequest`) or manual inspection with `portrait-bench`'s draggable custom Y-ruler slider, stored explicitly in `spec.json`.
- Quick offline bootstrap / synthetic testing: `process_portraits.py --auto-frame` (OpenCV Haar cascade with deterministic silhouette fallback) + `--write-framing-spec`. Always visually verify solved crops on the horizontal ruler sheet!

---

## 6. Multi-Slot UI Integration & Fail-Closed Resolution

A single `300×400` (`3:4`) master export scales cleanly across every game HUD slot (optionally export extra downscaled folders with `--extra-sizes 150x200,96x128`):

| UI Slot Tier | Typical Rendered Size | Notes |
| :--- | :---: | :--- |
| Micro list / split dialog (`xs`) | `33×44` | Strictly `3:4`, face stays clear thanks to `eye_y = 0.37` |
| Compact roster (`sm`) | `42×56` | Ledger slips, envoy queue |
| Unit HUD badge | `48×62` | Slight aspect shift handled by `object-position: center 14%` |
| Medium card (`md`) | `51×68` | City council / petition cards |
| Battle HUD / duel (`lg`) | `66×88` | Supports horizontal mirror (`transform: scaleX(-1)`) for opposing sides |
| Pre-battle hero (`xl`) | `78×104` | Largest crisp `~3×` retina headroom from `300×400` |

**Fail-Closed JS Resolver Rules**:
1. Validate ID format strictly (e.g. `/^char_[a-z0-9_]+$/`).
2. Look up ID inside the exported sorted `manifest.json` (`portraits[id]`).
3. If absent or malformed, return `""` and fall back gracefully to a faction seal / initial glyph — **zero HTTP 404 console errors**.
4. Apply `object-fit: cover; object-position: center 14%;` so slightly shorter containers trim torso bottom instead of slicing off foreheads or hats.

---

## 7. Quantitative Audit & Dual-Track Review

1. Run `gsc.py audit-portraits --spec ... --portraits-dir ... --sheet-out rulers.jpg --json-out audit.json --md-out audit.md`.
2. Confirm **0 FAIL**:
   - `eye_span <= 0.020` (achievable: `0.0000` when `y_top` unclamped at bottom)
   - `face_ratio <= 1.42×` (real 48-portrait benchmark: `1.09×`)
   - Opaque: `seam_jump <= 3.5`, `seam_clipped_cols <= 12`, clean top edge & grounded bottom torso
   - Cutout: `corner_alpha_max <= 10`, headroom in `[0.02, 0.35]`, `fringe_spill <= 0.14`
3. Build interactive bench: `gsc.py portrait-bench --after-dir ... --before-dir ... --spec ... --report audit.json --out bench.html`.
   - Hold **Spacebar** to instant-flip Before ↔ After without layout shift.
   - Toggle **HUD 48×62** preview and **Checkerboard** (for RGBA standees).
   - Export JSON / Markdown decisions for any individual character needing a redraw.
