# Verified Production Pitfalls & Rework Lessons

Every entry below comes directly from real multi-pass production rework across **24 SSOT unit cards** and **48 character bust portraits** (with verified commit metrics — zero fabricated numbers). Use this ledger to avoid repeating costly mistakes on Day 1.

---

## Part I — Unit Cards (兵牌 · 11 Real Pitfalls)

### UC-01 · Stale Worktree Cutting a Retired Character Version
- **Symptom**: After resyncing cards in an older parallel branch, `cb_han_crossbow` flipped back to a retired bearded alternate version that had already been rejected by the player (`D-281`, commit `cae7170c`).
- **Root Cause**: The card extraction ran **53 minutes earlier** in a stale worktree branched before the sprite revert commit merged into `origin/main`.
- **Quantitative Signal**: Non-zero RGB MAE against freshly pulled `cb_han_crossbow_idle.webp` + older source commit ancestry.
- **Permanent Fix**: Always pull/fetch latest `origin/main` before opening a worktree; run `audit_unit_cards.py --sprites-dir ... --check-mtime` and CI `build_unit_cards.py --check` (byte-exact SHA-256 verification against live `idle` sprites).

### UC-02 · `72.22×` Extreme Sharpness Polarization Across the Same Row
- **Symptom**: Placing cards side-by-side in the faction-select bar and tech armory made soft legacy `1×` cards look blurry beside razor-sharp `2×` lamellar sprites.
- **Root Cause**: Source sprites upgraded unevenly from `1×` to `2×` density, and heavy linework sprites (`cb_xy_cataphract`) had drastically higher spatial frequency than smooth cloth/shield sprites (`cb_xy_archer`).
- **Measured Metrics**:
  - Legacy min: **`219.3`** (`cb_xy_archer`) vs max: **`15,838.7`** (`cb_xy_cataphract`) → **`72.22×`** ratio (`72.23×` rounded in review UI).
  - Raw `2×` resync (`S0`): `831.6` (`cb_xy_siege_ladder`) .. `3,702.1` (`cb_xy_cataphract`) → `4.45×` ratio.
  - Adaptive preset (`S2`): **`551.2`** (`cb_xy_siege_ladder`) .. **`1,048.8`** (`cb_han_wagon_wall`) → **`1.90×`** ratio; total size also dropped **`208.8 → 189.5 KiB`**.
- **Permanent Fix**: Continuous single-power-law adaptive softness `sigma = min(max_sigma, base_sigma * (max(400, lap_fg) / ref_lap) ** gamma)` in `build_unit_cards.py`, gated by `audit_unit_cards.py --max-lap-ratio 3.0`.

### UC-03 · Legacy `UnsharpMask + FIND_EDGES` Black-Edge Woodcut Ringing
- **Symptom**: High-resolution `2×` sprites turned into harsh, noisy dark-edged woodcut meshes with blown-out contrast (`lap > 6,000–15,800`).
- **Root Cause**: The original `ink_up()` helper (`UnsharpMask(radius=1.6, percent=90, threshold=1)` + `FIND_EDGES` dark multiplication) was authored to rescue blurry `1×` upscales and remained active after sprites moved to `2×`.
- **Permanent Fix**: Permanently deleted `ink_up()`. Replaced with `stylize_figure()` (edge-preserving `cv2.bilateralFilter` + premultiplied-alpha Gaussian blur + large-radius `clarity_r = 9.5` macro volume + silhouette relief + Orton-lite warm bloom + dual-layer AO).

### UC-04 · `body_mass` Kernel Size & Floating Weapon-Island Mis-Anchoring
- **Symptom**:
  1. After upgrading combat sprites to `RES=2` (`height ~400 px`), cavalry cards (`han_yulin_cav`, `xy_cataphract`) cropped onto floating halberd blades and horse ears, or shrank the entire rider to a tiny speck.
  2. Later changing `MinFilter/MaxFilter` opening kernel from `ks = 5` to `ks = 11` introduced **silent horizontal shifts** on already-synced cards when recut.
