# Game Standee Creator (`game-standee-creator`)

**题材无关的 2D 游戏静态立牌资产制作 Agent Skill 与确定性工具集** — 专注 **兵牌（Unit Cards）** 与 **武将 / 人物半身立绘（Character Portraits / Standees）**，从一线实战（24 张 SSOT 兵牌全量重制 + 48 员人物立绘考据统一与零误差眼线对齐）完整提炼。

A theme-agnostic **AI Agent Skill + deterministic Python CLI + zero-dependency HTML5 review benches** for producing crisp, cohesive **static 2D unit cards** and **character bust portraits / standees** (both opaque framed cards and transparent RGBA cutouts).

---

## Why This Toolkit Works / 核心解决的返工痛点

| Real-World Failure Mode / 常见返工问题 | Solution in `game-standee-creator` / 本仓根治方案 |
| :--- | :--- |
| Unit cards diverge from updated combat sprites (wrong weapon/shield/handedness or stale worktree cut) | **SSOT derivation** directly from shipped `idle` sprites + `audit-cards` MAE & mtime lag gate + `--check` byte-exact SHA-256 verification |
| Extreme sharpness split across cards (e.g. `72.22×` Laplacian ratio) & woodcut ringing from `UnsharpMask + FIND_EDGES` | **Continuous single-power-law adaptive softness (`S0–S3`)**: `cv2.bilateralFilter` + premultiplied Gaussian + macro 3D clarity + silhouette relief + Orton-lite bloom + dual AO (`72.22× → 1.90×`) |
| Clipped cavalry horse noses; wide siege engines floating beneath `44%–54%` empty top void | Explicit cavalry `(head_x, nose_x)` constraint (`nose_x < 1.0`) + siege `use_alpha_box` centering & soft elliptical grounding shadow (`54.2% → 22.1%–24.2%`) |
| Tall polearm cards shrink to an empty stick inside top-aligned secondary UI slots (`80.8×76 center top`) | `--slot-crop` simulation in `audit-cards` & dual-composition spotlight in `card-bench` |
| Blindly generating 40–60 portraits burns quota on era anachronisms & style-drift tokens (`ligne-claire`, `cel-shading`) | **Two-Step workflow** (6 cross-faction pilots → batched full run `<=2` concurrency) + `lint-portraits` negation-aware forbidden-term & roster-drift linter |
| Tall crowns/helmets vs bare heads make eye-lines bounce (`0.230` span, `~92px/400px`) | Closed-form **`solve_framing` / `apply_framing`** eye-line & face-height registration + seamless deterministic **top-backdrop extension** (`eye_span → 0.0000`, `face_ratio → 1.09×`) |
| Flat-clipped dark cloud motifs exposed when extending top headroom | Clean top-border prompt clause + feathered polygon patch (`heal_top_poly`) + automated seam jump & clipped-column gate |
| Chroma/border keying eats white collars, light beards & feather tips or leaves pink/green halos | Neutral/luminance guard (`magenta`/`green`) + exterior-only `border` flood keying + near-component rescue + linear color unmixing & premultiplied LANCZOS resize |

---

## Division With Sibling Toolkits / 与兄弟仓库分工

| Repository / Skill | Primary Asset Domain | Motion / Output |
| :--- | :--- | :--- |
| **`game_standee_creator`** (`game-standee-creator`) | **Unit cards (兵牌) & Character bust portraits / standees (武将立绘)** | **Static** opaque cards & transparent RGBA cutouts + alignment/softness gates |
| `game_sprite_animation_creator` | Map tokens, combat action sheets, camp morphs, wheeled vehicles | **Animated** multi-frame sprite strips & V3 8-clip state machines |
| `game_map_creator` | Multi-LOD `z0–z3` hand-painted strategic world maps & city patches | **Terrain** WebP tile pyramids & Canvas 2D runtime |
| `game_preview_tools` | Cross-domain preview gate, no-cache HTTP/206 server, audio & 2.5D warp | **Inspection** workflow, audio LUFS & perspective tuners |

---

## Quickstart / 快速上手

### 1. Install Dependencies (Python 3.9+)

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# Optional: enable live Gemini API generation in `gsc.py portraits --generate`
# pip install google-genai
```

### 2. Install as an Agent Skill

```sh
# Preview without touching disk
python3 install.py --dry-run

