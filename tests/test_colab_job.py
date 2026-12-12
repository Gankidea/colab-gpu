"""Tests of skills/colab-gpu/scripts/colab_job.py, which runs on the Colab runtime.

Linux process tests use /proc. Input validation is portable and the shell wrapper also runs on macOS.
Run: python tests/test_colab_job.py
"""
import os, shutil, signal, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = str(Path(__file__).resolve().parents[1] / "skills" / "colab-gpu" / "scripts" / "colab_job.py")
if not Path(SCRIPT).exists():                                   # run beside the script, as on a Colab runtime
    SCRIPT = str(Path(__file__).resolve().with_name("colab_job.py"))


@unittest.skipUnless(sys.platform.startswith("linux"), "colab_job.py is for Linux")
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(self.clean)

    def clean(self):
        for pid_file in self.tmp.glob("jobs/*/pid"):
            try:
                os.killpg(int(pid_file.read_text().strip()), signal.SIGKILL)
            except (OSError, ValueError):
                pass
        shutil.rmtree(str(self.tmp), True)

    def job(self, *args, **env):
        r = subprocess.run([sys.executable, SCRIPT, *args], cwd=str(self.tmp), capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, **env))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def count(self, exact_command_line):
        """How many processes have exactly this command line. The wrapper, whose line only contains it, is not one."""
        return int(subprocess.run(["pgrep", "-fxc", exact_command_line], capture_output=True, text=True).stdout.strip() or 0)

    def until(self, test, seconds=10):
        end = time.time() + seconds
        while time.time() < end:
            if test():
                return True
            time.sleep(0.05)
        return test()

    def test_start_returns_at_once_and_the_job_keeps_running(self):
        t0 = time.time()
        out = self.job("start", "render", "--", "bash", "-c", "echo drawing; sleep 30")
        self.assertLess(time.time() - t0, 5)
        self.assertIn("render: running, pid ", out)
        self.assertTrue(self.until(lambda: "drawing" in self.job("status", "render")))
        self.assertEqual(sorted(p.name for p in (self.tmp / "jobs" / "render").iterdir()), ["cmd", "log", "pid"])

    def test_simultaneous_starts_claim_one_job(self):
        args = [sys.executable, SCRIPT, "start", "race", "--", "echo once >> count; exit 7"]
        clients = [subprocess.Popen(args, cwd=self.tmp) for _ in range(8)]
        self.assertEqual([p.wait(timeout=10) for p in clients], [0] * 8)
        self.assertTrue(self.until(lambda: "ended with exit code 7" in self.job("status", "race")))
        self.assertEqual((self.tmp / "count").read_text(), "once\n")

    def test_stop_refuses_a_pid_from_a_different_job(self):
        self.job("start", "owner", "--", "sleep 45")
        other = self.tmp / "jobs" / "other"
        other.mkdir()
        shutil.copy(other.parent / "owner" / "pid", other)
        r = subprocess.run([sys.executable, SCRIPT, "stop", "other"], cwd=self.tmp,
                           capture_output=True, text=True, timeout=10)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("running", self.job("status", "owner"))

    def test_starting_the_same_job_twice_starts_it_once(self):
        for _ in range(2):
            out = self.job("start", "render", "--", "echo started >> starts.txt; sleep 30")
        self.assertIn("running", out)
        self.assertTrue(self.until(lambda: (self.tmp / "starts.txt").exists()))
        time.sleep(0.3)
        self.assertEqual((self.tmp / "starts.txt").read_text(), "started\n")

    def test_the_exit_code_is_kept_and_a_finished_job_is_not_started_again(self):
        self.job("start", "fails", "--", sys.executable, "-c", "import sys; print('about to fail'); sys.exit(3)")
        self.assertTrue(self.until(lambda: "ended with exit code 3" in self.job("status", "fails")))
        out = self.job("start", "fails", "--", "touch", "second-run")
        self.assertIn("ended with exit code 3", out)
        self.assertIn("about to fail", out)
        self.assertFalse((self.tmp / "second-run").exists())

    def test_one_quoted_string_is_a_shell_line_and_several_words_are_run_as_they_stand(self):
        self.job("start", "shell", "--", "echo a > out.txt && echo b >> out.txt")
        self.assertTrue(self.until(lambda: "ended with exit code 0" in self.job("status", "shell")))
        self.assertEqual((self.tmp / "out.txt").read_text(), "a\nb\n")
        self.job("start", "exact", "--", sys.executable, "-c", "import sys; print(sys.argv[1:])", "two words", "a && b")
        self.assertTrue(self.until(lambda: "ended with exit code 0" in self.job("status", "exact")))
        self.assertIn("['two words', 'a && b']", self.job("status", "exact"))

    def test_a_job_name_with_spaces_keeps_its_files_in_its_own_folder(self):
        self.job("start", "my shot v1", "--", sys.executable, "-c", "print('hi')")
        self.assertTrue(self.until(lambda: "ended with exit code 0" in self.job("status", "my shot v1")))
        self.assertEqual([p.name for p in (self.tmp / "jobs").iterdir()], ["my shot v1"])
        self.assertEqual(sorted(p.name for p in (self.tmp / "jobs" / "my shot v1").iterdir()), ["cmd", "exit", "log", "pid"])

    def test_stop_ends_the_whole_job(self):
        self.job("start", "render", "--", "sleep 31 & sleep 32; wait")
        self.assertTrue(self.until(lambda: self.count("sleep 3[12]") == 2))
        out = self.job("stop", "render")
        self.assertIn("render: stopped without an exit code", out)
        self.assertEqual(self.count("sleep 3[12]"), 0)
        self.assertIn("stopped without an exit code", self.job("start", "render", "--", "touch", "again"))
        self.assertFalse((self.tmp / "again").exists())

    def test_a_job_counts_as_running_while_any_of_its_processes_lives(self):
        self.job("start", "render", "--", "sleep 33")
        wrapper = int((self.tmp / "jobs" / "render" / "pid").read_text())
        self.assertTrue(self.until(lambda: self.count("sleep 33") == 1))
        os.kill(wrapper, signal.SIGKILL)                               # the wrapper only; the worker lives on
        time.sleep(0.5)
        self.assertIn("render: running", self.job("status", "render"))
        self.assertIn("stopped without an exit code", self.job("stop", "render"))

    def test_a_process_that_has_ended_but_was_never_collected_does_not_count_as_running(self):
        p = subprocess.Popen(["true"], start_new_session=True)            # ends at once and stays in /proc until wait() is called
        self.addCleanup(p.wait)
        ended = lambda: Path("/proc/%d/stat" % p.pid).read_text().rsplit(")", 1)[1].split()[0] == "Z"
        self.assertTrue(self.until(ended))
        (self.tmp / "jobs" / "over").mkdir(parents=True)
        (self.tmp / "jobs" / "over" / "pid").write_text("%d\n" % p.pid)
        self.assertIn("over: stopped without an exit code", self.job("status", "over"))

    def test_a_job_that_ends_between_the_two_looks_is_reported_with_its_exit_code(self):
        sys.path.insert(0, str(Path(SCRIPT).parent))
        self.addCleanup(sys.path.remove, str(Path(SCRIPT).parent))
        import colab_job
        job = self.tmp / "jobs" / "justnow"
        job.mkdir(parents=True)
        (job / "pid").write_text("999999\n")

        def ends_while_we_look(group):                                    # the job writes its code and ends after the first look
            (job / "exit").write_text("0\n")
            return False

        real, colab_job.alive = colab_job.alive, ends_while_we_look
        self.addCleanup(setattr, colab_job, "alive", real)
        self.assertEqual(colab_job.state(job), "ended with exit code 0")

    def test_the_gpu_switch_adds_no_empty_entry_to_the_library_path(self):
        env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
        r = subprocess.run([sys.executable, SCRIPT, "start", "bare", "--nvidia-gl", "--", "echo libs=$LD_LIBRARY_PATH."],
                           cwd=str(self.tmp), capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.until(lambda: "ended" in self.job("status", "bare")))
        self.assertIn("libs=/usr/lib64-nvidia.\n", (self.tmp / "jobs" / "bare" / "log").read_text())

    def test_a_folder_that_holds_no_job_is_never_taken_for_a_new_one(self):
        (self.tmp / "jobs" / "claimed").mkdir(parents=True)
        out = self.job("start", "claimed", "--", "touch", "ran")
        self.assertIn("claimed: start did not complete", out)
        (self.tmp / "jobs" / "half" ).mkdir()
        (self.tmp / "jobs" / "half" / "pid").write_text("999999\n")
        (self.tmp / "jobs" / "half" / "exit").write_text("")              # the code is still being written
        self.assertIn("half: stopped without an exit code", self.job("status", "half"))
        time.sleep(0.3)
        self.assertFalse((self.tmp / "ran").exists())

    def test_env_and_the_gpu_switch_reach_the_job(self):
        self.job("start", "env", "--env", "SHOT=12", "--nvidia-gl", "--",
                 "echo shot=$SHOT; echo icd=$__EGL_VENDOR_LIBRARY_FILENAMES; echo libs=$LD_LIBRARY_PATH", LD_LIBRARY_PATH="/opt/lib")
        self.assertTrue(self.until(lambda: "ended with exit code 0" in self.job("status", "env")))
        log = (self.tmp / "jobs" / "env" / "log").read_text()
        icd = self.tmp.resolve() / "jobs" / "env" / "nvidia_icd.json"
        self.assertIn("shot=12\n", log)
        self.assertIn("icd=%s\n" % icd, log)
        self.assertIn("libs=/usr/lib64-nvidia:/opt/lib\n", log)
        self.assertIn("libEGL_nvidia.so.0", icd.read_text())

    def test_status_without_a_name_lists_every_job_and_a_long_log_shows_only_its_end(self):
        self.assertIn("no jobs", self.job("status"))
        self.job("start", "a", "--", sys.executable, "-c", "print('x' * 5000); print('the end')")
        self.job("start", "b", "--", "sleep 30")
        self.assertTrue(self.until(lambda: "a: ended with exit code 0" in self.job("status")))
        self.assertIn("b: running", self.job("status"))
        out = self.job("status", "a")
        self.assertIn("the end", out)
        self.assertLess(len(out), 1700)

    def test_options_may_come_before_or_after_the_name_and_the_command_is_left_alone(self):
        self.job("start", "--env", "A=1", "first", "--", sys.executable, "-c", "import os, sys; print(os.environ['A'], sys.argv[1:])", "--env", "--", "x")
        self.job("start", "second", "--env", "A=2", "--", sys.executable, "-c", "import os; print(os.environ['A'])")
        self.assertTrue(self.until(lambda: "ended with exit code 0" in self.job("status", "second")))
        self.assertIn("1 ['--env', '--', 'x']", self.job("status", "first"))
        self.assertIn("\n2", self.job("status", "second"))
        r = subprocess.run([sys.executable, SCRIPT, "start", "third"], cwd=str(self.tmp), capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("after --", r.stderr)
        self.assertFalse((self.tmp / "jobs" / "third").exists())

    def test_another_jobs_folder_can_be_named(self):
        self.job("--jobs", "elsewhere", "start", "a", "--", "true")
        self.assertTrue(self.until(lambda: "ended with exit code 0" in self.job("--jobs", "elsewhere", "status", "a")))
        self.assertFalse((self.tmp / "jobs").exists())

    def test_stop_ignores_corrupt_pid_file(self):
        job = self.tmp / "jobs" / "corrupt"
        job.mkdir(parents=True)
        (job / "pid").write_text("not-a-number\n")
        out = self.job("stop", "corrupt")
        self.assertIn("corrupt:", out)


class TestValidation(unittest.TestCase):
    """Cross-platform validation tests for colab_job.py security and input checks."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(SCRIPT).parent))
        sys.dont_write_bytecode = True
        import colab_job
        cls.colab_job = colab_job

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(self.tmp), True)

    def test_job_name_rejects_traversal_and_separators(self):
        root = self.tmp / "jobs"
        root.mkdir()
        for bad in ("", ".", "..", "../escape", "a/b", "a\\b", "bad\x00name"):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                self.colab_job._validate_job_name(root, bad)
        for good in ("render_v1", "my shot v1", "job-2026"):
            with self.subTest(good=good):
                self.assertEqual(self.colab_job._validate_job_name(root, good), good)

    def test_extra_env_validation_rejects_malformed_entries(self):
        for bad in ("NOEQUALS", "=value", "BAD\x00KEY=1", "KEY=val\x00ue"):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                self.colab_job._validate_extra_env([bad])
        self.assertEqual(self.colab_job._validate_extra_env(["SHOT=12", "EMPTY=", "EXPR=a=b"]),
                         [("SHOT", "12"), ("EMPTY", ""), ("EXPR", "a=b")])

    @unittest.skipUnless(os.name == "posix", "requires bash")
    def test_shell_exit_and_directory_change_leave_a_status(self):
        job = self.tmp / "shell"
        popen = subprocess.Popen
        children = []

        def capture(*args, **kwargs):
            children.append(popen(*args, **kwargs))
            return children[-1]

        with patch.object(subprocess, "Popen", capture):
            self.colab_job.start(job, ["cd / && exit 7"], [], False)
        children[0].wait(timeout=5)
        self.assertEqual(self.colab_job.state(job), "ended with exit code 7")

    def test_failure_to_spawn_is_actionable_and_does_not_replay(self):
        job = self.tmp / "failed"
        with patch.object(subprocess, "Popen", side_effect=OSError("cannot spawn")) as launch:
            with self.assertRaisesRegex(SystemExit, "start did not complete"):
                self.colab_job.start(job, ["true"], [], False)
            self.colab_job.start(job, ["true"], [], False)
            launch.assert_called_once()
        self.assertEqual(self.colab_job.state(job), "start did not complete")

    def test_sibling_alias_is_not_a_job(self):
        (self.tmp / "real").mkdir()
        try:
            (self.tmp / "alias").symlink_to(self.tmp / "real", target_is_directory=True)
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaises(SystemExit):
            self.colab_job._validate_job_name(self.tmp, "alias")

    def test_bad_env_does_not_print_its_value(self):
        with self.assertRaises(SystemExit) as caught:
            self.colab_job._validate_extra_env(["=private-value"])
        self.assertNotIn("private-value", str(caught.exception))

    def test_cli_rejects_traversal_job_name(self):
        r = subprocess.run([sys.executable, "-B", SCRIPT, "start", "../evil", "--", "true"],
                           cwd=str(self.tmp), capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("invalid job name", r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
