#!/usr/bin/env python3
"""Unit card QA gate & aspect-ratio-locked contact-sheet builder.

Checks shipped unit cards for:
  1. Exact dimensions (`W x H`) and non-empty file size.
  2. Stale / desync lag against source `idle` sprites (MAE + optional mtime check) —
     catches un-resynced upstream redraws, stale worktree cuts, handedness flips,
     and silent `body_mass` kernel shifts.
  3. Laplacian sharpness spread (`min`, `median`, `max`, `ratio = max / min`).
  4. Top whitespace percentage (detects 44%-54% empty top voids on wide siege cards).
  5. Border clip probe (detects hard-clipped horse noses, ram heads, or helmets).
  6. Multi-slot crop safety probe (e.g. `80.8x76:top` matching `object-position: center top`
     in faction-select cards so tall polearms never crop down to an empty stick).

Optional contact sheets (atomic writes, strict aspect preservation):
  - `--sheet-out`: grouped-by-faction row sheet
  - `--compare-dir` + `--compare-sheet`: Before vs After paired comparison sheet
  - `--presets-dir` + `--presets-sheet`: multi-preset matrix (`S0/S1/S2/S3`)
  - `--macro-out`: strict 1:1 native-pixel unscaled contact sheet
"""
from __future__ import annotations

import argparse
import statistics
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _io_utils import (  # noqa: E402
    IMAGE_EXTS,
    atomic_save_image,
    atomic_write_text,
    find_asset,
    laplacian_variance,
    load_font,
    parse_rgb,
    save_json_sorted,
)
from build_unit_cards import (  # noqa: E402
    discover_units_from_sprites,
    iter_card_specs,
    kind_of,
    load_card_config,
    load_units_catalog,
    make_card,
    resolve_sprite_path,
)


def parse_slot_crop(spec: str) -> tuple[float, float, str]:
    """Parse `'WxH:anchor'` (e.g. `'80.8x76:top'`, anchor in `top|center|bottom`)."""
    parts = spec.strip().lower().split(":")
    dims = parts[0].split("x")
    if len(dims) != 2:
        raise ValueError(f"Invalid --slot-crop {spec!r}; expected 'WxH[:top|center|bottom]'")
    w, h = float(dims[0]), float(dims[1])
    if w <= 0 or h <= 0:
        raise ValueError(f"Slot dimensions must be positive: {spec!r}")
    anchor = parts[1] if len(parts) > 1 else "top"
    if anchor not in ("top", "center", "bottom"):
        raise ValueError(f"Unsupported slot anchor {anchor!r}; use top, center, or bottom")
    return w, h, anchor


def estimate_top_blank_pct(arr_f: np.ndarray, paper_f: np.ndarray, dist_thr: float = 72.0) -> float:
    """Measure % of card height from top border before the first subject row.

    Ignores smooth border vignette and soft faction ink wash by detecting either
    strong pigment deviation (`dist > dist_thr`) or crisp local subject gradient.
    """
    h, w, _ = arr_f.shape
    inner = arr_f[2:, 8: max(9, w - 8), :]
    dist = np.linalg.norm(inner - paper_f[None, None, :], axis=-1)
    gray = inner.mean(axis=-1)
    gx = np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
    gy = np.abs(np.diff(gray, axis=0, prepend=gray[:1, :]))
    grad = np.maximum(gx, gy)
    fg = (dist > dist_thr) | ((grad > 14.0) & (dist > 28.0))
    row_cov = fg.mean(axis=1)
    hits = np.where(row_cov >= 0.03)[0]
    if len(hits) == 0:
        return 100.0
    return round(((int(hits[0]) + 2) / float(h)) * 100.0, 2)