# Default: symlink globally into ~/.gemini/config/skills/game-standee-creator
python3 install.py

# Copy self-contained skill into any target game repository (.agents/skills/)
python3 install.py --target /path/to/your-game --copy

# Verify or uninstall cleanly (never touches sibling skills)
python3 install.py --verify
python3 install.py --uninstall
```

### 3. Run Offline End-to-End Tests

Zero network calls — uses procedurally synthesized PIL/NumPy sprites and portraits:

```sh
python3 -m unittest discover -s tests -v
```

---

## CLI Command Reference (`gsc.py`)

Every subcommand supports `-h` / `--help` and delegates straight to the self-contained scripts inside [`skills/game-standee-creator/scripts/`](skills/game-standee-creator/scripts/).

| Command | Script | Purpose |
| :--- | :--- | :--- |
| `gsc.py list` | `install.py --list` | List bundled skill summary, references, scripts, examples, and templates |
| `gsc.py install` | `install.py` | Symlink, copy, verify, or uninstall the Agent Skill |
| `gsc.py cards` | `build_unit_cards.py` | Build deterministic unit cards (`S0–S3` or custom presets), `--all-presets`, contact sheet & `--check` SHA-256 gate |
| `gsc.py audit-cards` | `audit_unit_cards.py` | Check sprite sync MAE/mtime, Laplacian sharpness ratio, top whitespace %, edge clip, secondary slot crops & sheets |
| `gsc.py card-bench` | `make_card_bench.py` | Generate standalone HTML5 multi-preset (`S0–S3`) A/B review bench with verdict JSON/Markdown export |
| `gsc.py lint-portraits` | `lint_portrait_spec.py` | Validate portrait spec schema, duplicate/sorted keys, roster drift, era/style forbidden terms & sample `N` diverse pilots |
| `gsc.py portraits` | `process_portraits.py` | Build prompts, optional Gemini API gen (`GEMINI_API_KEY`, 429 backoff), chroma/border cutout, eye-line frame, multi-size export & `manifest.json` |
| `gsc.py audit-portraits` | `audit_portraits.py` | Run eye-line span, face-size ratio, bottom torso, top-pad seam/clipped-cloud or RGBA alpha/spill gate & ruler contact sheet |
| `gsc.py portrait-bench` | `make_portrait_bench.py` | Generate standalone HTML5 Spacebar A/B instant-flip + horizontal headroom/eye/chin ruler bench |

### Example Usage

```sh
# Unit Cards (Track A)
python3 gsc.py cards \
  --config skills/game-standee-creator/examples/unit_cards_config.historical_ink.json \
  --units data/units.json --sprites-dir art/combat/idle --out-dir out/cards \
  --preset S2 --all-presets out/presets --metadata-out out/meta.json

python3 gsc.py audit-cards \
  --config skills/game-standee-creator/examples/unit_cards_config.historical_ink.json \
  --cards-dir out/cards --sprites-dir art/combat/idle --units data/units.json \
  --slot-crop 80.8x76:top --json-out out/audit_cards.json --sheet-out out/sheet.jpg

python3 gsc.py card-bench \
  --cards-dir out/cards --presets-dir out/presets \
  --report out/audit_cards.json --out out/card_bench.html

# Character Portraits / Standees (Track B)
python3 gsc.py lint-portraits \
  --spec skills/game-standee-creator/examples/portraits_spec.example.json \
  --check-sorted --sample-pilot 6

python3 gsc.py portraits \
  --spec portraits_spec.json --raw-dir raw/ --out-dir out/portraits \
  --size 300x400 --extra-sizes 150x200 --auto-frame \
  --write-framing-spec out/spec.aligned.json

python3 gsc.py audit-portraits \
  --spec out/spec.aligned.json --portraits-dir out/portraits \
  --sheet-out out/rulers.jpg --json-out out/audit_portraits.json

python3 gsc.py portrait-bench \
  --after-dir out/portraits --spec out/spec.aligned.json \
  --report out/audit_portraits.json --out out/portrait_bench.html
```

---

## Repository Layout

See [`CODEMAP.md`](CODEMAP.md) for the full module map. All configuration examples (`examples/*.json`) keep deterministically sorted keys and zero proprietary game artwork or credentials.

## License

[MIT](LICENSE)
