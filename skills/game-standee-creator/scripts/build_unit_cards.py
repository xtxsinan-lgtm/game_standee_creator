#!/usr/bin/env python3
"""Deterministic, config-driven SSOT unit card generator (2D strategy / Total War style).

Derives uniformly stylized unit cards directly from shipped single-figure RGBA `idle`
sprites so weapon, armor, shield, and handedness stay locked to combat sprites (SSOT).
Stylization (`S0`–`S3` continuous single-power-law adaptive softness + bilateral +
premultiplied Gaussian + macro 3D clarity + silhouette relief + Orton-lite bloom +
dual-layer AO + vehicle grounding shadow) is strictly scoped to unit cards.
"""
from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageFilter

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _io_utils import (  # noqa: E402
    IMAGE_EXTS, atomic_save_image, atomic_write_bytes, det_seed_crc32,
    encode_image_bytes, find_asset, laplacian_variance, load_json,
    parse_rgb, save_json_sorted, sha256_bytes, sha256_file,
)

DEFAULT_PRESETS: dict[str, dict[str, Any]] = {
    "S0": dict(
        label="Raw baseline (downsample + backing only, no softening)",
        base_sigma=0.0, gamma=0.0, ref_lap=3200.0, max_sigma=0.0,
        bilat_mix=0.0, bilat_sc=0.0, bloom_r=0.0, bloom_mix=0.0,
        clarity_r=0.0, clarity_amt=0.0, vol_relief=0.0, vol_core=0.0,
        ink_lift=0.0, warm_shift=0.0, sat_scale=1.0,
        ao_tight=[4.0, 0.22], ao_wide=[0.0, 0.0],
        wash_alpha=0.42, paper_overlay=0.0, vig_rad=0.0, vig_edge=0.60,
    ),
    "S1": dict(
        label="Light volumetric softness (crisper detail, faint wash halo)",
        base_sigma=0.35, gamma=0.30, ref_lap=3200.0, max_sigma=0.55,
        bilat_mix=0.14, bilat_sc=22.0, bloom_r=3.0, bloom_mix=0.10,
        clarity_r=8.5, clarity_amt=0.13, vol_relief=0.08, vol_core=0.045,
        ink_lift=0.045, warm_shift=0.012, sat_scale=0.98,
        ao_tight=[3.6, 0.23], ao_wide=[11.5, 0.12],
        wash_alpha=0.44, paper_overlay=0.016, vig_rad=0.07, vig_edge=0.58,
    ),
    "S2": dict(
        label="Balanced atmospheric relief (default: soft ink bloom, legible face/armor)",
        base_sigma=0.47, gamma=0.30, ref_lap=3200.0, max_sigma=0.65,
        bilat_mix=0.19, bilat_sc=25.0, bloom_r=3.8, bloom_mix=0.17,
        clarity_r=9.5, clarity_amt=0.18, vol_relief=0.11, vol_core=0.068,
        ink_lift=0.060, warm_shift=0.020, sat_scale=0.96,
        ao_tight=[4.0, 0.26], ao_wide=[14.0, 0.17],
        wash_alpha=0.47, paper_overlay=0.022, vig_rad=0.12, vig_edge=0.62,
    ),
    "S3": dict(
        label="Strong soft-focus vignette (heavier painterly bloom and border falloff)",
        base_sigma=0.68, gamma=0.30, ref_lap=3200.0, max_sigma=0.92,
        bilat_mix=0.28, bilat_sc=30.0, bloom_r=5.0, bloom_mix=0.24,
        clarity_r=11.0, clarity_amt=0.21, vol_relief=0.14, vol_core=0.095,
        ink_lift=0.082, warm_shift=0.030, sat_scale=0.93,
        ao_tight=[4.6, 0.29], ao_wide=[17.5, 0.22],
        wash_alpha=0.51, paper_overlay=0.030, vig_rad=0.19, vig_edge=0.68,
    ),
}

DEFAULT_FRAMING: dict[str, dict[str, Any]] = {
    "cavalry": dict(crop_h=0.78, head_pad=0.09, horse=True, head_x=0.30, nose_x=0.95, fade=0.25),
    "chariot": dict(fit_w=0.80, cx_shift=-0.05, top_frac=0.16, fade=0.18, ground=0.18),
    "infantry": dict(crop_h=0.82, head_pad=0.07, cx_bias=0.07, fade=0.28),
    "siege": dict(fit_w=1.04, cx_shift=0.0, top_frac=0.22, use_alpha_box=True, fade=0.10, ground=0.26),
}

