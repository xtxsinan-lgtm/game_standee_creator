# Character Portrait Pre-Generation Era & Style Audit Checklist

> Fill out this table **BEFORE** running any full-roster generation batch.
> Lock **Step 1 (6 representative pilots)** first, obtain explicit visual approval, then execute **Step 2** in small batches (`--concurrency <= 2`).

- **Project / Setting**: `<game name>`
- **Era / Lore Anchor**: `<exact year / period / world-building anchor>`
- **Baseline Commit / Tag**: `<git short sha>`
- **Master Style Reference Images** (list 2–4 clean, non-anachronistic assets):
  - `<path/to/ref_1.webp>`
  - `<path/to/ref_2.webp>`
- **Excluded / Toxic Legacy References** (never feed into img2img):
  - `<path/to/deprecated_or_anachronistic_ref>`

---

## 1. Summary Triage Matrix

| Grade | Count | Share | Definition | Step 2 Action | Step 1 Pilots Included |
| :---: | :---: | :---: | :--- | :--- | :--- |
| **A (Severe)** | `0` | `0%` | Major anachronism, wrong culture/faction trope, or fantasy/opera gear that contradicts era anchor | Full redraw from corrected spec | `char_...` |
| **B (Moderate)** | `0` | `0%` | Localized issue (helmet construction, collar lapel, belt clasp, weapon silhouette, or forbidden spec keyword) | Fix spec + redraw / constrained edit | `char_...` |
| **C (Style-only)** | `0` | `0%` | Costume & props are accurate; only linework/shading/backdrop drifts from master style | Evaluate img2img touch-up vs full redraw | `char_...` |
| **Total** | `0` | `100%` | Faction split: `<A: n / B: n / C: n>` | — | `6 pilots` |

---

## 2. Spec Linter & Metadata Pre-Flight

- [ ] `python3 gsc.py lint-portraits --spec <spec.json> --check-sorted` exited `0` (zero duplicate keys, zero forbidden terms)
- [ ] Cross-checked against authoritative game roster (`--roster <roster.json>`); note any role/faction drift below:
  - Example: `char_example`: roster `role="army"` vs spec `role="scout"`
- [ ] Verified visually similar names / IDs are not confused (e.g. two characters with similar romanizations)
- [ ] Verified collar / lapel direction conventions (if applicable: e.g. right-over-left vs left-over-right vs open lapel)
- [ ] Checked `style_anchor` positive clauses do NOT contain unintended style-drift triggers (e.g. `ligne-claire`, `cel-shading`, `glossy`, `dark vector outlines`)
- [ ] Verified `bg_variants` keeps the **upper top border completely clean & empty** (so `extend_top_backdrop` never clips a dark motif flat at `y=0`)

---

## 3. Quick Problem Index (Grades A + B Only)

- **Grade A (`0`)**: `<id (short reason)>, ...`
- **Grade B (`0`)**: `<id (short reason)>, ...`

---

## 4. Full Per-Character Audit Table

> Group by faction. Reference contact sheet(s): `<audit_sheet_part1.jpg>`, `<audit_sheet_part2.jpg>`.

### Faction 1: `<Name>` (`0` characters)

| # | ID | Name (Title) | Role | Grade | Verified Image & Spec Issues | Corrected Era/Lore Spec & Reference | Step 2 Plan |
| :-: | :--- | :--- | :---: | :-: | :--- | :--- | :--- |
| 01 | `char_...` | `<Name>` | `army` | **A** | `<exact issue + forbidden term hit>` | `<authentic silhouette, material, prop>` | Full redraw |
| 02 | `char_...` | `<Name>` | `envoy` | **B** | `<localized issue>` | `<targeted fix>` | Spec fix + redraw |
| 03 | `char_...` | `<Name>` | `scout` | **C** | Style-only (uniform digital outline) | Keep likeness & attire; apply master brushwork | Img2img / light repaint |

---

## 5. Step 2 Batch Execution Plan (After Pilot Approval)

1. **Batch 2A — Remaining Grade A (`0`)**: `<ids...>` (eliminate all severe defects first)
2. **Batch 2B — Faction 1 remaining (`0`)**: `<ids...>`
3. **Batch 2C — Faction 2 remaining (`0`)**: `<ids...>`
4. **Batch 2D — Faction 3 remaining (`0`)**: `<ids...>`

### Per-Batch Sign-Off Gate
- [ ] Raw originals backed up with metadata preserved (`cp -p` / `shutil.copy2`) before overwriting
- [ ] Measured `eye_y` & `face_size` updated in `spec.json` (`solve_framing` / `--auto-frame`)
- [ ] `python3 gsc.py audit-portraits --spec <spec.json> --portraits-dir <out/> --sheet-out <rulers.jpg>` **100% PASS** (`eye_span <= 0.020`, `face_ratio <= 1.42x`, zero seam jump / clipped clouds / alpha leaks)
- [ ] Reviewed Spacebar A/B flip + horizontal ruler HTML bench (`gsc.py portrait-bench`) and 1:1 native pixel crops
- [ ] Verified in-game HUD portrait slots (smallest frame, e.g. `48×62`, `object-position: center 14%`)