- **Root Cause**: `ks = 5` eroded the thin wooden shaft on `2×` sprites but left wide detached blade tips / lance heads as floating alpha islands (`head_anchor` picked the highest island as "head top"). Expanding to `ks = 11` also trimmed asymmetrical shoulder cloaks/sleeves.
- **Permanent Fix**: Keep only the **largest 8-connected component** after opening (`cv2.connectedComponentsWithStats`), scale `ks = 11` for `height >= 280` (else `5`), and expose an explicit `body_mass.kernel_size` override in config JSON to lock alignment across partial reruns.

### UC-05 · Ultra-Long Polearm vs Multi-Slot Top-Aligned Crop Conflict
- **Symptom**: Trying to fit the entire `卜`-shaped halberd blade of `cb_han_halberd` into the card shrank the soldier to half height and caused `start.html`'s top-cropped slot to show mostly empty polearm shaft.
- **Measured Geometry**: `cb_han_halberd_idle.webp` (`197×480`) has its blade cross-branch at `y = 40..59` and helmet top at `y = 168` — a **`109 px` pure vertical empty shaft gap**. Meanwhile `start.html` `.ss-uc-art` renders at `~80.8×76` with `object-fit: cover; object-position: center top` (slicing off the bottom ~37%).
- **Permanent Fix**: Never blindly zoom out tall polearms. Compare Option A (`0.83 / 0.07`, head-matched bust, safe in `80.8×76` top crop) vs Option B (`1.20 / 0.39`, full blade tip, small figure near bottom troop bar) side-by-side via `make_card_bench.py --alt-framing`, and probe coverage with `audit_unit_cards.py --slot-crop 80.8x76:top`.

### UC-06 · Cavalry Horse-Nose Right-Edge Clipping Math Flaw
- **Symptom**: Forward-striding cavalry cards sliced the horse's muzzle cleanly off the right edge.
- **Root Cause**: Legacy formula estimated `horse_x = percentile(xs, 98)` (discarding the protruding nose tip!) and computed `w = max(w, (horse_x - hx) / 0.72)` with `cx = hx + 0.20 * w`, placing the nose at `0.30 + 0.72 = 1.02 > 1.0`.
- **Permanent Fix**: Measure exact `xs.max()` across `[0.22, 0.58]` vertical body band and enforce explicit `(head_x, nose_x)` bounds (`head_x = 0.28..0.30`, `nose_x = 0.94..0.95 < 1.0`), validated fail-closed on config load.

### UC-07 · Wide Siege Engines `44.2%–54.2%` Empty Top Void & Clipped Ram Heads
- **Symptom**: Battering rams, scaling ladders, and catapults squatted at the bottom edge underneath half a card of blank paper, with thin wooden beam/ram ends trimmed.
- **Measured Metrics**:
  - `cb_han_siege_ladder` / `cb_xy_siege_ladder`: **`54.2% → 24.2%`** top whitespace
  - `cb_han_siege_ram` / `cb_xy_siege_ram`: **`44.6% → 22.1%`** top whitespace
  - `cb_siege_catapult`: **`44.2% → 22.5%`** top whitespace
- **Root Cause**: Legacy `fit_w` code anchored to the **bottom** (`y1 = bot + 0.04 * h`) and measured width from eroded `body_mass` instead of raw alpha.
- **Permanent Fix**: Enable `use_alpha_box = True` (`alpha > 80`), anchor from top via `top_frac = 0.22..0.24` (with bottom clamp `<= 0.95 * h`), drop `fade` to `0.10`, and add soft elliptical grounding shadow (`ground = 0.26`).

