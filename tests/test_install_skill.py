"""Tests of skills/colab-gpu/scripts/install_skill.py across simulated agent harness directories.

Run: python tests/test_install_skill.py
"""
import io
import hashlib
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock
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
        self.target = self.home / ".agents" / "skills" / "colab-gpu"
        sys.path.insert(0, str(Path(SCRIPT).parent))
        self.addCleanup(sys.path.remove, str(Path(SCRIPT).parent))
        import install_skill
        self.installer = install_skill

    def snapshot(self):
        return {p.relative_to(self.home): os.readlink(p) if p.is_symlink()
                else hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
                for p in self.home.rglob("*")}

    def test_unknown_directory_survives_uninstall_and_forced_install_can_roll_back(self):
        self.target.mkdir(parents=True)
        user = self.target / "个人 notes"
        user.write_bytes(b"mine")
        before = self.snapshot()
        result = self.run_cli("--uninstall")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.run_cli("--force", "--dry-run").returncode, 0)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.run_cli("--force", "--mode", "copy").returncode, 0)
        self.assertFalse(user.exists())
        previous = self.snapshot()
        self.assertEqual(self.run_cli("--rollback", "--dry-run").returncode, 0)
        self.assertEqual(self.snapshot(), previous)
        self.assertEqual(self.run_cli("--rollback").returncode, 0)
        self.assertEqual(user.read_bytes(), b"mine")

    def test_all_targets_repeat_in_unicode_home_and_doctor(self):
        self.home = self.tmp / "中文 home"
        for mode in ("copy", "symlink"):
            args = ("--targets", "all", "--mode", mode)
            self.assertEqual(self.run_cli(*args, "--dry-run").returncode, 0)
            self.assertFalse(self.home.exists())
            self.assertEqual(self.run_cli(*args).returncode, 0)
            before = self.snapshot()
            again = self.run_cli(*args)
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertEqual(self.snapshot(), before)
            result = self.run_cli("--targets", "all", "--doctor")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("MCP", result.stdout)
            self.assertEqual(self.snapshot(), before)
            self.assertEqual(self.run_cli("--targets", "all", "--uninstall").returncode, 0)
            self.home = self.tmp / "中文 links"

    def test_non_unicode_output_pipe_does_not_abort_install(self):
        self.home = self.tmp / "中文 home"
        with mock.patch.dict(os.environ, PYTHONIOENCODING="ascii"):
            result = self.run_cli("--mode", "copy")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.home / ".agents" / "skills" / "colab-gpu" / "SKILL.md").is_file())

    def test_added_or_changed_files_block_upgrade_and_uninstall(self):
        self.assertEqual(self.run_cli("--mode", "copy").returncode, 0)
        for path in (self.target / "notes", self.target / "SKILL.md"):
            old = path.read_bytes() if path.exists() else None
            path.write_bytes(b"mine")
            before = self.snapshot()
            for args in (("--mode", "copy"), ("--uninstall",), ("--doctor",)):
                self.assertEqual(self.run_cli(*args).returncode, 1)
                self.assertEqual(self.snapshot(), before)
            if old is None:
                path.unlink()
            else:
                path.write_bytes(old)

    def test_foreign_link_preserved_and_broken_link_repair_is_explicit(self):
        self.target.parent.mkdir(parents=True)
        other = self.tmp / "other"
        other.mkdir()
        try:
            self.target.symlink_to(other, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        for args in (("--uninstall",), ("--repair",), ("--doctor",)):
            self.assertEqual(self.run_cli(*args).returncode, 1)
            self.assertEqual(self.target.resolve(), other.resolve())
        other.rmdir()
        self.assertEqual(self.run_cli().returncode, 1)
        self.assertEqual(self.run_cli("--repair", "--dry-run").returncode, 0)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.run_cli("--repair").returncode, 0)
        self.assertEqual(self.target.resolve(), self.installer.SKILL_SRC)
        self.assertEqual(self.run_cli("--rollback").returncode, 0)
        self.assertTrue(self.target.is_symlink())
        self.assertFalse(self.target.exists())

    def test_moved_manifest_is_not_authority_to_remove_another_target(self):
        self.assertEqual(self.run_cli("--mode", "copy").returncode, 0)
        other = self.home / ".claude" / "skills" / "colab-gpu"
        shutil.copytree(self.target, other)
        before = self.snapshot()
        result = self.run_cli("--targets", "claude", "--uninstall")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.snapshot(), before)

    def test_empty_directory_and_partial_success(self):
        self.target.mkdir(parents=True)
        result = self.run_cli("--targets", "agents,claude", "--mode", "copy")
        self.assertEqual(result.returncode, 1)
        self.assertIn("agents", result.stderr)
        self.assertIn("claude", result.stdout)
        self.assertEqual(list(self.target.iterdir()), [])
        self.assertEqual(self.run_cli("--targets", "claude", "--doctor").returncode, 0)

    def test_rollback_ignores_unowned_backup_lookalike(self):
        fake = self.target.parent / ".colab-gpu-backup-9999999999999999999-abcdef12" / "previous"
        fake.mkdir(parents=True)
        (fake / "notes").write_bytes(b"mine")
        before = self.snapshot()
        self.assertEqual(self.run_cli("--rollback").returncode, 1)
        self.assertEqual(self.snapshot(), before)

    def test_doctor_reports_only_configuration_hints(self):
        self.assertEqual(self.run_cli("--targets", "codex,claude", "--mode", "copy").returncode, 0)
        (self.home / ".codex" / "config.toml").write_bytes(b'args=["colab_mcp_bridge.py", "fake-secret"]')
        (self.home / ".claude.json").write_bytes(b'{"colab-mcp":"fake-secret"}')
        before = self.snapshot()
        result = self.run_cli("--targets", "codex,claude", "--doctor")
        self.assertEqual(result.returncode, 0)
        self.assertIn("browser candidate", result.stdout)
        self.assertIn("managed candidate", result.stdout)
        self.assertNotIn("fake-secret", result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_copy_rejects_nested_source_link(self):
        src = self.tmp / "source"
        shutil.copytree(self.installer.SKILL_SRC, src)
        outside = self.tmp / "private"
        outside.write_bytes(b"private")
        try:
            (src / "scripts" / "other").symlink_to(outside)
        except OSError as exc:
            self.skipTest(str(exc))
        with mock.patch.object(self.installer, "SKILL_SRC", src):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(self.installer.main(["--home", str(self.home), "--mode", "copy"]), 1)
        self.assertFalse(self.target.exists())

    def test_copy_upgrade_and_rollback(self):
        src = self.tmp / "src"
        shutil.copytree(self.installer.SKILL_SRC, src)
        script = src / "scripts" / "install_skill.py"
        def install(*args):
            return subprocess.run([sys.executable, "-B", str(script), "--home", str(self.home),
                                   "--mode", "copy", *args], capture_output=True, timeout=30)
        self.assertEqual(install().returncode, 0)
        original = (self.target / "REFERENCE.md").read_bytes()
        (src / "REFERENCE.md").write_bytes(b"new")
        self.assertEqual(install("--doctor").returncode, 1)
        self.assertEqual(install().returncode, 0)
        self.assertEqual((self.target / "REFERENCE.md").read_bytes(), b"new")
        self.assertEqual(install("--rollback").returncode, 0)
        self.assertEqual((self.target / "REFERENCE.md").read_bytes(), original)

    def test_disk_failure_and_interrupted_switch_preserve_old_files(self):
        self.target.mkdir(parents=True)
        (self.target / "notes").write_bytes(b"mine")
        before = self.snapshot()
        real_replace = os.replace
        def fail_publish(src, dst):
            if Path(dst) == self.target and Path(src).name == "new":
                raise OSError("simulated switch failure")
            return real_replace(src, dst)
        args = ["--home", str(self.home), "--mode", "copy", "--force"]
        for fault in (mock.patch.object(self.installer, "_copy_skill", side_effect=OSError("disk full")),
                      mock.patch.object(os, "replace", side_effect=fail_publish)):
            with fault, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(self.installer.main(args), 1)
            self.assertEqual(self.snapshot(), before)

    def test_unavailable_symlink_falls_back_to_managed_copy(self):
        with mock.patch.object(os, "symlink", side_effect=OSError("permission denied")):
            with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
                self.assertEqual(self.installer.main(["--home", str(self.home), "--mode", "symlink"]), 0)
        self.assertFalse(self.target.is_symlink())
        self.assertEqual(self.run_cli("--doctor").returncode, 0)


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
