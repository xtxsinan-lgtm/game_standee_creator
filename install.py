#!/usr/bin/env python3
"""Install, verify, or uninstall the self-contained `game-standee-creator` Agent Skill.

Defaults to symlinking into `~/.gemini/config/skills/game-standee-creator`.

Examples:
  python3 install.py                                  # symlink to ~/.gemini/config/skills/
  python3 install.py --dry-run                        # preview planned action only
  python3 install.py --copy                           # copy instead of symlink (global)
  python3 install.py --target /path/to/my-game        # symlink into <repo>/.agents/skills/
  python3 install.py --target /path/to/my-game --copy # copy into <repo>/.agents/skills/
  python3 install.py --skills-dir /custom/skills      # explicit skills parent directory
  python3 install.py --verify                         # check installed status
  python3 install.py --uninstall                      # remove installed skill entry only
  python3 install.py --list                           # print bundled skill summary
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

SKILL_NAME = "game-standee-creator"
REPO_ROOT = Path(__file__).resolve().parent
SRC_DIR = REPO_ROOT / "skills" / SKILL_NAME
IGNORE_PATTERNS = shutil.ignore_patterns(
    "__pycache__",
    "*.pyc",
    "*.pyo",
    ".DS_Store",
    "*.local.json",
    "*.tmp",
    "*.tmp.*",
)


def parse_frontmatter_summary(skill_dir: Path) -> str:
    txt = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    lines = txt.splitlines()
    if not lines or lines[0].strip() != "---":
        return ""
    desc_lines: list[str] = []
    in_desc = False
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if line.startswith("description:"):
            val = line.split(":", 1)[1].strip()
            if val in (">-", ">", "|", "|-"):
                in_desc = True
            else:
                desc_lines.append(val.strip('"').strip("'"))
                in_desc = False
        elif in_desc:
            if line.startswith("  ") or line.startswith("\t"):
                desc_lines.append(line.strip())
            else:
                in_desc = False
    summary = " ".join(desc_lines).strip()
    return (summary[:110] + "...") if len(summary) > 110 else summary


def _remove_existing(dst: Path) -> None:
    if dst.is_symlink() or dst.is_file():
        dst.unlink()
    elif dst.is_dir():
        shutil.rmtree(dst)


def resolve_parent(args: argparse.Namespace) -> Path:
    if args.skills_dir is not None:
        return args.skills_dir.expanduser().resolve()
    if args.target is not None:
        target = args.target.expanduser().resolve()
        if not target.is_dir():
            raise FileNotFoundError(f"Target directory does not exist: {target}")
        return target / ".agents" / "skills"
    return Path.home() / ".gemini" / "config" / "skills"


def install_skill(
    dst_parent: Path,
    *,
    copy_mode: bool,
    force: bool,
    dry_run: bool,
) -> Path:
    if not (SRC_DIR / "SKILL.md").is_file():
        raise FileNotFoundError(f"Canonical skill directory missing SKILL.md: {SRC_DIR}")
    dst = dst_parent / SKILL_NAME
    exists = dst.exists() or dst.is_symlink()

    if not copy_mode and dst.is_symlink():
        try:
            cur_target = Path(os.readlink(dst))
            resolved = (dst.parent / cur_target).resolve() if not cur_target.is_absolute() else cur_target.resolve()
            if resolved == SRC_DIR.resolve() and not force:
                tag = "[DRY-RUN]" if dry_run else "[OK]"
                print(f"{tag} already symlinked {dst} -> {SRC_DIR}")
                return dst
        except OSError:
            pass

    if exists and not force:
        raise FileExistsError(
            f"Destination already exists: {dst} (re-run with --force to replace)"
        )

    action = "copy" if copy_mode else "symlink"
    if dry_run:
        suffix = " (replace existing)" if exists else ""
        print(f"[DRY-RUN] would {action} {SRC_DIR} -> {dst}{suffix}")
        return dst

    dst_parent.mkdir(parents=True, exist_ok=True)
    if exists:
        _remove_existing(dst)
    if copy_mode:
        shutil.copytree(SRC_DIR, dst, ignore=IGNORE_PATTERNS)
        print(f"[OK] copied {SKILL_NAME} -> {dst}")
    else:
        os.symlink(SRC_DIR, dst)
        print(f"[OK] symlinked {dst} -> {SRC_DIR}")
    return dst


def uninstall_skill(dst_parent: Path, *, dry_run: bool) -> int:
    dst = dst_parent / SKILL_NAME
    if not (dst.exists() or dst.is_symlink()):
        tag = "[DRY-RUN]" if dry_run else "[OK]"
        print(f"{tag} not installed at {dst}")
        return 0
    if dry_run:
        kind = "symlink" if dst.is_symlink() else "directory"
        print(f"[DRY-RUN] would remove {kind} {dst}")
        return 0
    _remove_existing(dst)
    print(f"[OK] uninstalled {dst}")
    return 0


def verify_skill(dst_parent: Path) -> int:
    dst = dst_parent / SKILL_NAME
    if not (dst / "SKILL.md").is_file():
        print(f"[MISSING] {SKILL_NAME} not installed at {dst}", file=sys.stderr)
        return 1
    if dst.is_symlink():
        print(f"[OK] {SKILL_NAME} (symlink -> {os.readlink(dst)}) at {dst}")
    else:
        print(f"[OK] {SKILL_NAME} (copy) at {dst}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Install, verify, or uninstall the `game-standee-creator` Agent Skill."
    )
    ap.add_argument("--list", action="store_true", help="List bundled skill summary and exit")
    loc = ap.add_mutually_exclusive_group()
    loc.add_argument(
        "--global",
        dest="is_global",
        action="store_true",
        help="Install globally to ~/.gemini/config/skills/ (default)",
    )
    loc.add_argument(
        "--target",
        type=Path,
        help="Target game repository root (installs into <target>/.agents/skills/)",
    )
    loc.add_argument(
        "--skills-dir",
        type=Path,
        help="Explicit skills parent directory",
    )
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--symlink", action="store_true", help="Symlink skill directory (default)")
    mode.add_argument("--copy", action="store_true", help="Copy self-contained skill files instead of symlinking")
    act = ap.add_mutually_exclusive_group()
    act.add_argument("--uninstall", action="store_true", help="Remove installed skill entry")
    act.add_argument("--verify", action="store_true", help="Verify installed skill and exit")
    ap.add_argument("--force", action="store_true", help="Overwrite existing destination")
    ap.add_argument("--dry-run", action="store_true", help="Show planned actions without modifying files")
    args = ap.parse_args(argv)

    if args.list:
        if not (SRC_DIR / "SKILL.md").is_file():
            print(f"[FAIL] Missing {SRC_DIR / 'SKILL.md'}", file=sys.stderr)
            return 1
        print(f"  - {SKILL_NAME}: {parse_frontmatter_summary(SRC_DIR)}")
        return 0

    try:
        parent = resolve_parent(args)
        if args.verify:
            return verify_skill(parent)
        if args.uninstall:
            return uninstall_skill(parent, dry_run=args.dry_run)
        install_skill(parent, copy_mode=args.copy, force=args.force, dry_run=args.dry_run)
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
