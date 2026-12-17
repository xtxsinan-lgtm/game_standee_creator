# CODEMAP.md — `game_standee_creator` (≤100 lines)

> **Single Source of Truth (SSOT)**: All authoritative scripts, references, example configs, and templates live inside `skills/game-standee-creator/` so the skill works 100% standalone when symlinked or copied into any repository or `~/.gemini/config/skills/`. Root `gsc.py` is a zero-duplication thin dispatcher.

## 1. Root Entrypoints & Packaging
- [`README.md`](README.md) — Bilingual (CN/EN) overview, quickstart, CLI command table, and sibling-repo boundary matrix.
- [`LICENSE`](LICENSE) — MIT license.
- [`pyproject.toml`](pyproject.toml) / [`requirements.txt`](requirements.txt) — Python 3.9+ runtime (`pillow`, `numpy`, `opencv-python-headless`; optional `google-genai`).
- [`gsc.py`](gsc.py) — Thin CLI router (`list`, `install`, `cards`, `audit-cards`, `card-bench`, `lint-portraits`, `portraits`, `audit-portraits`, `portrait-bench`).
- [`install.py`](install.py) — Self-contained skill installer supporting symlink (default), `--copy`, `--target <repo>`, `--skills-dir <dir>`, `--global`, `--uninstall`, `--verify`, `--force`, `--dry-run`, `--list`.

## 2. Self-Contained Agent Skill (`skills/game-standee-creator/`)
- [`SKILL.md`](skills/game-standee-creator/SKILL.md) — Core Agent Skill runbook (≤350 lines) covering Track A (Unit Cards) and Track B (Character Portraits / Standees).

### References (`references/`)
- [`unit_cards_playbook.md`](skills/game-standee-creator/references/unit_cards_playbook.md) — SSOT & eye-level `card_sources/` decoupling, category `FRAMING` math, `crop_w_frac`/`crop_y0_frac`/`fade_end` non-infantry framing taxonomy, top-aligned multi-slot crop trap, continuous single-power-law `S0–S3` pipeline, sharpness convergence, and preference isolation.
- [`character_portraits_playbook.md`](skills/game-standee-creator/references/character_portraits_playbook.md) — Two-step 6-pilot workflow, spec modeling & linting, pluggable generation with 429 backoff, opaque seamless top extension & cutout keying, eye-line/face-size registration, and multi-slot CSS integration.
- [`pitfalls_and_rework_lessons.md`](skills/game-standee-creator/references/pitfalls_and_rework_lessons.md) — Verified production rework ledger (11 unit card pitfalls + 8 character portrait pitfalls) with real measured metrics.

