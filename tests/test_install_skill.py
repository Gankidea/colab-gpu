"""Tests of skills/colab-gpu/scripts/install_skill.py across simulated agent harness directories.

Run: python tests/test_install_skill.py
"""
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = str(Path(__file__).resolve().parents[1] / "skills" / "colab-gpu" / "scripts" / "install_skill.py")


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.home = self.tmp / "home"
        self.home.mkdir()

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", SCRIPT, "--home", str(self.home), *args],
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_auto_installs_agents_and_detected_harnesses_only(self):
        (self.home / ".claude").mkdir()
        (self.home / ".gemini" / "config").mkdir(parents=True)
        (self.home / ".dsh").mkdir()
        (self.home / ".workbuddy").mkdir()
        r = self.run_cli("--targets", "auto", "--mode", "copy")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.home / ".agents" / "skills" / "colab-gpu" / "SKILL.md").is_file())
        self.assertTrue((self.home / ".claude" / "skills" / "colab-gpu" / "SKILL.md").is_file())
        self.assertTrue((self.home / ".gemini" / "config" / "skills" / "colab-gpu" / "SKILL.md").is_file())
        self.assertTrue((self.home / ".dsh" / "skills" / "colab-gpu" / "SKILL.md").is_file())
        self.assertTrue((self.home / ".workbuddy" / "skills" / "colab-gpu" / "SKILL.md").is_file())
        self.assertFalse((self.home / ".codex" / "skills" / "colab-gpu").exists())
        self.assertFalse((self.home / ".cursor" / "skills" / "colab-gpu").exists())

    def test_all_targets_and_status_and_uninstall(self):
        r = self.run_cli("--targets", "all", "--mode", "copy")
        self.assertEqual(r.returncode, 0, r.stderr)
        for rel in (
            ".agents/skills/colab-gpu/SKILL.md",
            ".gemini/config/skills/colab-gpu/SKILL.md",
            ".claude/skills/colab-gpu/SKILL.md",
            ".codex/skills/colab-gpu/SKILL.md",
            ".dsh/skills/colab-gpu/SKILL.md",
            ".workbuddy/skills/colab-gpu/SKILL.md",
            ".cursor/skills/colab-gpu/SKILL.md",
            ".codeium/windsurf/skills/colab-gpu/SKILL.md",
        ):
            self.assertTrue((self.home / rel).is_file(), rel)
        status = self.run_cli("--status")
        self.assertEqual(status.returncode, 0)
        self.assertIn("copied directory", status.stdout)
        un = self.run_cli("--targets", "all", "--uninstall")
        self.assertEqual(un.returncode, 0, un.stderr)
        self.assertFalse((self.home / ".codex" / "skills" / "colab-gpu").exists())
        self.assertFalse((self.home / ".dsh" / "skills" / "colab-gpu").exists())
        self.assertFalse((self.home / ".workbuddy" / "skills" / "colab-gpu").exists())

    def test_symlink_mode_idempotent_and_conflict_handling(self):
        r = self.run_cli("--targets", "agents", "--mode", "symlink")
        self.assertEqual(r.returncode, 0, r.stderr)
        target = self.home / ".agents" / "skills" / "colab-gpu"
        if not target.is_symlink():
            self.assertTrue((target / "SKILL.md").is_file())
            return
        again = self.run_cli("--targets", "agents", "--mode", "symlink")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("already linked", again.stdout)

        # Replace with a conflicting directory and ensure --force is required
        target.unlink()
        target.mkdir(parents=True)
        (target / "stale.txt").write_text("old")
        conflict = self.run_cli("--targets", "agents", "--mode", "symlink")
        self.assertNotEqual(conflict.returncode, 0)
        self.assertIn("--force", conflict.stderr)

        forced = self.run_cli("--targets", "agents", "--mode", "symlink", "--force")
        self.assertEqual(forced.returncode, 0, forced.stderr)
        self.assertTrue((target / "SKILL.md").is_file())
        self.assertFalse((target / "stale.txt").exists())

    def test_dry_run_makes_no_changes_and_source_cannot_be_deleted(self):
        r = self.run_cli("--targets", "agents", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("would install", r.stdout)
        self.assertFalse((self.home / ".agents").exists())

        sys.path.insert(0, str(Path(SCRIPT).parent))
        sys.dont_write_bytecode = True
        self.addCleanup(sys.path.remove, str(Path(SCRIPT).parent))
        import install_skill
        with self.assertRaises(SystemExit):
            install_skill._remove_existing(install_skill.SKILL_SRC, install_skill.SKILL_SRC)


if __name__ == "__main__":
    unittest.main(verbosity=2)
