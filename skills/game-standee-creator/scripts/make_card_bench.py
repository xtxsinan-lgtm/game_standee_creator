#!/usr/bin/env python3
"""Generate a standalone zero-dependency HTML5 interactive unit card review bench.

Features:
  - Multi-preset switcher (S0 / S1 / S2 / S3 or any custom preset directories)
  - Scale switcher: 0.5x live HUD size, 1:1 native pixel size, and optional
    secondary top-aligned UI slot crop simulation (e.g. `80.8x76:top`)
  - Side-by-side `Before vs After` toggle
  - Simulated unit-card HUD bottom bar / badge chrome toggle
  - Group/faction filter tabs
  - Optional dual-composition spotlight section (e.g. tall polearm trade-off:
    head-matched bust crop vs zoomed-out full-weapon crop)
  - Per-card Keep New / Keep Old / Tweak verdicts & notes saved to `localStorage`
    keyed by dataset signature (prevents stale drafts)
  - One-click Export Review JSON & Copy Markdown summary
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _io_utils import IMAGE_EXTS, atomic_write_text, find_asset, load_json, safe_rel_url  # noqa: E402


def _safe_inline_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True).replace("</", "<\\/").replace("<!--", "<\\!--")


def _parse_slot(spec: str) -> tuple[float, float, str]:
    parts = spec.strip().lower().split(":")
    w_s, h_s = parts[0].split("x")
    w, h = float(w_s), float(h_s)
    if w <= 0 or h <= 0:
        raise ValueError(f"Invalid --slot-crop dimensions: {spec!r}")
    anchor = parts[1] if len(parts) > 1 else "top"
    if anchor not in ("top", "center", "bottom"):
        raise ValueError(f"Invalid --slot-crop anchor {anchor!r}")
    return w, h, anchor


def build_card_bench_html(
    *,
    title: str,
    subtitle: str,
    card_w: int,
    card_h: int,
    default_preset: str,
    preset_names: list[str],
    rows: list[dict[str, Any]],
    has_before: bool,
    alt_items: list[dict[str, Any]],
    slot_crop: tuple[float, float, str] | None,
) -> str:
    live_w = max(40, card_w // 2)
    live_h = max(60, card_h // 2)
    slot_w, slot_h, slot_anchor = slot_crop if slot_crop else (float(live_w), round(live_h * 0.633, 1), "top")
    obj_pos = {"top": "center top", "bottom": "center bottom", "center": "center center"}[slot_anchor]
    sig = hashlib.sha256(_safe_inline_json([preset_names, [r["id"] for r in rows]]).encode("utf-8")).hexdigest()[:12]
    storage_key = f"gsc_card_bench::{sig}"

    preset_btns = "".join(
        f'<button data-preset="{html.escape(p)}" class="{"active" if p == default_preset else ""}">{html.escape(p)}</button>'
        for p in preset_names
    )
    groups: list[str] = []
    for r in rows:
        g = str(r.get("group") or "all")
        if g not in groups:
            groups.append(g)
    grp_btns = [f'<button data-grp="all" class="active">All ({len(rows)})</button>']
    for g in groups:
        cnt = sum(1 for r in rows if str(r.get("group") or "all") == g)
        grp_btns.append(f'<button data-grp="{html.escape(g)}">{html.escape(g)} ({cnt})</button>')

    payload = _safe_inline_json({
        "altItems": alt_items,
        "defaultPreset": default_preset,
        "hasBefore": has_before,
        "presetNames": preset_names,
        "rows": rows,
        "storageKey": storage_key,
    })

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{html.escape(title)}</title>
<style>
  :root {{ --bg:#161310; --panel:#221c16; --ink:#efe6d4; --muted:#a99c85; --gold:#c9a255; --line:#3a3026; --ok:#4b8a58; --warn:#a87a2c; --bad:#9e443a; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; padding:18px 22px 96px; background:var(--bg); color:var(--ink); font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Noto Sans SC",sans-serif; }}
  h1 {{ margin:0 0 6px; font-size:19px; color:var(--gold); letter-spacing:0.5px; }}
  .sub {{ margin:0 0 12px; font-size:12.5px; color:var(--muted); }}
  .bar {{ display:flex; flex-wrap:wrap; gap:10px; align-items:center; background:var(--panel); border:1px solid var(--line); padding:10px 12px; border-radius:6px; position:sticky; top:8px; z-index:20; }}
  .grp {{ display:flex; flex-wrap:wrap; gap:5px; align-items:center; }}
  .grp label {{ font-size:11.5px; color:var(--muted); margin-right:2px; }}
  button {{ background:#2c241c; color:var(--ink); border:1px solid #524434; padding:4px 9px; border-radius:4px; cursor:pointer; font-size:11.5px; }}
  button.active {{ background:#7a5b28; border-color:var(--gold); color:#fff8e8; font-weight:600; }}
  .sec {{ margin-top:20px; }}
  .sec h2 {{ font-size:14.5px; color:var(--gold); border-bottom:1px solid var(--line); padding-bottom:4px; margin:0 0 10px; }}
  .grid {{ display:flex; flex-wrap:wrap; gap:12px; }}
  .item {{ background:var(--panel); border:1px solid var(--line); border-radius:6px; padding:8px; display:flex; flex-direction:column; gap:6px; }}
  .item.v-new {{ border-color:var(--ok); }}
  .item.v-old {{ border-color:var(--bad); }}
  .item.v-tweak {{ border-color:var(--warn); }}
  .pair {{ display:flex; gap:6px; align-items:flex-end; }}
  .slot {{ display:flex; flex-direction:column; align-items:center; gap:3px; }}
  .slot small {{ font-size:10px; color:var(--muted); font-variant-numeric:tabular-nums; }}
  .card-wrap {{ position:relative; overflow:hidden; border:1px solid #6e593d; border-radius:2px; background:#e5d8bc; }}
  .size-live .card-wrap {{ width:{live_w}px; height:{live_h}px; }}
  .size-native .card-wrap {{ width:{card_w}px; height:{card_h}px; }}
  .size-slot .card-wrap {{ width:{slot_w:g}px; height:{slot_h:g}px; }}
  .card-wrap img {{ width:100%; height:100%; display:block; object-fit:cover; object-position:center center; }}
  .size-slot .card-wrap img {{ object-position:{obj_pos}; }}
  .chrome .uc-foot {{ display:flex; }}
  .chrome .uc-kind {{ display:block; }}
  .uc-kind {{ display:none; position:absolute; top:3px; right:3px; font-size:9px; padding:0 3px; background:rgba(36,27,19,.8); color:#f2e6cf; border:1px solid #8a6e45; line-height:1.3; }}
  .uc-foot {{ display:none; position:absolute; left:0; right:0; bottom:0; height:18px; background:linear-gradient(transparent,rgba(20,15,10,.9) 42%); color:#f6ead2; font-size:10px; align-items:flex-end; justify-content:space-between; padding:0 4px 2px; }}
  .size-native .uc-foot {{ height:34px; font-size:14px; padding:0 8px 4px; }}
  .meta {{ font-size:11px; line-height:1.35; }}
  .stat {{ color:var(--muted); font-size:10px; font-variant-numeric:tabular-nums; }}
  .picks {{ display:flex; gap:3px; }}
  .picks button {{ flex:1; font-size:10px; padding:2px 4px; }}
  .picks button.on-new {{ background:var(--ok); border-color:#80c98e; color:#fff; }}
  .picks button.on-old {{ background:var(--bad); border-color:#df887e; color:#fff; }}
  .picks button.on-tweak {{ background:var(--warn); border-color:#e5bd6c; color:#fff; }}
  .note-in {{ width:100%; background:#18130f; color:var(--ink); border:1px solid #3f3326; border-radius:3px; font-size:10.5px; padding:2px 5px; }}
  .alt-box {{ display:flex; gap:14px; flex-wrap:wrap; background:#1f1913; border:1px solid #6c5534; padding:12px 14px; border-radius:6px; align-items:center; margin-bottom:10px; }}
  .alt-note {{ max-width:480px; font-size:12px; color:#d7cab2; line-height:1.55; }}
  .miss {{ display:grid; place-items:center; width:100%; height:100%; background:#3c1f1b; color:#f7b9b0; font-size:10px; text-align:center; padding:4px; }}
  footer {{ position:fixed; left:0; right:0; bottom:0; z-index:30; background:#13100d; border-top:1px solid var(--line); padding:8px 18px; display:flex; flex-wrap:wrap; gap:8px; align-items:center; font-size:12px; }}
  #exportBox {{ width:100%; height:92px; background:#1d1813; color:var(--ink); border:1px solid #594732; font:11px ui-monospace,monospace; padding:6px; display:none; }}
</style>
</head>
<body class="size-live chrome">
  <h1>{html.escape(title)}</h1>
  <p class="sub">{html.escape(subtitle)}</p>
  <div class="bar">
    <div class="grp"><label>Preset:</label>{preset_btns}</div>
    <div class="grp">
      <label>Scale:</label>
      <button data-size="size-live" class="active">{live_w}×{live_h} (0.5× HUD)</button>
      <button data-size="size-native">{card_w}×{card_h} (1:1 Native)</button>
      <button data-size="size-slot">{slot_w:g}×{slot_h:g} (Slot:{html.escape(slot_anchor)})</button>
    </div>
    <div class="grp">
      <label>View:</label>
      <button id="btnCompare" class="{"active" if has_before else ""}" {"disabled" if not has_before else ""}>Before vs After</button>
      <button id="btnChrome" class="active">HUD Chrome</button>
    </div>
    <div class="grp"><label>Group:</label>{"".join(grp_btns)}</div>
  </div>
  <div id="altRoot"></div>
  <div id="root"></div>
  <footer>
    <span id="summaryTxt">0 reviewed</span>
    <button id="btnExportJson">Export JSON</button>
    <button id="btnExportMd">Copy Markdown</button>
    <button id="btnClear">Reset Picks</button>
    <textarea id="exportBox" readonly></textarea>
  </footer>
<script>
const DATA = {payload};
const escHtml = (s) => String(s == null ? "" : s)
  .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
let curPreset = DATA.defaultPreset;
let curGroup = "all";
let showCompare = !!DATA.hasBefore;
let state = {{}};
try {{ state = JSON.parse(localStorage.getItem(DATA.storageKey) || "{{}}") || {{}}; }} catch (_) {{ state = {{}}; }}
function saveState() {{
  try {{ localStorage.setItem(DATA.storageKey, JSON.stringify(state)); }} catch (_) {{}}
  updateSummary();
}}
function setVerdict(id, v) {{
  state[id] = state[id] || {{}};
  state[id].verdict = (state[id].verdict === v) ? "" : v;
  state[id].preset = curPreset;
  saveState();
  render();
}}
function setNote(id, txt) {{
  state[id] = state[id] || {{}};
  state[id].note = txt;
  saveState();
}}
function imgOrMiss(url, label) {{
  if (!url) return `<div class="miss">Missing ${{escHtml(label)}}</div>`;
  return `<img src="${{escHtml(url)}}" alt="${{escHtml(label)}}" draggable="false" />`;
}}
function renderAlt() {{
  const el = document.getElementById("altRoot");
  if (!DATA.altItems.length) {{ el.innerHTML = ""; return; }}
  const cards = DATA.altItems.map((it) => {{
    const opts = (it.options || []).map((o) => `
      <div class="slot">
        <div class="card-wrap">${{imgOrMiss(o.url, o.label)}}<span class="uc-foot"><span>1000</span></span></div>
        <small>${{escHtml(o.label)}}</small>
      </div>`).join("");
    return `<div class="alt-box">${{opts}}<div class="alt-note"><b>${{escHtml(it.title)}}</b><br/>${{escHtml(it.note || "")}}</div></div>`;
  }}).join("");
  el.innerHTML = `<div class="sec"><h2>Dual-Composition Spotlight (${{DATA.altItems.length}})</h2>${{cards}}</div>`;
}}
function render() {{
  const filtered = DATA.rows.filter((r) => curGroup === "all" || r.group === curGroup);
  const groups = [];
  filtered.forEach((r) => {{ if (!groups.includes(r.group)) groups.push(r.group); }});
  const root = document.getElementById("root");
  root.innerHTML = groups.map((g) => {{
    const list = filtered.filter((r) => r.group === g);
    const htmlItems = list.map((r) => {{
      const st = state[r.id] || {{}};
      const v = st.verdict || "";
      const vCls = v ? `v-${{v}}` : "";
      const pUrl = (r.presets && r.presets[curPreset]) || r.cardUrl || "";
      const pLap = (r.presetLaps && r.presetLaps[curPreset] != null) ? r.presetLaps[curPreset] : r.lap;
      const oldSlot = (showCompare && r.beforeUrl)
        ? `<div class="slot"><div class="card-wrap">${{imgOrMiss(r.beforeUrl, "old")}}<span class="uc-kind">U</span><span class="uc-foot"><span>1000</span></span></div><small>Before${{r.beforeLap != null ? " · lap " + r.beforeLap : ""}}</small></div>`
        : "";
      const topTxt = r.beforeTop != null ? `${{r.beforeTop}}%→${{r.topBlank}}%` : `${{r.topBlank}}%`;
      return `<div class="item ${{vCls}}" data-id="${{escHtml(r.id)}}">
        <div class="pair">
          ${{oldSlot}}
          <div class="slot"><div class="card-wrap">${{imgOrMiss(pUrl, curPreset)}}<span class="uc-kind">U</span><span class="uc-foot"><span>1000</span></span></div><small>${{escHtml(curPreset)}}${{pLap != null ? " · lap " + pLap : ""}}</small></div>
        </div>
        <div class="meta"><b>${{escHtml(r.name)}}</b><br/><span class="stat">${{escHtml(r.id)}} · top ${{escHtml(topTxt)}}</span></div>
        <div class="picks">
          <button data-act="new" data-cid="${{escHtml(r.id)}}" class="${{v === "new" ? "on-new" : ""}}">New</button>
          <button data-act="old" data-cid="${{escHtml(r.id)}}" class="${{v === "old" ? "on-old" : ""}}">Old</button>
          <button data-act="tweak" data-cid="${{escHtml(r.id)}}" class="${{v === "tweak" ? "on-tweak" : ""}}">Tweak</button>
        </div>
        <input class="note-in" data-note="${{escHtml(r.id)}}" placeholder="note..." value="${{escHtml(st.note || "")}}" />
      </div>`;
    }}).join("");
    return `<div class="sec"><h2>${{escHtml(g)}} (${{list.length}})</h2><div class="grid">${{htmlItems}}</div></div>`;
  }}).join("");
  root.querySelectorAll("button[data-act]").forEach((b) => {{
    b.addEventListener("click", () => setVerdict(b.dataset.cid, b.dataset.act));
  }});
  root.querySelectorAll("input[data-note]").forEach((inp) => {{
    inp.addEventListener("input", () => setNote(inp.dataset.note, inp.value));
  }});
  updateSummary();
}}
function updateSummary() {{
  let nNew = 0, nOld = 0, nTweak = 0;
  DATA.rows.forEach((r) => {{
    const v = (state[r.id] && state[r.id].verdict) || "";
    if (v === "new") nNew++; else if (v === "old") nOld++; else if (v === "tweak") nTweak++;
  }});
  document.getElementById("summaryTxt").textContent =
    `Preset: ${{curPreset}} | Reviewed ${{nNew + nOld + nTweak}}/${{DATA.rows.length}} (New:${{nNew}} Old:${{nOld}} Tweak:${{nTweak}})`;
}}
document.querySelectorAll("[data-preset]").forEach((b) => b.addEventListener("click", () => {{
  document.querySelectorAll("[data-preset]").forEach((x) => x.classList.remove("active"));
  b.classList.add("active"); curPreset = b.dataset.preset; render();
}}));
document.querySelectorAll("[data-size]").forEach((b) => b.addEventListener("click", () => {{
  document.querySelectorAll("[data-size]").forEach((x) => x.classList.remove("active"));
  b.classList.add("active");
  document.body.classList.remove("size-live", "size-native", "size-slot");
  document.body.classList.add(b.dataset.size);
}}));
document.querySelectorAll("[data-grp]").forEach((b) => b.addEventListener("click", () => {{
  document.querySelectorAll("[data-grp]").forEach((x) => x.classList.remove("active"));
  b.classList.add("active"); curGroup = b.dataset.grp; render();
}}));
document.getElementById("btnCompare").addEventListener("click", (e) => {{
  if (e.target.disabled) return;
  showCompare = !showCompare; e.target.classList.toggle("active", showCompare); render();
}});
document.getElementById("btnChrome").addEventListener("click", (e) => {{
  e.target.classList.toggle("active"); document.body.classList.toggle("chrome");
}});
document.getElementById("btnExportJson").addEventListener("click", () => {{
  const box = document.getElementById("exportBox");
  const out = {{ active_preset: curPreset, decisions: state }};
  box.value = JSON.stringify(out, null, 2);
  box.style.display = "block"; box.select();
  const blob = new Blob([box.value], {{ type: "application/json" }});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = "unit_card_review.json"; a.click();
}});
document.getElementById("btnExportMd").addEventListener("click", () => {{
  const lines = ["- Active preset: `" + curPreset + "`"];
  DATA.rows.forEach((r) => {{
    const st = state[r.id];
    if (st && (st.verdict || st.note)) {{
      lines.push("- `" + r.id + "` (" + r.name + "): **" + (st.verdict || "note") + "**" + (st.note ? " — " + st.note : ""));
    }}
  }});
  const box = document.getElementById("exportBox");
  box.value = lines.join("\\n"); box.style.display = "block"; box.select();
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(box.value).catch(() => {{}});
}});
document.getElementById("btnClear").addEventListener("click", () => {{ state = {{}}; saveState(); render(); }});
renderAlt();
render();
</script>
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate standalone HTML5 multi-preset unit card A/B bench.")
    ap.add_argument("--cards-dir", type=Path, required=True, help="Primary (active) unit cards directory")
    ap.add_argument("--out", type=Path, required=True, help="Output HTML file path")
    ap.add_argument("--presets-dir", type=Path, help="Optional directory containing <preset>/<id>.* subdirectories")
    ap.add_argument("--before-dir", type=Path, help="Optional legacy cards directory for side-by-side comparison")
    ap.add_argument("--report", type=Path, help="Optional JSON audit report from audit_unit_cards.py")
    ap.add_argument("--alt-framing", type=Path, help="Optional JSON list of dual-composition spotlight comparisons")
    ap.add_argument("--default-preset", default="S2", help="Default highlighted preset key (default: S2)")
    ap.add_argument("--card-size", default="160x240", help="Native card size WxH when --report omitted (default: 160x240)")
    ap.add_argument("--slot-crop", help="Optional secondary UI slot crop toggle 'WxH:anchor' (e.g. '80.8x76:top')")
    ap.add_argument("--title", default="Unit Card Multi-Preset A/B Review Bench", help="Page title")
    ap.add_argument("--base-url", help="Optional base URL prefix for --cards-dir assets")
    args = ap.parse_args(argv)

    try:
        if not args.cards_dir.is_dir():
            raise FileNotFoundError(f"Cards directory not found: {args.cards_dir}")
        slot_crop = _parse_slot(args.slot_crop) if args.slot_crop else None
        report = load_json(args.report) if args.report is not None else None
        if report and isinstance(report.get("summary"), dict):
            cw, ch = [int(v) for v in report["summary"].get("card_size", [160, 240])]
            card_entries = report.get("cards") or []
            s = report["summary"]
            subtitle = (
                f"{s.get('count', len(card_entries))} cards ({cw}×{ch}) · "
                f"Laplacian {s.get('lap_min', 0):.1f}..{s.get('lap_max', 0):.1f} "
                f"(ratio {s.get('lap_ratio', 0):.2f}×) · {s.get('total_bytes', 0) / 1024.0:.1f} KiB"
            )
        else:
            w_s, h_s = args.card_size.lower().split("x")
            cw, ch = int(w_s), int(h_s)
            card_entries = [
                {"faction": "all", "lap": None, "name": p.stem, "sprite_id": p.stem, "top_blank_pct": 0.0}
                for p in sorted(args.cards_dir.iterdir())
                if p.is_file() and p.suffix.lower() in IMAGE_EXTS
            ]
            subtitle = f"{len(card_entries)} cards ({cw}×{ch}) · Local interactive review bench"
        if not card_entries:
            raise ValueError("No unit cards found for bench generation")

        preset_names: list[str] = []
        if args.presets_dir is not None and args.presets_dir.is_dir():
            preset_names = sorted(p.name for p in args.presets_dir.iterdir() if p.is_dir())
        if args.default_preset not in preset_names:
            preset_names.append(args.default_preset)
            preset_names.sort()

        rows: list[dict[str, Any]] = []
        has_before = False
        for c in card_entries:
            sid = str(c["sprite_id"])
            main_fp = find_asset(sid, args.cards_dir)
            main_url = safe_rel_url(main_fp, args.out, args.base_url) if main_fp else ""
            p_urls: dict[str, str] = {args.default_preset: main_url}
            if args.presets_dir is not None and args.presets_dir.is_dir():
                for pn in preset_names:
                    pfp = find_asset(sid, args.presets_dir / pn)
                    if pfp is not None:
                        p_urls[pn] = safe_rel_url(pfp, args.out)
            b_url = ""
            if args.before_dir is not None and args.before_dir.is_dir():
                bfp = find_asset(sid, args.before_dir)
                if bfp is not None:
                    b_url = safe_rel_url(bfp, args.out)
                    has_before = True
            rows.append({
                "beforeLap": c.get("before_lap"),
                "beforeTop": c.get("before_top_blank_pct"),
                "beforeUrl": b_url,
                "cardUrl": main_url,
                "group": str(c.get("faction") or "all"),
                "id": sid,
                "lap": c.get("lap"),
                "name": str(c.get("name") or sid),
                "presetLaps": c.get("preset_laps") or {},
                "presets": p_urls,
                "topBlank": c.get("top_blank_pct", 0.0),
            })

        alt_items: list[dict[str, Any]] = []
        if args.alt_framing is not None:
            raw_alt = load_json(args.alt_framing)
            if not isinstance(raw_alt, list):
                raise ValueError("--alt-framing JSON must be a list of comparison objects")
            for item in raw_alt:
                opts = []
                for o in item.get("options") or []:
                    u = o.get("url") or ""
                    if not u and o.get("path"):
                        u = safe_rel_url(Path(o["path"]), args.out)
                    opts.append({"label": str(o.get("label") or ""), "url": str(u)})
                alt_items.append({"note": str(item.get("note") or ""), "options": opts, "title": str(item.get("title") or "")})

        doc = build_card_bench_html(
            title=args.title,
            subtitle=subtitle,
            card_w=cw,
            card_h=ch,
            default_preset=args.default_preset,
            preset_names=preset_names,
            rows=rows,
            has_before=has_before,
            alt_items=alt_items,
            slot_crop=slot_crop,
        )
        atomic_write_text(doc, args.out)
        print(f"[OK] card bench -> {args.out} ({len(rows)} cards, presets={','.join(preset_names)})")
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
