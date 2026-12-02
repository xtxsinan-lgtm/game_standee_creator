#!/usr/bin/env python3
"""Deterministic character portrait / standee processing & optional generation pipeline.

Supports both opaque framed bust portraits (seamless deterministic top-backdrop
extension + flat-clipped polygon heal + polish) and transparent RGBA cutout standees
(magenta/green chroma key with neutral/luminance white-collar protection, exterior-only
border flood key, near-component small-part rescue, edge despill & premultiplied resize).
Zero SciPy dependency (uses Pillow + NumPy + OpenCV).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import copy
import io
import math
import os
import sys
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _io_utils import (  # noqa: E402
    IMAGE_EXTS, atomic_save_image, det_seed_sha256, find_asset,
    load_font, load_json, parse_size, save_json_sorted, smoothstep,
)

DEFAULT_W, DEFAULT_H = 300, 400


def _gauss_2d(arr: np.ndarray, sigma: float, border: int = cv2.BORDER_REFLECT) -> np.ndarray:
    if sigma <= 1e-4:
        return arr.astype(np.float32, copy=True)
    k = max(3, int(round(sigma * 6.0)) | 1)
    return cv2.GaussianBlur(arr.astype(np.float32), (k, k), sigmaX=sigma, sigmaY=sigma, borderType=border)


def _gauss_1d_axis0(arr_2d: np.ndarray, sigma: float) -> np.ndarray:
    if sigma <= 1e-4 or arr_2d.shape[0] <= 1:
        return arr_2d.astype(np.float32, copy=True)
    k = max(3, int(round(sigma * 6.0)) | 1)
    return cv2.GaussianBlur(arr_2d[:, None, :].astype(np.float32), (1, k), sigmaX=0.0, sigmaY=sigma, borderType=cv2.BORDER_REPLICATE)[:, 0, :]


def _premul_resize_rgba(im: Image.Image, size: tuple[int, int], box: tuple[float, float, float, float] | None = None) -> Image.Image:
    """Resize RGBA in premultiplied color space to avoid dark/colored contour halos."""
    rgba = np.asarray(im.convert("RGBA"), dtype=np.float32) / 255.0
    pm_u8 = (np.clip(rgba[..., :3] * rgba[..., 3:4], 0.0, 1.0) * 255.0).astype(np.uint8)
    a_u8 = (np.clip(rgba[..., 3], 0.0, 1.0) * 255.0).astype(np.uint8)
    pm_r = np.asarray(Image.fromarray(pm_u8).resize(size, Image.LANCZOS, box=box), dtype=np.float32) / 255.0
    a_r = np.asarray(Image.fromarray(a_u8).resize(size, Image.LANCZOS, box=box), dtype=np.float32) / 255.0
    rgb_r = np.where(a_r[..., None] > 1e-4, pm_r / np.maximum(a_r[..., None], 1e-4), 0.0)
    return Image.fromarray((np.dstack([np.clip(rgb_r, 0.0, 1.0), np.clip(a_r, 0.0, 1.0)]) * 255.0).astype(np.uint8))


def _despeckle_with_rescue(
    alpha: np.ndarray, *, alpha_thr: float = 0.25, min_area: int = 120,
    min_area_frac: float = 0.01, rescue_radius: int = 18, rescue_min_area: int = 8,
) -> np.ndarray:
    """O(H*W) connected-component despeckle with single-dilate near-subject small-part rescue."""
    num, labels, stats, _ = cv2.connectedComponentsWithStats((alpha > alpha_thr).astype(np.uint8), connectivity=8)
    if num <= 1:
        return alpha
    areas = stats[1:, cv2.CC_STAT_AREA].astype(np.float32)
    keep = np.zeros(num, dtype=bool)
    keep[1:] = areas >= max(float(min_area), float(min_area_frac) * float(areas.max()))
    if not keep.any():
        keep[1 + int(np.argmax(areas))] = True
    if rescue_radius > 0 and rescue_min_area > 0:
        ks = max(3, int(rescue_radius) * 2 + 1)
        near = cv2.dilate(keep[labels].astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ks, ks)), iterations=1) > 0
        for cid in np.unique(labels[near & (labels > 0)]):
            if not keep[cid] and stats[cid, cv2.CC_STAT_AREA] >= rescue_min_area:
                keep[cid] = True
    return np.where(keep[labels], alpha, 0.0).astype(np.float32)


def cutout_portrait(
    im: Image.Image, *, mode: str = "auto", border_px: int = 6,
    border_tol: float = 28.0, rescue_radius: int = 18, min_area: int = 120,
) -> Image.Image:
    """Extract clean RGBA standee while preserving white collars, gray beards & feather tips."""
    if mode not in ("auto", "magenta", "green", "border"):
        raise ValueError(f"Unsupported cutout mode {mode!r}; choose auto, magenta, green, or border")
    rgb = np.asarray(im.convert("RGB"), dtype=np.float32)
    h, w, _ = rgb.shape
    b = max(1, min(border_px, h // 4, w // 4))
    border = np.concatenate([rgb[:b].reshape(-1, 3), rgb[-b:].reshape(-1, 3), rgb[:, :b].reshape(-1, 3), rgb[:, -b:].reshape(-1, 3)], axis=0)
    bg = np.median(border, axis=0)
    resolved = mode
    if mode == "auto":
        resolved = "magenta" if (min(bg[0], bg[2]) - bg[1]) > 55.0 else ("green" if (bg[1] - max(bg[0], bg[2])) > 55.0 else "border")

    r, g, bl = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    sat = np.maximum(np.maximum(r, g), bl) - np.minimum(np.minimum(r, g), bl)
    bg_dist = np.linalg.norm(rgb - bg[None, None, :], axis=-1)
    out_rgb = rgb.copy()

    if resolved in ("magenta", "green"):
        if resolved == "magenta":
            mn_rb = np.minimum(r, bl)
            excess = mn_rb - g
            neutral_guard = (sat < 40.0) | (r < 88.0) | (bl < 88.0) | (g > 0.72 * mn_rb)
        else:
            mx_rb = np.maximum(r, bl)
            excess = g - mx_rb
            neutral_guard = (sat < 40.0) | (g < 88.0) | (mx_rb > 0.72 * g)
        alpha = np.where(neutral_guard, 1.0, np.maximum(1.0 - smoothstep(excess, 18.0, 92.0), smoothstep(bg_dist, 42.0, 125.0) * 0.85)).astype(np.float32)
        alpha = _despeckle_with_rescue(alpha, min_area=min_area, rescue_radius=rescue_radius)
        fringe = (alpha > 0.02) & (alpha < 0.98)
        if fringe.any():
            unmixed = np.clip((rgb[fringe] - (1.0 - alpha[fringe, None]) * bg[None, :]) / np.maximum(alpha[fringe, None], 0.22), 0.0, 255.0)
            wu = smoothstep(alpha[fringe], 0.02, 0.85)[:, None]
            out_rgb[fringe] = unmixed * wu + rgb[fringe] * (1.0 - wu)
        spill_w = np.where((alpha > 0.01) & (alpha < 0.96), 1.0 - alpha * 0.5, 0.0)
        if resolved == "magenta":
            cap = np.maximum(out_rgb[..., 1], (np.minimum(out_rgb[..., 0], out_rgb[..., 2]) + out_rgb[..., 1]) * 0.5)
            out_rgb[..., 0] = np.where(out_rgb[..., 0] > cap, out_rgb[..., 0] * (1.0 - spill_w) + cap * spill_w, out_rgb[..., 0])
            out_rgb[..., 2] = np.where(out_rgb[..., 2] > cap, out_rgb[..., 2] * (1.0 - spill_w) + cap * spill_w, out_rgb[..., 2])
        else:
            cap = np.maximum(out_rgb[..., 0], out_rgb[..., 2])
            out_rgb[..., 1] = np.where(out_rgb[..., 1] > cap, out_rgb[..., 1] * (1.0 - spill_w) + cap * spill_w, out_rgb[..., 1])
    else:
        _, labels, _, _ = cv2.connectedComponentsWithStats((bg_dist <= border_tol).astype(np.uint8), connectivity=4)
        border_ids = set(np.unique(np.concatenate([labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1]]))) - {0}
        ext_bg = np.isin(labels, list(border_ids)) if border_ids else np.zeros((h, w), dtype=bool)
        near_bg = cv2.dilate(ext_bg.astype(np.uint8), np.ones((5, 5), np.uint8), iterations=1) > 0
        alpha = np.where(near_bg & (~ext_bg), np.minimum((~ext_bg).astype(np.float32), smoothstep(bg_dist, border_tol * 0.65, border_tol * 1.95)), (~ext_bg).astype(np.float32))
        alpha = _despeckle_with_rescue(alpha, min_area=min_area, rescue_radius=rescue_radius)
        fringe = (alpha > 0.05) & (alpha < 0.95)
        if fringe.any():
            out_rgb[fringe] = np.clip((rgb[fringe] - (1.0 - alpha[fringe, None]) * bg[None, :]) / np.maximum(alpha[fringe, None], 0.25), 0.0, 255.0)

    out_rgb = np.where(alpha[..., None] > 0.005, out_rgb, 0.0)
    return Image.fromarray(np.dstack([np.clip(out_rgb, 0.0, 255.0), np.clip(alpha * 255.0, 0.0, 255.0)]).astype(np.uint8))


def _synth_backdrop_patch(col_color: np.ndarray, height: int, std: np.ndarray, seed_key: str) -> np.ndarray:
    w = col_color.shape[0]
    rng = np.random.default_rng(det_seed_sha256(seed_key))
    fine = rng.normal(0.0, 1.0, (height, w, 1)).astype(np.float32) * (std[None, None, :] * 0.55)
    c2 = _gauss_2d(rng.normal(0.0, 1.0, (height, w)).astype(np.float32), sigma=5.0)
    coarse = (c2 / (float(np.std(c2)) + 1e-6))[..., None] * (std[None, None, :] * 0.55)
    return np.clip(np.broadcast_to(col_color[None, :, :], (height, w, 3)) + fine + coarse, 0.0, 255.0)


def _estimate_top_backdrop(arr: np.ndarray, strip_h: int = 48) -> tuple[np.ndarray, np.ndarray]:
    h, w, _ = arr.shape
    sh = min(strip_h, h)
    strip = arr[:sh].astype(np.float32)
    gmed = np.median(strip.reshape(-1, 3), axis=0)
    clean = np.linalg.norm(strip - gmed, axis=2) < 16.0
    nh = min(24, sh)
    cols = np.empty((w, 3), dtype=np.float32)
    for x in range(w):
        cm = clean[:nh, x]
        cols[x] = np.median(strip[:nh, x][cm], axis=0) if int(cm.sum()) >= 4 else (np.median(strip[:, x][clean[:, x]], axis=0) if int(clean[:, x].sum()) >= 4 else gmed)
    cols = _gauss_1d_axis0(cols, sigma=30.0)
    res = (strip - cols[None, :, :])[clean]
    std = np.std(res, axis=0) if len(res) > 100 else np.array([2.5, 2.2, 1.8], dtype=np.float32)
    return cols, np.clip(std, 1.0, 4.5).astype(np.float32)


def heal_backdrop_polygon(arr: np.ndarray, poly_norm: list[list[float]], char_id: str) -> np.ndarray:
    """Feather-heal a normalized top-border polygon (removes flat-clipped clouds/motifs)."""
    h, w, _ = arr.shape
    pts = [(float(px) * w, float(py) * h) for px, py in poly_norm]
    my = min(h, int(math.ceil(max(py for _, py in pts))) + 16)
    mask = Image.new("L", (w, my), 0)
    ImageDraw.Draw(mask).polygon(pts, fill=255)
    a = np.clip(_gauss_2d(np.asarray(mask, dtype=np.float32) / 255.0, sigma=2.2), 0.0, 1.0)[..., None]
    cols, std = _estimate_top_backdrop(arr, strip_h=min(my, 140))
    patch = _synth_backdrop_patch(cols, my, std, f"{char_id}:heal")
    out = arr.copy()
    out[:my] = np.clip(arr[:my].astype(np.float32) * (1.0 - a) + patch * a, 0.0, 255.0).astype(np.uint8)
    return out


def extend_top_backdrop(arr: np.ndarray, pad_top: int, char_id: str) -> np.ndarray:
    """Seamlessly extend top backdrop headroom when lowering an elevated eye-line (`y_top < 0`)."""
    if pad_top <= 0:
        return arr
    cols, std = _estimate_top_backdrop(arr, strip_h=48)
    top_canvas = _synth_backdrop_patch(cols, pad_top, std, f"{char_id}:top")
    out = np.vstack([top_canvas, arr.astype(np.float32)])
    bh = min(12, arr.shape[0], pad_top)
    clean = np.linalg.norm(arr[:bh].astype(np.float32) - cols[None, :, :], axis=2) < 16.0
    for dy in range(bh):
        a = (dy + 1.0) / (bh + 1.0)
        out[pad_top + dy] = np.where(clean[dy, :, None], top_canvas[pad_top - 1 - dy] * (1.0 - a) + out[pad_top + dy] * a, out[pad_top + dy])
    return np.clip(out, 0.0, 255.0).astype(np.uint8)


def solve_framing(
    eye_y: float, face_size: float, targets: dict[str, Any], *,
    face_cx: float = 0.5, raw_aspect: float | None = None,
    target_aspect: float = DEFAULT_W / DEFAULT_H, max_scale_override: float | None = None,
) -> dict[str, float]:
    """Closed-form solver mapping measured `(eye_y, face_size)` to aligned `framing` dict."""
    if face_size <= 0.0:
        raise ValueError(f"face_size must be positive, got {face_size}")
    min_s = float(targets["min_scale"])
    max_s = min(float(targets["max_scale"]), float(max_scale_override)) if max_scale_override is not None else float(targets["max_scale"])
    if max_s < min_s or min_s <= 0.0:
        raise ValueError(f"Invalid scale bounds [{min_s}, {max_s}]")
    r_ar = float(raw_aspect if raw_aspect is not None else targets.get("raw_aspect", target_aspect))
    scale = max(min_s, min(max_s, float(targets["target_face_size"]) / float(face_size)))
    crop_h = 1.0 / scale
    crop_w = min(1.0, crop_h * (target_aspect / max(1e-6, r_ar)))
    x_left = max(0.0, min(1.0 - crop_w, float(face_cx) - crop_w * 0.5))
    y_top = min(1.0 - crop_h, float(eye_y) - float(targets["target_eye_y"]) / scale)
    return {
        "eye_y": round(float(eye_y), 5), "face_size": round(float(face_size), 5),
        "scale": round(float(scale), 5), "x_left": round(float(x_left), 5), "y_top": round(float(y_top), 5),
    }


def estimate_landmarks_simple(im: Image.Image) -> tuple[float, float, float]:
    """Estimate normalized `(eye_y, face_size, face_cx)` via OpenCV Haar or silhouette fallback."""
    rgb = np.asarray(im.convert("RGB"), dtype=np.uint8)
    h, w, _ = rgb.shape
    cdir = getattr(getattr(cv2, "data", None), "haarcascades", "")
    xml = os.path.join(cdir, "haarcascade_frontalface_default.xml") if cdir else ""
    if xml and os.path.isfile(xml):
        faces = cv2.CascadeClassifier(xml).detectMultiScale(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), 1.1, 4, minSize=(max(16, w // 12), max(16, h // 12)))
        if len(faces) > 0:
            fx, fy, fw, fh = max(faces, key=lambda b: b[2] * b[3])
            return float((fy + fh * 0.42) / h), float(fh / h), float((fx + fw * 0.5) / w)
    if im.mode == "RGBA":
        fg = np.asarray(im)[..., 3] > 128
    else:
        bg = np.median(np.vstack([rgb[:4, :4].reshape(-1, 3), rgb[:4, -4:].reshape(-1, 3)]), axis=0).astype(np.float32)
        fg = np.linalg.norm(rgb.astype(np.float32) - bg, axis=-1) > 25.0
    ys, xs = np.where(fg)
    if len(ys) == 0:
        return 0.37, 0.156, 0.5
    top, span = int(ys.min()), max(1, int(ys.max() - ys.min()))
    head_xs = xs[ys <= top + int(span * 0.30)]
    return float((top + span * 0.16) / h), float(max(0.08, min(0.30, (span * 0.24) / h))), float(head_xs.mean() / w) if len(head_xs) else 0.5


def crop_headsafe(im: Image.Image, out_w: int = DEFAULT_W, out_h: int = DEFAULT_H, *, top_bias: float = 0.18, transparent: bool = False) -> Image.Image:
    src = im.convert("RGBA") if transparent else im.convert("RGB")
    w, h = src.size
    tar, car = out_w / float(out_h), w / float(h)
    box: tuple[float, float, float, float] = (0.0, 0.0, float(w), float(h))
    if abs(car - tar) > 0.004:
        if car > tar:
            nw = h * tar
            box = ((w - nw) * 0.5, 0.0, (w + nw) * 0.5, float(h))
        else:
            nh = w / tar
            y0 = (h - nh) * top_bias
            box = (0.0, y0, float(w), y0 + nh)
    return _premul_resize_rgba(src, (out_w, out_h), box=box) if transparent else src.resize((out_w, out_h), Image.LANCZOS, box=box)


def apply_framing(im: Image.Image, char_id: str, framing: dict[str, Any], *, out_w: int = DEFAULT_W, out_h: int = DEFAULT_H, transparent: bool = False) -> Image.Image:
    """Apply eye-line & face-height normalized crop (`y_top < 0` seamlessly pads top)."""
    scale = float(framing["scale"])
    if scale <= 0.0:
        raise ValueError(f"Invalid framing.scale for {char_id}: {scale}")
    tar = out_w / float(out_h)
    src = im.convert("RGBA") if transparent else im.convert("RGB")
    rw, rh = src.size
    crop_h = rh / scale
    crop_w = crop_h * tar
    if crop_w > rw:
        crop_w, crop_h = float(rw), float(rw) / tar
    x_left = max(0.0, min(rw - crop_w, float(framing["x_left"]) * rw))
    y_top = min(rh - crop_h, float(framing["y_top"]) * rh)
    pad_top = max(0, int(math.ceil(-y_top)))
    y_adj = y_top + pad_top
    box = (x_left, y_adj, x_left + crop_w, y_adj + crop_h)
    if transparent:
        if pad_top > 0:
            canvas = Image.new("RGBA", (rw, rh + pad_top), (0, 0, 0, 0))
            canvas.paste(src, (0, pad_top))
            src = canvas
        return _premul_resize_rgba(src, (out_w, out_h), box=box)
    arr = np.asarray(src)
    poly = framing.get("heal_top_poly")
    if isinstance(poly, list) and len(poly) >= 3:
        arr = heal_backdrop_polygon(arr, poly, char_id)
    if pad_top > 0:
        arr = extend_top_backdrop(arr, pad_top, char_id)
    return Image.fromarray(arr).resize((out_w, out_h), Image.LANCZOS, box=box)


def polish_portrait(im: Image.Image, *, vignette: float = 0.14, sharpen_pct: int = 42) -> Image.Image:
    if im.mode == "RGBA":
        rgb = im.convert("RGB").filter(ImageFilter.UnsharpMask(radius=1.0, percent=min(35, sharpen_pct), threshold=3)) if sharpen_pct > 0 else im.convert("RGB")
        return Image.merge("RGBA", (*rgb.split(), im.split()[3]))
    out = im.convert("RGB").filter(ImageFilter.UnsharpMask(radius=1.1, percent=int(sharpen_pct), threshold=2)) if sharpen_pct > 0 else im.convert("RGB")
    if vignette <= 0.0:
        return out
    w, h = out.size
    arr = np.asarray(out, dtype=np.float32) / 255.0
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    edge = np.sqrt((((xx / w - 0.5) * 2.0) * 0.92) ** 2 + (((yy / h - 0.5) * 2.0) * 0.95) ** 2)
    vig = (np.clip((edge - 0.92) / 0.55, 0.0, 1.0) ** 1.6) * float(vignette)
    return Image.fromarray((np.clip(arr * (1.0 - vig[..., None]), 0.0, 1.0) * 255.0).astype(np.uint8))


def _pick_key(faction: str, mapping: dict[str, Any]) -> str:
    for k in (faction, "default", "other", "any"):
        if k in mapping:
            return k
    return sorted(mapping)[0]


def build_prompt(spec: dict[str, Any], char_id: str, bg_variant: str | None = None) -> str:
    """Assemble deterministic theme-agnostic generation prompt from `spec.json`."""
    chars = spec["characters"]
    if char_id not in chars:
        raise ValueError(f"Unknown char_id in spec: {char_id!r}")
    ch, st = chars[char_id], spec["style_anchor"]
    pal = st.get("palette") or {}
    fac = str(ch.get("faction") or "default")
    pal_line = pal.get(_pick_key(fac, pal), "") if pal else ""
    base_col, ink_col = pal.get("backdrop_base") or pal.get("silk_base") or "", pal.get("ink_line") or ""

    bg_clause = ""
    bvs = spec.get("bg_variants") or {}
    if bvs:
        chosen = bg_variant or next((k for k, v in bvs.items() if isinstance(v, dict) and v.get("approved_default")), sorted(bvs)[0])
        if chosen not in bvs:
            raise ValueError(f"Unknown bg_variant {chosen!r}; expected {sorted(bvs)}")
        bgs = bvs[chosen]
        pc = bgs.get("prompt_clause")
        bg_clause = str(pc[_pick_key(fac, pc)]) if (isinstance(pc, dict) and pc) else (str(pc) if isinstance(pc, str) else "")
        layouts = bgs.get("layouts") or []
        if layouts:
            bg_clause = f"{bg_clause} {layouts[sorted(chars).index(char_id) % len(layouts)]} Vary background motif placement fresh per this layout."

    title = f"{ch['name']} / {ch['courtesy']}" if ch.get("courtesy") else str(ch["name"])
    refs = st.get("reference_assets") or st.get("native_game_references") or []
    ref_txt = f" Match visual grammar of native references ({', '.join(Path(r).name for r in refs[:5])})." if refs else ""
    avoid = "; ".join(str(x) for x in (st.get("avoid_explicit") or []))
    parts = [
        f"{st.get('project_context', '2D strategy game character bust portrait')} ({char_id} · {title}).",
        f"Style: {st.get('linework', '')} {st.get('shading_and_detail', '')}{ref_txt}".strip(),
        f"Palette: {pal_line}" + (f", backdrop base {base_col}" if base_col else "") + (f", line ink {ink_col}." if ink_col else "."),
        f"Framing: {st.get('approved_format_keep', '3:4 vertical half-body bust portrait, subject grounded cleanly at lower edge, zero text, zero borders.')}",
        f"Subject: {ch['age_build']}; expression & features: {ch['face_mood']}; headgear: {ch['headgear']}; attire: {ch['attire']}; pose & prop: {ch['prop_pose']}.",
        bg_clause.strip(),
        f"Strictly avoid: {avoid}." if avoid else "",
    ]
    return " ".join(p for p in parts if p)


def _generate_one_gemini(char_id: str, prompt: str, dst: Path, *, model: str, aspect: str, max_retries: int, base_delay: float) -> Path:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set.")
    try:
        from google import genai  # type: ignore
        from google.genai import types  # type: ignore
    except ImportError as exc:
        raise RuntimeError("Optional package 'google-genai' is not installed. Run: pip install google-genai") from exc
    client = genai.Client(api_key=api_key)
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            resp = client.models.generate_content(
                model=model, contents=prompt,
                config=types.GenerateContentConfig(response_modalities=["IMAGE"], image_config=types.ImageConfig(aspect_ratio=aspect)),
            )
            for cand in getattr(resp, "candidates", []) or []:
                for part in getattr(getattr(cand, "content", None), "parts", []) or []:
                    data = getattr(getattr(part, "inline_data", None), "data", None)
                    if data:
                        atomic_save_image(Image.open(io.BytesIO(data)), dst)
                        return dst
            raise RuntimeError(f"Gemini returned no image bytes for {char_id}")
        except Exception as exc:
            last_exc = exc
            if not any(t in str(exc).lower() for t in ("429", "resource_exhausted", "quota", "503", "500", "timeout")) or attempt >= max_retries:
                break
            wait_s = base_delay * (2.0 ** attempt) * (0.85 + 0.30 * ((det_seed_sha256(f"{char_id}:{attempt}") % 1000) / 1000.0))
            print(f"[RETRY] {char_id} attempt {attempt + 1}/{max_retries} in {wait_s:.1f}s", file=sys.stderr)
            time.sleep(wait_s)
    raise RuntimeError(f"Generation failed for {char_id}: {last_exc}")


def write_manifest(char_ids: list[str], out_dir: Path, *, w: int, h: int, ext: str, base_label: str, extra_sizes: list[tuple[int, int]] = ()) -> Path:
    avail = {cid: f"{cid}.{ext}" for cid in sorted(char_ids) if (out_dir / f"{cid}.{ext}").is_file() and (out_dir / f"{cid}.{ext}").stat().st_size > 0}
    manifest: dict[str, Any] = {"base": base_label, "format": ext.upper(), "h": int(h), "portraits": avail, "w": int(w)}
    if extra_sizes:
        manifest["extra_sizes"] = [f"{ew}x{eh}" for ew, eh in extra_sizes]
    dst = out_dir / "manifest.json"
    save_json_sorted(manifest, dst)
    return dst


def build_contact_sheet(chars: dict[str, dict[str, Any]], ids: list[str], out_dir: Path, out_path: Path, *, ext: str, cols: int = 6, cw: int = 180, ch: int = 240) -> Path:
    pad, lbl_h = 12, 36
    rows = max(1, (len(ids) + cols - 1) // cols)
    sheet = Image.new("RGB", (cols * (cw + pad) + pad, rows * (ch + lbl_h + pad) + pad), (30, 22, 16))
    draw, fn, fs = ImageDraw.Draw(sheet), load_font(15), load_font(11)
    for idx, cid in enumerate(ids):
        r, c = divmod(idx, cols)
        x, y = pad + c * (cw + pad), pad + r * (ch + lbl_h + pad)
        fp = out_dir / f"{cid}.{ext}"
        if fp.is_file():
            im = Image.open(fp)
            if im.mode == "RGBA":
                bg = Image.new("RGBA", im.size, (52, 46, 40, 255))
                bg.alpha_composite(im)
                im = bg.convert("RGB")
            sheet.paste(im.convert("RGB").resize((cw, ch), Image.LANCZOS), (x, y))
        else:
            draw.rectangle([x, y, x + cw - 1, y + ch - 1], fill=(54, 40, 32))
            draw.text((x + 12, y + ch // 2 - 8), "MISSING", fill=(230, 120, 90), font=fn)
        draw.rectangle([x, y, x + cw - 1, y + ch - 1], outline=(185, 148, 86), width=1)
        ch_d = chars[cid]
        draw.text((x + 4, y + ch + 3), str(ch_d.get("name") or cid)[:18], fill=(246, 234, 206), font=fn)
        draw.text((x + 4, y + ch + 21), f"{ch_d.get('faction', '')} · {ch_d.get('role', '')}"[:24], fill=(196, 174, 138), font=fs)
    atomic_save_image(sheet, out_path, quality=92)
    return out_path


def _run_generate(args: argparse.Namespace, spec: dict[str, Any], target_ids: list[str]) -> int:
    if args.raw_dir is None:
        print("[FAIL] --generate requires --raw-dir", file=sys.stderr)
        return 1
    if not (1 <= args.concurrency <= 4):
        print("[FAIL] --concurrency must be between 1 and 4 (recommended <= 2)", file=sys.stderr)
        return 1
    args.raw_dir.mkdir(parents=True, exist_ok=True)
    todo = []
    for cid in target_ids:
        ex = find_asset(cid, args.raw_dir)
        if ex is not None and args.resume and not args.force:
            print(f"[SKIP] raw exists: {ex.name}")
            continue
        todo.append((cid, build_prompt(spec, cid, args.bg), args.raw_dir / f"{cid}.png"))
    if args.backend == "dry-run":
        for cid, prompt, dst in todo:
            print(f"[DRY-RUN] would generate {cid} -> {dst} ({len(prompt)} chars)")
        return 0
    if not os.environ.get("GEMINI_API_KEY", "").strip():
        print("[FAIL] GEMINI_API_KEY environment variable is required for --backend gemini", file=sys.stderr)
        return 1
    errs = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futs = {pool.submit(_generate_one_gemini, c, p, d, model=args.model, aspect=args.aspect, max_retries=args.max_retries, base_delay=args.base_delay): c for c, p, d in todo}
        for fut in concurrent.futures.as_completed(futs):
            try:
                print(f"[GEN] {futs[fut]} -> {fut.result()}")
            except Exception as exc:
                errs += 1
                print(f"[FAIL] {exc}", file=sys.stderr)
    return 1 if errs else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build prompts, optionally generate, key, frame, and export character portraits.")
    ap.add_argument("ids", nargs="*", help="Optional subset of character IDs to process")
    ap.add_argument("--spec", type=Path, required=True, help="Portrait spec JSON path")
    ap.add_argument("--raw-dir", type=Path, help="Input raw portrait directory (and output for --generate)")
    ap.add_argument("--out-dir", type=Path, help="Output directory for processed portraits + manifest.json")
    ap.add_argument("--base-label", default="portraits", help="Relative `base` field stored in manifest.json")
    ap.add_argument("--size", default=f"{DEFAULT_W}x{DEFAULT_H}", help="Primary output WxH (default: 300x400)")
    ap.add_argument("--extra-sizes", default="", help="Optional comma-separated extra WxH exports (e.g. 150x200,96x128)")
    ap.add_argument("--format", dest="fmt", choices=("webp", "png"), default="webp", help="Output format")
    ap.add_argument("--quality", type=int, default=90, help="WebP quality (default: 90)")
    ap.add_argument("--cutout", choices=("none", "auto", "magenta", "green", "border"), default="none", help="Optional transparent standee keying")
    ap.add_argument("--border-tol", type=float, default=28.0, help="Color tolerance for --cutout border mode")
    ap.add_argument("--no-polish", action="store_true", help="Disable unsharp mask & corner vignette")
    ap.add_argument("--auto-frame", action="store_true", help="Estimate missing framing landmarks automatically")
    ap.add_argument("--write-framing-spec", type=Path, help="Write sorted spec copy with solved framing entries")
    ap.add_argument("--resume", action="store_true", help="Skip already exported characters")
    ap.add_argument("--force", action="store_true", help="Overwrite existing outputs even with --resume")
    ap.add_argument("--allow-missing", action="store_true", help="Skip missing raw files instead of failing")
    ap.add_argument("--status", action="store_true", help="Print raw/output completeness summary and exit")
    ap.add_argument("--prompt", help="Print deterministic prompt for `<char_id>`, `pilot`, or `all`")
    ap.add_argument("--bg", help="Background variant key for --prompt / --generate")
    ap.add_argument("--generate", action="store_true", help="Generate raw images using pluggable backend")
    ap.add_argument("--backend", choices=("gemini", "dry-run"), default="gemini", help="Generation backend")
    ap.add_argument("--model", default="gemini-2.5-flash-image", help="Gemini image model name")
    ap.add_argument("--aspect", default="3:4", help="Requested aspect ratio (default: 3:4)")
    ap.add_argument("--concurrency", type=int, default=1, help="Max parallel generation requests (<= 2 recommended; cap 4)")
    ap.add_argument("--max-retries", type=int, default=4, help="Retry count on HTTP 429/503")
    ap.add_argument("--base-delay", type=float, default=2.0, help="Base exponential backoff seconds")
    ap.add_argument("--sheet", type=Path, help="Write contact sheet after processing")
    args = ap.parse_args(argv)
    try:
        spec = load_json(args.spec, reject_duplicates=True)
        chars = spec.get("characters")
        if not isinstance(chars, dict) or not chars:
            raise ValueError(f"Spec missing non-empty 'characters' object: {args.spec}")
        out_w, out_h = parse_size(args.size)
        extra_sizes = [parse_size(tok) for tok in args.extra_sizes.split(",") if tok.strip()]
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1

    all_ids = sorted(chars)
    if args.prompt:
        try:
            q_ids = (spec.get("pilot_ids") or all_ids[:6]) if args.prompt == "pilot" else (all_ids if args.prompt == "all" else [args.prompt])
            for cid in q_ids:
                print((f"\n[{cid}]\n" if len(q_ids) > 1 or args.prompt in ("pilot", "all") else "") + build_prompt(spec, cid, args.bg))
        except Exception as exc:
            print(f"[FAIL] {exc}", file=sys.stderr)
            return 1
        return 0

    only = list(dict.fromkeys(args.ids))
    unknown = sorted(c for c in only if c not in chars)
    if unknown:
        print(f"[FAIL] Unknown character ID(s): {', '.join(unknown)}", file=sys.stderr)
        return 1
    target_ids, ext = (only or all_ids), args.fmt.lower()

    if args.status:
        if not (args.raw_dir and args.out_dir):
            print("[FAIL] --status requires --raw-dir and --out-dir", file=sys.stderr)
            return 1
        mr = [c for c in target_ids if find_asset(c, args.raw_dir) is None]
        mo = [c for c in target_ids if not (args.out_dir / f"{c}.{ext}").is_file()]
        print(f"Total: {len(target_ids)} | raw: {len(target_ids)-len(mr)}/{len(target_ids)} | {ext}: {len(target_ids)-len(mo)}/{len(target_ids)}")
        return 0

    if args.generate:
        rc = _run_generate(args, spec, target_ids)
        if rc != 0 or args.out_dir is None:
            return rc

    if not (args.raw_dir and args.out_dir) or not args.raw_dir.is_dir():
        print("[FAIL] Provide existing --raw-dir and --out-dir", file=sys.stderr)
        return 1

    args.out_dir.mkdir(parents=True, exist_ok=True)
    updated_spec = copy.deepcopy(spec)
    targets = spec.get("framing_targets") or dict(max_eye_y_dev=0.016, max_scale=1.25, min_scale=1.0, target_eye_y=0.37, target_face_size=0.156)
    processed = skipped = errors = 0

    for cid in target_ids:
        dst = args.out_dir / f"{cid}.{ext}"
        if args.resume and not args.force and dst.is_file() and dst.stat().st_size > 0:
            skipped += 1
            continue
        src = find_asset(cid, args.raw_dir, IMAGE_EXTS)
        if src is None:
            if args.allow_missing:
                skipped += 1
                continue
            errors += 1
            print(f"[FAIL] missing raw image for {cid}", file=sys.stderr)
            continue
        try:
            raw_im = Image.open(src)
            transparent = args.cutout != "none" or (raw_im.mode == "RGBA" and int(np.asarray(raw_im)[..., 3].min()) < 250)
            work_im = cutout_portrait(raw_im, mode=args.cutout, border_tol=args.border_tol) if args.cutout != "none" else (raw_im.convert("RGBA") if transparent else raw_im.convert("RGB"))
            fr = chars[cid].get("framing")
            if fr is None and args.auto_frame:
                ey, fs, fcx = estimate_landmarks_simple(work_im)
                fr = solve_framing(ey, fs, targets, face_cx=fcx, raw_aspect=work_im.width / float(work_im.height), target_aspect=out_w / float(out_h))
                updated_spec["characters"][cid]["framing"] = fr
            elif isinstance(fr, dict) and "scale" not in fr and "eye_y" in fr and "face_size" in fr:
                fr = solve_framing(float(fr["eye_y"]), float(fr["face_size"]), targets, face_cx=float(fr.get("face_cx", 0.5)), raw_aspect=work_im.width / float(work_im.height), target_aspect=out_w / float(out_h), max_scale_override=fr.get("max_scale_override"))
                updated_spec["characters"][cid]["framing"] = fr
            base = apply_framing(work_im, cid, fr, out_w=out_w, out_h=out_h, transparent=transparent) if isinstance(fr, dict) else crop_headsafe(work_im, out_w=out_w, out_h=out_h, transparent=transparent)
            final_im = base if args.no_polish else polish_portrait(base)
            data = atomic_save_image(final_im, dst, fmt=ext.upper(), quality=args.quality, method=6)
            for ew, eh in extra_sizes:
                res = _premul_resize_rgba(final_im, (ew, eh)) if final_im.mode == "RGBA" else final_im.resize((ew, eh), Image.LANCZOS)
                atomic_save_image(res, args.out_dir / f"{ew}x{eh}" / f"{cid}.{ext}", fmt=ext.upper(), quality=args.quality, method=6)
            processed += 1
            print(f"[OK] {dst.name} ({len(data)} B, {final_im.mode})")
        except Exception as exc:
            errors += 1
            print(f"[FAIL] {cid}: {exc}", file=sys.stderr)

    if args.write_framing_spec is not None:
        save_json_sorted(updated_spec, args.write_framing_spec)
    mp = write_manifest(all_ids, args.out_dir, w=out_w, h=out_h, ext=ext, base_label=args.base_label, extra_sizes=extra_sizes)
    print(f"[MANIFEST] {mp} (processed={processed}, skipped={skipped}, errors={errors})")
    if args.sheet is not None:
        print(f"[SHEET] {build_contact_sheet(chars, target_ids, args.out_dir, args.sheet, ext=ext)}")
    return 1 if errors > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
