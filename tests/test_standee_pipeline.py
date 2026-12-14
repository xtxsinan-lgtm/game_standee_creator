#!/usr/bin/env python3
"""Fully offline end-to-end verification suite for `game_standee_creator`.

Uses procedurally generated synthetic PIL/NumPy sprites and portraits — zero
network calls, zero proprietary assets, zero leftover temp files.
"""
from __future__ import annotations

import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parent.parent
GSC = REPO_ROOT / "gsc.py"
INSTALL = REPO_ROOT / "install.py"
SKILL_DIR = REPO_ROOT / "skills" / "game-standee-creator"
SCRIPTS_DIR = SKILL_DIR / "scripts"
EXAMPLES_DIR = SKILL_DIR / "examples"

sys.path.insert(0, str(SCRIPTS_DIR))

from _io_utils import json_unsorted_paths, laplacian_variance, load_json, save_json_sorted, sha256_file  # noqa: E402
from audit_unit_cards import estimate_top_blank_pct, simulate_slot_coverage  # noqa: E402
from build_unit_cards import load_card_config, make_card  # noqa: E402
from process_portraits import cutout_portrait, solve_framing  # noqa: E402

JSC_CANDIDATES = (
    "/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc",
    shutil.which("jsc") or "",
)


def run_cli(script: Path, *args: str, env_override: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    if env_override:
        for k, v in env_override.items():
            if v == "":
                env.pop(k, None)
            else:
                env[k] = v
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )


