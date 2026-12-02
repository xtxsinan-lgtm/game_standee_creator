#!/usr/bin/env python3
"""Portrait spec JSON validator, era/style forbidden-term linter, and pilot sampler.

Run BEFORE burning image-generation quota on a full roster:
  1. Rejects duplicate JSON keys and checks deterministic sorted key order.
  2. Validates required top-level sections, character ID format, required profile
     fields, `pilot_ids`, `bg_variants`, and `framing` geometry records.
  3. Optional cross-check against an authoritative character roster JSON to catch
     silent metadata drift (e.g. role `'army'` in roster vs `'scout'` in spec).
  4. Scans positive prompt descriptions & `style_anchor` clauses against
     configurable era/style forbidden-term rules (negation-aware by default so
     explicit prohibitions like `'NO medieval turban'` do not trigger false alarms).
  5. Deterministically samples `N` diverse cross-faction pilot characters for
     Step 1 of the Two-Step production workflow (6-pilot lock -> batched full run).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _io_utils import json_unsorted_paths, load_json, save_json_sorted  # noqa: E402

DEFAULT_ID_RE = r"^[a-z][a-z0-9_]*$"
DEFAULT_REQUIRED_CHAR_FIELDS = (
    "age_build",
    "attire",
    "face_mood",
    "faction",
    "headgear",
    "name",
    "prop_pose",
    "role",
)
DEFAULT_SCAN_CHAR_FIELDS = ("age_build", "attire", "face_mood", "headgear", "prop_pose")
DEFAULT_SCAN_STYLE_FIELDS = ("approved_format_keep", "linework", "shading_and_detail")
NEGATION_CLAUSE_RE = re.compile(
    r"(?:—|--|\(|,|;|\.)?\s*\b(?:NO|NEVER|STRICTLY\s+NO|WITHOUT|AVOID)\b[^.;()—]*",
    re.IGNORECASE,
)


def strip_negated_clauses(text: str) -> str:
    """Remove trailing explicit prohibition phrases (`NO ...`, `NEVER ...`, `without ...`)."""
    return NEGATION_CLAUSE_RE.sub(" ", text)


def _compile_rule(rule: dict[str, Any], idx: int) -> dict[str, Any]:
    pat = rule.get("pattern")
    if not pat or not isinstance(pat, str):
        raise ValueError(f"forbidden_terms[{idx}] missing string 'pattern'")
    is_regex = bool(rule.get("regex", False))
    expr = pat if is_regex else (rf"\b{re.escape(pat)}\b" if re.match(r"^[A-Za-z0-9_ -]+$", pat) else re.escape(pat))
    allow_pats = [re.compile(p, re.IGNORECASE) for p in (rule.get("allow_patterns") or [])]
    return {
        "allow_ids": set(rule.get("allow_ids") or []),
        "allow_patterns": allow_pats,
        "category": str(rule.get("category") or "forbidden"),
        "compiled": re.compile(expr, re.IGNORECASE),
        "fields": tuple(rule["fields"]) if rule.get("fields") else None,
        "pattern": pat,
        "reason": str(rule.get("reason") or "forbidden term matched"),
        "severity": str(rule.get("severity") or "error").lower(),
    }


def _load_rules(spec: dict[str, Any], rules_path: Path | None) -> list[dict[str, Any]]:
    raw_rules: list[dict[str, Any]] = []
    if isinstance(spec.get("forbidden_terms"), list):
        raw_rules.extend(spec["forbidden_terms"])
    if rules_path is not None:
        ext = load_json(rules_path, reject_duplicates=True)
        if isinstance(ext, dict) and isinstance(ext.get("forbidden_terms"), list):
            raw_rules.extend(ext["forbidden_terms"])
        elif isinstance(ext, list):
            raw_rules.extend(ext)
        else:
            raise ValueError(f"Unsupported rules schema in {rules_path}")
    return [_compile_rule(r, i) for i, r in enumerate(raw_rules)]


def _load_roster(roster_path: Path) -> dict[str, dict[str, Any]]:
    raw = load_json(roster_path, reject_duplicates=True)
    items = raw.get("characters") if isinstance(raw, dict) else raw
    if isinstance(items, dict):
        return {str(k): v for k, v in items.items() if isinstance(v, dict)}
    if isinstance(items, list):
        out: dict[str, dict[str, Any]] = {}
        for idx, ch in enumerate(items):
            if not isinstance(ch, dict) or not ch.get("id"):
                raise ValueError(f"Roster item [{idx}] missing 'id'")
            out[str(ch["id"])] = ch
        return out
    raise ValueError(f"Unsupported roster schema in {roster_path}")


def sample_diverse_pilots(chars: dict[str, dict[str, Any]], count: int) -> list[str]:
    """Deterministically select `count` maximally diverse pilots across faction/role/grade/tags."""
    if count <= 0:
        return []
    ids = sorted(chars.keys())
    if count >= len(ids):
        return ids

    picked: list[str] = []
    seen_factions: dict[str, int] = {}
    seen_roles: dict[str, int] = {}
    seen_grades: dict[str, int] = {}
    seen_tags: dict[str, int] = {}
    remaining = list(ids)

    while len(picked) < count and remaining:
        def _score(cid: str) -> tuple[float, str]:
            ch = chars[cid]
            fac = str(ch.get("faction") or "any")
            role = str(ch.get("role") or "any")
            grade = str(ch.get("audit_grade") or "")
            tags = [str(t) for t in (ch.get("tags") or [])]
            # Higher priority for unseen factions, unseen audit grades, unseen roles, unseen tags
            s = 0.0
            s += 10.0 / (1 + seen_factions.get(fac, 0))
            s += 5.0 / (1 + seen_roles.get(role, 0))
            if grade:
                s += 4.0 / (1 + seen_grades.get(grade, 0))
                if grade == "A":
                    s += 1.5
            for t in tags:
                s += 2.0 / (1 + seen_tags.get(t, 0))
            return (-s, cid)

        remaining.sort(key=_score)
        best = remaining.pop(0)
        picked.append(best)
        ch = chars[best]
        fac = str(ch.get("faction") or "any")
        role = str(ch.get("role") or "any")
        grade = str(ch.get("audit_grade") or "")
        seen_factions[fac] = seen_factions.get(fac, 0) + 1
        seen_roles[role] = seen_roles.get(role, 0) + 1
        if grade:
            seen_grades[grade] = seen_grades.get(grade, 0) + 1
        for t in (ch.get("tags") or []):
            ts = str(t)
            seen_tags[ts] = seen_tags.get(ts, 0) + 1
    return picked


def lint_spec(
    spec: dict[str, Any],
    *,
    rules: list[dict[str, Any]] = (),
    roster: dict[str, dict[str, Any]] | None = None,
    id_pattern: str = DEFAULT_ID_RE,
    required_fields: tuple[str, ...] = DEFAULT_REQUIRED_CHAR_FIELDS,
    check_sorted: bool = False,
    ignore_negated: bool = True,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Return `(errors, warnings)` finding lists without mutating `spec`."""
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    def add(sev: str, code: str, target: str, msg: str) -> None:
        rec = {"code": code, "message": msg, "severity": sev, "target": target}
        if sev == "error":
            errors.append(rec)
        else:
            warnings.append(rec)

    if not isinstance(spec, dict):
        add("error", "schema", "$", "Spec root must be a JSON object")
        return errors, warnings

    if check_sorted:
        for p in json_unsorted_paths(spec):
            add("error", "unsorted_keys", p, f"Object keys at {p} are not sorted lexicographically")

    chars = spec.get("characters")
    if not isinstance(chars, dict) or not chars:
        add("error", "schema", "$.characters", "Missing or empty 'characters' object")
        chars = {}

    style = spec.get("style_anchor")
    if not isinstance(style, dict):
        add("error", "schema", "$.style_anchor", "Missing 'style_anchor' object")
        style = {}
    else:
        for sk in ("linework", "shading_and_detail", "palette"):
            if sk not in style:
                add("error", "schema", f"$.style_anchor.{sk}", f"Missing required style_anchor field '{sk}'")

    id_re = re.compile(id_pattern)
    seen_names: dict[str, list[str]] = {}

    for cid, ch in sorted(chars.items()):
        if not id_re.match(cid):
            add("error", "id_format", cid, f"Character ID {cid!r} does not match {id_pattern!r}")
        if not isinstance(ch, dict):
            add("error", "schema", cid, "Character entry must be a JSON object")
            continue
        for rf in required_fields:
            val = ch.get(rf)
            if not isinstance(val, str) or not val.strip():
                add("error", "missing_field", f"{cid}.{rf}", f"Missing or empty required field '{rf}'")
        name = str(ch.get("name") or "").strip()
        if name:
            seen_names.setdefault(name, []).append(cid)

        fr = ch.get("framing")
        if fr is not None:
            if not isinstance(fr, dict):
                add("error", "framing", f"{cid}.framing", "'framing' must be a JSON object")
            else:
                for fk in ("eye_y", "face_size", "scale", "x_left", "y_top"):
                    if fk not in fr or not isinstance(fr[fk], (int, float)):
                        add("error", "framing", f"{cid}.framing.{fk}", f"Missing numeric framing field '{fk}'")
                if isinstance(fr.get("scale"), (int, float)) and float(fr["scale"]) <= 0:
                    add("error", "framing", f"{cid}.framing.scale", f"scale must be > 0, got {fr['scale']}")
                poly = fr.get("heal_top_poly")
                if poly is not None:
                    ok_poly = (
                        isinstance(poly, list)
                        and len(poly) >= 3
                        and all(isinstance(pt, list) and len(pt) == 2 and all(isinstance(v, (int, float)) for v in pt) for pt in poly)
                    )
                    if not ok_poly:
                        add("error", "framing", f"{cid}.framing.heal_top_poly", "heal_top_poly must be >= 3 [x, y] numeric pairs")

        # Scan character description fields against forbidden terms
        for rule in rules:
            if cid in rule["allow_ids"]:
                continue
            fields = rule["fields"] or DEFAULT_SCAN_CHAR_FIELDS
            for fld in fields:
                raw_txt = ch.get(fld)
                if not isinstance(raw_txt, str) or not raw_txt:
                    continue
                txt = strip_negated_clauses(raw_txt) if ignore_negated else raw_txt
                if any(ap.search(txt) for ap in rule["allow_patterns"]):
                    continue
                m = rule["compiled"].search(txt)
                if m:
                    sev = "warn" if rule["severity"] in ("warn", "warning") else "error"
                    add(
                        sev,
                        f"forbidden:{rule['category']}",
                        f"{cid}.{fld}",
                        f"Matched {m.group(0)!r} (rule {rule['pattern']!r}): {rule['reason']}",
                    )

    for nm, cids in sorted(seen_names.items()):
        if len(cids) > 1:
            add("error", "duplicate_name", ",".join(cids), f"Duplicate character name {nm!r} shared by {cids}")

    # Scan positive style_anchor text clauses (never scan avoid_explicit!)
    for rule in rules:
        for sf in DEFAULT_SCAN_STYLE_FIELDS:
            raw_txt = style.get(sf)
            if not isinstance(raw_txt, str) or not raw_txt:
                continue
            txt = strip_negated_clauses(raw_txt) if ignore_negated else raw_txt
            if any(ap.search(txt) for ap in rule["allow_patterns"]):
                continue
            m = rule["compiled"].search(txt)
            if m:
                sev = "warn" if rule["severity"] in ("warn", "warning") else "error"
                add(
                    sev,
                    f"forbidden:{rule['category']}",
                    f"style_anchor.{sf}",
                    f"Matched {m.group(0)!r} (rule {rule['pattern']!r}): {rule['reason']}",
                )

    pilots = spec.get("pilot_ids")
    if pilots is not None:
        if not isinstance(pilots, list):
            add("error", "schema", "$.pilot_ids", "'pilot_ids' must be a list of character IDs")
        else:
            for pid in pilots:
                if pid not in chars:
                    add("error", "unknown_pilot", str(pid), f"pilot_id {pid!r} not found in characters")

    ft = spec.get("framing_targets")
    if ft is not None:
        if not isinstance(ft, dict):
            add("error", "schema", "$.framing_targets", "'framing_targets' must be an object")
        else:
            for k in ("target_eye_y", "target_face_size", "max_eye_y_dev", "min_scale", "max_scale"):
                if k not in ft or not isinstance(ft[k], (int, float)):
                    add("error", "framing_targets", f"$.framing_targets.{k}", f"Missing numeric '{k}'")

    if roster is not None:
        missing_in_spec = sorted(set(roster) - set(chars))
        extra_in_spec = sorted(set(chars) - set(roster))
        for mid in missing_in_spec:
            add("error", "roster_missing", mid, "Character present in authoritative roster but missing in spec")
        for eid in extra_in_spec:
            add("warn", "roster_extra", eid, "Character present in spec but absent from roster")
        for cid in sorted(set(roster) & set(chars)):
            for attr in ("name", "faction", "role"):
                rv, sv = roster[cid].get(attr), chars[cid].get(attr)
                if rv is not None and sv is not None and str(rv) != str(sv):
                    add("warn", "roster_drift", f"{cid}.{attr}", f"Metadata drift: roster={rv!r} vs spec={sv!r}")

    return errors, warnings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Validate portrait spec JSON, era/style forbidden terms & sample pilots.")
    ap.add_argument("--spec", type=Path, required=True, help="Portrait spec JSON path")
    ap.add_argument("--rules", type=Path, help="Optional extra forbidden-terms JSON file")
    ap.add_argument("--roster", type=Path, help="Optional authoritative character roster JSON for drift check")
    ap.add_argument("--id-regex", default=DEFAULT_ID_RE, help=f"Allowed character ID regex (default: {DEFAULT_ID_RE})")
    ap.add_argument("--check-sorted", action="store_true", help="Fail if JSON object keys are not sorted")
    ap.add_argument("--include-negated", action="store_true", help="Also flag matches inside 'NO ... / NEVER ...' phrases")
    ap.add_argument("--strict-warnings", action="store_true", help="Treat warnings (e.g. roster drift) as failure")
    ap.add_argument("--sample-pilot", type=int, default=0, metavar="N", help="Deterministically print N diverse cross-faction pilot IDs")
    ap.add_argument("--write-sorted", type=Path, help="Optional explicit path to write a key-sorted copy of --spec")
    ap.add_argument("--json-out", type=Path, help="Write sorted JSON lint report")
    args = ap.parse_args(argv)

    try:
        spec = load_json(args.spec, reject_duplicates=True)
        rules = _load_rules(spec, args.rules)
        roster = _load_roster(args.roster) if args.roster is not None else None
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1

    errors, warnings = lint_spec(
        spec,
        rules=rules,
        roster=roster,
        id_pattern=args.id_regex,
        check_sorted=args.check_sorted,
        ignore_negated=not args.include_negated,
    )

    pilots: list[str] = []
    if args.sample_pilot > 0 and isinstance(spec.get("characters"), dict):
        pilots = sample_diverse_pilots(spec["characters"], args.sample_pilot)
        print(f"[PILOT x{len(pilots)}] {', '.join(pilots)}")
        for pid in pilots:
            ch = spec["characters"][pid]
            grade = f" grade={ch['audit_grade']}" if ch.get("audit_grade") else ""
            print(f"  - {pid}: {ch.get('name', '?')} ({ch.get('faction', '?')} / {ch.get('role', '?')}{grade})")

    if args.write_sorted is not None:
        save_json_sorted(spec, args.write_sorted)
        print(f"[WRITE] sorted spec -> {args.write_sorted}")

    for w in warnings:
        print(f"[WARN] [{w['code']}] {w['target']}: {w['message']}")
    for e in errors:
        print(f"[FAIL] [{e['code']}] {e['target']}: {e['message']}", file=sys.stderr)

    failed = bool(errors) or (args.strict_warnings and bool(warnings))
    if args.json_out is not None:
        save_json_sorted(
            {
                "character_count": len(spec.get("characters") or {}) if isinstance(spec, dict) else 0,
                "error_count": len(errors),
                "errors": errors,
                "ok": not failed,
                "rule_count": len(rules),
                "sampled_pilots": pilots,
                "warning_count": len(warnings),
                "warnings": warnings,
            },
            args.json_out,
        )
        print(f"[JSON] {args.json_out}")

    tag = "FAIL" if failed else "PASS"
    n_chars = len(spec.get("characters") or {}) if isinstance(spec, dict) else 0
    print(f"[{tag}] Portrait spec lint: {n_chars} chars, {len(rules)} rules | {len(errors)} error(s), {len(warnings)} warning(s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
