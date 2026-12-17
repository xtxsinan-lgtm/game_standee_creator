# Unit Cards Production Playbook (兵牌全流程 SOP)

A complete, theme-agnostic engineering playbook for **Total War–style static unit cards** derived deterministically from single-figure transparent `idle` combat sprites.

---

## 1. Single Source of Truth (SSOT) & Eye-Level Card Source Separation

Unit cards represent **the exact unit fighting on the battlefield** (same weapon, shield, armor, mount tack, and handedness). However, **camera elevation matters dramatically** at `80×120` card size:

- **Eye-Level / 3/4 Standee Rule (Empirical Lesson)**: Eye-level or low 3/4 side portraits read dramatically clearer on vertical unit cards than **30°–40° oblique top-down combat sprite cutouts**. Top-down sprites squash vertical torso stature, hide faces under helmet brims, and compress mounts/vehicles into awkward overhead silhouettes.
- **When Combat Sprites Are Eye-Level**: Point `--sprites-dir` directly at shipped `combat/units/<sprite_id>_idle.(webp|png)` for zero-maintenance SSOT.
- **When Combat Sprites Upgrade to Oblique Top-Down Angles**: Decouple `--sprites-dir` to a dedicated eye-level **`card_sources/<sprite_id>_idle.(webp|png)`** directory (and require an explicit opt-in flag if cutting from oblique combat sprites so routine rebuilds never overwrite eye-level cards). Whenever combat sprite equipment changes (e.g., quiver/bowcase position, held vs slung weapons, mount barding vs unarmored horse), update the corresponding eye-level master in `card_sources/` and re-render cards in the same PR so equipment parity stays locked.
- **Input & Faction Variants**: Single transparent RGBA figure (conventionally facing right) + unit catalog JSON (`sprite_id`, `faction`, `kind`, `horses`, optional `sprite_id_by_faction` for faction-reskinned siege equipment such as shared battering rams / scaling ladders). When multiple factions share a `sprite_id` across entries, pin canonical wash faction via sprite prefix/metadata rather than relying on alphabetical iteration order.
- **Output**: `<out_dir>/<sprite_id>.webp` at `2×` HiDPI native resolution (e.g. `160×240`, displayed at `80×120` in the bottom army card bar).
- **Pre-Flight Check**: Before cutting or batch-resyncing cards, confirm your `git worktree` / branch points to the **latest** commit containing upstream sprite updates. Run `audit_unit_cards.py --check-mtime` to catch stale cuts immediately.
- **Backup Rule**: Before overwriting existing production cards, archive the active folder with metadata preserved (`cp -p` / `shutil.copy2`).

---

## 2. Subject Mask Extraction (`body_mass`)

Raw `idle` sprites contain protruding spears, halberd blades, bow tips, and detached weapon islands. Cropping directly from raw alpha makes tall polearms shrink the soldier to half height.

`build_unit_cards.py::body_mass()` applies:
1. Binary alpha threshold (`alpha > 110`, configurable via `body_mass.alpha_threshold`).
2. Morphological opening (`MinFilter(ks)` → `MaxFilter(ks)`): removes thin horizontal/vertical shafts (polearms, javelins, whip handles, bow strings).
3. **Largest 8-connected component** (`cv2.connectedComponentsWithStats`): drops surviving floating islands such as wide halberd cross-blades or heavy lance tips separated from the torso once the thin shaft disappears.
4. `head_anchor(mass)` measures `top = ys.min()`, `bot = ys.max()`, and `head_cx = mean(xs)` inside the top `10%` band (`max(6, int((bot - top) * 0.10))`).

### Resolution Scaling & Kernel-Shift Warning
- Default adaptive kernel: `ks = 11` when `fig.height >= 280` (`2×` sprites), else `ks = 5` (`1×` sprites).
- **Critical warning**: Changing `ks` from `5` to `11` subtly trims shoulder pads, capes, and asymmetrical sleeves, shifting `head_cx` horizontally even when the source sprite barely changed. If maintaining mixed-resolution legacy cards, pin `body_mass.kernel_size` explicitly in your config JSON and inspect Before/After diffs.

