#!/usr/bin/env python3
"""Quantitative portrait / standee alignment & pixel QA gate.

Generalizes `test_portrait_alignment.py` across BOTH:
  - Opaque framed bust portraits (top-backdrop color, bottom torso presence,
    seamless top-extension row luminance jump, flat-clipped dark cloud detection)
  - Transparent RGBA cutout standees (4-corner alpha leak, headroom bounds,
    bottom torso anchor, semi-transparent fringe chroma spill)

Plus spec-level geometric verification:
  - `framing_targets` presence & completeness
  - 100% character `framing` coverage
  - Projected eye-line height convergence (`eye_span <= max_eye_span`, `max_err <= max_eye_y_dev`)
  - Projected face-size convergence (`[min_face_size, max_face_size]` and `ratio <= max_face_ratio`)
  - Scale range & bottom/left/right crop zero out-of-bounds
  - Deterministic `apply_framing()` byte-exact SHA-256 self-check
  - Optional horizontal ruler contact sheet (`--sheet-out`)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _io_utils import (  # noqa: E402
    atomic_save_image,
    atomic_write_text,
    find_asset,
    load_font,
    load_json,
    parse_rgb,
    parse_size,
    save_json_sorted,
    sha256_bytes,
)
from process_portraits import apply_framing  # noqa: E402


def _measure_spill(rgba_f: np.ndarray, key: str) -> float:
    """Mean normalized chroma excess (0..1) on semi-transparent border pixels."""
    a = rgba_f[..., 3] / 255.0
    fringe = (a > 0.05) & (a < 0.85)
    if int(fringe.sum()) < 8:
        return 0.0
    r, g, b = rgba_f[fringe, 0], rgba_f[fringe, 1], rgba_f[fringe, 2]
    if key == "magenta":
        ex = np.maximum(0.0, np.minimum(r, b) - g) / 255.0
    elif key == "green":
        ex = np.maximum(0.0, g - np.maximum(r, b)) / 255.0
    else:
        ex_m = np.maximum(0.0, np.minimum(r, b) - g) / 255.0
        ex_g = np.maximum(0.0, g - np.maximum(r, b)) / 255.0
        ex = np.maximum(ex_m, ex_g)
    return float(ex.mean())


def _draw_dashed_hline(draw: ImageDraw.ImageDraw, x0: int, x1: int, y: int, color: tuple[int, int, int], dash: int = 6) -> None:
    x = x0
    while x < x1:
        draw.line([(x, y), (min(x1, x + dash - 1), y)], fill=color, width=1)
        x += dash * 2


def build_ruler_sheet(
    rows: list[dict[str, Any]],
    portraits_dir: Path,
    out_path: Path,
    *,
    cell_w: int = 180,
    cell_h: int = 240,
    target_eye_y: float = 0.37,
    headroom_y: float = 0.08,
    chin_y: float = 0.48,
    cols: int = 6,
) -> Path:
    pad, lbl_h = 12, 38
    n_rows = max(1, (len(rows) + cols - 1) // cols)
    canvas = Image.new("RGB", (cols * (cell_w + pad) + pad, n_rows * (cell_h + lbl_h + pad) + pad), (24, 20, 16))
    draw = ImageDraw.Draw(canvas)
    f_lbl = load_font(12)
    f_sub = load_font(10)
    for idx, r in enumerate(rows):
        rr, cc = divmod(idx, cols)
        x = pad + cc * (cell_w + pad)
        y = pad + rr * (cell_h + lbl_h + pad)
        fp = find_asset(r["id"], portraits_dir)
        if fp is not None:
            im = Image.open(fp)
            if im.mode == "RGBA":
                bg = Image.new("RGBA", im.size, (52, 48, 44, 255))
                bg.alpha_composite(im)
                im = bg.convert("RGB")
            else:
                im = im.convert("RGB")
            canvas.paste(im.resize((cell_w, cell_h), Image.LANCZOS), (x, y))
        else:
            draw.rectangle([x, y, x + cell_w - 1, y + cell_h - 1], fill=(58, 30, 26))
        # Horizontal alignment reference lines
        _draw_dashed_hline(draw, x, x + cell_w - 1, y + int(round(headroom_y * cell_h)), (140, 220, 140), dash=4)
        draw.line([(x, y + int(round(target_eye_y * cell_h))), (x + cell_w - 1, y + int(round(target_eye_y * cell_h)))], fill=(0, 235, 255), width=1)
        _draw_dashed_hline(draw, x, x + cell_w - 1, y + int(round(chin_y * cell_h)), (255, 210, 64), dash=5)
        border = (210, 78, 66) if r["issues"] else (112, 180, 118)
        draw.rectangle([x, y, x + cell_w - 1, y + cell_h - 1], outline=border, width=2 if r["issues"] else 1)
        draw.text((x + 3, y + cell_h + 3), f"{r['name']} ({r['id']})"[:24], fill=(246, 236, 214), font=f_lbl)
        eye_s = f"{r['out_eye_y']:.3f}" if r.get("out_eye_y") is not None else "-"
        fs_s = f"{r['out_face_size']:.3f}" if r.get("out_face_size") is not None else "-"
        draw.text((x + 3, y + cell_h + 20), f"eye={eye_s} face={fs_s} {'OK' if not r['issues'] else 'FAIL'}", fill=(186, 172, 148), font=f_sub)
    atomic_save_image(canvas, out_path, quality=92)
    return out_path


def _format_md(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        "# Portrait Alignment & QA Audit Report",
        "",
        f"- **Portraits**: {s['count']} (`{s['size'][0]}×{s['size'][1]}`, mode=`{s['mode']}`)",
        f"- **Eye-line span**: `{s['eye_span']}` | **Face-size ratio**: `{s['face_ratio']}×`",
        f"- **Checks**: `{s['passes']} PASS, {s['fails']} FAIL`",
        "",
        "| ID | Name | Faction | Eye Y | Face Size | Scale | Top Pad | Issues |",
        "| :--- | :--- | :--- | ---: | ---: | ---: | :---: | :--- |",
    ]
    for r in report["characters"]:
        ey = "-" if r.get("out_eye_y") is None else f"{r['out_eye_y']:.4f}"
        fs = "-" if r.get("out_face_size") is None else f"{r['out_face_size']:.4f}"
        sc = "-" if r.get("scale") is None else f"{r['scale']:.3f}"
        tp = "yes" if r.get("top_padded") else "no"
        iss = "; ".join(r["issues"]) if r["issues"] else "OK"
        lines.append(f"| `{r['id']}` | {r['name']} | {r['faction']} | {ey} | {fs} | {sc} | {tp} | {iss} |")
    return "\n".join(lines) + "\n"


def _infer_backdrop_rgb(spec: dict[str, Any], portraits_dir: Path, ids: list[str]) -> np.ndarray:
    pal = (spec.get("style_anchor") or {}).get("palette") or {}
    for k in ("backdrop_base", "silk_base"):
        if pal.get(k):
            try:
                return parse_rgb(pal[k], normalized=False)
            except ValueError:
                pass
    samples: list[np.ndarray] = []
    for cid in ids:
        fp = find_asset(cid, portraits_dir)
        if fp is not None:
            arr = np.asarray(Image.open(fp).convert("RGB"), dtype=np.float32)
            samples.append(arr[0:4, :, :].reshape(-1, 3))
    if samples:
        return np.median(np.vstack(samples), axis=0).astype(np.float32)
    return np.array([216.0, 186.0, 132.0], dtype=np.float32)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Quantitative eye-line, face-scale, seam, and alpha fringe QA gate.")
    ap.add_argument("--spec", type=Path, required=True, help="Portrait spec JSON path")
    ap.add_argument("--portraits-dir", type=Path, required=True, help="Directory holding exported portraits")
    ap.add_argument("--size", default="300x400", help="Expected portrait WxH (default: 300x400)")
    ap.add_argument("--mode", choices=("auto", "opaque", "cutout"), default="auto", help="Pixel audit mode (default: auto)")
    ap.add_argument("--backdrop-rgb", help="Expected top backdrop color '#RRGGBB' (opaque mode; default auto from spec)")
    ap.add_argument("--max-eye-span", type=float, default=0.020, help="Max allowed eye-line span (default: 0.020)")
    ap.add_argument("--min-face-size", type=float, default=0.130, help="Min projected face_size (default: 0.130)")
    ap.add_argument("--max-face-size", type=float, default=0.192, help="Max projected face_size (default: 0.192)")
    ap.add_argument("--max-face-ratio", type=float, default=1.42, help="Max projected face_size max/min ratio (default: 1.42)")
    ap.add_argument("--min-bottom-cov", type=float, default=0.35, help="Min torso coverage along bottom strip (default: 0.35)")
    ap.add_argument("--max-top-dist", type=float, default=48.0, help="Max RGB distance of top edge from backdrop (default: 48.0)")
    ap.add_argument("--max-seam-jump", type=float, default=3.5, help="Max luminance row-median jump across top-pad seam (default: 3.5)")
    ap.add_argument("--max-clipped-cols", type=int, default=12, help="Max flat-clipped dark cloud columns at top-pad seam (default: 12)")
    ap.add_argument("--max-corner-alpha", type=int, default=10, help="Max alpha (0..255) allowed in 4 cutout corners (default: 10)")
    ap.add_argument("--min-headroom", type=float, default=0.02, help="Min top headroom fraction for cutout standees (default: 0.02)")
    ap.add_argument("--max-headroom", type=float, default=0.35, help="Max top headroom fraction for cutout standees (default: 0.35)")
    ap.add_argument("--spill-key", choices=("auto", "magenta", "green", "none"), default="auto", help="Fringe chroma spill check key")
    ap.add_argument("--max-spill", type=float, default=0.14, help="Max mean normalized fringe spill on cutout borders (default: 0.14)")
    ap.add_argument("--skip-determinism", action="store_true", help="Skip synthetic apply_framing() determinism check")
    ap.add_argument("--sheet-out", type=Path, help="Write horizontal alignment ruler contact sheet")
    ap.add_argument("--json-out", type=Path, help="Write sorted JSON audit report")
    ap.add_argument("--md-out", type=Path, help="Write Markdown audit report")
    args = ap.parse_args(argv)

    try:
        spec = load_json(args.spec, reject_duplicates=True)
        chars = spec.get("characters")
        if not isinstance(chars, dict) or not chars:
            raise ValueError(f"Spec missing non-empty 'characters' object: {args.spec}")
        if not args.portraits_dir.is_dir():
            raise FileNotFoundError(f"Portraits directory not found: {args.portraits_dir}")
        pw, ph = parse_size(args.size)
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1

    ids = sorted(chars.keys())
    target_ar = pw / float(ph)
    targets = spec.get("framing_targets")
    checks: list[dict[str, Any]] = []
    passes = 0
    fails = 0

    def record(cond: bool, msg: str) -> None:
        nonlocal passes, fails
        checks.append({"message": msg, "ok": bool(cond)})
        if cond:
            passes += 1
            print(f"[PASS] {msg}")
        else:
            fails += 1
            print(f"[FAIL] {msg}", file=sys.stderr)

    # 1. Spec framing targets & coverage
    req_t = ("target_eye_y", "target_face_size", "max_eye_y_dev", "min_scale", "max_scale")
    has_targets = isinstance(targets, dict) and all(k in targets for k in req_t)
    record(has_targets, "framing_targets complete in spec")

    target_eye = float(targets["target_eye_y"]) if has_targets else 0.37
    target_face = float(targets["target_face_size"]) if has_targets else 0.156
    max_dev = float(targets["max_eye_y_dev"]) if has_targets else 0.016
    min_scale = float(targets["min_scale"]) if has_targets else 1.0
    max_scale = float(targets["max_scale"]) if has_targets else 1.25
    raw_ar = float(targets.get("raw_aspect", target_ar)) if has_targets else target_ar

    rows: list[dict[str, Any]] = []
    row_by_id: dict[str, dict[str, Any]] = {}
    missing_framing: list[str] = []
    out_eyes: list[float] = []
    out_faces: list[float] = []
    scale_errs: list[str] = []
    bound_errs: list[str] = []

    for cid in ids:
        ch = chars[cid]
        r: dict[str, Any] = {
            "audit_grade": str(ch.get("audit_grade") or ""),
            "faction": str(ch.get("faction") or "any"),
            "id": cid,
            "issues": [],
            "name": str(ch.get("name") or cid),
            "out_eye_y": None,
            "out_face_size": None,
            "role": str(ch.get("role") or ""),
            "scale": None,
            "top_padded": False,
        }
        rows.append(r)
        row_by_id[cid] = r
        fr = ch.get("framing")
        req_f = ("eye_y", "face_size", "scale", "x_left", "y_top")
        if not isinstance(fr, dict) or not all(k in fr for k in req_f):
            missing_framing.append(cid)
            r["issues"].append("missing framing")
            continue
        sc = float(fr["scale"])
        xl = float(fr["x_left"])
        yt = float(fr["y_top"])
        ey = float(fr["eye_y"])
        fs = float(fr["face_size"])
        if sc <= 0:
            scale_errs.append(f"{cid}:{sc:.3f}")
            r["issues"].append(f"invalid scale {sc:.3f}")
            continue
        oe = (ey - yt) * sc
        of = fs * sc
        r["out_eye_y"] = round(oe, 5)
        r["out_face_size"] = round(of, 5)
        r["scale"] = round(sc, 4)
        r["top_padded"] = yt < -0.005
        out_eyes.append(oe)
        out_faces.append(of)
        if not (min_scale - 1e-4 <= sc <= max_scale + 1e-4):
            scale_errs.append(f"{cid}:{sc:.3f}")
            r["issues"].append(f"scale {sc:.3f} out of [{min_scale}, {max_scale}]")
        crop_h = 1.0 / sc
        crop_w = crop_h * (target_ar / raw_ar)
        if yt + crop_h > 1.001 or xl < -0.001 or xl + crop_w > 1.001:
            bound_errs.append(cid)
            r["issues"].append("crop bounds overflow")
        if abs(oe - target_eye) > max_dev + 1e-4:
            r["issues"].append(f"eye_y {oe:.4f} dev > {max_dev:.4f}")
        if not (args.min_face_size - 1e-4 <= of <= args.max_face_size + 1e-4):
            r["issues"].append(f"face_size {of:.4f} outside [{args.min_face_size}, {args.max_face_size}]")

    record(len(missing_framing) == 0, f"{len(ids) - len(missing_framing)}/{len(ids)} characters have complete framing")
    eye_span = (max(out_eyes) - min(out_eyes)) if out_eyes else 0.0
    max_eye_err = max((abs(v - target_eye) for v in out_eyes), default=0.0)
    face_ratio = (max(out_faces) / max(1e-6, min(out_faces))) if out_faces else 0.0
    if len(out_eyes) == len(ids):
        record(
            max_eye_err <= max_dev + 1e-4 and eye_span <= args.max_eye_span + 1e-4,
            f"eye-line convergence: {min(out_eyes):.4f}..{max(out_eyes):.4f} (span={eye_span:.4f} <= {args.max_eye_span:.4f})",
        )
        record(
            min(out_faces) >= args.min_face_size - 1e-4
            and max(out_faces) <= args.max_face_size + 1e-4
            and face_ratio <= args.max_face_ratio + 1e-4,
            f"face-size convergence: {min(out_faces):.4f}..{max(out_faces):.4f} (ratio={face_ratio:.2f}x <= {args.max_face_ratio:.2f}x)",
        )
        record(len(scale_errs) == 0, f"scale within [{min_scale}, {max_scale}] (violations={len(scale_errs)})")
        record(len(bound_errs) == 0, f"crop bottom/left/right inside raw bounds (violations={len(bound_errs)})")

    # Detect mode from first available image when auto
    eff_mode = args.mode
    if eff_mode == "auto":
        eff_mode = "opaque"
        for cid in ids:
            fp = find_asset(cid, args.portraits_dir)
            if fp is not None:
                probe = Image.open(fp)
                if probe.mode == "RGBA" and int(np.asarray(probe)[..., 3].min()) < 250:
                    eff_mode = "cutout"
                break

    backdrop_ref = parse_rgb(args.backdrop_rgb, normalized=False) if args.backdrop_rgb else _infer_backdrop_rgb(spec, args.portraits_dir, ids)

    # 2. Pixel-level checks
    dim_errs: list[str] = []
    bottom_errs: list[str] = []
    edge_errs: list[str] = []
    seam_errs: list[str] = []
    corner_errs: list[str] = []
    headroom_errs: list[str] = []
    spill_errs: list[str] = []

    for cid in ids:
        r = row_by_id[cid]
        fp = find_asset(cid, args.portraits_dir)
        if fp is None:
            dim_errs.append(f"{cid}:missing")
            r["issues"].append("missing image")
            continue
        r["file"] = fp.name
        r["bytes"] = int(fp.stat().st_size)
        im = Image.open(fp)
        if im.size != (pw, ph):
            dim_errs.append(f"{cid}:{im.size}")
            r["issues"].append(f"size {im.size[0]}x{im.size[1]} != {pw}x{ph}")
            continue

        bh = max(4, int(round(ph * 0.025)))
        bx0, bx1 = int(round(pw * 0.13)), max(1, int(round(pw * 0.87)))

        if eff_mode == "cutout":
            rgba = np.asarray(im.convert("RGBA"), dtype=np.float32)
            alpha = rgba[..., 3]
            cs = max(2, min(8, pw // 30, ph // 30))
            c_max = int(max(alpha[:cs, :cs].max(), alpha[:cs, -cs:].max(), alpha[-cs:, :cs].max(), alpha[-cs:, -cs:].max()))
            r["corner_alpha_max"] = c_max
            if c_max > args.max_corner_alpha:
                corner_errs.append(f"{cid}:{c_max}")
                r["issues"].append(f"corner alpha leak {c_max} > {args.max_corner_alpha}")
            fg_rows = np.where((alpha > 128).any(axis=1))[0]
            headroom = (int(fg_rows[0]) / float(ph)) if len(fg_rows) else 1.0
            r["headroom"] = round(headroom, 4)
            if not (args.min_headroom <= headroom <= args.max_headroom):
                headroom_errs.append(f"{cid}:{headroom:.3f}")
                r["issues"].append(f"headroom {headroom:.3f} out of [{args.min_headroom}, {args.max_headroom}]")
            bot_cov = float((alpha[ph - bh: ph, bx0:bx1] > 128).mean())
            r["bottom_cov"] = round(bot_cov, 4)
            if bot_cov < args.min_bottom_cov:
                bottom_errs.append(f"{cid}:{bot_cov:.2f}")
                r["issues"].append(f"bottom torso cov {bot_cov:.2f} < {args.min_bottom_cov}")
            if args.spill_key != "none":
                spill = _measure_spill(rgba, args.spill_key)
                r["fringe_spill"] = round(spill, 4)
                if spill > args.max_spill:
                    spill_errs.append(f"{cid}:{spill:.3f}")
                    r["issues"].append(f"fringe spill {spill:.3f} > {args.max_spill}")
        else:
            arr = np.asarray(im.convert("RGB"), dtype=np.float32)
            bot_dist = np.linalg.norm(arr[ph - bh: ph, bx0:bx1] - backdrop_ref, axis=2)
            bot_cov = float((bot_dist > 28.0).mean())
            r["bottom_cov"] = round(bot_cov, 4)
            if bot_cov < args.min_bottom_cov:
                bottom_errs.append(f"{cid}:{bot_cov:.2f}")
                r["issues"].append(f"bottom torso cov {bot_cov:.2f} < {args.min_bottom_cov}")
            top_med = np.median(arr[0: min(4, ph), :, :].reshape(-1, 3), axis=0)
            top_d = float(np.linalg.norm(top_med - backdrop_ref))
            r["top_backdrop_dist"] = round(top_d, 2)
            if top_d > args.max_top_dist:
                edge_errs.append(f"{cid}:dist={top_d:.1f}")
                r["issues"].append(f"top edge dist {top_d:.1f} > {args.max_top_dist}")
            fr = chars[cid].get("framing") or {}
            yt = float(fr.get("y_top", 0.0))
            sc = float(fr.get("scale", 1.0))
            if yt < -0.005:
                seam_y = int(round((-yt) * sc * ph))
                if 2 <= seam_y < int(ph * 0.35):
                    lum = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
                    row_med = np.median(lum, axis=1)
                    jump = float(max(abs(row_med[seam_y] - row_med[seam_y - 1]), abs(row_med[min(ph - 1, seam_y + 1)] - row_med[seam_y])))
                    above = np.linalg.norm(arr[max(0, seam_y - 6): max(1, seam_y - 1)] - backdrop_ref, axis=2)
                    below = np.linalg.norm(arr[min(ph - 1, seam_y + 1): min(ph, seam_y + 6)] - backdrop_ref, axis=2)
                    clipped_cols = int(((above.max(axis=0) < 28.0) & (below.max(axis=0) > 65.0)).sum())
                    r["seam_jump"] = round(jump, 3)
                    r["seam_clipped_cols"] = clipped_cols
                    if jump > args.max_seam_jump:
                        seam_errs.append(f"{cid}@{seam_y}:jump={jump:.2f}")
                        r["issues"].append(f"seam jump {jump:.2f} > {args.max_seam_jump}")
                    if clipped_cols > args.max_clipped_cols:
                        seam_errs.append(f"{cid}@{seam_y}:clipped={clipped_cols}")
                        r["issues"].append(f"clipped top motif cols={clipped_cols} > {args.max_clipped_cols}")

    record(len(dim_errs) == 0, f"dimensions exact {pw}x{ph} (errors={len(dim_errs)})")
    record(len(bottom_errs) == 0, f"bottom edge grounded with torso pixels (errors={bottom_errs})")
    if eff_mode == "cutout":
        record(len(corner_errs) == 0, f"cutout 4-corner alpha clean <= {args.max_corner_alpha} (errors={corner_errs})")
        record(len(headroom_errs) == 0, f"cutout headroom within [{args.min_headroom}, {args.max_headroom}] (errors={headroom_errs})")
        if args.spill_key != "none":
            record(len(spill_errs) == 0, f"cutout border chroma spill <= {args.max_spill} (errors={spill_errs})")
    else:
        record(len(edge_errs) == 0, f"top edge matches backdrop without black/white bars (errors={edge_errs})")
        record(len(seam_errs) == 0, f"top-padded seams smooth with zero flat-clipped motifs (errors={seam_errs})")

    # 3. Synthetic determinism verification
    if not args.skip_determinism:
        syn = np.full((120, 90, 3), (216, 186, 132), dtype=np.uint8)
        syn[40:120, 15:75] = (110, 68, 48)
        fr_pad = {"eye_y": 0.28, "face_size": 0.15, "scale": 1.05, "x_left": 0.02, "y_top": -0.06}
        b1 = apply_framing(Image.fromarray(syn), "det_check", fr_pad, out_w=pw, out_h=ph).tobytes()
        b2 = apply_framing(Image.fromarray(syn), "det_check", fr_pad, out_w=pw, out_h=ph).tobytes()
        record(sha256_bytes(b1) == sha256_bytes(b2) and len(b1) == pw * ph * 3, "apply_framing() deterministic byte-for-byte")

    report = {
        "characters": rows,
        "checks": checks,
        "summary": {
            "count": len(ids),
            "eye_span": round(eye_span, 5),
            "face_ratio": round(face_ratio, 3),
            "fails": fails,
            "mode": eff_mode,
            "passes": passes,
            "size": [pw, ph],
            "target_eye_y": target_eye,
            "target_face_size": target_face,
        },
    }

    if args.sheet_out is not None:
        chin_y = min(0.85, target_eye + target_face * 0.70)
        build_ruler_sheet(rows, args.portraits_dir, args.sheet_out, target_eye_y=target_eye, chin_y=chin_y)
        print(f"[SHEET] {args.sheet_out}")
    if args.json_out is not None:
        save_json_sorted(report, args.json_out)
        print(f"[JSON] {args.json_out}")
    if args.md_out is not None:
        atomic_write_text(_format_md(report), args.md_out)
        print(f"[MD] {args.md_out}")

    print(f"Portrait audit: {passes} PASS, {fails} FAIL")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
