#!/usr/bin/env python3
"""Install or manage the colab-gpu skill across global agent harness directories.

Supports Open Agents (~/.agents/skills), Antigravity / Gemini CLI (~/.gemini/config/skills),
Claude Code (~/.claude/skills), Codex (~/.codex/skills), DeepSeek Harness (~/.dsh/skills),
WorkBuddy (~/.workbuddy/skills), Cursor (~/.cursor/skills), and Windsurf (~/.codeium/windsurf/skills).

Python 3.7 or newer, standard library only.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

SKILL_NAME = "colab-gpu"
SKILL_SRC = Path(__file__).resolve().parents[1]
HARNESS_ORDER = ("agents", "gemini", "claude", "codex", "dsh", "workbuddy", "cursor", "windsurf")


def harness_roots(home: Path) -> dict[str, tuple[Path, Path]]:
    """Return {harness: (config_anchor_dir, target_skill_dir)} under `home`."""
    return {
        "agents": (home / ".agents", home / ".agents" / "skills" / SKILL_NAME),
        "gemini": (home / ".gemini" / "config", home / ".gemini" / "config" / "skills" / SKILL_NAME),
        "claude": (home / ".claude", home / ".claude" / "skills" / SKILL_NAME),
        "codex": (home / ".codex", home / ".codex" / "skills" / SKILL_NAME),
        "dsh": (home / ".dsh", home / ".dsh" / "skills" / SKILL_NAME),
        "workbuddy": (home / ".workbuddy", home / ".workbuddy" / "skills" / SKILL_NAME),
        "cursor": (home / ".cursor", home / ".cursor" / "skills" / SKILL_NAME),
        "windsurf": (home / ".codeium" / "windsurf", home / ".codeium" / "windsurf" / "skills" / SKILL_NAME),
    }


def resolve_targets(raw_targets: str, home: Path) -> list[str]:
    roots = harness_roots(home)
    tokens = [t.strip().lower() for t in raw_targets.split(",") if t.strip()]
    if not tokens:
        raise SystemExit("no targets specified")
    valid = {"auto", "all"} | set(HARNESS_ORDER)
    unknown = [t for t in tokens if t not in valid]
    if unknown:
        raise SystemExit("unknown target(s): %s (valid: %s)" % (", ".join(unknown), ", ".join(("auto", "all") + HARNESS_ORDER)))
    selected: list[str] = []
    for tok in tokens:
        if tok == "all":
            items = list(HARNESS_ORDER)
        elif tok == "auto":
            items = ["agents"] + [h for h in HARNESS_ORDER if h != "agents" and roots[h][0].exists()]
        else:
            items = [tok]
        for item in items:
            if item not in selected:
                selected.append(item)
    return selected


def _is_same_source(target: Path, src: Path) -> bool:
    try:
        return target.resolve() == src.resolve()
    except OSError:
        return False


def _copy_skill(src: Path, dst: Path) -> None:
    shutil.copytree(
        src,
        dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".DS_Store"),
    )


def _remove_existing(target: Path, src: Path) -> None:
    if target.is_symlink():
        target.unlink()
        return
    if _is_same_source(target, src):
        raise SystemExit("refusing to delete the skill source directory itself: %s" % target)
    if target.is_dir():
        shutil.rmtree(target)
    elif target.exists():
        target.unlink()


def target_status(target: Path, src: Path) -> str:
    if target.is_symlink():
        if _is_same_source(target, src):
            return "linked -> %s" % target.resolve()
        return "symlink -> %s (different source)" % os.readlink(target)
    if target.is_dir():
        if _is_same_source(target, src):
            return "source directory"
        return "copied directory" if (target / "SKILL.md").is_file() else "directory (missing SKILL.md)"
    if target.exists():
        return "file conflict"
    return "not installed"


def cmd_status(home: Path, src: Path) -> int:
    roots = harness_roots(home)
    for name in HARNESS_ORDER:
        anchor, target = roots[name]
        state = target_status(target, src)
        detected = "detected" if anchor.exists() else "absent"
        print("%-9s [%-8s] %s (%s)" % (name, detected, target, state))
    return 0


def cmd_install(targets: list[str], home: Path, src: Path, mode: str, force: bool, dry_run: bool) -> int:
    roots = harness_roots(home)
    errors = 0
    for name in targets:
        _, target = roots[name]
        if target.is_symlink() and _is_same_source(target, src):
            print("%-9s already linked -> %s" % (name, target))
            continue
        if target.exists() or target.is_symlink():
            if _is_same_source(target, src) and not target.is_symlink():
                print("%-9s skipped (target is source directory): %s" % (name, target))
                continue
            if not force:
                print("%-9s conflict at %s (%s); pass --force to replace" % (name, target, target_status(target, src)), file=sys.stderr)
                errors += 1
                continue
            if not dry_run:
                _remove_existing(target, src)

        if dry_run:
            print("%-9s would install (%s) -> %s" % (name, mode, target))
            continue

        target.parent.mkdir(parents=True, exist_ok=True)
        chosen = mode
        if chosen == "symlink":
            try:
                os.symlink(src, target, target_is_directory=True)
                print("%-9s linked -> %s" % (name, target))
                continue
            except OSError as exc:
                print("%-9s symlink unavailable (%s); falling back to copy" % (name, exc), file=sys.stderr)
                chosen = "copy"
        if chosen == "copy":
            _copy_skill(src, target)
            print("%-9s copied -> %s" % (name, target))
    return 1 if errors else 0


def cmd_uninstall(targets: list[str], home: Path, src: Path, dry_run: bool) -> int:
    roots = harness_roots(home)
    for name in targets:
        _, target = roots[name]
        if not target.exists() and not target.is_symlink():
            print("%-9s not installed" % name)
            continue
        if not target.is_symlink() and _is_same_source(target, src):
            print("%-9s skipped (refusing to remove skill source): %s" % (name, target), file=sys.stderr)
            continue
        if dry_run:
            print("%-9s would remove %s" % (name, target))
            continue
        _remove_existing(target, src)
        print("%-9s removed %s" % (name, target))
    return 0


def main(argv: list[str] | None = None) -> int:
    default_mode = "copy" if os.name == "nt" else "symlink"
    ap = argparse.ArgumentParser(description="Install colab-gpu across global agent skill directories.")
    ap.add_argument("--targets", default="auto",
                    help="comma-separated targets: auto, all, or any of %s (default: auto)" % ", ".join(HARNESS_ORDER))
    ap.add_argument("--mode", choices=("symlink", "copy"), default=default_mode,
                    help="install mode (default: %s)" % default_mode)
    ap.add_argument("--home", help="override home directory (for testing)")
    ap.add_argument("--force", action="store_true", help="replace existing non-matching target")
    ap.add_argument("--dry-run", action="store_true", help="print actions without modifying files")
    ap.add_argument("--status", action="store_true", help="show installation status for all known harnesses")
    ap.add_argument("--uninstall", action="store_true", help="remove colab-gpu from selected targets")
    args = ap.parse_args(argv)

    home = Path(args.home).expanduser() if args.home else Path.home()
    if not (SKILL_SRC / "SKILL.md").is_file():
        raise SystemExit("SKILL.md not found beside %s" % SKILL_SRC)
    if args.status:
        return cmd_status(home, SKILL_SRC)
    targets = resolve_targets(args.targets, home)
    if args.uninstall:
        return cmd_uninstall(targets, home, SKILL_SRC, args.dry_run)
    return cmd_install(targets, home, SKILL_SRC, args.mode, args.force, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
