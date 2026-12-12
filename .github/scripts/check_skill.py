#!/usr/bin/env python3
"""Validate the colab-gpu skill: structure, frontmatter, section pointers, links, line endings and hygiene."""
from __future__ import annotations

import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "skills" / "colab-gpu"
REQUIRED_FILES = [
    ROOT / "README.md",
    ROOT / "LICENSE",
    ROOT / "CONTRIBUTING.md",
    ROOT / "SECURITY.md",
    ROOT / "CHANGELOG.md",
    SKILL_DIR / "SKILL.md",
    SKILL_DIR / "REFERENCE.md",
    SKILL_DIR / "scripts" / "colab_files.py",
    SKILL_DIR / "scripts" / "smoke_render.py",
    SKILL_DIR / "scripts" / "colab_job.py",
    SKILL_DIR / "scripts" / "colab_mcp_bridge.py",
    SKILL_DIR / "scripts" / "install_skill.py",
    ROOT / "docs" / "live-runs.md",
    ROOT / "docs" / "connect.md",
    ROOT / "tests" / "test_colab_mcp_bridge.py",
    ROOT / "tests" / "test_colab_job.py",
    ROOT / "tests" / "test_colab_files.py",
    ROOT / "tests" / "test_install_skill.py",
]

TEXT_EXTS = {".md", ".py", ".yml", ".yaml", ".json", ".txt"}
TEXT_NAMES = {"LICENSE", ".gitignore", ".gitattributes"}

# Guard against local paths, credentials or one account's details slipping into tracked files.
HYGIENE_PATTERNS = [
    (re.compile(r"[A-Za-z]:\\Users\\", re.I), "Windows user path"),
    (re.compile(r"/Users/[A-Za-z0-9._-]+/"), "macOS user path"),
    (re.compile(r"/home/[A-Za-z0-9._-]+/"), "Linux home path"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "GitHub token"),
    (re.compile(r"ya29\.[A-Za-z0-9_-]{20,}"), "Google access token"),
    (re.compile(r"AIza[0-9A-Za-z_-]{35}"), "Google API key"),
    (re.compile(r"GOCSPX-[A-Za-z0-9_-]{10,}"), "Google OAuth client secret"),
    (re.compile(r"[0-9]{6,}-[a-z0-9]{20,}\.apps\.googleusercontent\.com"), "Google OAuth client ID"),
    (re.compile(r"[a-z0-9-]+\.prod\.r\.colab\.dev"), "a real runtime address"),
    (re.compile(r"runtimes/r-[0-9a-f]{8}-"), "a real runtime name"),
    (re.compile(r"project-[0-9a-f]{8}-[0-9a-f]{4}-"), "a Google Cloud project id"),
    (re.compile(r"project_number:[0-9]{6,}"), "a Google Cloud project number"),
    (re.compile(r"1//0[A-Za-z0-9_-]{30,}"), "Google refresh token"),
    (re.compile(r"BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY"), "private key block"),
]

LINK_RE = re.compile(r"\[[^\]]+\]\(([^)#]+)(?:#[^)]*)?\)")
POINTER_RE = re.compile(r"\(`REFERENCE\.md`,([^)]*)\)")


def check_frontmatter(skill_md: pathlib.Path, errors: list[str]) -> None:
    text = skill_md.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        errors.append("SKILL.md must start with YAML frontmatter (---)")
        return
    parts = text.split("---\n", 2)
    if len(parts) < 3:
        errors.append("SKILL.md YAML frontmatter is not closed")
        return
    fm = parts[1]
    name_m = re.search(r"^name:\s*(\S+)\s*$", fm, re.M)
    desc_m = re.search(r"^description:\s*(.+)$", fm, re.M)
    if not name_m or name_m.group(1) != "colab-gpu":
        errors.append("SKILL.md frontmatter must declare 'name: colab-gpu'")
    if not desc_m or len(desc_m.group(1).strip()) < 20:
        errors.append("SKILL.md frontmatter must include a descriptive 'description'")
    if desc_m and len(desc_m.group(1).strip()) > 1024:
        errors.append("SKILL.md 'description' is longer than 1024 characters")


def check_pointers(skill_md: pathlib.Path, reference_md: pathlib.Path, errors: list[str]) -> None:
    """Every section of REFERENCE.md that SKILL.md names must exist under that exact heading, and SKILL.md must name
    every section, because an agent opens only the sections it is pointed to."""
    headings = set(re.findall(r"^## (.+)$", reference_md.read_text(encoding="utf-8"), re.M))
    named = set()
    for group in POINTER_RE.findall(skill_md.read_text(encoding="utf-8")):
        named.update(re.findall(r'"([^"]+)"', group))
    if not named:
        errors.append("SKILL.md names no section of REFERENCE.md")
    for section in sorted(named - headings):
        errors.append(f'SKILL.md points at REFERENCE.md section "{section}", which does not exist')
    for section in sorted(headings - named):
        errors.append(f'REFERENCE.md has a section "{section}" that SKILL.md never points at')


def check_files(errors: list[str]) -> None:
    for req in REQUIRED_FILES:
        if not req.is_file():
            errors.append(f"Missing required file: {req.relative_to(ROOT)}")

    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or ".git" in path.parts or "__pycache__" in path.parts:
            continue
        is_text = path.suffix.lower() in TEXT_EXTS or path.name in TEXT_NAMES
        if not is_text:
            continue
        raw = path.read_bytes()
        rel = path.relative_to(ROOT)
        if rel.parts[0] == ".omx" and (ROOT / ".git").exists():
            if subprocess.run(["git", "check-ignore", "-q", "--", str(rel)], cwd=ROOT).returncode == 0:
                continue
        if b"\r\n" in raw:
            errors.append(f"CRLF line endings found in {rel}")
        text = raw.decode("utf-8")
        if path != pathlib.Path(__file__).resolve():
            for rx, label in HYGIENE_PATTERNS:
                if rx.search(text):
                    errors.append(f"Hygiene check failed ({label}) in {rel}")
        if path.suffix.lower() == ".md":
            for target in LINK_RE.findall(text):
                if target.startswith(("http://", "https://", "mailto:")):
                    continue
                if not (path.parent / target).resolve().exists():
                    errors.append(f"Broken relative link '{target}' in {rel}")


def main() -> int:
    errors: list[str] = []
    check_files(errors)
    skill_md, reference_md = SKILL_DIR / "SKILL.md", SKILL_DIR / "REFERENCE.md"
    if skill_md.is_file():
        check_frontmatter(skill_md, errors)
    if skill_md.is_file() and reference_md.is_file():
        check_pointers(skill_md, reference_md, errors)
    if errors:
        print("FAIL:")
        for e in errors:
            print(f" - {e}")
        return 1
    print("PASS: colab-gpu skill validation succeeded.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