---

## 3. Category `FRAMING` Mathematics

Card aspect ratio: $A = W / H$ (default `160 / 240 = 0.6667`).

### 3.1 Infantry & Foot Ranged (`crop_h`, `head_pad`, `cx_bias`, `fade`)
- Window height: $h = (\text{bot} - \text{top}) \cdot \text{crop\_h}$
- Window width: $w = h \cdot A$
- Vertical origin: $y_0 = \text{top} - h \cdot \text{head\_pad}$ (typical `head_pad = 0.07` keeps helmets framed cleanly near the top without clipping).
- Horizontal center: $c_x = \text{head\_cx} + w \cdot \text{cx\_bias}$ (positive `cx_bias` shifts the crop right toward forward-held weapons: axe, crossbow, bow, sword, sling).
- Typical production tuning:
  - Compact melee (`dao_shield`, base infantry): `crop_h = 0.82–0.85`, `cx_bias = 0.03–0.07`
  - Forward-reaching ranged / axes (`crossbow`, `archer`, `convict`, `heavy_axe`): `crop_h = 0.88–1.00`, `cx_bias = 0.12–0.19`
  - Tall tower shield / spear: `crop_h = 1.22`, `cx_bias = -0.01`, `fade = 0.24`

### 3.2 Tall Polearms & Multi-Slot Top-Crop Trap
Game UIs rarely render unit cards at a single aspect ratio. Real production slots include:
- Primary bottom HUD bar (`game.html` `#unitCards`): `80×120` (`2:3`, `0.5×` of `160×240`) with bottom troop-count overlay (`~18–19px` tall).
- Secondary faction-select strip (`start.html` `.ss-uc-art`): `~80.8×76` (`object-fit: cover; object-position: center top` — crops off the **bottom 37%**!).
- Portal / encyclopedia thumbnails (`index.html` / tech armory): square or landscape top-anchored cards.

When a polearm sprite has a long vertical empty shaft (e.g. `197×480` sprite with cross-blade at `y=40..59` and helmet top at `y=168` → **`109 px` empty shaft**):
- **Option A — Head-Matched Bust (`crop_h=0.83, head_pad=0.07`)**: preserves uniform head-height across the row, sharp face/armor at `80×120`, and keeps the soldier's head safely inside `start.html`'s `80.8×76` top crop (blade tip exits top).
- **Option B — Full Weapon Tip (`crop_h=1.20, head_pad=0.39, wash_y=0.58`)**: captures the entire polearm blade, **but** shrinks the soldier to half height, pushes the head down near the bottom troop-count gradient, and causes `start.html`'s top `76px` crop to display almost only a stick!
- **Rule**: Never silently choose Option B. Always pass `--slot-crop 80.8x76:top` to `audit_unit_cards.py` and render **both** options in `make_card_bench.py --alt-framing` for explicit user approval.

### 3.3 Cavalry (`horse: true`, Explicit `head_x`, `nose_x` & Chest-Level `fade_end`)
Naive formulas using `percentile(xs, 98)` and a loose `cx = hx + 0.20*w` clip protruding horse noses on the right border whenever the mount stretches forward.

Use explicit left/right anchor targets:
1. Scan the horse-head vertical band: `[top + 0.22*H_body, top + 0.58*H_body]` and compute `horse_x = xs.max()`.
2. Guarantee rider head sits at fraction `head_x` (`0.28–0.30`, keeping `head_x >= 0.28` so helmets clear any top-left ~`17×17` unit-class badge) and horse nose sits at `<= nose_x`:
   $$w = \max\!\left(h \cdot A,\; \frac{\text{horse\_x} - \text{head\_cx}}{\max(0.35,\; \text{nose\_x} - \text{head\_x})}\right)$$
   $$h = w / A,\quad x_0 = \text{head\_cx} - w \cdot \text{head\_x},\quad y_0 = \text{top} - h \cdot \text{head\_pad}$$