### UC-08 · Upstream Sprite Upgrades Leaving Cards Out of Sync (Wrong Gear / Handedness)
- **Symptom**: **13 of 24** shipped unit cards lagged behind upgraded `idle` sprites: plain unpainted wood wagon vs crimson-black lacquered spiked `cb_han_wagon_wall`, swapped left/right spear & shield hands, anachronistic Viking-style nasal helmet vs Saka conical felt cap; later, commit `6df34dc9` redrew **5** combat units (`cb_han_yulin_cav`, `cb_siege_catapult`, `cb_xn_noble_archer`, `cb_xy_cataphract`, `cb_xy_heavy_axe`) without recutting a single file in `cards/`.
- **Permanent Fix**: Couple sprite updates with mandatory `audit_unit_cards.py` MAE scan (`--max-sync-mae 2.5`) and `build_unit_cards.py --check` in the repository's fast push gate.

### UC-09 · Visual Preference Leakage ("Soft Volumetric Haze" Escaping `cards/`)
- **Symptom**: Risk of applying the player's approved "softer, hazy 3D" card aesthetic globally to maps, HUD icons, portraits, or city panoramas, blurring crisp hand-painted ink assets.
- **Permanent Fix**: Document and enforce strict scope isolation: `stylize_figure()` presets apply **exclusively** inside `cards/`.

### UC-10 · Oblique Top-Down Combat Sprites Degrading Unit Cards & Post-Decoupling Gear Drift
- **Symptom**:
  1. When battlefield combat sprites upgraded from eye-level side view to a **35° oblique top-down camera**, re-cutting `cards/` directly from combat sprites produced squashed torsos, obscured faces, and poor readability across 26 cards.
  2. After decoupling `card_sources/` to preserve eye-level card masters, a subsequent combat animation revision changed rider bowcase/quiver/spare-javelin layouts on 5 cavalry units, leaving the decoupled eye-level cards out of sync with battlefield gear.
- **Permanent Fix**: Keep dedicated eye-level / 3/4 `card_sources/` masters as the default `--sprites-dir` whenever combat sprites use an oblique top-down angle (requiring an explicit opt-in flag to cut from combat sprites), **and** treat every combat weapon/armor/tack revision as a mandatory trigger to update matching `card_sources/` masters and re-render cards in the same pass.

### UC-11 · Whole-Silhouette Non-Infantry Framing Shrinking Figures vs. Infantry Row Parity
- **Symptom**: Fitting full-length cavalry horses, full war beasts, horse-drawn wagons with empty shafts, 4-crew catapults, and flat ground-resting scaling ladders into `80×120` cards made non-infantry cards look tiny beside bust-framed infantry, while flat ladders collapsed into thin horizontal sticks. Also, trapped opaque white pixels between spoked wagon wheels leaked onto the warm paper wash once zoomed in.
- **Permanent Fix**:
  - Use `crop_w_frac` / `crop_y0_frac` + `fade_end` in `build_unit_cards.py` to align figure/chassis scale across all classes: zoomed cavalry bust (`crop_h = 0.58`, `head_x = 0.28–0.29` clearing top-left badge, `nose_x = 1.02`, chest-level `fade_end = 0.96, fade = 0.38`), tight beast bust (`fade_end = 0.89`), body-only wagon crop (excluding horses/shafts + cleaning trapped spoke pixels), timber-frame-only catapult crop (~`1.9×` larger), front-head + front-2-crew battering ram crop, and **raised diagonal deploy/clash poses** for scaling ladders instead of flat ground props.
  - Resolve `kind_of()` by `sprite_id` before `unit_id` so faction-reskinned siege variants sharing a `unit_id` can carry independent crop windows; lock canonical wash faction by sprite prefix when factions share `sprite_id_by_faction` entries.

---

## Part II — Character Portraits / Standees (武将立绘 · 8 Real Pitfalls)