### Scripts (`scripts/`)
- [`_io_utils.py`](skills/game-standee-creator/scripts/_io_utils.py) — Atomic `.tmp.<pid>` byte/text/image saves, duplicate-rejecting & sorted JSON I/O, SHA-256/CRC32 deterministic seeds, RGB/size parsers, `smoothstep`, Laplacian variance, relative URL & CJK font loaders.
- [`build_unit_cards.py`](skills/game-standee-creator/scripts/build_unit_cards.py) — Config-driven unit card generator: `body_mass` opening, per-sprite/unit/class framing (`infantry`/`cavalry`/`beast`/`chariot`/`siege`, `crop_w_frac`/`crop_y0_frac`/`fade_end`), `S0–S3` + custom presets, `stylize_figure` continuous power-law softening, bilateral + premul Gaussian + clarity + relief + Orton-lite bloom + dual AO + grounding shadow, `--all-presets`, and `--check` SHA-256 verification.
- [`audit_unit_cards.py`](skills/game-standee-creator/scripts/audit_unit_cards.py) — QA gate & contact-sheet builder: source idle MAE/mtime lag detection, Laplacian sharpness distribution (`min/med/max/ratio`), top blank %, border clip probe, secondary UI slot crop simulation, grouped/compare/presets/1:1-macro sheets, JSON & Markdown reports.
- [`lint_portrait_spec.py`](skills/game-standee-creator/scripts/lint_portrait_spec.py) — Spec validator: duplicate-key rejection, sorted-key check, required fields, `framing` validation, roster metadata drift check, negation-aware era/style forbidden-term scanner, and deterministic cross-faction `N`-pilot sampler.
- [`process_portraits.py`](skills/game-standee-creator/scripts/process_portraits.py) — Portrait processor & optional generator: deterministic prompt builder, pluggable Gemini API backend (`GEMINI_API_KEY`, 429 exponential backoff, `--resume`), chroma (`magenta`/`green`) & exterior-flood (`border`) cutout keying with neutral/white-collar protection + near-component rescue + despill, seamless OpenCV-only `extend_top_backdrop` & `heal_backdrop_polygon`, closed-form `solve_framing` / `apply_framing`, multi-size export, sorted `manifest.json`.
- [`audit_portraits.py`](skills/game-standee-creator/scripts/audit_portraits.py) — Quantitative portrait QA gate: `eye_span`, `face_ratio`, scale & crop bounds, opaque bottom torso / top backdrop / top-pad seam jump & flat-clipped motif columns, cutout 4-corner alpha leak / headroom / border chroma spill, determinism check, horizontal ruler contact sheet.
- [`audit_expressions.py`](skills/game-standee-creator/scripts/audit_expressions.py) — VN/RPG expression-pack consistency auditor (outside-face MAE freeze vs facial ROI change), circular/hex/bottom-30% VN dialogue safe-zone check, and WCAG silhouette luminance contrast check.
- [`make_card_bench.py`](skills/game-standee-creator/scripts/make_card_bench.py) — Standalone zero-dependency HTML5 multi-preset (`S0–S3`) unit card A/B bench with `0.5×`/`1×`/slot-crop scales, HUD chrome toggle, dual-composition spotlight, and JSON/Markdown verdict export.
- [`make_portrait_bench.py`](skills/game-standee-creator/scripts/make_portrait_bench.py) — Standalone zero-dependency HTML5 portrait A/B bench with hold-Spacebar instant flip, split view, horizontal headroom/eye/chin + custom Y slider rulers, checkerboard & small HUD slot preview, and JSON/Markdown verdict export.

### Examples & Templates
- [`examples/unit_cards_config.historical_ink.json`](skills/game-standee-creator/examples/unit_cards_config.historical_ink.json) — Sorted JSON preset for warm silk/rice-paper mineral-ink cards (5 framing classes + `S0–S3`).
- [`examples/unit_cards_config.generic.json`](skills/game-standee-creator/examples/unit_cards_config.generic.json) — Sorted JSON neutral slate template for fantasy/sci-fi/realistic games.
- [`examples/portraits_spec.example.json`](skills/game-standee-creator/examples/portraits_spec.example.json) — Sorted JSON portrait spec with `framing_targets`, layout rotation, and `forbidden_terms` rules.
- [`templates/era_audit_checklist.md`](skills/game-standee-creator/templates/era_audit_checklist.md) — Pre-generation per-character Grade A/B/C era audit Markdown template.

## 3. Automated Verification
- [`tests/test_standee_pipeline.py`](tests/test_standee_pipeline.py) — Fully offline synthetic PIL/NumPy end-to-end `unittest` suite covering all 7 CLI commands, determinism, fail-closed errors, sharpness convergence, cavalry nose safety, siege whitespace drop, MAE desync, cutout keying, seam/cloud healing, forbidden-term lint, HTML bench XSS/JS-syntax, and `install.py`.
- [`tests/test_unit_card_framing.py`](tests/test_unit_card_framing.py) — Behavioral `pytest` / `unittest` suite verifying non-default `crop_w_frac`, `crop_y0_frac`, `fade_end`, zoomed cavalry bust (`nose_x <= 1.05`, chest-level fade), per-`sprite_id` framing resolution, backwards-compatibility byte parity, and fail-closed framing validation.