3. Two proven production modes:
   - **Conservative full-mount baseline**: `crop_h = 0.78–0.82`, `head_x = 0.28–0.30`, `nose_x = 0.94–0.95`, `fade = 0.24–0.25`.
   - **Infantry-scale zoomed cavalry bust (recommended for row parity)**: `crop_h = 0.58`, `head_pad = 0.09–0.11`, `head_x = 0.28–0.29`, `nose_x = 1.02`, `fade = 0.38`, `fade_end = 0.96`. Zooms the rider and horse chest/neck/head up to match adjacent infantry bust scale, while the chest-level fade (`fade_end = 0.96`, `fade = 0.38`) dissolves hind and lower legs cleanly into the paper backing.
4. Config loader fails closed unless `0 < head_x < nose_x <= 1.05` (always verify muzzle clearance visually and via `audit_unit_cards.py` right-edge contact).

### 3.4 Vehicles, Chariots & Wide Siege Engines (`fit_w`, `use_alpha_box`, `ground`)
Bottom-aligning a wide low-slung battering ram or catapult inside a tall `2:3` vertical card leaves **`44.2%–54.2%` empty blank paper at the top** and clips ram heads when `body_mass` erodes thin beams.

When showing a complete symmetric machine:
1. Enable `use_alpha_box: true` (threshold `alpha > 80`) for siege engines so wooden ladders, catapult arms, and ram heads define the true horizontal/vertical bounds.
2. Size width from span: $w = (\text{right} - \text{left}) \cdot \text{fit\_w}$, $h = w / A$.
3. Anchor from the **top** with comfortable breathing room (`top_frac = 0.22–0.24`), clamped so the bottom never exits past `95%` of card height (`if bot - y0 > 0.95 * h: y0 = bot - 0.95 * h`). This keeps wide engines clear of the bottom troop-count bar and cuts top void from `44.2%–54.2%` down to **`22.1%–24.2%`**.
4. Reduce bottom fade (`fade = 0.10`) so wheels and operator boots stay intact.
5. Add a **soft elliptical grounding shadow** (`ground = 0.18–0.26`) centered beneath the 99th-percentile bottom contact band (`exp(-d * 1.8) * ground`), eliminating the floating-sticker illusion.

### 3.5 Normalized Fractional Crop (`crop_w_frac`, `crop_y0_frac`) & Early Dissolve (`fade_end`) — Non-Infantry Alignment Taxonomy
Whole-silhouette `fit_w` framing still shrinks large beasts, horse-drawn wagons, multi-crew artillery, and long siege engines relative to bust-framed infantry cards in the same army bar. Use direct normalized fractional framing + early vertical fade (`fade_end < 1.0`) to isolate the iconic focal silhouette at infantry-matched scale:

- **Crop box math**:
  $$x_0 = W_{\text{src}} \cdot f_{x0},\quad x_1 = W_{\text{src}} \cdot f_{x1},\quad y_0 = H_{\text{src}} \cdot f_{y0},\quad y_1 = y_0 + \frac{x_1 - x_0}{A}$$
  Values `fx0 < 0`, `fx1 > 1`, or `crop_y0_frac < 0` are legal and automatically padded with transparent canvas via `extract_crop()`. Config validation fails closed unless `crop_w_frac` has 2 finite numbers with `fx1 > fx0`.
- **Early vertical dissolve (`fade_end`)**:
  $$t(y) = \operatorname{clip}\!\left(\frac{\text{fade\_end} - y - r \cdot a_{\text{rough}}}{\max(0.05, \text{fade})},\; 0,\; 1\right)^{1.4}$$
  where $a_{\text{rough}} = 0.06$ when $\text{fade\_end} < 1.0$ (else $0.07$ when omitted/`1.0`, preserving 100% byte parity for legacy cards). Setting `fade_end < 1.0` cleanly dissolves lower legs/undercarriage before the bottom HUD troop bar.