### CP-01 · Full-Roster Generation Without a 6-Pilot Style Lock
- **Symptom**: Early v1 batch generated **27 portraits** before checking native style fit; player rejected them as looking too much like glossy *Romance of the Three Kingdoms* oil/3D art, forcing a full backup & restart.
- **Permanent Fix**: Strict **Two-Step rule**: run `lint_portrait_spec.py --sample-pilot 6`, lock **Step 1** (6 cross-faction pilots, e.g. commit `b77c45aa`) with explicit user sign-off on A/B backdrop & brushwork before running **Step 2** (remaining 42 portraits, commit `9199b3b4`).

### CP-02 · Style-Drift Trigger Tokens Hidden Inside `style_anchor`
- **Symptom**: **48/48** v2 portraits exhibited uniform pure-black digital comic outlines, flat vector cel-shading, and loud overpowering cloud lines — despite naming historical tomb murals in the prompt.
- **Root Cause**: The `spec.json` itself injected contradictory tokens: `#1f1208` + `ligne-claire` in `linework`, `cel/gouache fills` in `shading_and_detail`, and `dark-sepia ink-line` in `bg_variants.cloud`.
- **Permanent Fix**: Replace with warm sepia brush ink (`#3A2B1F`), `matte mineral-pigment watercolor washes with subtle pigment granulation`, and low-contrast pale-sepia `#9A7B56` clouds — **and** add `ligne-claire`, `cel-shading`, `glossy`, `chrome`, `neon` to `forbidden_terms` so `lint_portrait_spec.py` scans positive `style_anchor` fields too.

### CP-03 · Era Anachronisms, Name Mix-Ups & Metadata Drift Inside `spec.json`
- **Symptom**: Full 48-portrait audit (`portrait_48_era_audit.md`) uncovered:
  - **Grade A (Severe): 9 / 48 (18.8%)** — Tang/Song/Ming phoenix-wing helmet (`char_liguangli`), Hollywood Roman centurion crest (`char_wugua`), medieval Arab/Islamic turbans & keffiyehs ~750 yrs early (`char_changgui`, `char_wugui`, `char_xy_lun_tai`, `char_xy_shu_le`, `char_xy_jing_jue`), dense modern floral brocade (`char_jiangbin`), fantasy crescent battle-axe (`char_hutuzheng`).
  - **Grade B (Moderate): 22 / 48 (45.8%)** — smooth cast helmets without lamellar lacing, modern ushanka/papakha fur hats, apron chest-guards, prong belt buckles.
  - **Grade C (Style-only): 17 / 48 (35.4%)**.
  - **Total needing era fixes: 31 / 48 (64.6%)!**
  - **Forbidden spec keyword hits**: `curved`/`saber` (`4` chars; `1` benign `curved` felt-cap tip!), `wolf emblem` (`1`), `turban`/`wrap` (`9`), `chain` (`1`), `buckle` (`1`).
  - **Romanization confusion**: `char_changgui` (尝归, Loulan King) easily confused with `char_changhui` (常惠, Han General).
  - **Silent roster drift**: `char_huyan` had `role = "army"` in `politics.json` vs `role = "scout"` in `char_portraits_spec.json`.
- **Permanent Fix**: Fill `templates/era_audit_checklist.md` and run `lint_portrait_spec.py --spec ... --roster ...` (with negation-aware matching & `allow_patterns` for benign phrases like `curved tip`) **before** spending any generation quota.

### CP-04 · Whole-Image Cropping Causing Wild Eye-Line Jump & Scale Disparity (`PFT-069` / `D-270`)
- **Symptom**: Side-by-side portraits bounced violently up and down and looked drastically different sizes (high helmets hugging top edge while bareheaded/zoomed-out busts sank low).
- **Measured Metrics**:
  - Before alignment (`crop_3x4_headsafe` on `896×1200` raws): `eye_y` spanned **`0.258..0.488` (span = `0.230`, ~`92 px / 400 px`, `std = 0.0535`)**; `face_size` spanned **`0.110..0.193` (`1.76×` ratio)**.
  - After D-270 pass (`f8db11d4`, 19/48 top-padded, max pad `103 px / 1200 px`): `eye_span = 0.0137` (`std = 0.0053`, **`10.1×` drop**), `face_ratio <= 1.42×`.
  - After Task 09 Step 2 (`9199b3b4`, 45/48 top-padded): **`eye_span = 0.0000`** (`0.3700..0.3700`), **`face_ratio = 1.09×`** (`0.1497..0.1633`), **14/14 PASS**.