DEFAULT_CONFIG: dict[str, Any] = {
    "ao_color": [0.52, 0.44, 0.36],
    "bloom_tint": [1.05, 1.01, 0.94],
    "body_mass": dict(alpha_threshold=110, hi_res_height=280, kernel_hi=11, kernel_lo=5, kernel_size=None),
    "card_size": [160, 240],
    "default_preset": "S2",
    "framing": DEFAULT_FRAMING,
    "ground_color": [0.46, 0.39, 0.31],
    "kind_rules": dict(
        cavalry_kinds=["cavalry", "mounted"],
        siege_kinds=["siege", "artillery", "machine"],
        siege_prefixes=["siege_"],
        wagon_kinds=["wagon", "chariot", "vehicle"],
    ),
    "method": 6,
    "output_format": "WEBP",
    "paper_noise": dict(cloud_amp=0.05, cloud_base=0.96, cloud_blur=2.5, cloud_up=4, fiber_amp=0.035, fiber_blur=0.7),
    "paper_rgb": [236, 228, 210],
    "presets": DEFAULT_PRESETS,
    "quality": 90,
    "sepia_ink": [0.155, 0.115, 0.090],
    "sprite_suffix": "_idle",
    "vignette_color": [0.74, 0.67, 0.57],
    "warm_hi": [1.06, 1.02, 0.94],
    "warm_lo": [0.81, 0.76, 0.71],
    "wash_boost": 1.24,
    "wash_colors": dict(any=[120, 108, 88], blue=[62, 120, 132], gold=[168, 124, 58], red=[184, 72, 52]),
    "wash_default_y": 0.40,
    "wash_rx": 0.50,
    "wash_ry": 0.36,
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        out[k] = _deep_merge(out[k], v) if (isinstance(v, dict) and isinstance(out.get(k), dict)) else copy.deepcopy(v)
    return out


def _validate_framing_entry(fk: str, fr: dict[str, Any]) -> None:
    """Fail-closed validation for a single framing specification."""
    if not isinstance(fr, dict):
        raise ValueError(f"Framing entry for {fk!r} must be a JSON object")
    if "crop_w_frac" in fr:
        cwf = fr["crop_w_frac"]
        if not (isinstance(cwf, (list, tuple)) and len(cwf) == 2):
            raise ValueError(f"Invalid crop_w_frac for {fk!r}: expected 2-element [fx0, fx1], got {cwf!r}")
        fx0, fx1 = float(cwf[0]), float(cwf[1])
        if not (np.isfinite(fx0) and np.isfinite(fx1) and fx1 > fx0):
            raise ValueError(f"Invalid crop_w_frac for {fk!r}: require finite fx0 ({fx0}) < fx1 ({fx1})")
    if "crop_y0_frac" in fr:
        cy0 = float(fr["crop_y0_frac"])
        if not np.isfinite(cy0):
            raise ValueError(f"Invalid crop_y0_frac for {fk!r}: must be finite, got {cy0!r}")
    if "fade_end" in fr:
        fe = float(fr["fade_end"])
        if not (np.isfinite(fe) and 0.0 < fe <= 1.0):
            raise ValueError(f"Invalid fade_end for {fk!r}: require 0 < fade_end <= 1.0, got {fe!r}")
    if fr.get("horse"):
        hx, nx = float(fr.get("head_x", 0.30)), float(fr.get("nose_x", 0.95))
        if not (0.0 < hx < nx <= 1.05):
            raise ValueError(f"Invalid cavalry framing for {fk!r}: require 0 < head_x ({hx}) < nose_x ({nx}) <= 1.05")


def load_card_config(config_path: Path | None) -> dict[str, Any]:
    """Load and validate unit card config JSON merged over defaults (fail-closed)."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if config_path is not None:
        raw = load_json(config_path, reject_duplicates=True)
        if not isinstance(raw, dict):
            raise ValueError(f"Config root must be a JSON object: {config_path}")
        cfg = _deep_merge(cfg, raw)
    cw, ch = cfg["card_size"]
    if int(cw) <= 0 or int(ch) <= 0:
        raise ValueError(f"Invalid card_size: {cfg['card_size']!r}")
    cfg["card_size"] = [int(cw), int(ch)]
    parse_rgb(cfg["paper_rgb"], normalized=True)
    for col in cfg["wash_colors"].values():
        parse_rgb(col, normalized=True)
    if "any" not in cfg["wash_colors"]:
        raise ValueError("wash_colors must contain an 'any' fallback entry")
    for fk, fr in cfg["framing"].items():
        _validate_framing_entry(fk, fr)
    ks_opt = cfg["body_mass"].get("kernel_size")
    if ks_opt is not None and (int(ks_opt) < 1 or int(ks_opt) % 2 == 0):
        raise ValueError(f"body_mass.kernel_size must be a positive odd integer, got {ks_opt}")
    return cfg


def load_units_catalog(units_path: Path) -> dict[str, dict[str, Any]]:
    """Load unit catalog from dict-keyed or list-of-objects JSON."""
    raw = load_json(units_path, reject_duplicates=True)
    if isinstance(raw, dict) and "units" in raw and isinstance(raw["units"], (dict, list)):
        raw = raw["units"]
    if isinstance(raw, dict):
        for uid, spec in raw.items():
            if not isinstance(spec, dict):
                raise ValueError(f"Unit entry {uid!r} must be a JSON object")
        return {str(k): v for k, v in raw.items()}
    if isinstance(raw, list):
        out: dict[str, dict[str, Any]] = {}
        for idx, item in enumerate(raw):
            if not isinstance(item, dict) or not item.get("id"):
                raise ValueError(f"Unit list entry [{idx}] missing required 'id'")
            uid = str(item["id"])
            if uid in out:
                raise ValueError(f"Duplicate unit id {uid!r} in {units_path}")
            out[uid] = item
        return out
    raise ValueError(f"Unsupported units JSON schema in {units_path}")


def discover_units_from_sprites(sprites_dir: Path, suffix: str) -> dict[str, dict[str, Any]]:
    """Build a minimal deterministic catalog by scanning `<sprites_dir>/*<suffix>.<ext>`."""
    if not sprites_dir.is_dir():
        raise FileNotFoundError(f"Sprites directory does not exist: {sprites_dir}")
    units: dict[str, dict[str, Any]] = {}
    for p in sorted(sprites_dir.iterdir()):
        if not p.is_file() or p.suffix.lower() not in IMAGE_EXTS:
            continue
        stem = p.stem
        if suffix and not stem.endswith(suffix):
            continue
        sid = stem[: -len(suffix)] if suffix else stem
        if sid and sid not in units:
            units[sid] = {"faction": "any", "kind": "infantry", "name": sid, "sprite_id": sid}
    if not units:
        raise ValueError(f"No sprite files matching suffix {suffix!r} in {sprites_dir}")
    return units


def iter_card_specs(units: dict[str, dict[str, Any]]) -> list[tuple[str, dict[str, Any], str, str]]:
    """Expand units catalog in sorted order -> [(uid, spec, faction, sprite_id)]."""
    seen: set[str] = set()
    out: list[tuple[str, dict[str, Any], str, str]] = []
    for uid in sorted(units.keys()):
        spec = units[uid]
        if not spec.get("sprite_id"):
            continue
        by_fac = spec.get("sprite_id_by_faction")
        variants = sorted(by_fac.items(), key=lambda kv: str(kv[0])) if (isinstance(by_fac, dict) and by_fac) else [(str(spec.get("faction") or "any"), str(spec["sprite_id"]))]
        for v_fac, sid in variants:
            sid_s = str(sid)
            if sid_s not in seen:
                seen.add(sid_s)
                out.append((uid, spec, str(v_fac), sid_s))
    return out


def kind_of(uid: str, spec: dict[str, Any], cfg: dict[str, Any], sprite_id: str | None = None) -> str:
    """Resolve framing key (per-sprite override, then per-unit override, then category rules)."""
    framing = cfg["framing"]
    if sprite_id and sprite_id in framing:
        return sprite_id
    if uid in framing:
        return uid
    rules = cfg.get("kind_rules") or {}
    raw_kind = str(spec.get("kind") or "").lower()
    if any(uid.startswith(pref) for pref in rules.get("siege_prefixes", ("siege_",))) or spec.get("is_machine") or raw_kind in rules.get("siege_kinds", ("siege",)):
        return "siege"
    if (spec.get("is_beast") or raw_kind in rules.get("beast_kinds", ())) and "beast" in framing:
        return "beast"
    if raw_kind in rules.get("wagon_kinds", ("wagon", "chariot", "vehicle")):
        return "chariot"
    if float(spec.get("horses", 0) or 0) > 0 or raw_kind in rules.get("cavalry_kinds", ("cavalry", "mounted")):
        return "cavalry"
    if raw_kind and raw_kind in framing:
        return raw_kind
    return "infantry"


def resolve_sprite_path(sprite_id: str, sprites_dir: Path, suffix: str) -> Path | None:
    """Locate `<sprites_dir>/<sprite_id><suffix>.<ext>`."""
    if "." in suffix and any(suffix.lower().endswith(e) for e in IMAGE_EXTS):
        cand = sprites_dir / f"{sprite_id}{suffix}"
        if cand.is_file() and cand.stat().st_size > 0:
            return cand
        suffix = Path(suffix).stem
    return find_asset(f"{sprite_id}{suffix}", sprites_dir)


def body_mass(fig: Image.Image, cfg: dict[str, Any]) -> np.ndarray:
    """Morphologically open alpha to strip thin shafts/floating tips; return largest CC."""
    bm = cfg["body_mass"]
    ks = int(bm["kernel_size"]) if bm.get("kernel_size") is not None else (int(bm["kernel_hi"]) if fig.height >= int(bm["hi_res_height"]) else int(bm["kernel_lo"]))
    ks = max(1, ks | 1)
    thr = int(bm.get("alpha_threshold", 110))
    alpha_u8 = np.asarray(fig.split()[3], dtype=np.uint8)
    binary = Image.fromarray(np.where(alpha_u8 > thr, np.uint8(255), np.uint8(0)))
    m = (np.asarray(binary.filter(ImageFilter.MinFilter(ks)).filter(ImageFilter.MaxFilter(ks))) > 0) if ks >= 3 else (alpha_u8 > thr)
    if not m.any():
        m = alpha_u8 > thr
    if not m.any():
        raise ValueError("Sprite contains no opaque foreground pixels above alpha_threshold")
    n_cc, lab, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
    return m if n_cc <= 2 else (lab == (1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))))


def head_anchor(mass: np.ndarray) -> tuple[float, int, int, int, int]:
    """Return `(head_cx, top, bot, left, right)` from largest connected body mask."""
    ys, xs = np.where(mass)
    top, bot = int(ys.min()), int(ys.max())
    _, bx = np.where(mass[top: top + max(6, int((bot - top) * 0.10))])
    return (float(bx.mean()) if len(bx) else float(xs.mean())), top, bot, int(xs.min()), int(xs.max())


def crop_window(
    fig: Image.Image,
    kind: str,
    cfg: dict[str, Any],
    framing_override: dict[str, Any] | None = None,
) -> tuple[float, float, float, float]:
    """Compute source-image crop box `(x0, y0, x1, y1)` (may extend outside bounds)."""
    fr = framing_override if framing_override is not None else cfg["framing"][kind]
    if framing_override is not None:
        _validate_framing_entry(kind, fr)
    cw, ch = cfg["card_size"]
    aspect = float(cw) / float(ch)
    if "crop_w_frac" in fr:
        fx0, fx1 = float(fr["crop_w_frac"][0]), float(fr["crop_w_frac"][1])
        x0, x1 = fig.width * fx0, fig.width * fx1
        y0 = fig.height * float(fr.get("crop_y0_frac", 0.0))
        return float(x0), float(y0), float(x1), float(y0 + (x1 - x0) / aspect)
    mass = body_mass(fig, cfg)
    hx, top, bot, left, right = head_anchor(mass)

    if "fit_w" in fr:
        if fr.get("use_alpha_box"):
            ya, xa = np.where(np.asarray(fig)[..., 3] > int(fr.get("alpha_box_threshold", 80)))
            if len(xa):
                left, right, top, bot = int(xa.min()), int(xa.max()), int(ya.min()), int(ya.max())
        span_w = max(1.0, float(right - left))
        w = span_w * float(fr["fit_w"])
        h = w / aspect
        cx = (left + right) / 2.0 + span_w * float(fr.get("cx_shift", 0.0))
        y0 = top - h * float(fr.get("top_frac", 0.18))
        if (bot - y0) > h * 0.95:
            y0 = bot - h * 0.95
        return float(cx - w / 2.0), float(y0), float(cx + w / 2.0), float(y0 + h)

    span_h = max(1.0, float(bot - top))
    h = span_h * float(fr["crop_h"])
    w = h * aspect
    if fr.get("horse"):
        r0 = int(top + span_h * 0.22)
        _, xs = np.where(mass[r0: max(r0 + 1, int(top + span_h * 0.58))])
        horse_x = float(xs.max()) if len(xs) else float(right)
        head_x, nose_x = float(fr.get("head_x", 0.30)), float(fr.get("nose_x", 0.95))
        w = max(w, (horse_x - hx) / max(0.35, nose_x - head_x))
        h = w / aspect
        x0, y0 = hx - w * head_x, top - h * float(fr["head_pad"])
        return float(x0), float(y0), float(x0 + w), float(y0 + h)

    y0 = top - h * float(fr["head_pad"])
    cx = hx + w * float(fr.get("cx_bias", 0.0))
    return float(cx - w / 2.0), float(y0), float(cx + w / 2.0), float(y0 + h)


def extract_crop(fig: Image.Image, box: tuple[float, float, float, float], card_size: tuple[int, int]) -> Image.Image:
    x0, y0, x1, y1 = box
    pad = max(64, int(max(-x0, -y0, x1 - fig.width, y1 - fig.height)) + 64)
    big = Image.new("RGBA", (fig.width + pad * 2, fig.height + pad * 2), (0, 0, 0, 0))
    big.alpha_composite(fig, (pad, pad))
    return big.resize(card_size, Image.LANCZOS, box=(x0 + pad, y0 + pad, x1 + pad, y1 + pad))


def premul_blur(rgb: np.ndarray, alpha: np.ndarray, sigma: float) -> np.ndarray:
    """Premultiplied-alpha Gaussian blur preventing transparent border color bleed."""
    if sigma <= 1e-3:
        return rgb
    k = max(3, int(round(sigma * 6.0)) | 1)
    pm_b = cv2.GaussianBlur(rgb * alpha[..., None], (k, k), sigmaX=sigma, borderType=cv2.BORDER_REPLICATE)
    a_b = cv2.GaussianBlur(alpha, (k, k), sigmaX=sigma, borderType=cv2.BORDER_REPLICATE)
    return np.clip(np.where(a_b[..., None] > 1e-4, pm_b / np.maximum(a_b[..., None], 1e-4), rgb), 0.0, 1.0)


def stylize_figure(rgb: np.ndarray, alpha: np.ndarray, pr: dict[str, Any], cfg: dict[str, Any]) -> tuple[np.ndarray, np.ndarray, float, float]:
    """Continuous single-power-law adaptive softness + macro clarity + relief + Orton-lite bloom."""
    paper = parse_rgb(cfg["paper_rgb"], normalized=True)
    on_paper = paper * (1.0 - alpha[..., None]) + rgb * alpha[..., None]
    rgb_u8 = (np.clip(on_paper, 0.0, 1.0) * 255.0).astype(np.uint8)
    fg_mask = alpha > 0.45
    lap_fg = laplacian_variance(rgb_u8, fg_mask) if int(fg_mask.sum()) > 20 else float(pr["ref_lap"])

    base_sigma = float(pr["base_sigma"])
    if base_sigma <= 0.0:
        return rgb, alpha, 0.0, lap_fg

    sigma = float(min(float(pr["max_sigma"]), base_sigma * ((max(400.0, lap_fg) / max(1.0, float(pr["ref_lap"]))) ** float(pr["gamma"]))))

    # 1. Bilateral edge-preserving + premultiplied Gaussian capillary ink softening
    bilat = cv2.bilateralFilter(rgb_u8, d=5, sigmaColor=float(pr["bilat_sc"]), sigmaSpace=2.0).astype(np.float32) / 255.0
    soft = premul_blur(rgb * (1.0 - float(pr["bilat_mix"])) + bilat * float(pr["bilat_mix"]), alpha, sigma)
    edge_sig = float(min(0.45, 0.22 + 0.14 * (sigma / max(0.35, base_sigma))))
    alpha_out = alpha * 0.62 + cv2.GaussianBlur(alpha, (3, 3), sigmaX=edge_sig, borderType=cv2.BORDER_CONSTANT) * 0.38

    # 2. Large-radius macro 3D clarity (zero 1px ringing)
    if float(pr["clarity_amt"]) > 0.0 and float(pr["clarity_r"]) > 0.0:
        macro = premul_blur(soft, alpha_out, float(pr["clarity_r"]))
        soft = np.clip(soft + (soft - macro) * float(pr["clarity_amt"]), 0.0, 1.0)

    # 3. Smooth silhouette height-field directional relief (upper-left warm key light)
    vr, vc = float(pr["vol_relief"]), float(pr["vol_core"])
    if vr > 0.0 or vc > 0.0:
        a_h = cv2.GaussianBlur(alpha_out, (0, 0), sigmaX=11.0, borderType=cv2.BORDER_CONSTANT)
        gy, gx = np.gradient(a_h)
        ndotl = np.clip((gx * 0.65 + gy * 0.76) / np.maximum(np.sqrt(gx * gx + gy * gy) + 1e-4, 0.035), -1.0, 1.0)
        soft = soft * (1.0 + np.clip(ndotl, 0.0, 1.0)[..., None] * vr * (np.asarray(cfg["warm_hi"], np.float32) - 1.0))
        soft = soft * (1.0 + np.clip(-ndotl, 0.0, 1.0)[..., None] * vr * 1.35 * (np.asarray(cfg["warm_lo"], np.float32) - 1.0))
        soft = np.clip(soft * (1.0 - np.clip(1.0 - a_h * 1.25, 0.0, 1.0)[..., None] * vc), 0.0, 1.0)

    # 4. Orton-lite warm atmospheric bloom
    bm = float(pr["bloom_mix"])
    if bm > 0.0 and float(pr["bloom_r"]) > 0.0:
        gw = np.clip(premul_blur(soft, alpha_out, float(pr["bloom_r"])) * np.asarray(cfg["bloom_tint"], np.float32), 0.0, 1.0)
        soft = soft * (1.0 - bm) + (gw * 0.60 + (1.0 - (1.0 - soft) * (1.0 - gw * 0.70)) * 0.40) * bm

    # 5. Restrained ink black-point lift + mineral color harmony
    lum = (0.299 * soft[..., 0] + 0.587 * soft[..., 1] + 0.114 * soft[..., 2])[..., None]
    soft = lum + (soft - lum) * float(pr["sat_scale"])
    dark_w = ((1.0 - np.clip(lum, 0.0, 1.0)) ** 2.2) * float(pr["ink_lift"]) * 3.0
    soft = soft * (1.0 - dark_w) + np.asarray(cfg["sepia_ink"], np.float32) * dark_w
    ws = float(pr["warm_shift"])
    tint = np.array([1.0 + ws, 1.0 + ws * 0.35, 1.0 - ws * 0.85], dtype=np.float32)
    return np.clip(soft * tint, 0.0, 1.0), alpha_out, sigma, lap_fg


def smooth_noise(h: int, w: int, seed: int, blur: float, up: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = rng.random((max(2, h // up), max(2, w // up))).astype(np.float32)
    img = Image.fromarray((n * 255.0).astype(np.uint8)).filter(ImageFilter.GaussianBlur(blur))
    if up > 1:
        img = img.resize((w, h), Image.BICUBIC)
    v = np.asarray(img, dtype=np.float32) / 255.0
    return (v - v.min()) / max(1e-6, float(v.max() - v.min()))


def paper_and_wash(fac: str, seed: int, cx_frac: float, cfg: dict[str, Any], *, cy_frac: float = 0.40, wash_alpha: float = 0.47) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    cw, ch = cfg["card_size"]
    pn = cfg["paper_noise"]
    yy, xx = np.mgrid[0:ch, 0:cw].astype(np.float32)
    base = np.broadcast_to(parse_rgb(cfg["paper_rgb"], normalized=True), (ch, cw, 3)).copy()
    fib = smooth_noise(ch, cw, seed, float(pn["fiber_blur"])) - 0.5
    cloud = smooth_noise(ch, cw, seed + 1, float(pn["cloud_blur"]), up=int(pn["cloud_up"]))
    base = base * (float(pn["cloud_base"]) + cloud[..., None] * float(pn["cloud_amp"])) + fib[..., None] * float(pn["fiber_amp"])
    wm = cfg["wash_colors"]
    wc = parse_rgb(wm.get(fac, wm["any"]), normalized=True)
    d = np.sqrt(((xx - cw * cx_frac) / max(1.0, cw * float(cfg.get("wash_rx", 0.50)))) ** 2 + ((yy - ch * cy_frac) / max(1.0, ch * float(cfg.get("wash_ry", 0.36)))) ** 2)
    blot = (np.clip(1.15 - d - smooth_noise(ch, cw, seed + 2, 1.2, up=3) * 0.35, 0.0, 1.0) ** 1.3) * float(wash_alpha)
    base = base * (1.0 - blot[..., None]) + (base * wc * float(cfg.get("wash_boost", 1.24))) * blot[..., None]
    return np.clip(base, 0.0, 1.0), fib, cloud


def make_card(
    uid: str,
    spec: dict[str, Any],
    sprite_path: Path,
    cfg: dict[str, Any],
    *,
    sprite_id: str | None = None,
    fac_override: str | None = None,
    preset: str | None = None,
    framing_override: dict[str, Any] | None = None,
) -> tuple[Image.Image, dict[str, Any]]:
    """Render one unit card in memory and return `(RGB Image, metrics dict)`."""
    preset_name = preset or str(cfg.get("default_preset", "S2"))
    if preset_name not in cfg["presets"]:
        raise ValueError(f"Unknown preset {preset_name!r}; expected one of {sorted(cfg['presets'])}")
    pr = cfg["presets"][preset_name]
    cw, ch = cfg["card_size"]
    sid = sprite_id or str(spec.get("sprite_id") or uid)
    fac = fac_override or str(spec.get("faction") or "any")
    kind = kind_of(uid, spec, cfg, sprite_id=sid)
    fr = framing_override if framing_override is not None else cfg["framing"][kind]
    if framing_override is not None:
        _validate_framing_entry(kind, fr)
    seed = det_seed_crc32(sid)

    fig = Image.open(sprite_path).convert("RGBA")
    box = crop_window(fig, kind, cfg, framing_override=fr)
    f = np.asarray(extract_crop(fig, box, (cw, ch)), dtype=np.float32) / 255.0
    rgb, a_raw, sigma, lap_fg = stylize_figure(f[..., :3], f[..., 3], pr, cfg)

    fade = max(0.05, float(fr.get("fade", 0.25)))
    fade_end = float(fr.get("fade_end", 1.0))
    rough_amp = 0.06 if fade_end < 1.0 else 0.07
    yy = np.linspace(0.0, 1.0, ch, dtype=np.float32)[:, None]
    t = np.clip((fade_end - yy - smooth_noise(ch, cw, seed + 3, 1.0, up=2) * rough_amp) / fade, 0.0, 1.0) ** 1.4
    alpha = a_raw * t

    ys, xs = np.where(alpha > 0.3)
    cx_frac = float(xs.mean() / cw) if len(xs) else 0.5
    cy_fig = float(ys.mean() / ch) if len(ys) else 0.42
    wash_y = float(
        fr.get(
            "wash_y",
            float(cfg.get("wash_default_y", 0.40))
            if ("fit_w" not in fr and "crop_w_frac" not in fr)
            else min(0.54, max(0.38, cy_fig)),
        )
    )
    bg, fib, cloud = paper_and_wash(fac, seed, cx_frac, cfg, cy_frac=wash_y, wash_alpha=float(pr["wash_alpha"]))
    yy2, xx2 = np.mgrid[0:ch, 0:cw].astype(np.float32)

    ground_k = float(fr.get("ground", 0.0))
    if ground_k > 0.0 and len(ys) > 0:
        bot_y = int(np.percentile(ys, 99))
        band_xs = xs[ys >= bot_y - 10]
        if len(band_xs) > 0:
            gx0, gx1 = float(band_xs.min()), float(band_xs.max())
            gd = ((xx2 - (gx0 + gx1) * 0.5) / max(24.0, (gx1 - gx0) * 0.54)) ** 2 + ((yy2 - (bot_y + 1.5)) / 9.0) ** 2
            gsh = np.exp(-gd * 1.8) * ground_k
            bg = bg * (1.0 - gsh[..., None]) + (bg * np.asarray(cfg["ground_color"], np.float32)) * gsh[..., None]

    ao_col = np.asarray(cfg["ao_color"], np.float32)
    for (r_s, k_s), (dy, dx), mult in ((pr["ao_wide"], (4, 3), 1.0), (pr["ao_tight"], (3, 2), 0.85)):
        if float(k_s) > 0.0 and float(r_s) > 0.0:
            sh = np.roll(np.roll(cv2.GaussianBlur(alpha, (0, 0), sigmaX=float(r_s), borderType=cv2.BORDER_CONSTANT), dy, 0), dx, 1) * float(k_s)
            bg = bg * (1.0 - sh[..., None]) + (bg * ao_col * mult) * sh[..., None]

    out = bg * (1.0 - alpha[..., None]) + rgb * alpha[..., None]
    po = float(pr["paper_overlay"])
    if po > 0.0:
        out = out + fib[..., None] * po + (cloud[..., None] - 0.5) * po * 0.6
    if float(pr["vig_rad"]) > 0.0:
        rn = np.sqrt(((xx2 / cw - 0.5) * 2.0) ** 2 + ((yy2 / ch - 0.46) * 2.0) ** 2)
        rv = (np.clip((rn - 0.58) / 0.85, 0.0, 1.0) ** 1.7) * float(pr["vig_rad"])
        out = out * (1.0 - rv[..., None]) + (out * np.asarray(cfg["vignette_color"], np.float32)) * rv[..., None]
    edge = np.maximum(np.abs((xx2 / cw - 0.5) * 2.0), np.abs((yy2 / ch - 0.5) * 2.0))
    out = out * (1.0 - np.clip(edge - 0.82, 0.0, 1.0)[..., None] * float(pr["vig_edge"]))

    out_u8 = (np.clip(out, 0.0, 1.0) * 255.0).astype(np.uint8)
    metrics = {
        "box": [round(v, 2) for v in box],
        "faction": fac,
        "kind": kind,
        "lap_card": round(laplacian_variance(out_u8), 2),
        "lap_fg_raw": round(lap_fg, 2),
        "preset": preset_name,
        "sigma": round(sigma, 4),
        "sprite_id": sid,
        "top_alpha_pct": round((float(ys.min()) / ch) * 100.0, 2) if len(ys) else 100.0,
        "unit_id": uid,
    }
    return Image.fromarray(out_u8), metrics


def _run_preset(
    specs: list[tuple[str, dict[str, Any], str, str]],
    sprites_dir: Path,
    out_dir: Path,
    cfg: dict[str, Any],
    *,
    preset: str,
    fmt: str,
    ext: str,
    strict_missing: bool,
    check_only: bool,
    sheet_path: Path | None = None,
) -> tuple[list[dict[str, Any]], int]:
    suffix, quality, method = str(cfg.get("sprite_suffix", "_idle")), int(cfg.get("quality", 90)), int(cfg.get("method", 6))
    cw, ch = cfg["card_size"]
    records: list[dict[str, Any]] = []
    images: list[Image.Image] = []
    errors = 0
    if not check_only:
        out_dir.mkdir(parents=True, exist_ok=True)
    for uid, spec, v_fac, sid in specs:
        sp = resolve_sprite_path(sid, sprites_dir, suffix)
        if sp is None:
            print(f"[{'FAIL' if strict_missing else 'SKIP'}] missing sprite for {uid} ({sid}{suffix}.*)", file=sys.stderr if strict_missing else sys.stdout)
            errors += int(strict_missing)
            continue
        img, meta = make_card(uid, spec, sp, cfg, sprite_id=sid, fac_override=v_fac, preset=preset)
        encoded = encode_image_bytes(img, fmt, quality=quality, method=method)
        digest = sha256_bytes(encoded)
        dst = out_dir / f"{sid}.{ext}"
        meta.update({"bytes": len(encoded), "file": dst.name, "sha256": digest})
        if check_only:
            if not dst.is_file():
                print(f"[DRIFT] missing card: {dst}", file=sys.stderr)
                errors += 1
            elif sha256_file(dst) != digest:
                print(f"[DRIFT] hash mismatch: {dst.name}", file=sys.stderr)
                errors += 1
            else:
                print(f"[OK] {dst.name} ({digest[:12]})")
        else:
            atomic_write_bytes(encoded, dst)
            print(f"[OK] {dst} ({len(encoded)} B, lap={meta['lap_card']}, sigma={meta['sigma']})")
        records.append(meta)
        images.append(img)
    if sheet_path is not None and images and not check_only:
        cols, pad = 6, 8
        rows = max(1, (len(images) + cols - 1) // cols)
        sheet = Image.new("RGB", (cols * (cw + pad), rows * (ch + pad)), (24, 18, 14))
        for i, im in enumerate(images):
            sheet.paste(im, ((i % cols) * (cw + pad) + pad // 2, (i // cols) * (ch + pad) + pad // 2))
        atomic_save_image(sheet, sheet_path, quality=92)
        print(f"[SHEET] {sheet_path}")
    return records, errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build deterministic SSOT unit cards from idle combat sprites.")
    ap.add_argument("units", nargs="*", help="Optional subset of unit IDs to process (default: all)")
    ap.add_argument("--config", type=Path, help="Card styling & framing JSON config")
    ap.add_argument("--units", dest="units_json", type=Path, help="Unit catalog JSON path")
    ap.add_argument("--auto-discover", action="store_true", help="Discover units directly from --sprites-dir")
    ap.add_argument("--sprites-dir", type=Path, required=True, help="Directory holding transparent single-figure idle sprites (use dedicated eye-level card_sources/ if combat sprites are oblique top-down)")
    ap.add_argument("--out-dir", type=Path, required=True, help="Output directory for generated unit cards")
    ap.add_argument("--preset", help="Softness/relief preset key (e.g. S0, S1, S2, S3 or custom key)")
    ap.add_argument("--all-presets", type=Path, help="Also generate every configured preset under <DIR>/<preset>/")
    ap.add_argument("--format", dest="fmt", choices=("webp", "png"), help="Output image format override")
    ap.add_argument("--allow-missing", action="store_true", help="Skip missing sprites instead of failing closed")
    ap.add_argument("--check", action="store_true", help="Verify existing cards match deterministic SHA-256 bytes")
    ap.add_argument("--sheet", type=Path, help="Write contact sheet grid image")
    ap.add_argument("--metadata-out", type=Path, help="Write sorted JSON generation report")
    args = ap.parse_args(argv)
    try:
        cfg = load_card_config(args.config)
        preset = args.preset or str(cfg.get("default_preset", "S2"))
        if preset not in cfg["presets"]:
            raise ValueError(f"Unknown preset {preset!r}; available: {', '.join(sorted(cfg['presets']))}")
        if not args.sprites_dir.is_dir():
            raise FileNotFoundError(f"Sprites directory not found: {args.sprites_dir}")
        catalog = load_units_catalog(args.units_json) if args.units_json else (discover_units_from_sprites(args.sprites_dir, str(cfg.get("sprite_suffix", "_idle"))) if args.auto_discover else None)
        if catalog is None:
            raise ValueError("Provide --units <units.json> or --auto-discover")
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    only = set(args.units)
    unknown = sorted(u for u in only if u not in catalog or not catalog[u].get("sprite_id"))
    if unknown:
        print(f"[FAIL] Unknown or sprite-less unit ID(s): {', '.join(unknown)}", file=sys.stderr)
        return 1
    specs = [row for row in iter_card_specs(catalog) if not only or row[0] in only]
    if not specs:
        print("[FAIL] No card variants selected to process", file=sys.stderr)
        return 1
    fmt = (args.fmt or str(cfg.get("output_format", "WEBP"))).upper()
    ext = "webp" if fmt == "WEBP" else "png"
    try:
        records, errors = _run_preset(specs, args.sprites_dir, args.out_dir, cfg, preset=preset, fmt=fmt, ext=ext, strict_missing=not args.allow_missing, check_only=args.check, sheet_path=args.sheet)
        if args.all_presets is not None and not args.check:
            for pname in sorted(cfg["presets"]):
                _, pe = _run_preset(specs, args.sprites_dir, args.all_presets / pname, cfg, preset=pname, fmt=fmt, ext=ext, strict_missing=not args.allow_missing, check_only=False)
                errors += pe
        if args.metadata_out is not None and not args.check:
            laps = [r["lap_card"] for r in records]
            save_json_sorted({
                "card_size": cfg["card_size"], "cards": records, "count": len(records), "format": fmt,
                "lap_max": max(laps) if laps else 0.0, "lap_min": min(laps) if laps else 0.0,
                "lap_ratio": round(max(laps) / max(1e-6, min(laps)), 3) if laps else 0.0,
                "preset": preset, "total_bytes": sum(r["bytes"] for r in records),
            }, args.metadata_out)
            print(f"[META] {args.metadata_out}")
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    return 1 if errors > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