- **Auto wash tracking & per-variant lookup**: When `crop_w_frac` is active and `wash_y` is omitted, faction wash vertically tracks the cropped subject (`clamp(cy_fig, 0.38, 0.54)`). `kind_of()` checks `sprite_id` first, then `unit_id`, then class rules, so faction-reskinned variants sharing one `unit_id` (via `sprite_id_by_faction`) can specify per-sprite `crop_w_frac` bounds.

| Non-Infantry Class | Recommended Framing Strategy | Typical Parameters |
| :--- | :--- | :--- |
| **Cavalry (bust-aligned)** | Zoom rider + horse head/neck/chest to infantry scale; clear top-left badge; hide lower/hind legs | `horse: true, crop_h: 0.58, head_pad: 0.09–0.11, head_x: 0.28–0.29, nose_x: 1.02, fade: 0.38, fade_end: 0.96` |
| **Large War Beasts (elephants / monsters)** | Tight upper bust of head, tusks/armor, handler & howdah crew; dissolve bulky legs completely | `crop_w_frac: [0.36, 1.005], crop_y0_frac: -0.10, fade: 0.22, fade_end: 0.89, ground: 0.0` |
| **Wagons / Chariots / Drawn Vehicles** | Crop strictly to the **vehicle body**; exclude draft horses & empty shafts; clean trapped white spoke pixels in source | `crop_w_frac: [-0.01, 0.49–0.50], crop_y0_frac: -0.04..-0.18, fade: 0.16–0.18, ground: 0.16–0.20` |
| **Artillery / Trebuchets / Catapults** | Crop to **core timber frame, arm & ropes** (~1.9× larger) rather than shrinking to include distant outer crew | `crop_w_frac: [0.175, 0.708], crop_y0_frac: -0.16, fade: 0.14, ground: 0.22` |
| **Battering Rams / Assault Engines** | Zoom onto **ram head, front wheel, roof & front 2 complete crew** | `crop_w_frac: [0.46–0.48, 1.01], crop_y0_frac: -0.09, fade: 0.14, ground: 0.22` |
| **Scaling Ladders / Deployable Props** | **Never use flat ground-resting idle poses**; source a **raised diagonal deploy/clash pose** and crop lower-mid rungs + bracing crew | `crop_w_frac: [0.34–0.35, 0.70–0.71], crop_y0_frac: 0.39–0.44, fade: 0.18, ground: 0.16` |

---

## 4. Continuous Single-Power-Law Stylization (`stylize_figure`)

Never apply `UnsharpMask + FIND_EDGES` to high-resolution (`2×`) linework sprites — it creates harsh digital woodcut ringing and explodes Laplacian variance across mixed-detail sprites (measured up to `15,838.7` on dense cataphract scale armor vs `219.3` on soft `1×` sprites = **`72.22×` spread**).

Instead, `build_unit_cards.py` applies a 5-stage deterministic pipeline with **zero stepped brackets**:

1. **Adaptive Single-Power-Law Softening**:
   - Measure foreground Laplacian variance `lap_fg` composited over `paper_rgb` (`alpha > 0.45`).
   - Compute continuous blur sigma:
     $$\sigma = \min\!\left(\sigma_{\max},\; \sigma_{\text{base}} \cdot \left(\frac{\max(400,\; \text{lap\_fg})}{\text{ref\_lap}}\right)^{\gamma}\right)$$
   - Blend edge-preserving `cv2.bilateralFilter(d=5, sigmaColor=bilat_sc, sigmaSpace=2.0)` with raw RGB (`bilat_mix`), then apply **premultiplied-alpha Gaussian blur** (`premul_blur`) to prevent dark/white background bleed across silhouette edges.
   - Feather alpha gently (`0.62 * alpha + 0.38 * blur(alpha)`).
2. **Large-Radius Macro 3D Clarity**:
   - `soft = clip(soft + (soft - premul_blur(soft, alpha_out, clarity_r)) * clarity_amt)` (`clarity_r = 8.5–11.0 px`) — brings out chest, shield, and horse-neck volume **without** 1 px high-frequency halo ringing.