- **Permanent Fix**: Closed-form `solve_framing()` + `apply_framing()` enforced by `audit_portraits.py`.

### CP-05 · Flat-Clipped Top Cloud Motif Exposed by `extend_top_silk`
- **Symptom**: Extending top parchment headroom on `char_xy_shu_le` (`f8db11d4`) revealed a dark ink cloud sliced completely flat along the original `y = 0` seam line.
- **Root Cause**: Raw generated portrait drew a decorative cloud touching the top border (`y = 0`). When `extend_top_silk()` inserted clean parchment above it, the cut edge stood out visibly inside the frame.
- **Permanent Fix**:
  1. Immediate repair for existing raws: 7-vertex normalized `framing.heal_top_poly` in `apply_framing()`.
  2. Structural prevention: add *"leaving the upper top border completely clean and empty"* to `bg_variants` prompts (reduced `heal_top_poly` entries from `1` to **`0`** across all 48 repainted Step 2 portraits, including 45 top-padded ones!).
  3. Regression gate: `audit_portraits.py` asserts both `row_med` luminance jump `<= 3.5` **and** `clipped_cols <= 12` across `seam_y`.

### CP-06 · Non-PID-Safe `.tmp` Suffix & Unnecessary SciPy Dependency
- **Symptom**: Legacy `char_portraits.py` wrote `dst.with_suffix(dst.suffix + ".tmp")` (vulnerable to race conditions when two workers process overlapping files) and pulled in `scipy.ndimage` solely for 1D/2D Gaussian blur.
- **Permanent Fix**: Always use `<path>.tmp.<pid>` + `os.replace` (`_io_utils.py`), and replace `scipy.ndimage.gaussian_filter{,1d}` with explicit odd-kernel `cv2.GaussianBlur(..., borderType=cv2.BORDER_REPLICATE)` so the toolkit needs only `pillow`, `numpy`, and `opencv-python-headless`.

### CP-07 · Cutout Keying Eroding White Collars, Light Beards & Leaving Colored Halos
- **Symptom**: Naive global Euclidean distance keying punches transparent holes inside white inner collars, silver beards, ivory ornaments, and pearl pins; plain `RGBA.resize(LANCZOS)` drags `(0,0,0,0)` into bright edges leaving gray/pink fringes.
- **Permanent Fix**: In `process_portraits.py::cutout_portrait()`:
  - Chroma modes (`magenta`/`green`): neutral/low-saturation guard (`sat < 40`) locks white/gray neutrals at `alpha = 1.0`, paired with linear color unmixing + edge despill.
  - Non-chroma solid backdrops (`border` mode): 4-connected exterior-only flood fill removes only background touching the image frame — interior white garments stay untouched.
  - Near-component single-dilate rescue keeps detached feather tips & hair wisps while clearing distant speckles.
  - Premultiplied-alpha LANCZOS resize (`_premul_resize_rgba`) keeps bright edges halo-free.

### CP-08 · HTTP 429 Throttling, Partial Batch Loss & Loop-Order RNG Drift
- **Symptom**: Firing high-concurrency image generation requests triggers `429 RESOURCE_EXHAUSTED`, corrupts partial batches if rerun from scratch, and global RNG seeding changes top-extension grain whenever the character list order shifts.
- **Permanent Fix**: Default `--concurrency 1` (recommend `<= 2`, hard cap `4`), exponential backoff with deterministic jitter, `--resume` skipping non-empty files, positional per-ID reruns, and **`sha256(f"{char_id}:top")`** deterministic texture seeding (verified byte-exact by `audit_portraits.py`).
