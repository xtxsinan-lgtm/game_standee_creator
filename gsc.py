#!/usr/bin/env python3
"""Unified CLI dispatcher for `game-standee-creator` (SSOT: delegates straight into `skills/`).

Examples:
  python3 gsc.py --help
  python3 gsc.py list
  python3 gsc.py install --dry-run
  python3 gsc.py cards --config cfg.json --units units.json --sprites-dir spr/ --out-dir cards/
  python3 gsc.py audit-cards --cards-dir cards/ --sprites-dir spr/ --units units.json
  python3 gsc.py card-bench --cards-dir cards/ --report audit.json --out bench_cards.html
  python3 gsc.py lint-portraits --spec portraits_spec.json --sample-pilot 6
  python3 gsc.py portraits --spec portraits_spec.json --raw-dir raw/ --out-dir portraits/
  python3 gsc.py audit-portraits --spec portraits_spec.json --portraits-dir portraits/
  python3 gsc.py portrait-bench --after-dir portraits/ --out bench_portraits.html
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCRIPTS = ROOT / "skills" / "game-standee-creator" / "scripts"

ROUTES: dict[str, tuple[Path, str]] = {
    "cards": (
        SCRIPTS / "build_unit_cards.py",
        "Generate deterministic SSOT unit cards (S0-S3 adaptive softness, framing & shadows)",
    ),
    "audit-cards": (
        SCRIPTS / "audit_unit_cards.py",
        "Audit unit card sync MAE, Laplacian sharpness ratio, top blank %, slot crops & sheets",
    ),
    "card-bench": (
        SCRIPTS / "make_card_bench.py",
        "Build standalone HTML5 multi-preset (S0-S3) A/B unit card review bench",
    ),
    "lint-portraits": (
        SCRIPTS / "lint_portrait_spec.py",
        "Validate portrait spec schema, key order, era/style forbidden terms & sample pilots",
    ),
    "portraits": (
        SCRIPTS / "process_portraits.py",
        "Build prompts, optional Gemini API gen, cutout key, eye-line frame & export portraits",
    ),
    "audit-portraits": (
        SCRIPTS / "audit_portraits.py",
        "Run eye-line span, face-size ratio, seam/alpha fringe QA gate & ruler contact sheet",
    ),
    "audit-expressions": (
        SCRIPTS / "audit_expressions.py",
        "Audit VN/RPG expression packs (outside-face freeze), circular/VN safe zones & silhouette contrast",
    ),
    "portrait-bench": (
        SCRIPTS / "make_portrait_bench.py",
        "Build standalone HTML5 Spacebar A/B flip + horizontal eye-line ruler portrait bench",
    ),
    "install": (
        ROOT / "install.py",
        "Install, verify, or uninstall the `game-standee-creator` Agent Skill",
    ),
}

ORDERED_COMMANDS = (
    "cards",
    "audit-cards",
    "card-bench",
    "lint-portraits",
    "portraits",
    "audit-portraits",
    "audit-expressions",
    "portrait-bench",
    "install",
)


def print_help() -> None:
    print("Usage: python3 gsc.py <command> [args...]\n")
    print("Static unit card & character portrait / standee production CLI.\n")
    print("Commands:")
    print(f"  {'list':16} List bundled skill, scripts, examples, and templates")
    for name in ORDERED_COMMANDS:
        _, desc = ROUTES[name]
        print(f"  {name:16} {desc}")
    print("\nPass -h / --help after any subcommand for detailed flags.")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help", "help"):
        print_help()
        return 0
    cmd, rest = args[0], args[1:]
    if cmd == "list":
        rc = subprocess.call([sys.executable, str(ROOT / "install.py"), "--list"])
        skill_root = ROOT / "skills" / "game-standee-creator"
        for sub in ("references", "scripts", "examples", "templates"):
            d = skill_root / sub
            if d.is_dir():
                print(f"\n{sub}/:")
                for p in sorted(d.iterdir()):
                    if p.is_file() and not p.name.startswith("."):
                        print(f"  - {p.relative_to(ROOT)}")
        return rc
    if cmd not in ROUTES:
        print(f"[FAIL] Unknown command: {cmd}\n", file=sys.stderr)
        print_help()
        return 2
    script, _ = ROUTES[cmd]
    if not script.is_file():
        print(f"[FAIL] Missing script: {script}", file=sys.stderr)
        return 1
    return subprocess.call([sys.executable, str(script), *rest])


if __name__ == "__main__":
    sys.exit(main())