3. **Smooth Silhouette Height-Field Relief**:
   - Blur `alpha_out` (`sigma = 11.0`), take spatial gradient `(gx, gy)`, project onto upper-left warm key-light vector `(0.65, 0.76)`. Apply gentle warm highlight (`warm_hi`) on lit bevels, cool/warm shadow (`warm_lo`) on rear bevels, and subtle perimeter wrap (`rim_wrap`).
4. **Orton-Lite Warm Bloom**:
   - Blur `soft` at `bloom_r` (`3.0–5.0 px`), tint by `bloom_tint`, blend `0.60 * glow + 0.40 * screen(soft, 0.70 * glow)` at low `bloom_mix` (`0.10–0.24`). Keeps eyes & armor readable while adding atmospheric glow.
5. **Ink Black-Point Lift & Tonal Harmony**:
   - Mild desaturation (`sat_scale = 0.93–0.98`), lift pure `#000` shadows smoothly toward warm ink (`sepia_ink`) weighted by `(1 - lum)^2.2 * ink_lift * 3.0`, plus gentle color temperature shift (`warm_shift`).

### Backing, Shadows & Surface Unification
- **Backing paper**: `paper_rgb` + deterministic CRC32 fine fiber noise + `4×` upscaled cloud mottling.
- **Faction ink wash**: ragged radial blot (`(1.15 - d - 0.35 * rough)^1.3 * wash_alpha`) anchored behind the figure's horizontal centroid.
- **Dual-layer AO shadow**: wide soft offset halo (`ao_wide`, shift `(+3, +4)`) for figure lift + tight contact shadow (`ao_tight`, shift `(+2, +3)`) for depth.
- **Surface grain & vignette**: tiny top-layer fiber/cloud pass (`paper_overlay = 0.016–0.030`) unifies pigment into the card backing, followed by soft radial portrait vignette and edge darkening (`edge > 0.82`).

### Preset Comparison Table (24-Card Real Benchmark)
| Metric | Pre-Upgrade Legacy | `S0` (Raw 2×) | `S2` (Recommended Default) |
| :--- | :---: | :---: | :---: |
| Laplacian Min (`cb_xy_archer` / `cb_xy_siege_ladder`) | `219.3` | `831.6` | `551.2` |
| Laplacian Max (`cb_xy_cataphract` / `cb_han_wagon_wall`) | `15,838.7` | `3,702.1` | `1,048.8` |
| **Sharpness Spread (`max / min`)** | **`72.22×`** | `4.45×` | **`1.90×`** |
| Siege Top Whitespace (5 cards) | `44.2%–54.2%` | — | **`22.1%–24.2%`** |
| Total Size (24 WebP @ q90) | `208.8 KiB` | — | **`189.5 KiB`** |

---

## 5. Preference Isolation Rule (Hard Boundary)

Soft volumetric bloom (`S1`–`S3`) works well **specifically** on small unit cards viewed side-by-side on a dark HUD frame because it hides 1×/2× source detail variance and adds tactile miniature depth. **Never copy this stylization** onto:
- World map tiles or strategic map tokens
- Battlefield combat action sheets (`combat/units/*`)
- HUD resource icons or seals
- City panoramas
- Character bust portraits (which stay sharp brush-ink + matte pigment)

---

## 6. Resync & Verification SOP

1. Run `gsc.py cards --preset S2 --all-presets _out/presets --metadata-out _out/meta.json`.
2. Run `gsc.py audit-cards --cards-dir ... --sprites-dir ... --units ... --before-dir ... --presets-dir _out/presets --slot-crop 80.8x76:top --sheet-out ... --macro-out ... --compare-sheet ... --presets-sheet ... --json-out _out/audit.json`.
3. Inspect contact sheets and 1:1 native macro (`160×240`) with actual vision — never rely solely on numbers.
4. Build interactive review page via `gsc.py card-bench` (include `--alt-framing` for any long-polearm trade-off).
5. Capture real in-game HUD screenshots at `1920×1080` across **every** UI slot that displays unit cards (bottom bar, faction select, armory/tech view).
6. In CI / pre-push gates, run `gsc.py cards --check` so any upstream idle sprite edit that forgets to re-run card generation fails loudly.
