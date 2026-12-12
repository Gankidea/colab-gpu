#!/usr/bin/env python3
"""Install or manage the colab-gpu skill across global agent harness directories.

Supports Open Agents (~/.agents/skills), Antigravity / Gemini CLI (~/.gemini/config/skills),
Claude Code (~/.claude/skills), Codex (~/.codex/skills), DeepSeek Harness (~/.dsh/skills),
WorkBuddy (~/.workbuddy/skills), Cursor (~/.cursor/skills), and Windsurf (~/.codeium/windsurf/skills).

Python 3.9+ target, standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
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


MANIFEST = ".colab-gpu-install.json"
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".DS_Store", MANIFEST)


def _inventory(root: Path, source: bool = False) -> dict:
    """Include empty directories. Never follow links or ignore extra files in a copy."""
    entries = {}

    def visit(folder):
        children = list(folder.iterdir())
        ignored = IGNORE(str(folder), [p.name for p in children]) if source else set()
        for path in children:
            if path.name in ignored or path == root / MANIFEST:
                continue
            key = path.relative_to(root).as_posix()
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                raise ValueError("unexpected link: %s" % path)
            if path.is_dir():
                entries[key] = None
                visit(path)
            elif path.is_file():
                entries[key] = hashlib.sha256(path.read_bytes()).hexdigest()
            else:
                raise ValueError("unexpected file type: %s" % path)

    visit(root)
    return entries


def _destination(target: Path) -> str:
    return str(target.parent.resolve() / target.name)


def _copy_skill(src: Path, dst: Path, target: Path) -> None:
    files = _inventory(src, source=True)
    shutil.copytree(src, dst, ignore=IGNORE, symlinks=True)
    if files != _inventory(dst):
        raise ValueError("staged copy verification failed")
    record = {"source": str(src), "target": _destination(target), "files": files}
    (dst / MANIFEST).write_text(json.dumps(record), encoding="utf-8")


def target_status(target: Path, src: Path, destination: Path | None = None) -> str:
    if target.is_symlink():
        if not target.exists():
            return "broken link"
        return "linked" if target.resolve() == src else "different source"
    if not target.exists():
        return "not installed"
    if target.resolve() == src:
        return "source directory"
    if not target.is_dir():
        return "file conflict"
    marker = target / MANIFEST
    if marker.is_symlink() or not marker.is_file():
        return "unmanaged directory"
    try:
        record = json.loads(marker.read_text(encoding="utf-8"))
        if not isinstance(record, dict) or record.get("source") != str(src):
            return "different source"
        if record.get("target") != _destination(destination or target):
            return "different destination"
        files = _inventory(target)
        if "SKILL.md" not in files or record.get("files") != files:
            return "modified copy"
    except ValueError:
        return "modified copy"
    return "copied directory" if files == _inventory(src, source=True) else "outdated copy"


OWNED = ("linked", "copied directory", "outdated copy")


def _remove_existing(target: Path, src: Path) -> None:
    state = target_status(target, src)
    if state == "source directory":
        raise SystemExit("refusing to delete the skill source directory itself: %s" % target)
    if state not in OWNED:
        raise ValueError("refusing to remove %s" % state)
    if target.is_symlink():
        target.unlink()
    else:
        shutil.rmtree(target)


def _latest_backup(target: Path) -> Path:
    for folder in sorted(target.parent.glob(".colab-gpu-backup-*"), reverse=True):
        previous = folder / "previous"
        marker = folder / MANIFEST
        if folder.is_symlink() or marker.is_symlink() or not marker.is_file():
            continue
        if marker.read_bytes() != _destination(target).encode("utf-8"):
            continue
        if previous.is_symlink() or previous.exists():
            return previous
    raise ValueError("no previous installation to restore")


def _switch(target: Path, new: Path) -> None:
    if not target.is_symlink() and not target.exists():
        os.replace(new, target)
        return
    # Keep backups outside the staging directory so even a failed restore cannot erase them.
    folder = Path(tempfile.mkdtemp(prefix=".colab-gpu-backup-%d-" % time.time_ns(), dir=str(target.parent)))
    previous = folder / "previous"
    try:
        (folder / MANIFEST).write_bytes(_destination(target).encode("utf-8"))
        os.replace(target, previous)
        try:
            os.replace(new, target)
        except BaseException:
            os.replace(previous, target)
            raise
    finally:
        if previous.is_symlink() or previous.exists():
            print("backup: %s (use --rollback)" % previous)
        else:
            if (folder / MANIFEST).exists():
                (folder / MANIFEST).unlink()
            folder.rmdir()


def _manage(target: Path, src: Path, state: str, args) -> str:
    if state == "source directory" or target.parent.resolve() == src or src in target.parent.resolve().parents:
        raise ValueError("refusing to modify the skill source")
    if not target.is_symlink() and target.resolve() in src.parents:
        raise ValueError("target contains the skill source")
    if args.uninstall:
        if state == "not installed":
            return state
        if state not in OWNED:
            raise ValueError("preserved %s; inspect manually" % state)
        if not args.dry_run:
            _remove_existing(target, src)
        return "would remove" if args.dry_run else "removed"
    if args.rollback:
        if state not in OWNED and state != "not installed":
            raise ValueError("preserved %s; inspect manually" % state)
        previous = _latest_backup(target)
        if args.dry_run:
            return "would restore %s" % previous
        _switch(target, previous)
        (previous.parent / MANIFEST).unlink()
        previous.parent.rmdir()
        return "restored previous installation"
    if args.repair:
        if state in OWNED:
            return state
        if state != "broken link":
            raise ValueError("repair only accepts broken links, found %s" % state)
    elif state == "linked" and not args.force:
        return "already linked"
    elif state == "copied directory" and not args.force:
        return "already copied"
    elif state not in OWNED and state != "not installed" and not args.force:
        raise ValueError("conflict: %s; inspect first, use --repair for broken links or --force to back up and replace" % state)

    mode = "symlink" if args.repair else args.mode
    if args.dry_run:
        return "would install (%s)%s" % (mode, " with backup" if state != "not installed" else "")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".colab-gpu-stage-", dir=str(target.parent)) as stage:
        new = Path(stage) / "new"
        if mode == "symlink":
            try:
                os.symlink(src, new, target_is_directory=True)
            except OSError as exc:
                if args.repair:
                    raise
                print("symlink unavailable (%s); falling back to copy" % exc, file=sys.stderr)
                mode = "copy"
        if mode == "copy":
            _copy_skill(src, new, target)
        if target_status(new, src, target) not in ("linked", "copied directory"):
            raise ValueError("staged installation verification failed")
        _switch(target, new)
    return "linked" if mode == "symlink" else "copied"


CONFIG_PATHS = {
    "gemini": (".gemini/config/mcp_config.json", ".gemini/settings.json"),
    "claude": (".claude.json",),
    "codex": (".codex/config.toml",),
    "dsh": (".dsh/profiles/desktop/cordis.patch.yml", ".dsh/profiles/web/cordis.patch.yml"),
    "workbuddy": (".workbuddy/mcp.json",),
    "cursor": (".cursor/mcp.json",),
    "windsurf": (".codeium/windsurf/mcp_config.json",),
}


def _config_hints(home: Path, name: str) -> None:
    """Check only local markers. Do not emit file contents or attempt a connection."""
    if name not in CONFIG_PATHS:
        print("%-9s MCP: check the consuming client" % name)
    for relative in CONFIG_PATHS.get(name, ()):
        path = home / relative
        try:
            path.resolve().relative_to(home.resolve())
            if not path.is_file():
                hint = "missing"
            else:
                data = path.read_bytes()
                matches = [route + " candidate" for route, marker in
                           (("managed", b"colab_mcp_bridge.py"), ("browser", b"colab-mcp"))
                           if marker in data]
                hint = ", ".join(matches) or "no known Colab marker"
        except (OSError, ValueError, RuntimeError):
            hint = "unreadable or outside home"
        print("%-9s MCP %s: %s" % (name, relative, hint))


def main(argv: list[str] | None = None) -> int:
    default_mode = "copy" if os.name == "nt" else "symlink"
    ap = argparse.ArgumentParser(description="Install colab-gpu across global agent skill directories.")
    ap.add_argument("--targets", default="auto",
                    help="comma-separated targets: auto, all, or any of %s (default: auto)" % ", ".join(HARNESS_ORDER))
    ap.add_argument("--mode", choices=("symlink", "copy"), default=default_mode,
                    help="install mode (default: %s)" % default_mode)
    ap.add_argument("--home", help="override home directory (for testing)")
    actions = ap.add_mutually_exclusive_group()
    actions.add_argument("--force", action="store_true", help="back up and replace existing target")
    actions.add_argument("--status", action="store_true", help="show all known harness paths")
    actions.add_argument("--doctor", action="store_true", help="check selected installations and local MCP prerequisites")
    actions.add_argument("--repair", action="store_true", help="relink broken symlinks to this source")
    actions.add_argument("--rollback", action="store_true", help="restore last backup for each selected target")
    actions.add_argument("--uninstall", action="store_true", help="remove only verified installations")
    ap.add_argument("--dry-run", action="store_true", help="print actions without modifying files")
    args = ap.parse_args(argv)

    home = Path(args.home).expanduser() if args.home else Path.home()
    if not (SKILL_SRC / "SKILL.md").is_file():
        raise SystemExit("SKILL.md not found beside %s" % SKILL_SRC)
    targets = HARNESS_ORDER if args.status else resolve_targets(args.targets, home)
    roots = harness_roots(home)
    errors = 0
    if args.doctor:
        print("Local files only; Agent recognition and MCP connections unverified.")
        for route, tool in (("managed", "gcloud"), ("browser", "uvx")):
            print("%s MCP: %s %s" % (route, tool, "found" if shutil.which(tool) else "missing"))
    for name in targets:
        anchor, target = roots[name]
        try:
            if args.doctor:
                _config_hints(home, name)
            if not args.status:
                target.parent.resolve().relative_to(home.resolve())
            state = target_status(target, SKILL_SRC)
            if args.status:
                state = "[%s] %s" % ("detected" if anchor.exists() else "absent", state)
            elif args.doctor:
                if state not in ("linked", "copied directory", "source directory"):
                    raise ValueError(state)
                for item in ("SKILL.md", "REFERENCE.md", "scripts/colab_mcp_bridge.py",
                             "scripts/colab_job.py", "scripts/colab_files.py"):
                    if not (target / item).is_file():
                        raise ValueError("missing %s" % item)
            else:
                state = _manage(target, SKILL_SRC, state, args)
            if target.is_symlink():
                state += " -> %s" % os.readlink(target)
            print("%-9s %s (%s)" % (name, target, state))
        except (OSError, ValueError, RuntimeError) as exc:
            errors += 1
            print("%-9s %s: %s" % (name, target, exc), file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    # Redirected Windows output may use a code page that cannot represent a user's path.
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