def measure_edge_contact(arr_f: np.ndarray, paper_f: np.ndarray, dist_thr: float = 82.0) -> dict[str, float]:
    """Fraction of pixels along top/left/right inner 2px strips deviating strongly from paper+vignette."""
    h, w, _ = arr_f.shape
    top_s = np.linalg.norm(arr_f[2:4, 8: max(9, w - 8)] - paper_f, axis=-1)
    left_s = np.linalg.norm(arr_f[6: max(7, int(h * 0.72)), 2:4] - paper_f, axis=-1)
    right_s = np.linalg.norm(arr_f[6: max(7, int(h * 0.72)), max(0, w - 4): max(1, w - 2)] - paper_f, axis=-1)
    return {
        "left": round(float((left_s > dist_thr).mean()), 4),
        "right": round(float((right_s > dist_thr).mean()), 4),
        "top": round(float((top_s > dist_thr).mean()), 4),
    }


def simulate_slot_coverage(
    arr_f: np.ndarray,
    paper_f: np.ndarray,
    slot_w: float,
    slot_h: float,
    anchor: str,
    dist_thr: float = 72.0,
) -> float:
    """Simulate CSS `object-fit: cover` crop and measure foreground subject coverage in slot."""
    ch, cw, _ = arr_f.shape
    card_ar = cw / float(ch)
    slot_ar = slot_w / float(slot_h)
    if slot_ar >= card_ar:
        vis_h = max(1, int(round(cw / slot_ar)))
        if anchor == "top":
            y0 = 0
        elif anchor == "bottom":
            y0 = max(0, ch - vis_h)
        else:
            y0 = max(0, (ch - vis_h) // 2)
        sub = arr_f[y0: min(ch, y0 + vis_h), 6: max(7, cw - 6), :]
    else:
        vis_w = max(1, int(round(ch * slot_ar)))
        x0 = max(0, (cw - vis_w) // 2)
        sub = arr_f[:, x0: min(cw, x0 + vis_w), :]
    dist = np.linalg.norm(sub - paper_f, axis=-1)
    gray = sub.mean(axis=-1)
    grad = np.maximum(np.abs(np.diff(gray, axis=1, prepend=gray[:, :1])), np.abs(np.diff(gray, axis=0, prepend=gray[:1, :])))
    return round(float(((dist > dist_thr) | ((grad > 14.0) & (dist > 28.0))).mean()), 4)


def _discover_cards_only(cards_dir: Path) -> list[tuple[str, dict[str, Any], str, str]]:
    rows: list[tuple[str, dict[str, Any], str, str]] = []
    for p in sorted(cards_dir.iterdir()):
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            sid = p.stem
            rows.append((sid, {"faction": "any", "kind": "infantry", "name": sid, "sprite_id": sid}, "any", sid))
    return rows


def build_grouped_sheet(
    rows: list[dict[str, Any]],
    cards_dir: Path,
    card_size: tuple[int, int],
    out_path: Path,
    *,
    native_1x: bool = False,
) -> None:
    cw, ch = card_size
    scale = 1.0 if native_1x else 0.75
    tw, th = max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))
    pad, lbl_h, hdr_h = 10, 30, 26
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault(r["faction"], []).append(r)
    max_cols = max((min(8, len(v)) for v in groups.values()), default=1)
    total_h = pad
    layout: list[tuple[str, list[dict[str, Any]], int]] = []
    for g in sorted(groups.keys()):
        items = groups[g]
        g_rows = max(1, (len(items) + max_cols - 1) // max_cols)
        layout.append((g, items, total_h))
        total_h += hdr_h + g_rows * (th + lbl_h + pad) + pad
    total_w = pad + max_cols * (tw + pad)
    canvas = Image.new("RGB", (total_w, total_h), (24, 19, 14))
    draw = ImageDraw.Draw(canvas)
    f_hdr = load_font(15)
    f_lbl = load_font(11)
    for g, items, gy in layout:
        draw.text((pad, gy + 4), f"{g} ({len(items)})", fill=(216, 180, 108), font=f_hdr)
        for idx, r in enumerate(items):
            rr, cc = divmod(idx, max_cols)
            x = pad + cc * (tw + pad)
            y = gy + hdr_h + rr * (th + lbl_h + pad)
            fp = find_asset(r["sprite_id"], cards_dir)
            if fp is not None:
                im = Image.open(fp).convert("RGB")
                if not native_1x and im.size != (tw, th):
                    im = im.resize((tw, th), Image.LANCZOS)
                canvas.paste(im, (x, y))
            color = (196, 86, 72) if r["issues"] else (120, 174, 122)
            draw.rectangle([x, y, x + tw - 1, y + th - 1], outline=color, width=2 if r["issues"] else 1)
            draw.text((x + 2, y + th + 2), r["sprite_id"][:18], fill=(242, 232, 212), font=f_lbl)
            draw.text((x + 2, y + th + 15), f"lap {r['lap']:.0f} top {r['top_blank_pct']:.0f}%", fill=(176, 160, 134), font=f_lbl)
    atomic_save_image(canvas, out_path, quality=92)


def build_compare_sheet(
    rows: list[dict[str, Any]],
    before_dir: Path,
    after_dir: Path,
    card_size: tuple[int, int],
    out_path: Path,
) -> None:
    cw, ch = card_size
    gap, pad, lbl_h = 4, 12, 32
    pair_w = cw * 2 + gap
    cols = min(4, max(1, len(rows)))
    n_rows = (len(rows) + cols - 1) // cols
    canvas = Image.new("RGB", (pad + cols * (pair_w + pad), pad + n_rows * (ch + lbl_h + pad)), (22, 18, 14))
    draw = ImageDraw.Draw(canvas)
    f_lbl = load_font(12)
    for idx, r in enumerate(rows):
        rr, cc = divmod(idx, cols)
        x = pad + cc * (pair_w + pad)
        y = pad + rr * (ch + lbl_h + pad)
        for off, d, tag in ((0, before_dir, "OLD"), (cw + gap, after_dir, "NEW")):
            fp = find_asset(r["sprite_id"], d)
            if fp is not None:
                im = Image.open(fp).convert("RGB")
                if im.size != (cw, ch):
                    im = im.resize((cw, ch), Image.LANCZOS)
                canvas.paste(im, (x + off, y))
            else:
                draw.rectangle([x + off, y, x + off + cw - 1, y + ch - 1], fill=(55, 34, 30))
                draw.text((x + off + 10, y + ch // 2 - 6), f"NO {tag}", fill=(230, 140, 120), font=f_lbl)
            draw.rectangle([x + off, y, x + off + cw - 1, y + ch - 1], outline=(165, 134, 86), width=1)
        old_lap = r.get("before_lap")
        lap_txt = f"{old_lap:.0f}->{r['lap']:.0f}" if old_lap is not None else f"lap {r['lap']:.0f}"
        draw.text((x + 2, y + ch + 3), f"{r['name']} ({r['sprite_id']})", fill=(244, 232, 208), font=f_lbl)
        draw.text((x + 2, y + ch + 17), f"{lap_txt} | top {r['top_blank_pct']:.1f}%", fill=(184, 168, 142), font=f_lbl)
    atomic_save_image(canvas, out_path, quality=92)


def build_presets_sheet(
    rows: list[dict[str, Any]],
    presets_dir: Path,
    preset_names: list[str],
    card_size: tuple[int, int],
    out_path: Path,
) -> None:
    cw, ch = card_size
    tw, th = cw // 2, ch // 2
    gap, pad, name_w, hdr_h = 6, 10, 150, 26
    total_w = pad * 2 + name_w + len(preset_names) * (tw + gap)
    total_h = pad * 2 + hdr_h + len(rows) * (th + gap)
    canvas = Image.new("RGB", (total_w, total_h), (22, 18, 14))
    draw = ImageDraw.Draw(canvas)
    f_lbl = load_font(12)
    for c_idx, pn in enumerate(preset_names):
        draw.text((pad + name_w + c_idx * (tw + gap) + 4, pad + 4), pn, fill=(216, 180, 108), font=f_lbl)
    for r_idx, r in enumerate(rows):
        y = pad + hdr_h + r_idx * (th + gap)
        draw.text((pad, y + th // 2 - 8), r["sprite_id"][:20], fill=(242, 232, 212), font=f_lbl)
        for c_idx, pn in enumerate(preset_names):
            x = pad + name_w + c_idx * (tw + gap)
            fp = find_asset(r["sprite_id"], presets_dir / pn)
            if fp is not None:
                im = Image.open(fp).convert("RGB").resize((tw, th), Image.LANCZOS)
                canvas.paste(im, (x, y))
            draw.rectangle([x, y, x + tw - 1, y + th - 1], outline=(120, 98, 68), width=1)
    atomic_save_image(canvas, out_path, quality=92)


def _format_md(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        "# Unit Card QA Audit Report",
        "",
        f"- **Cards audited**: {s['count']} (`{s['card_size'][0]}×{s['card_size'][1]}`)",
        f"- **Total size**: {s['total_bytes'] / 1024.0:.1f} KiB",
        f"- **Laplacian sharpness**: min `{s['lap_min']:.1f}`, median `{s['lap_median']:.1f}`, max `{s['lap_max']:.1f}`, **ratio `{s['lap_ratio']:.2f}×`**",
        f"- **Result**: {'PASS' if s['failures'] == 0 else 'FAIL'} ({s['failures']} failure(s))",
        "",
        "| Sprite | Name | Faction | Kind | Lap | Top Blank % | Sync MAE | Issues |",
        "| :--- | :--- | :--- | :--- | ---: | ---: | ---: | :--- |",
    ]
    for r in report["cards"]:
        mae_s = "-" if r.get("sync_mae") is None else f"{r['sync_mae']:.2f}"
        iss = "; ".join(r["issues"]) if r["issues"] else "OK"
        lines.append(
            f"| `{r['sprite_id']}` | {r['name']} | {r['faction']} | {r['kind']} | "
            f"{r['lap']:.1f} | {r['top_blank_pct']:.1f}% | {mae_s} | {iss} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Audit unit cards for sprite sync, sharpness spread, whitespace, and crops.")
    ap.add_argument("--cards-dir", type=Path, required=True, help="Directory holding generated unit cards")
    ap.add_argument("--config", type=Path, help="Card config JSON (matches build_unit_cards.py)")
    ap.add_argument("--units", dest="units_json", type=Path, help="Optional unit catalog JSON")
    ap.add_argument("--sprites-dir", type=Path, help="Optional source idle sprite directory for MAE sync checks")
    ap.add_argument("--preset", help="Preset name used to generate --cards-dir (for MAE sync check)")
    ap.add_argument("--before-dir", "--compare-dir", dest="before_dir", type=Path, help="Optional legacy cards directory for Before/After metrics & sheet")
    ap.add_argument("--presets-dir", type=Path, help="Optional directory containing <preset>/<sprite_id>.* subdirs")
    ap.add_argument("--max-sync-mae", type=float, default=2.5, help="Max allowed RGB MAE (0..255) vs freshly generated card (default: 2.5)")
    ap.add_argument("--check-mtime", action="store_true", help="Fail if card file mtime is older than its source idle sprite")
    ap.add_argument("--max-lap-ratio", type=float, default=3.0, help="Max allowed Laplacian max/min ratio (default: 3.0; <=0 disables)")
    ap.add_argument("--max-top-blank", type=float, default=32.0, help="Max allowed top whitespace %% (default: 32.0)")
    ap.add_argument("--max-edge-right", type=float, default=0.35, help="Max foreground ratio touching right 2px border (default: 0.35)")
    ap.add_argument("--slot-crop", help="Optional secondary UI slot check 'WxH:anchor' (e.g. '80.8x76:top')")
    ap.add_argument("--min-slot-cov", type=float, default=0.10, help="Min subject coverage in --slot-crop viewport (default: 0.10)")
    ap.add_argument("--sheet-out", type=Path, help="Write grouped-by-faction contact sheet")
    ap.add_argument("--macro-out", type=Path, help="Write strict 1:1 native-pixel contact sheet")
    ap.add_argument("--compare-sheet", type=Path, help="Write Before vs After paired comparison sheet (requires --before-dir)")
    ap.add_argument("--presets-sheet", type=Path, help="Write multi-preset comparison matrix (requires --presets-dir)")
    ap.add_argument("--json-out", type=Path, help="Write sorted JSON audit report")
    ap.add_argument("--md-out", type=Path, help="Write Markdown audit report")
    args = ap.parse_args(argv)

    try:
        cfg = load_card_config(args.config)
        if not args.cards_dir.is_dir():
            raise FileNotFoundError(f"Cards directory not found: {args.cards_dir}")
        preset = args.preset or str(cfg.get("default_preset", "S2"))
        if args.sprites_dir is not None and preset not in cfg["presets"]:
            raise ValueError(f"Unknown preset {preset!r}")
        slot_spec = parse_slot_crop(args.slot_crop) if args.slot_crop else None
        if args.units_json is not None:
            specs = iter_card_specs(load_units_catalog(args.units_json))
        elif args.sprites_dir is not None:
            specs = iter_card_specs(discover_units_from_sprites(args.sprites_dir, str(cfg.get("sprite_suffix", "_idle"))))
        else:
            specs = _discover_cards_only(args.cards_dir)
        if not specs:
            raise ValueError("No unit cards found to audit")
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1

    cw, ch = cfg["card_size"]
    paper_f = parse_rgb(cfg["paper_rgb"], normalized=False)
    suffix = str(cfg.get("sprite_suffix", "_idle"))
    preset_names = sorted(p.name for p in args.presets_dir.iterdir() if p.is_dir()) if args.presets_dir and args.presets_dir.is_dir() else []

    rows: list[dict[str, Any]] = []
    global_issues: list[str] = []

    for uid, spec, v_fac, sid in specs:
        issues: list[str] = []
        fp = find_asset(sid, args.cards_dir)
        kname = kind_of(uid, spec, cfg, sprite_id=sid)
        row: dict[str, Any] = {
            "bytes": 0,
            "faction": v_fac,
            "file": fp.name if fp else "",
            "issues": issues,
            "kind": kname,
            "lap": 0.0,
            "name": str(spec.get("name") or uid),
            "preset_laps": {},
            "sprite_id": sid,
            "sync_mae": None,
            "top_blank_pct": 100.0,
            "unit_id": uid,
        }
        if fp is None:
            issues.append("missing card image")
            rows.append(row)
            continue

        row["bytes"] = int(fp.stat().st_size)
        im = Image.open(fp).convert("RGB")
        if im.size != (cw, ch):
            issues.append(f"size {im.size[0]}x{im.size[1]} != {cw}x{ch}")
        arr_u8 = np.asarray(im, dtype=np.uint8)
        arr_f = arr_u8.astype(np.float32)

        lap = round(laplacian_variance(arr_u8), 2)
        top_pct = estimate_top_blank_pct(arr_f, paper_f)
        edges = measure_edge_contact(arr_f, paper_f)
        row["edge_contact"] = edges
        row["lap"] = lap
        row["top_blank_pct"] = top_pct

        if top_pct > args.max_top_blank:
            issues.append(f"top_blank {top_pct:.1f}% > {args.max_top_blank:.1f}%")
        if edges["right"] > args.max_edge_right:
            issues.append(f"right_edge_contact {edges['right']:.2f} > {args.max_edge_right:.2f}")

        if slot_spec is not None:
            cov = simulate_slot_coverage(arr_f, paper_f, *slot_spec)
            row["slot_coverage"] = cov
            if cov < args.min_slot_cov:
                issues.append(f"slot_cov {cov:.3f} < {args.min_slot_cov:.3f}")

        if args.sprites_dir is not None:
            sp = resolve_sprite_path(sid, args.sprites_dir, suffix)
            if sp is None:
                issues.append("missing source sprite")
            else:
                if args.check_mtime and fp.stat().st_mtime + 1e-3 < sp.stat().st_mtime:
                    issues.append("stale mtime older than source sprite")
                exp_im, _ = make_card(uid, spec, sp, cfg, sprite_id=sid, fac_override=v_fac, preset=preset)
                if exp_im.size == im.size:
                    mae = float(np.abs(arr_f - np.asarray(exp_im, dtype=np.float32)).mean())
                    row["sync_mae"] = round(mae, 3)
                    if mae > args.max_sync_mae:
                        issues.append(f"desync MAE {mae:.2f} > {args.max_sync_mae:.2f}")

        if args.before_dir is not None:
            bf = find_asset(sid, args.before_dir)
            if bf is not None:
                b_arr = np.asarray(Image.open(bf).convert("RGB"), dtype=np.uint8)
                row["before_bytes"] = int(bf.stat().st_size)
                row["before_lap"] = round(laplacian_variance(b_arr), 2)
                row["before_top_blank_pct"] = estimate_top_blank_pct(b_arr.astype(np.float32), paper_f)

        for pn in preset_names:
            pf = find_asset(sid, args.presets_dir / pn)
            if pf is not None:
                p_arr = np.asarray(Image.open(pf).convert("RGB"), dtype=np.uint8)
                row["preset_laps"][pn] = round(laplacian_variance(p_arr), 2)

        rows.append(row)

    valid_laps = [r["lap"] for r in rows if r["bytes"] > 0]
    lap_min = min(valid_laps) if valid_laps else 0.0
    lap_max = max(valid_laps) if valid_laps else 0.0
    lap_med = float(statistics.median(valid_laps)) if valid_laps else 0.0
    lap_ratio = (lap_max / max(1e-6, lap_min)) if valid_laps else 0.0

    if args.max_lap_ratio > 0 and valid_laps and lap_ratio > args.max_lap_ratio:
        global_issues.append(f"Laplacian ratio {lap_ratio:.2f}x > {args.max_lap_ratio:.2f}x ({lap_min:.1f}..{lap_max:.1f})")

    card_failures = sum(len(r["issues"]) for r in rows)
    total_failures = card_failures + len(global_issues)

    report = {
        "cards": rows,
        "global_issues": global_issues,
        "summary": {
            "card_size": [cw, ch],
            "count": len(rows),
            "failures": total_failures,
            "lap_max": round(lap_max, 2),
            "lap_median": round(lap_med, 2),
            "lap_min": round(lap_min, 2),
            "lap_ratio": round(lap_ratio, 3),
            "preset": preset,
            "total_bytes": sum(r["bytes"] for r in rows),
        },
    }

    if args.sheet_out is not None:
        build_grouped_sheet(rows, args.cards_dir, (cw, ch), args.sheet_out, native_1x=False)
        print(f"[SHEET] {args.sheet_out}")
    if args.macro_out is not None:
        build_grouped_sheet(rows, args.cards_dir, (cw, ch), args.macro_out, native_1x=True)
        print(f"[MACRO] {args.macro_out}")
    if args.compare_sheet is not None:
        if args.before_dir is None:
            print("[FAIL] --compare-sheet requires --before-dir", file=sys.stderr)
            return 1
        build_compare_sheet(rows, args.before_dir, args.cards_dir, (cw, ch), args.compare_sheet)
        print(f"[COMPARE] {args.compare_sheet}")
    if args.presets_sheet is not None:
        if args.presets_dir is None or not preset_names:
            print("[FAIL] --presets-sheet requires --presets-dir with preset subdirectories", file=sys.stderr)
            return 1
        build_presets_sheet(rows, args.presets_dir, preset_names, (cw, ch), args.presets_sheet)
        print(f"[PRESETS] {args.presets_sheet}")
    if args.json_out is not None:
        save_json_sorted(report, args.json_out)
        print(f"[JSON] {args.json_out}")
    if args.md_out is not None:
        atomic_write_text(_format_md(report), args.md_out)
        print(f"[MD] {args.md_out}")

    for gi in global_issues:
        print(f"[FAIL] {gi}", file=sys.stderr)
    for r in rows:
        if r["issues"]:
            print(f"[FAIL] {r['sprite_id']}: {'; '.join(r['issues'])}", file=sys.stderr)
    status = "PASS" if total_failures == 0 else "FAIL"
    print(
        f"[{status}] Unit cards audit: {len(rows)} cards | "
        f"lap={lap_min:.1f}..{lap_max:.1f} (med={lap_med:.1f}, ratio={lap_ratio:.2f}x) | "
        f"total={report['summary']['total_bytes'] / 1024.0:.1f} KiB | failures={total_failures}"
    )
    return 0 if total_failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