def _make_infantry_sprite(dense: bool = False) -> Image.Image:
    im = Image.new("RGBA", (240, 420), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    # Head + helmet
    d.ellipse([90, 80, 146, 138], fill=(196, 152, 120, 255), outline=(45, 34, 24, 255), width=2)
    d.pieslice([86, 66, 150, 118], 180, 360, fill=(76, 82, 86, 255), outline=(32, 24, 18, 255), width=2)
    # Torso & lower robe
    d.rectangle([74, 138, 164, 300], fill=(138, 64, 48, 255), outline=(38, 28, 20, 255), width=2)
    d.rectangle([82, 300, 112, 390], fill=(58, 48, 40, 255))
    d.rectangle([126, 300, 156, 390], fill=(58, 48, 40, 255))
    # Forward shield
    d.rounded_rectangle([144, 154, 194, 280], radius=8, fill=(116, 94, 66, 255), outline=(40, 30, 22, 255), width=2)
    if dense:
        # Realistic high-detail iron lamellar scale lines (high S0 variance, converges cleanly under S2)
        arr = np.asarray(im).copy()
        for y in range(142, 296, 3):
            for x in range(78, 160, 3):
                c = (32, 28, 24, 255) if ((x + y) % 2 == 0) else (164, 158, 148, 255)
                arr[y: y + 2, x: x + 2] = c
        im = Image.fromarray(arr)
    else:
        # Subtle cloth fold lines on smooth tunic
        for y in (176, 212, 248):
            d.line([(80, y), (156, y + 6)], fill=(78, 38, 28, 255), width=2)
    return im


def _make_polearm_sprite() -> Image.Image:
    im = Image.new("RGBA", (200, 480), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    # Soldier helmet at y=168 (109px empty vertical shaft below cross-blade y=40..59)
    d.ellipse([72, 168, 124, 222], fill=(192, 148, 116, 255), outline=(36, 26, 18, 255), width=2)
    d.rectangle([58, 222, 138, 376], fill=(142, 62, 44, 255), outline=(34, 24, 18, 255), width=2)
    d.rectangle([68, 376, 94, 456], fill=(52, 42, 34, 255))
    d.rectangle([104, 376, 130, 456], fill=(52, 42, 34, 255))
    # Thin 3px vertical wooden shaft eroded by ks=11 opening
    d.rectangle([136, 42, 139, 448], fill=(110, 76, 46, 255))
    # Wide detached halberd cross-blade island at y=40..59
    d.rectangle([126, 40, 164, 59], fill=(80, 86, 92, 255))
    return im


def _make_cavalry_sprite() -> Image.Image:
    im = Image.new("RGBA", (420, 380), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    # Rider head & torso (left-center) with consistent brush ink outlines
    d.ellipse([122, 56, 168, 102], fill=(198, 154, 120, 255), outline=(40, 28, 20, 255), width=2)
    d.rectangle([112, 102, 178, 198], fill=(156, 68, 48, 255), outline=(40, 28, 20, 255), width=2)
    # Horse barrel & legs
    d.rounded_rectangle([72, 178, 294, 268], radius=24, fill=(118, 78, 48, 255), outline=(38, 26, 18, 255), width=2)
    for lx in (90, 126, 232, 266):
        d.rectangle([lx, 260, lx + 20, 356], fill=(92, 58, 36, 255), outline=(38, 26, 18, 255), width=2)
    # Forward neck & protruding muzzle reaching x=382 (bright distinct nose marker)
    d.polygon([(254, 198), (308, 118), (344, 132), (294, 224)], fill=(118, 78, 48, 255), outline=(38, 26, 18, 255))
    d.polygon([(308, 118), (382, 146), (376, 174), (318, 158)], fill=(118, 78, 48, 255), outline=(38, 26, 18, 255))
    d.ellipse([362, 148, 384, 172], fill=(32, 196, 220, 255))  # distinct cyan nose probe
    return im


def _make_siege_ram_sprite() -> Image.Image:
    im = Image.new("RGBA", (480, 220), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    # Wide low-slung timber frame with realistic plank/rafter seams + iron ram head + spoked wheels
    d.rectangle([58, 92, 392, 174], fill=(158, 122, 82, 255), outline=(34, 24, 16, 255), width=3)
    for py in range(102, 174, 10):
        d.line([(60, py), (390, py)], fill=(36, 26, 18, 255), width=2)
    for px in range(74, 390, 18):
        d.line([(px, 92), (px, 174)], fill=(38, 28, 18, 255), width=2)
    d.polygon([(48, 92), (225, 58), (402, 92)], fill=(124, 92, 58, 255), outline=(30, 22, 14, 255))
    for rx in range(90, 370, 22):
        d.line([(rx, 92), (225, 60)], fill=(34, 24, 16, 255), width=2)
    # Protruding iron ram beam & head on right
    d.rectangle([386, 128, 456, 146], fill=(64, 68, 74, 255), outline=(28, 24, 20, 255), width=2)
    d.ellipse([444, 120, 470, 154], fill=(52, 56, 62, 255), outline=(24, 20, 16, 255), width=2)
    for wx in (96, 184, 286, 358):
        d.ellipse([wx - 22, 162, wx + 22, 206], fill=(74, 52, 34, 255), outline=(30, 20, 12, 255), width=2)
        d.line([(wx - 20, 184), (wx + 20, 184)], fill=(34, 24, 16, 255), width=2)
        d.line([(wx, 164), (wx, 204)], fill=(34, 24, 16, 255), width=2)
    return im


def _make_opaque_portrait(
    w: int,
    h: int,
    eye_y_frac: float,
    face_h_frac: float,
    *,
    silk: tuple[int, int, int] = (218, 194, 148),
    top_cloud: bool = False,
    seed: int = 1,
) -> Image.Image:
    rng = np.random.default_rng(seed)
    base = np.broadcast_to(np.array(silk, dtype=np.float32), (h, w, 3)).copy()
    base += rng.normal(0.0, 2.0, (h, w, 3)).astype(np.float32)
    im = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im)
    if top_cloud:
        # Dark ink cloud clipped flat against y=0 border
        d.rectangle([int(w * 0.28), 0, int(w * 0.56), int(h * 0.08)], fill=(48, 36, 26))
    ey = eye_y_frac * h
    fh = face_h_frac * h
    fw = fh * 0.78
    cx = w * 0.5
    top_face = ey - fh * 0.42
    bot_face = top_face + fh
    # Shoulders & torso reaching cleanly to bottom border
    d.polygon(
        [(cx - fw * 2.1, h), (cx - fw * 1.45, bot_face + fh * 0.2), (cx + fw * 1.45, bot_face + fh * 0.2), (cx + fw * 2.1, h)],
        fill=(112, 62, 44),
    )
    # Face oval + eyes + headgear
    d.ellipse([cx - fw * 0.5, top_face, cx + fw * 0.5, bot_face], fill=(208, 168, 134), outline=(58, 43, 31), width=2)
    d.rectangle([cx - fw * 0.28, ey - 2, cx - fw * 0.12, ey + 2], fill=(42, 30, 22))
    d.rectangle([cx + fw * 0.12, ey - 2, cx + fw * 0.28, ey + 2], fill=(42, 30, 22))
    d.pieslice([cx - fw * 0.62, top_face - fh * 0.45, cx + fw * 0.62, top_face + fh * 0.25], 180, 360, fill=(68, 72, 76))
    return im


def _make_chroma_portrait(bg_rgb: tuple[int, int, int]) -> Image.Image:
    im = Image.new("RGB", (240, 320), bg_rgb)
    d = ImageDraw.Draw(im)
    # Dark outer robe reaching bottom edge (with high collar rim enclosing interior white garment)
    d.polygon([(36, 320), (62, 166), (178, 166), (204, 320)], fill=(72, 48, 38))
    d.rectangle([94, 152, 146, 174], fill=(192, 152, 122))  # neck connecting face to shoulders
    # Pure white inner collar (MUST NOT be eroded even against pale off-white backdrop!)
    d.polygon([(98, 172), (120, 222), (142, 172)], fill=(248, 248, 248))
    # Face + light silver-gray beard (MUST NOT be eroded!)
    d.ellipse([90, 96, 150, 168], fill=(204, 164, 132))
    d.polygon([(98, 142), (120, 184), (142, 142)], fill=(214, 214, 214))
    # Helmet
    d.pieslice([84, 62, 156, 122], 180, 360, fill=(64, 70, 76))
    # Small detached feather tip near helmet (within rescue radius = 18px)
    d.ellipse([115, 48, 125, 58], fill=(182, 72, 54))
    # Distant isolated speckle in top-left corner (MUST be dropped!)
    d.rectangle([16, 16, 20, 20], fill=(92, 82, 74))
    return im


class TestStandeePipeline(unittest.TestCase):
    def test_01_repo_hygiene_and_examples(self) -> None:
        skill_md = SKILL_DIR / "SKILL.md"
        self.assertTrue(skill_md.is_file())
        lines = skill_md.read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(len(lines), 350, f"SKILL.md too long: {len(lines)} lines")
        self.assertEqual(lines[0].strip(), "---")
        self.assertIn("name: game-standee-creator", "\n".join(lines[:15]))

        py_files = sorted(p for p in REPO_ROOT.rglob("*.py") if "__pycache__" not in p.parts)
        self.assertGreaterEqual(len(py_files), 11)
        for pf in py_files:
            py_compile.compile(str(pf), doraise=True)
            n_lines = len(pf.read_text(encoding="utf-8").splitlines())
            self.assertLess(n_lines, 800, f"{pf.relative_to(REPO_ROOT)} has {n_lines} lines (>= 800)")

        for jf in sorted(EXAMPLES_DIR.glob("*.json")):
            data = load_json(jf, reject_duplicates=True)
            self.assertEqual(json_unsorted_paths(data), [], f"Unsorted keys in {jf.name}")

        load_card_config(EXAMPLES_DIR / "unit_cards_config.historical_ink.json")
        load_card_config(EXAMPLES_DIR / "unit_cards_config.generic.json")

        r = run_cli(GSC, "lint-portraits", "--spec", str(EXAMPLES_DIR / "portraits_spec.example.json"), "--check-sorted")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_02_cli_help_and_unknown_command(self) -> None:
        for cmd in ("--help", "list"):
            r = run_cli(GSC, cmd)
            self.assertEqual(r.returncode, 0, f"{cmd}: {r.stderr}")
        for sub in ("cards", "audit-cards", "card-bench", "lint-portraits", "portraits", "audit-portraits", "portrait-bench", "install"):
            r = run_cli(GSC, sub, "--help")
            self.assertEqual(r.returncode, 0, f"{sub} --help: {r.stderr}")
        bad = run_cli(GSC, "definitely-not-a-command")
        self.assertEqual(bad.returncode, 2)

    def test_03_unit_cards_e2e_sharpness_nose_siege_audit_and_bench(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            spr_dir = root / "sprites"
            spr_dir.mkdir()
            _make_infantry_sprite(dense=False).save(spr_dir / "spr_inf_smooth_idle.png")
            _make_infantry_sprite(dense=True).save(spr_dir / "spr_inf_dense_idle.png")
            _make_polearm_sprite().save(spr_dir / "spr_polearm_idle.png")
            _make_cavalry_sprite().save(spr_dir / "spr_cavalry_idle.png")
            _make_siege_ram_sprite().save(spr_dir / "spr_siege_ram_idle.png")

            units = {
                "cavalry_guard": {"faction": "nomad", "horses": 1, "kind": "cavalry", "name": "Steppe Lancer", "sprite_id": "spr_cavalry"},
                "inf_dense": {"faction": "empire", "kind": "infantry", "name": "Iron Lamellar", "sprite_id": "spr_inf_dense"},
                "inf_smooth": {"faction": "oasis", "kind": "infantry", "name": "Light <script>alert(1)</script> Foot", "sprite_id": "spr_inf_smooth"},
                "polearm_infantry": {"faction": "empire", "kind": "infantry", "name": "Tall Halberd", "sprite_id": "spr_polearm"},
                "siege_ram": {"faction": "empire", "is_machine": True, "kind": "siege", "name": "Battering Ram", "sprite_id": "spr_siege_ram"},
            }
            units_json = root / "units.json"
            save_json_sorted(units, units_json)
            cfg_path = EXAMPLES_DIR / "unit_cards_config.historical_ink.json"

            out_dir = root / "cards"
            presets_dir = root / "presets"
            meta_json = root / "meta.json"
            sheet_jpg = root / "sheet.jpg"

            r = run_cli(
                GSC, "cards",
                "--config", str(cfg_path),
                "--units", str(units_json),
                "--sprites-dir", str(spr_dir),
                "--out-dir", str(out_dir),
                "--preset", "S2",
                "--all-presets", str(presets_dir),
                "--sheet", str(sheet_jpg),
                "--metadata-out", str(meta_json),
            )
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertTrue(sheet_jpg.is_file())
            self.assertTrue(meta_json.is_file())
            for p in ("S0", "S1", "S2", "S3"):
                self.assertTrue((presets_dir / p / "spr_inf_dense.webp").is_file())

            # SHA-256 --check passes before tamper, fails on tamper, matches after rebuild
            chk_ok = run_cli(
                GSC, "cards", "--config", str(cfg_path), "--units", str(units_json),
                "--sprites-dir", str(spr_dir), "--out-dir", str(out_dir), "--preset", "S2", "--check",
            )
            self.assertEqual(chk_ok.returncode, 0, chk_ok.stderr + chk_ok.stdout)

            target_card = out_dir / "spr_inf_smooth.webp"
            orig_hash = sha256_file(target_card)
            target_card.write_bytes(target_card.read_bytes() + b"\x00")
            chk_bad = run_cli(
                GSC, "cards", "--config", str(cfg_path), "--units", str(units_json),
                "--sprites-dir", str(spr_dir), "--out-dir", str(out_dir), "--preset", "S2", "--check",
            )
            self.assertNotEqual(chk_bad.returncode, 0)

            rebuild = run_cli(
                GSC, "cards", "--config", str(cfg_path), "--units", str(units_json),
                "--sprites-dir", str(spr_dir), "--out-dir", str(out_dir), "--preset", "S2", "inf_smooth",
            )
            self.assertEqual(rebuild.returncode, 0, rebuild.stderr)
            self.assertEqual(sha256_file(target_card), orig_hash)

            # Fail-closed CLI assertions
            self.assertNotEqual(run_cli(GSC, "cards", "--units", str(units_json), "--sprites-dir", str(spr_dir), "--out-dir", str(out_dir), "no_such_unit").returncode, 0)
            self.assertNotEqual(run_cli(GSC, "cards", "--units", str(units_json), "--sprites-dir", str(spr_dir), "--out-dir", str(out_dir), "--preset", "S99").returncode, 0)

            # Sharpness spread convergence: S2 ratio strictly below S0 ratio
            s0_dense = laplacian_variance(np.asarray(Image.open(presets_dir / "S0" / "spr_inf_dense.webp").convert("RGB")))
            s0_smooth = laplacian_variance(np.asarray(Image.open(presets_dir / "S0" / "spr_inf_smooth.webp").convert("RGB")))
            s2_dense = laplacian_variance(np.asarray(Image.open(presets_dir / "S2" / "spr_inf_dense.webp").convert("RGB")))
            s2_smooth = laplacian_variance(np.asarray(Image.open(presets_dir / "S2" / "spr_inf_smooth.webp").convert("RGB")))
            self.assertGreater(s0_dense / s0_smooth, 1.5)
            self.assertLess(s2_dense / s2_smooth, (s0_dense / s0_smooth) * 0.70)

            # Cavalry horse nose zero clipping (cyan marker remains visible inside right half, away from border)
            cav_arr = np.asarray(Image.open(presets_dir / "S0" / "spr_cavalry.webp").convert("RGB"), dtype=np.float32)
            cyan = (cav_arr[..., 2] - cav_arr[..., 0] > 70) & (cav_arr[..., 1] - cav_arr[..., 0] > 60)
            cy, cx = np.where(cyan)
            self.assertGreater(len(cx), 5, "Cavalry horse nose marker missing/clipped!")
            self.assertLess(int(cx.max()), 158, f"Cavalry nose clipped at x={cx.max()}")

            # Tall polearm: head-matched beats zoomed-out alt inside top-aligned 80.8x76 slot
            cfg = load_card_config(cfg_path)
            paper_f = np.array(cfg["paper_rgb"], dtype=np.float32)
            hal_a, _ = make_card("polearm_infantry", units["polearm_infantry"], spr_dir / "spr_polearm_idle.png", cfg, preset="S2")
            hal_b, _ = make_card(
                "polearm_infantry", units["polearm_infantry"], spr_dir / "spr_polearm_idle.png", cfg,
                preset="S2", framing_override=cfg["framing"]["polearm_alt_full_tip"],
            )
            cov_a = simulate_slot_coverage(np.asarray(hal_a, np.float32), paper_f, 80.8, 76.0, "top")
            cov_b = simulate_slot_coverage(np.asarray(hal_b, np.float32), paper_f, 80.8, 76.0, "top")
            self.assertGreater(cov_a, cov_b * 1.4, f"Expected head-matched top slot cov ({cov_a}) >> full-tip ({cov_b})")

            # Siege ram top whitespace drops vs naive bottom-aligned card (~50% -> ~22%)
            ram_s2 = np.asarray(Image.open(out_dir / "spr_siege_ram.webp").convert("RGB"), dtype=np.float32)
            ram_top = estimate_top_blank_pct(ram_s2, paper_f)
            self.assertLess(ram_top, 30.0, f"Siege ram top whitespace too high: {ram_top}%")
            ram_low, _ = make_card(
                "siege_ram", units["siege_ram"], spr_dir / "spr_siege_ram_idle.png", cfg,
                preset="S2", framing_override={"cx_shift": 0.0, "fade": 0.2, "fit_w": 1.0, "top_frac": 0.50},
            )
            self.assertGreater(estimate_top_blank_pct(np.asarray(ram_low, np.float32), paper_f) - ram_top, 15.0)

            # Audit cards PASS + contact sheets + JSON/MD
            before_dir = presets_dir / "S0"
            audit_json = root / "audit_cards.json"
            audit_md = root / "audit_cards.md"
            r_aud = run_cli(
                GSC, "audit-cards",
                "--config", str(cfg_path),
                "--cards-dir", str(out_dir),
                "--sprites-dir", str(spr_dir),
                "--units", str(units_json),
                "--before-dir", str(before_dir),
                "--presets-dir", str(presets_dir),
                "--slot-crop", "80.8x76:top",
                "--max-lap-ratio", "3.0",
                "--sheet-out", str(root / "grouped.jpg"),
                "--macro-out", str(root / "macro.png"),
                "--compare-sheet", str(root / "compare.jpg"),
                "--presets-sheet", str(root / "presets.jpg"),
                "--json-out", str(audit_json),
                "--md-out", str(audit_md),
            )
            self.assertEqual(r_aud.returncode, 0, r_aud.stderr + r_aud.stdout)
            for fn in ("grouped.jpg", "macro.png", "compare.jpg", "presets.jpg", "audit_cards.json", "audit_cards.md"):
                self.assertTrue((root / fn).is_file(), f"Missing {fn}")

            # Verify tight Laplacian ratio threshold triggers fail-closed error
            r_tight = run_cli(GSC, "audit-cards", "--config", str(cfg_path), "--cards-dir", str(out_dir), "--units", str(units_json), "--max-lap-ratio", "1.05")
            self.assertNotEqual(r_tight.returncode, 0)
            self.assertIn("Laplacian ratio", r_tight.stderr)

            # Build interactive HTML5 card bench with dual-composition spotlight & XSS probe
            hal_b_path = root / "hal_alt.webp"
            hal_b.save(hal_b_path, "WEBP", quality=90)
            alt_json = root / "alt.json"
            save_json_sorted([{
                "note": "Tall polearm trade-off <script>bad()</script>",
                "options": [
                    {"label": "A (0.83/0.07)", "path": str(out_dir / "spr_polearm.webp")},
                    {"label": "B (1.20/0.39)", "path": str(hal_b_path)},
                ],
                "title": "Tall Halberd",
            }], alt_json)
            bench_html = root / "card_bench.html"
            r_b = run_cli(
                GSC, "card-bench",
                "--cards-dir", str(out_dir),
                "--presets-dir", str(presets_dir),
                "--before-dir", str(before_dir),
                "--report", str(audit_json),
                "--alt-framing", str(alt_json),
                "--slot-crop", "80.8x76:top",
                "--out", str(bench_html),
            )
            self.assertEqual(r_b.returncode, 0, r_b.stderr + r_b.stdout)
            self._assert_valid_standalone_html(bench_html, must_contain=("data-preset=\"S2\"", "Dual-Composition Spotlight", "Export JSON"))

            # Stale sprite mutation triggers audit-cards MAE failure
            _make_infantry_sprite(dense=True).save(spr_dir / "spr_inf_smooth_idle.png")
            r_stale = run_cli(
                GSC, "audit-cards",
                "--config", str(cfg_path),
                "--cards-dir", str(out_dir),
                "--sprites-dir", str(spr_dir),
                "--units", str(units_json),
                "--max-lap-ratio", "3.5",
            )
            self.assertNotEqual(r_stale.returncode, 0)
            self.assertIn("desync MAE", r_stale.stderr)

    def test_04_lint_portrait_spec_rules_negation_drift_and_pilot(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            spec = load_json(EXAMPLES_DIR / "portraits_spec.example.json")
            # Sample 6 diverse cross-faction pilots
            out_json = root / "lint_ok.json"
            r_ok = run_cli(
                GSC, "lint-portraits",
                "--spec", str(EXAMPLES_DIR / "portraits_spec.example.json"),
                "--check-sorted",
                "--sample-pilot", "6",
                "--json-out", str(out_json),
            )
            self.assertEqual(r_ok.returncode, 0, r_ok.stderr + r_ok.stdout)
            rep = load_json(out_json)
            pilots = rep["sampled_pilots"]
            self.assertEqual(len(pilots), 6)
            factions = {spec["characters"][p]["faction"] for p in pilots}
            self.assertEqual(factions, {"empire", "nomad", "oasis"})

            # Inject positive anachronisms + style-drift keyword
            bad_spec = json.loads(json.dumps(spec))
            bad_spec["characters"]["char_oasis_king"]["headgear"] = "large wrapped medieval turban"
            bad_spec["characters"]["char_oasis_king"]["prop_pose"] = "holding an ornate curved oasis saber hilt"
            bad_spec["characters"]["char_border_warden"]["attire"] = "leather sash with modern belt buckle"
            bad_spec["style_anchor"]["linework"] = "uniform black ligne-claire ink lines"
            bad_path = root / "bad_spec.json"
            save_json_sorted(bad_spec, bad_path)
            r_bad = run_cli(GSC, "lint-portraits", "--spec", str(bad_path))
            self.assertNotEqual(r_bad.returncode, 0)
            for tok in ("turban", "saber", "belt buckle", "ligne-claire"):
                self.assertIn(tok, r_bad.stderr)

            # Roster metadata drift warning -> fails with --strict-warnings
            roster_path = root / "roster.json"
            roster_list = [
                {"faction": ch["faction"], "id": cid, "name": ch["name"], "role": ("army" if cid == "char_highland_scout" else ch["role"])}
                for cid, ch in sorted(spec["characters"].items())
            ]
            save_json_sorted({"characters": roster_list}, roster_path)
            r_drift = run_cli(
                GSC, "lint-portraits",
                "--spec", str(EXAMPLES_DIR / "portraits_spec.example.json"),
                "--roster", str(roster_path),
                "--strict-warnings",
            )
            self.assertNotEqual(r_drift.returncode, 0)
            self.assertIn("roster_drift", r_drift.stdout)

            # Duplicate JSON key rejected fail-closed
            dup_path = root / "dup.json"
            dup_path.write_text('{"a": 1, "a": 2}\n', encoding="utf-8")
            self.assertNotEqual(run_cli(GSC, "lint-portraits", "--spec", str(dup_path)).returncode, 0)

    def test_05_portraits_opaque_alignment_cloud_heal_and_bench(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            raw_dir = root / "raw"
            out_dir = root / "out"
            raw_dir.mkdir()

            targets = {
                "max_eye_y_dev": 0.016,
                "max_scale": 1.25,
                "min_scale": 1.0,
                "raw_aspect": 0.75,
                "target_eye_y": 0.37,
                "target_face_size": 0.156,
            }
            fixtures = [
                ("char_alpha", "Alpha", "empire", 0.27, 0.150, False),
                ("char_beta", "Beta", "nomad", 0.31, 0.154, True),  # has flat-clipped dark cloud at y=0!
                ("char_gamma", "Gamma", "oasis", 0.36, 0.160, False),
                ("char_delta", "Delta", "empire", 0.40, 0.138, False),
            ]
            chars: dict = {}
            for i, (cid, nm, fac, ey, fs, has_cloud) in enumerate(fixtures):
                _make_opaque_portrait(240, 320, ey, fs, top_cloud=has_cloud, seed=10 + i).save(raw_dir / f"{cid}.png")
                chars[cid] = {
                    "age_build": "40s",
                    "attire": "plain wool robe",
                    "audit_grade": "A" if has_cloud else "C",
                    "face_mood": "steady",
                    "faction": fac,
                    "framing": solve_framing(ey, fs, targets, raw_aspect=0.75, target_aspect=0.75),
                    "headgear": "low cap",
                    "name": nm,
                    "prop_pose": "bust three-quarter",
                    "role": "army",
                }
            spec = {
                "bg_variants": {"cloud": {"approved_default": True, "layouts": ["Layout A"], "prompt_clause": {"default": "Clean parchment."}}},
                "characters": chars,
                "framing_targets": targets,
                "pilot_ids": ["char_alpha", "char_beta"],
                "style_anchor": {
                    "avoid_explicit": ["text"],
                    "linework": "fine warm ink",
                    "palette": {"backdrop_base": "#DAC294", "default": "ochre"},
                    "shading_and_detail": "matte wash",
                },
            }
            spec_path = root / "spec.json"
            save_json_sorted(spec, spec_path)

            # Prompt & dry-run generation & missing GEMINI_API_KEY fail-loud
            self.assertEqual(run_cli(GSC, "portraits", "--spec", str(spec_path), "--prompt", "pilot").returncode, 0)
            self.assertEqual(run_cli(GSC, "portraits", "--spec", str(spec_path), "--raw-dir", str(raw_dir), "--generate", "--backend", "dry-run").returncode, 0)
            r_nokey = run_cli(
                GSC, "portraits", "--spec", str(spec_path), "--raw-dir", str(root / "empty_raw"),
                "--generate", "--backend", "gemini", env_override={"GEMINI_API_KEY": ""},
            )
            self.assertNotEqual(r_nokey.returncode, 0)

            # Process WITHOUT heal_top_poly -> audit catches flat-clipped top cloud!
            r_p1 = run_cli(GSC, "portraits", "--spec", str(spec_path), "--raw-dir", str(raw_dir), "--out-dir", str(out_dir))
            self.assertEqual(r_p1.returncode, 0, r_p1.stderr)
            r_a1 = run_cli(GSC, "audit-portraits", "--spec", str(spec_path), "--portraits-dir", str(out_dir))
            self.assertNotEqual(r_a1.returncode, 0)
            self.assertIn("clipped=", r_a1.stderr)

            # Add heal_top_poly to char_beta -> reprocess with extra-sizes -> audit PASS!
            spec["characters"]["char_beta"]["framing"]["heal_top_poly"] = [
                [0.25, 0.0], [0.59, 0.0], [0.59, 0.10], [0.25, 0.10]
            ]
            save_json_sorted(spec, spec_path)
            r_p2 = run_cli(
                GSC, "portraits",
                "--spec", str(spec_path),
                "--raw-dir", str(raw_dir),
                "--out-dir", str(out_dir),
                "--extra-sizes", "150x200",
                "--sheet", str(root / "sheet_p.jpg"),
            )
            self.assertEqual(r_p2.returncode, 0, r_p2.stderr)
            self.assertTrue((out_dir / "150x200" / "char_beta.webp").is_file())
            manifest = load_json(out_dir / "manifest.json", reject_duplicates=True)
            self.assertEqual(json_unsorted_paths(manifest), [])
            self.assertEqual(len(manifest["portraits"]), 4)

            # Resume skips existing files
            r_res = run_cli(GSC, "portraits", "--spec", str(spec_path), "--raw-dir", str(raw_dir), "--out-dir", str(out_dir), "--resume")
            self.assertEqual(r_res.returncode, 0)
            self.assertIn("processed=0, skipped=4", r_res.stdout)

            # Full audit PASS with eye_span <= 0.001
            audit_json = root / "audit_p.json"
            r_a2 = run_cli(
                GSC, "audit-portraits",
                "--spec", str(spec_path),
                "--portraits-dir", str(out_dir),
                "--sheet-out", str(root / "rulers.jpg"),
                "--json-out", str(audit_json),
                "--md-out", str(root / "audit_p.md"),
            )
            self.assertEqual(r_a2.returncode, 0, r_a2.stderr + r_a2.stdout)
            arep = load_json(audit_json)
            self.assertLessEqual(arep["summary"]["eye_span"], 0.001)
            self.assertLessEqual(arep["summary"]["face_ratio"], 1.15)
            self.assertTrue((root / "rulers.jpg").is_file())

            # Portrait A/B Spacebar flip HTML bench
            p_bench = root / "portrait_bench.html"
            r_pb = run_cli(
                GSC, "portrait-bench",
                "--after-dir", str(out_dir),
                "--before-dir", str(raw_dir),
                "--spec", str(spec_path),
                "--report", str(audit_json),
                "--out", str(p_bench),
            )
            self.assertEqual(r_pb.returncode, 0, r_pb.stderr + r_pb.stdout)
            self._assert_valid_standalone_html(p_bench, must_contain=("Hold Space", "rl-eye", "Checkerboard", "Export JSON"))

    def test_06_portraits_rgba_cutout_collar_beard_rescue_and_gate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cases = [
                ("magenta", (255, 0, 255)),
                ("green", (0, 255, 0)),
                ("border", (242, 236, 224)),
            ]
            for mode, bg_rgb in cases:
                raw = _make_chroma_portrait(bg_rgb)
                rgba = np.asarray(cutout_portrait(raw, mode=mode))
                # Corners clean transparent
                self.assertEqual(int(rgba[2, 2, 3]), 0, f"{mode}: top-left corner leaked")
                self.assertEqual(int(rgba[2, -3, 3]), 0, f"{mode}: top-right corner leaked")
                # White inner collar & silver beard intact!
                self.assertGreater(int(rgba[185, 120, 3]), 240, f"{mode}: white collar eroded!")
                self.assertGreater(int(rgba[158, 120, 3]), 240, f"{mode}: light beard eroded!")
                # Distant isolated corner speckle removed; near detached feather tip rescued!
                self.assertEqual(int(rgba[18, 18, 3]), 0, f"{mode}: corner speckle survived")
                self.assertGreater(int(rgba[53, 120, 3]), 200, f"{mode}: near feather tip lost!")

            # End-to-end CLI cutout export + audit PASS & corner-leak FAIL
            raw_dir = root / "raw_c"
            out_dir = root / "out_c"
            raw_dir.mkdir()
            _make_chroma_portrait((255, 0, 255)).save(raw_dir / "char_hero.png")
            spec = {
                "characters": {
                    "char_hero": {
                        "age_build": "30s", "attire": "dark robe, white collar", "face_mood": "calm",
                        "faction": "empire", "headgear": "helmet with plume", "name": "Hero",
                        "prop_pose": "bust", "role": "army",
                        "framing": {"eye_y": 0.37, "face_size": 0.156, "scale": 1.0, "x_left": 0.0, "y_top": 0.0},
                    }
                },
                "framing_targets": {"max_eye_y_dev": 0.016, "max_scale": 1.25, "min_scale": 1.0, "raw_aspect": 0.75, "target_eye_y": 0.37, "target_face_size": 0.156},
                "style_anchor": {"linework": "ink", "palette": {"default": "slate"}, "shading_and_detail": "matte"},
            }
            sp = root / "spec_c.json"
            save_json_sorted(spec, sp)
            rc = run_cli(GSC, "portraits", "--spec", str(sp), "--raw-dir", str(raw_dir), "--out-dir", str(out_dir), "--cutout", "auto", "--format", "png", "--no-polish")
            self.assertEqual(rc.returncode, 0, rc.stderr)
            ra = run_cli(GSC, "audit-portraits", "--spec", str(sp), "--portraits-dir", str(out_dir), "--mode", "cutout")
            self.assertEqual(ra.returncode, 0, ra.stderr + ra.stdout)

            # Inject corner alpha leak -> audit MUST fail
            p_png = out_dir / "char_hero.png"
            arr = np.asarray(Image.open(p_png).convert("RGBA")).copy()
            arr[0:4, 0:4] = (200, 50, 200, 220)
            Image.fromarray(arr).save(p_png)
            ra_bad = run_cli(GSC, "audit-portraits", "--spec", str(sp), "--portraits-dir", str(out_dir), "--mode", "cutout")
            self.assertNotEqual(ra_bad.returncode, 0)
            self.assertIn("corner alpha", ra_bad.stderr)

    def test_07_install_script_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            skills_parent = Path(td) / "skills"
            skills_parent.mkdir()
            sibling = skills_parent / "other-existing-skill"
            sibling.mkdir()
            (sibling / "SKILL.md").write_text("keep me\n", encoding="utf-8")

            self.assertEqual(run_cli(INSTALL, "--list").returncode, 0)
            r_dry = run_cli(INSTALL, "--skills-dir", str(skills_parent), "--dry-run")
            self.assertEqual(r_dry.returncode, 0)
            self.assertFalse((skills_parent / "game-standee-creator").exists())

            # Default symlink install + idempotent re-run + verify
            self.assertEqual(run_cli(INSTALL, "--skills-dir", str(skills_parent)).returncode, 0)
            dst = skills_parent / "game-standee-creator"
            self.assertTrue(dst.is_symlink())
            self.assertEqual(run_cli(INSTALL, "--skills-dir", str(skills_parent)).returncode, 0)
            self.assertEqual(run_cli(INSTALL, "--skills-dir", str(skills_parent), "--verify").returncode, 0)

            # --copy without --force must fail closed
            self.assertNotEqual(run_cli(INSTALL, "--skills-dir", str(skills_parent), "--copy").returncode, 0)
            # --copy --force succeeds
            self.assertEqual(run_cli(INSTALL, "--skills-dir", str(skills_parent), "--copy", "--force").returncode, 0)
            self.assertFalse(dst.is_symlink())
            self.assertTrue((dst / "SKILL.md").is_file())

            # --uninstall removes only game-standee-creator, leaving sibling untouched
            self.assertEqual(run_cli(INSTALL, "--skills-dir", str(skills_parent), "--uninstall").returncode, 0)
            self.assertFalse(dst.exists() or dst.is_symlink())
            self.assertTrue((sibling / "SKILL.md").is_file())

    def test_08_expression_pack_safezone_and_contrast_audit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Base neutral portrait (120x160 RGBA cutout on dark & parchment backgrounds)
            base = np.zeros((160, 120, 4), dtype=np.uint8)
            base[22:86, 36:84] = (210, 175, 145, 255)   # face
            base[86:155, 22:98] = (70, 52, 42, 255)     # torso
            base[45:52, 48:56] = (30, 24, 20, 255)      # left eye
            base[45:52, 64:72] = (30, 24, 20, 255)      # right eye
            base[68:72, 50:70] = (140, 70, 65, 255)     # neutral mouth
            p_neu = root / "hero_neutral.png"
            Image.fromarray(base, "RGBA").save(p_neu)

            # Good angry variant: ONLY inside face box changes
            angry = base.copy()
            angry[40:44, 46:58] = (20, 16, 14, 255)
            angry[40:44, 62:74] = (20, 16, 14, 255)
            angry[64:76, 46:74] = (180, 45, 40, 255)
            p_ang = root / "hero_angry.png"
            Image.fromarray(angry, "RGBA").save(p_ang)

            r_ok = run_cli(GSC, "audit-expressions", "--neutral", str(p_neu), "--variants", str(p_ang), "--eye-y", "0.31")
            self.assertEqual(r_ok.returncode, 0, r_ok.stderr + r_ok.stdout)

            # Bad variant: outfit color morphed outside face box -> MUST FAIL
            bad = angry.copy()
            bad[95:145, 30:90] = (20, 160, 220, 255)
            p_bad = root / "hero_morphed.png"
            Image.fromarray(bad, "RGBA").save(p_bad)
            r_bad = run_cli(GSC, "audit-expressions", "--neutral", str(p_neu), "--variants", str(p_bad), "--eye-y", "0.31")
            self.assertNotEqual(r_bad.returncode, 0)
            self.assertIn("outside-face drift", r_bad.stdout + r_bad.stderr)

    def _assert_valid_standalone_html(self, path: Path, must_contain: tuple[str, ...]) -> None:
        txt = path.read_text(encoding="utf-8")
        self.assertNotIn("<script src=\"http", txt.lower())
        self.assertNotIn("<link ", txt.lower())
        self.assertNotIn("/Users/", txt)
        self.assertNotIn("<script>alert(1)</script>", txt)
        self.assertNotIn("<script>bad()</script>", txt)
        for needle in must_contain:
            self.assertIn(needle, txt)
        scripts = re.findall(r"<script>([\s\S]*?)</script>", txt)
        self.assertEqual(len(scripts), 1)
        jsc = next((c for c in JSC_CANDIDATES if c and os.path.isfile(c)), "")
        if jsc:
            check_js = f"new Function({json.dumps(scripts[0])}); print('JS_OK');"
            res = subprocess.run([jsc, "-e", check_js], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"JS syntax error in {path.name}: {res.stderr}")


if __name__ == "__main__":
    unittest.main()
