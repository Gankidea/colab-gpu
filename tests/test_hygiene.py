"""Ignore local OMX state only when Git excludes it from the checkout."""
import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class Hygiene(unittest.TestCase):
    def test_ignored_state_and_tracked_state(self):
        script = Path(__file__).resolve().parents[1] / ".github/scripts/check_skill.py"
        spec = importlib.util.spec_from_file_location("check_skill", script)
        check = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(check)
        with tempfile.TemporaryDirectory() as tmp, patch.object(check, "ROOT", Path(tmp)), patch.object(check, "REQUIRED_FILES", []):
            subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
            (Path(tmp) / ".git/info/exclude").write_text(".omx/\n")
            state = Path(tmp) / ".omx/session.json"
            state.parent.mkdir()
            state.write_text("/Users/" + "example/private")
            errors = []
            check.check_files(errors)
            self.assertEqual(errors, [])
            subprocess.run(["git", "add", "-f", ".omx/session.json"], cwd=tmp, check=True)
            check.check_files(errors)
            self.assertTrue(any("session.json" in e for e in errors))
