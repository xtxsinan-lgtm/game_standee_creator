#!/usr/bin/env python3
"""Generate a standalone zero-dependency HTML5 portrait A/B Spacebar flip & ruler bench.

Features:
  - Hold Spacebar (or toggle button) for instant zero-jump Before <-> After flip
  - Switch between `Flip (Space)` and `Side-by-Side Split` modes
  - Toggleable horizontal eye-line / headroom / chin reference rulers + live custom Y slider
  - Checkerboard background toggle for inspecting RGBA cutout borders & edge halos
  - Small HUD slot preview toggle (simulates `48x62` / `object-position: center 14%`)
  - Faction/group filter & issue/grade filter (`All` / `Fail` / `A` / `B` / `C`)
  - Per-character verdicts (`New` / `Old` / `Redraw`) + notes stored in `localStorage`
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


def build_portrait_bench_html(
    *,
    title: str,
    subtitle: str,
    aspect: str,
    eye_pct: float,
    headroom_pct: float,
    chin_pct: float,
    items: list[dict[str, Any]],
    has_before: bool,
) -> str:
    sig = hashlib.sha256(_safe_inline_json([it["id"] for it in items]).encode("utf-8")).hexdigest()[:12]
    storage_key = f"gsc_portrait_bench::{sig}"
    groups: list[str] = []
    grades: set[str] = set()
    for it in items:
        g = str(it.get("group") or "all")
        if g not in groups:
            groups.append(g)
        if it.get("grade"):
            grades.add(str(it["grade"]))

    grp_btns = [f'<button data-grp="all" class="on">All ({len(items)})</button>']
    for g in groups:
        cnt = sum(1 for it in items if str(it.get("group") or "all") == g)
        grp_btns.append(f'<button data-grp="{html.escape(g)}">{html.escape(g)} ({cnt})</button>')

    flt_btns = ['<button data-flt="all" class="on">Any</button>', '<button data-flt="fail">Issues</button>']
    for gr in sorted(grades):
        flt_btns.append(f'<button data-flt="grade:{html.escape(gr)}">Grade {html.escape(gr)}</button>')

    payload = _safe_inline_json({
        "hasBefore": has_before,
        "items": items,
        "storageKey": storage_key,
    })

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{html.escape(title)}</title>
<style>
  :root {{ --bg:#191511; --panel:#241e18; --ink:#f2e8d5; --muted:#ab9b82; --gold:#d6b16a; --line:#4e3f2d; --ok:#4b8a58; --bad:#9e443a; --warn:#a87a2c; --custom-y:22%; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0 0 96px; background:var(--bg); color:var(--ink); font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Noto Sans SC",sans-serif; }}
  header {{ position:sticky; top:0; z-index:20; background:rgba(25,21,17,.96); border-bottom:1px solid var(--line); padding:10px 18px; display:flex; flex-wrap:wrap; align-items:center; gap:10px; }}
  h1 {{ margin:0; font-size:17px; color:var(--gold); }}
  .bar {{ display:flex; gap:6px; flex-wrap:wrap; align-items:center; }}
  .sub {{ padding:7px 18px; font-size:12px; color:var(--muted); border-bottom:1px solid rgba(130,104,72,.3); display:flex; flex-wrap:wrap; gap:14px; align-items:center; }}
  button {{ background:#2d251d; color:var(--ink); border:1px solid #705a40; padding:4px 9px; border-radius:4px; cursor:pointer; font-size:11.5px; }}
  button.on {{ background:#b88435; border-color:#f5dfb0; color:#17120c; font-weight:600; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fill, minmax(182px, 1fr)); gap:12px; padding:14px 18px; }}
  body.split-mode .grid {{ grid-template-columns:repeat(auto-fill, minmax(310px, 1fr)); }}
  .card {{ background:var(--panel); border:1px solid var(--line); border-radius:5px; padding:7px; display:flex; flex-direction:column; gap:6px; }}
  .card.has-issue {{ box-shadow:inset 0 0 0 1px rgba(215,92,80,.65); }}
  .card.v-new {{ border-color:var(--ok); }}
  .card.v-old {{ border-color:var(--bad); }}
  .card.v-redraw {{ border-color:var(--warn); }}
  .pair {{ display:grid; grid-template-columns:1fr 1fr; gap:5px; }}
  .frame {{ position:relative; width:100%; aspect-ratio:{html.escape(aspect)}; overflow:hidden; border:1px solid #6e593e; background:#2c251f; }}
  body.checker .frame {{ background:repeating-conic-gradient(#3c3530 0% 25%, #554c45 0% 50%) 50% / 14px 14px; }}
  .frame img {{ width:100%; height:100%; object-fit:cover; object-position:center 14%; display:block; }}
  .hud-slot {{ display:none; width:48px; height:62px; overflow:hidden; border:1px solid var(--gold); border-radius:2px; flex:none; }}
  body.show-slot .hud-slot {{ display:block; }}
  .hud-slot img {{ width:100%; height:100%; object-fit:cover; object-position:center 14%; display:block; }}
  .rline {{ position:absolute; left:0; right:0; pointer-events:none; display:none; }}
  body.rulers .rline {{ display:block; }}
  .rl-head {{ top:{headroom_pct:g}%; border-top:1px dashed rgba(130,235,145,.88); }}
  .rl-eye {{ top:{eye_pct:g}%; border-top:1.5px solid rgba(0,240,255,.95); }}
  .rl-chin {{ top:{chin_pct:g}%; border-top:1px dashed rgba(255,212,68,.88); }}
  .rl-custom {{ top:var(--custom-y); border-top:1px dotted rgba(255,115,215,.95); display:none !important; }}
  body.rulers.custom-ruler .rl-custom {{ display:block !important; }}
  .tag {{ position:absolute; top:3px; left:3px; font-size:9.5px; padding:1px 5px; background:rgba(16,12,8,.84); color:#f6e7c7; border-radius:2px; }}
  .meta-row {{ display:flex; align-items:center; gap:7px; }}
  .meta {{ flex:1; min-width:0; font-size:11.5px; line-height:1.35; }}
  .meta small {{ display:block; color:var(--muted); font-size:10px; font-variant-numeric:tabular-nums; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
  .badge {{ display:inline-block; font-size:9.5px; padding:0 4px; border-radius:2px; margin-left:4px; background:#5f4a2e; color:#f7e8cb; }}
  .badge.err {{ background:#8a2f28; color:#ffe3df; }}
  .picks {{ display:flex; gap:3px; }}
  .picks button {{ flex:1; padding:2px 4px; font-size:10.5px; }}
  .picks button.on-new {{ background:var(--ok); border-color:#80c98e; color:#fff; }}
  .picks button.on-old {{ background:var(--bad); border-color:#df887e; color:#fff; }}
  .picks button.on-redraw {{ background:var(--warn); border-color:#e5bd6c; color:#fff; }}
  .note-in {{ width:100%; background:#18130f; color:var(--ink); border:1px solid #3f3326; border-radius:3px; font-size:10.5px; padding:2px 5px; }}
  .miss {{ display:grid; place-items:center; height:100%; color:#f7b3aa; font-size:11px; background:#3b1c18; text-align:center; padding:6px; }}
  .legend span {{ margin-right:10px; }}
  footer {{ position:fixed; left:0; right:0; bottom:0; z-index:25; background:#13100d; border-top:1px solid var(--line); padding:8px 18px; display:flex; gap:8px; flex-wrap:wrap; align-items:center; font-size:12px; }}
  #exportBox {{ width:100%; height:90px; background:#1f1a14; color:var(--ink); border:1px solid #594732; font:11px ui-monospace,monospace; display:none; padding:6px; }}
</style>
</head>
<body class="rulers">
  <header>
    <h1>{html.escape(title)}</h1>
    <div class="bar">
      <button id="btnFlip" class="on">Flip (Hold Space)</button>
      <button id="btnSplit" {"disabled" if not has_before else ""}>Side-by-Side</button>
      <button id="btnSide" {"disabled" if not has_before else ""}>Showing: AFTER</button>
      <button id="btnRulers" class="on">Rulers</button>
      <button id="btnChecker">Checkerboard</button>
      <button id="btnSlot">HUD 48×62</button>
    </div>
    <div class="bar">{"".join(grp_btns)}</div>
    <div class="bar">{"".join(flt_btns)}</div>
  </header>
  <div class="sub">
    <span>{html.escape(subtitle)}</span>
    <span class="legend">
      <span style="color:#82eb91">--- Head {headroom_pct:g}%</span>
      <span style="color:#00f0ff">─── Eye {eye_pct:g}%</span>
      <span style="color:#ffd444">--- Chin {chin_pct:g}%</span>
    </span>
    <label style="display:inline-flex;align-items:center;gap:5px;">
      <input type="checkbox" id="chkCustom" /> Custom Y:
      <input type="range" id="rngCustom" min="0" max="100" step="0.5" value="22" style="width:90px;" />
      <span id="lblCustom">22.0%</span>
    </label>
  </div>
  <div class="grid" id="grid"></div>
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
let splitMode = false;
let showingBefore = false;
let spaceHeld = false;
let curGroup = "all";
let curFilter = "all";
let state = {{}};
try {{ state = JSON.parse(localStorage.getItem(DATA.storageKey) || "{{}}") || {{}}; }} catch (_) {{ state = {{}}; }}
function saveState() {{
  try {{ localStorage.setItem(DATA.storageKey, JSON.stringify(state)); }} catch (_) {{}}
  updateSummary();
}}
function rulersHtml() {{
  return '<span class="rline rl-head"></span><span class="rline rl-eye"></span><span class="rline rl-chin"></span><span class="rline rl-custom"></span>';
}}
function frameHtml(url, tag) {{
  const inner = url ? `<img src="${{escHtml(url)}}" alt="${{escHtml(tag)}}" draggable="false" />` : `<div class="miss">No ${{escHtml(tag)}}</div>`;
  return `<div class="frame">${{inner}}${{rulersHtml()}}<span class="tag">${{escHtml(tag)}}</span></div>`;
}}
function effectiveBefore() {{
  return DATA.hasBefore && (showingBefore !== spaceHeld);
}}
function applyFlipImages() {{
  const bef = effectiveBefore();
  document.getElementById("btnSide").textContent = bef ? "Showing: BEFORE" : "Showing: AFTER";
  if (splitMode) return;
  document.querySelectorAll(".card[data-id]").forEach((el) => {{
    const it = DATA.items.find((x) => x.id === el.dataset.id);
    if (!it) return;
    const useBef = bef && !!it.beforeUrl;
    const img = el.querySelector(".frame img");
    const tag = el.querySelector(".frame .tag");
    if (img) img.src = useBef ? it.beforeUrl : it.afterUrl;
    if (tag) tag.textContent = useBef ? "BEFORE" : "AFTER";
  }});
}}
function matchesFilter(it) {{
  if (curGroup !== "all" && it.group !== curGroup) return false;
  if (curFilter === "fail") return (it.issues && it.issues.length > 0);
  if (curFilter.startsWith("grade:")) return it.grade === curFilter.slice(6);
  return true;
}}
function render() {{
  document.body.classList.toggle("split-mode", splitMode);
  const grid = document.getElementById("grid");
  const bef = effectiveBefore();
  const vis = DATA.items.filter(matchesFilter);
  grid.innerHTML = vis.map((it) => {{
    const st = state[it.id] || {{}};
    const v = st.verdict || "";
    const iss = it.issues || [];
    const media = splitMode
      ? `<div class="pair">${{frameHtml(it.beforeUrl, "BEFORE")}}${{frameHtml(it.afterUrl, "AFTER")}}</div>`
      : frameHtml((bef && it.beforeUrl) ? it.beforeUrl : it.afterUrl, (bef && it.beforeUrl) ? "BEFORE" : "AFTER");
    const eyeTxt = it.eyeY != null ? `eye ${{Number(it.eyeY).toFixed(3)}}` : "";
    const faceTxt = it.faceSize != null ? `face ${{Number(it.faceSize).toFixed(3)}}` : "";
    const stat = [it.id, eyeTxt, faceTxt].filter(Boolean).join(" · ");
    const gBadge = it.grade ? `<span class="badge">${{escHtml(it.grade)}}</span>` : "";
    const eBadge = iss.length ? `<span class="badge err" title="${{escHtml(iss.join('; '))}}">!${{iss.length}}</span>` : "";
    const hud = it.afterUrl ? `<div class="hud-slot"><img src="${{escHtml(it.afterUrl)}}" alt="" /></div>` : "";
    return `<div class="card ${{v ? "v-" + v : ""}} ${{iss.length ? "has-issue" : ""}}" data-id="${{escHtml(it.id)}}">
      ${{media}}
      <div class="meta-row">
        ${{hud}}
        <div class="meta"><b>${{escHtml(it.name)}}</b>${{gBadge}}${{eBadge}}<small>${{escHtml(stat)}}</small></div>
      </div>
      <div class="picks">
        <button data-act="new" data-cid="${{escHtml(it.id)}}" class="${{v === "new" ? "on-new" : ""}}">New</button>
        <button data-act="old" data-cid="${{escHtml(it.id)}}" class="${{v === "old" ? "on-old" : ""}}">Old</button>
        <button data-act="redraw" data-cid="${{escHtml(it.id)}}" class="${{v === "redraw" ? "on-redraw" : ""}}">Redraw</button>
      </div>
      <input class="note-in" data-note="${{escHtml(it.id)}}" placeholder="note..." value="${{escHtml(st.note || "")}}" />
    </div>`;
  }}).join("");
  grid.querySelectorAll("button[data-act]").forEach((b) => b.addEventListener("click", () => {{
    const id = b.dataset.cid, act = b.dataset.act;
    state[id] = state[id] || {{}};
    state[id].verdict = state[id].verdict === act ? "" : act;
    saveState(); render();
  }}));
  grid.querySelectorAll("input[data-note]").forEach((inp) => inp.addEventListener("input", () => {{
    const id = inp.dataset.note;
    state[id] = state[id] || {{}};
    state[id].note = inp.value;
    saveState();
  }}));
  updateSummary();
}}
function updateSummary() {{
  let nNew = 0, nOld = 0, nRedraw = 0;
  DATA.items.forEach((it) => {{
    const v = (state[it.id] && state[it.id].verdict) || "";
    if (v === "new") nNew++; else if (v === "old") nOld++; else if (v === "redraw") nRedraw++;
  }});
  document.getElementById("summaryTxt").textContent =
    `Reviewed ${{nNew + nOld + nRedraw}}/${{DATA.items.length}} (New:${{nNew}} Old:${{nOld}} Redraw:${{nRedraw}})`;
}}
document.getElementById("btnFlip").addEventListener("click", () => {{
  splitMode = false;
  document.getElementById("btnFlip").classList.add("on");
  document.getElementById("btnSplit").classList.remove("on");
  render();
}});
document.getElementById("btnSplit").addEventListener("click", (e) => {{
  if (e.target.disabled) return;
  splitMode = true;
  document.getElementById("btnSplit").classList.add("on");
  document.getElementById("btnFlip").classList.remove("on");
  render();
}});
document.getElementById("btnSide").addEventListener("click", (e) => {{
  if (e.target.disabled) return;
  showingBefore = !showingBefore; applyFlipImages();
}});
document.getElementById("btnRulers").addEventListener("click", (e) => {{
  e.target.classList.toggle("on"); document.body.classList.toggle("rulers");
}});
document.getElementById("btnChecker").addEventListener("click", (e) => {{
  e.target.classList.toggle("on"); document.body.classList.toggle("checker");
}});
document.getElementById("btnSlot").addEventListener("click", (e) => {{
  e.target.classList.toggle("on"); document.body.classList.toggle("show-slot");
}});
document.querySelectorAll("[data-grp]").forEach((b) => b.addEventListener("click", () => {{
  document.querySelectorAll("[data-grp]").forEach((x) => x.classList.remove("on"));
  b.classList.add("on"); curGroup = b.dataset.grp; render();
}}));
document.querySelectorAll("[data-flt]").forEach((b) => b.addEventListener("click", () => {{
  document.querySelectorAll("[data-flt]").forEach((x) => x.classList.remove("on"));
  b.classList.add("on"); curFilter = b.dataset.flt; render();
}}));
document.getElementById("chkCustom").addEventListener("change", (e) => {{
  document.body.classList.toggle("custom-ruler", e.target.checked);
}});
document.getElementById("rngCustom").addEventListener("input", (e) => {{
  const v = Number(e.target.value).toFixed(1);
  document.documentElement.style.setProperty("--custom-y", `${{v}}%`);
  document.getElementById("lblCustom").textContent = `${{v}}%`;
  if (!document.getElementById("chkCustom").checked) {{
    document.getElementById("chkCustom").checked = true;
    document.body.classList.add("custom-ruler");
  }}
}});
window.addEventListener("keydown", (e) => {{
  if (e.code === "Space" && document.activeElement && !["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)) {{
    e.preventDefault();
    if (!spaceHeld) {{ spaceHeld = true; applyFlipImages(); }}
  }}
}});
window.addEventListener("keyup", (e) => {{
  if (e.code === "Space" && spaceHeld) {{ spaceHeld = false; applyFlipImages(); }}
}});
document.getElementById("btnExportJson").addEventListener("click", () => {{
  const box = document.getElementById("exportBox");
  box.value = JSON.stringify({{ decisions: state }}, null, 2);
  box.style.display = "block"; box.select();
  const blob = new Blob([box.value], {{ type: "application/json" }});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = "portrait_review.json"; a.click();
}});
document.getElementById("btnExportMd").addEventListener("click", () => {{
  const lines = [];
  DATA.items.forEach((it) => {{
    const st = state[it.id];
    if (st && (st.verdict || st.note)) {{
      lines.push("- `" + it.id + "` (" + it.name + "): **" + (st.verdict || "note") + "**" + (st.note ? " — " + st.note : ""));
    }}
  }});
  const box = document.getElementById("exportBox");
  box.value = lines.join("\\n") || "(no verdicts yet)"; box.style.display = "block"; box.select();
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(box.value).catch(() => {{}});
}});
document.getElementById("btnClear").addEventListener("click", () => {{ state = {{}}; saveState(); render(); }});
render();
</script>
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate standalone HTML5 portrait Spacebar A/B flip + ruler bench.")
    ap.add_argument("--after-dir", type=Path, required=True, help="Directory of new/aligned portraits")
    ap.add_argument("--out", type=Path, required=True, help="Output HTML file path")
    ap.add_argument("--before-dir", type=Path, help="Optional directory of legacy portraits for Spacebar flip / split")
    ap.add_argument("--spec", type=Path, help="Optional portrait spec JSON for names, groups, and framing targets")
    ap.add_argument("--report", type=Path, help="Optional JSON audit report from audit_portraits.py")
    ap.add_argument("--aspect", default="3 / 4", help="CSS aspect-ratio (default: '3 / 4')")
    ap.add_argument("--eye-y", type=float, help="Eye-line horizontal ruler fraction 0..1 (default: from spec or 0.37)")
    ap.add_argument("--headroom-y", type=float, default=0.08, help="Headroom horizontal ruler fraction 0..1 (default: 0.08)")
    ap.add_argument("--chin-y", type=float, default=0.48, help="Chin horizontal ruler fraction 0..1 (default: 0.48)")
    ap.add_argument("--title", default="Character Portrait A/B Alignment Bench", help="Page title")
    ap.add_argument("--base-url", help="Optional base URL prefix for --after-dir assets")
    args = ap.parse_args(argv)

    try:
        if not args.after_dir.is_dir():
            raise FileNotFoundError(f"Portraits directory not found: {args.after_dir}")
        spec = load_json(args.spec) if args.spec is not None else {}
        report = load_json(args.report) if args.report is not None else {}
        rep_map = {str(r["id"]): r for r in (report.get("characters") or [])}
        spec_chars = spec.get("characters") or {}

        if spec_chars:
            ids = sorted(spec_chars.keys())
        elif rep_map:
            ids = sorted(rep_map.keys())
        else:
            ids = sorted({p.stem for p in args.after_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS})
        if not ids:
            raise ValueError("No portrait images found for bench generation")

        ft = spec.get("framing_targets") or {}
        eye_y = args.eye_y if args.eye_y is not None else float(ft.get("target_eye_y", 0.37))
        items: list[dict[str, Any]] = []
        has_before = False
        for cid in ids:
            ch = spec_chars.get(cid) or {}
            rr = rep_map.get(cid) or {}
            afp = find_asset(cid, args.after_dir)
            bfp = find_asset(cid, args.before_dir) if args.before_dir and args.before_dir.is_dir() else None
            if bfp is not None:
                has_before = True
            items.append({
                "afterUrl": safe_rel_url(afp, args.out, args.base_url) if afp else "",
                "beforeUrl": safe_rel_url(bfp, args.out) if bfp else "",
                "eyeY": rr.get("out_eye_y"),
                "faceSize": rr.get("out_face_size"),
                "grade": str(ch.get("audit_grade") or rr.get("audit_grade") or ""),
                "group": str(ch.get("faction") or rr.get("faction") or "all"),
                "id": cid,
                "issues": list(rr.get("issues") or []),
                "name": str(ch.get("name") or rr.get("name") or cid),
            })

        rs = report.get("summary") or {}
        if rs:
            subtitle = (
                f"{len(items)} portraits · eye span {rs.get('eye_span', '-')} · "
                f"face ratio {rs.get('face_ratio', '-')}× · Hold Space to flip Before/After"
            )
        else:
            subtitle = f"{len(items)} portraits · Hold Space to instant-flip Before/After"

        doc = build_portrait_bench_html(
            title=args.title,
            subtitle=subtitle,
            aspect=args.aspect,
            eye_pct=round(eye_y * 100.0, 2),
            headroom_pct=round(args.headroom_y * 100.0, 2),
            chin_pct=round(args.chin_y * 100.0, 2),
            items=items,
            has_before=has_before,
        )
        atomic_write_text(doc, args.out)
        print(f"[OK] portrait bench -> {args.out} ({len(items)} portraits)")
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
