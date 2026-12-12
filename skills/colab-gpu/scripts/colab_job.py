#!/usr/bin/env python3
"""Run long work on a Colab runtime as jobs that outlive the call that started them.

Upload this file to the runtime with the job's source, and run it there, from the folder the job should work in:

  python colab_job.py start render_v1 -- python render.py --out out/v1/frames
  python colab_job.py start encode_v1 -- "ffmpeg -y -i out/v1/frames/f%05d.png out/film.tmp.mp4 && mv out/film.tmp.mp4 out/film.mp4"
  python colab_job.py status render_v1        # its state and the end of its log
  python colab_job.py status                  # every job and its state
  python colab_job.py stop render_v1

`start` returns at once. A job that already exists is never started again: `start` then only reports its state, so
sending the same `start` twice is harmless. A command of several words is run as it stands. A command given as one
quoted string is run by the shell, which is what `&&`, `|` and `>` need.

`--nvidia-gl` makes OpenGL in the job draw on the NVIDIA GPU. Without it, headless OpenGL draws on the CPU.
`--env NAME=VALUE` adds a variable to the job's environment. `--jobs DIR` says where job folders are kept (default
`jobs`, under the folder you run this from). Each job's folder holds `log`, `pid`, `cmd` and, when it has ended, `exit`,
and with `--nvidia-gl` a small settings file, `nvidia_icd.json`.

States: `running`, `ended with exit code N` (0 means it finished), `stopped without an exit code` (it was killed or
the machine restarted), `start did not complete`. To run something again, give it a new name.

Linux only. Python 3, standard library only.
"""
import argparse, os, signal, subprocess, sys, time
from pathlib import Path

NVIDIA_ICD = '{"file_format_version":"1.0.0","ICD":{"library_path":"libEGL_nvidia.so.0"}}'


def _validate_job_name(root, name):
    """Ensure a job name stays a single relative child directory under `root`."""
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\0" in name:
        raise SystemExit("invalid job name: %r" % (name,))
    resolved_root = root.resolve()
    resolved_job = (resolved_root / name).resolve()
    if (root / name).is_symlink() or resolved_job.parent != resolved_root:
        raise SystemExit("invalid job name: %r" % (name,))
    return name


def _validate_extra_env(extra_env):
    """Validate `--env NAME=VALUE` pairs before launching the child process."""
    parsed = []
    for pair in extra_env:
        if "=" not in pair:
            raise SystemExit("invalid --env value (expected NAME=VALUE)")
        name, _, value = pair.partition("=")
        if not name or "\0" in name or "\0" in value:
            raise SystemExit("invalid --env value (expected NAME=VALUE)")
        parsed.append((name, value))
    return parsed


def alive(group, job=None):
    """Is any process of the job still running? A process that has ended can linger in /proc as a zombie ("Z")."""
    marker = b"COLAB_JOB_DIR=" + os.fsencode(job.resolve()) if job else None
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            status, _, pgrp = stat.read_text(errors="replace").rsplit(")", 1)[1].split()[:3]
        except (OSError, ValueError, IndexError):
            continue
        if pgrp == group and status != "Z":
            if marker is None:
                return True
            try:
                if marker in stat.with_name("environ").read_bytes().split(b"\0"):
                    return True
            except OSError:
                continue
    return False


def exit_code(job):
    return (job / "exit").read_text().strip() if (job / "exit").exists() else ""


def state(job):
    if not job.exists():
        return "not started"
    code = exit_code(job)
    if code:
        return "ended with exit code " + code
    if not (job / "pid").exists():
        return "start did not complete"
    pid = (job / "pid").read_text().strip()
    if not pid:
        return "start did not complete"
    if alive(pid):
        return "running, pid " + pid
    code = exit_code(job)                                 # writing the code is the job's last act: it may have ended since the first look
    return "ended with exit code " + code if code else "stopped without an exit code"


def tail(job, size=1500):
    log = job / "log"
    if not log.exists():
        return ""
    with open(log, "rb") as f:
        f.seek(max(0, log.stat().st_size - size))
        return f.read().decode("utf-8", "replace")


def start(job, command, extra_env, nvidia_gl):
    if state(job) != "not started":
        return
    env_pairs = _validate_extra_env(extra_env)
    job.parent.mkdir(parents=True, exist_ok=True)
    try:
        job.mkdir(exist_ok=False)                           # atomic claim: a concurrent start fails here instead of overwriting
    except FileExistsError:
        return
    env = dict(os.environ)
    for name, value in env_pairs:
        env[name] = value
    if nvidia_gl:
        icd = (job / "nvidia_icd.json").resolve()
        icd.write_text(NVIDIA_ICD)
        env["__EGL_VENDOR_LIBRARY_FILENAMES"] = str(icd)
        env["LD_LIBRARY_PATH"] = ":".join(p for p in ("/usr/lib64-nvidia", env.get("LD_LIBRARY_PATH", "")) if p)
    (job / "cmd").write_text(" ".join(command) + "\n")
    env["COLAB_JOB_DIR"] = str(job.resolve())
    # Keep exit, exec and shell options inside the child so the wrapper records its status.
    if len(command) == 1:
        command = ["bash", "-c", command[0]]
    wrapper = 'echo $$ > "$0/pid" || exit 1; "$@"; echo $? > "$0/exit"'
    try:
        with open(job / "log", "ab") as log_file:
            subprocess.Popen(["bash", "-c", wrapper, str(job.resolve())] + command,
                             env=env, stdin=subprocess.DEVNULL, stdout=log_file, stderr=subprocess.STDOUT,
                             start_new_session=True)
    except OSError as exc:
        raise SystemExit("start did not complete: %s. Check status before using a new name." % exc)
    for _ in range(40):                                   # the job writes its own process id; give it a moment
        if (job / "pid").exists() and (job / "pid").read_text().strip():
            break
        time.sleep(0.05)


def stop(job):
    if not state(job).startswith("running"):
        return
    try:
        group = int((job / "pid").read_text().strip())
    except (ValueError, OSError):
        return
    for sig, wait in ((signal.SIGTERM, 5.0), (signal.SIGKILL, 2.0)):
        if group <= 1 or not alive(str(group), job):
            if alive(str(group)):
                raise SystemExit("cannot verify this job owns the process group; refusing to stop it")
            return
        try:
            os.killpg(group, sig)
        except ProcessLookupError:
            return
        until = time.time() + wait
        while time.time() < until and alive(str(group)):
            time.sleep(0.1)
        if not alive(str(group)):
            return


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    command = []
    if "--" in argv:                                      # everything after the first -- is the job's command, untouched
        cut = argv.index("--")
        argv, command = argv[:cut], argv[cut + 1:]
    ap = argparse.ArgumentParser(description="Run long work on a Colab runtime as jobs that outlive the call.")
    ap.add_argument("--jobs", default="jobs", help="folder that holds one folder per job (default: jobs)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("start", help="start NAME [--nvidia-gl] [--env NAME=VALUE] -- COMMAND")
    p.add_argument("name")
    p.add_argument("--env", action="append", default=[], metavar="NAME=VALUE")
    p.add_argument("--nvidia-gl", action="store_true")
    p = sub.add_parser("status")
    p.add_argument("name", nargs="?")
    p = sub.add_parser("stop")
    p.add_argument("name")
    args = ap.parse_args(argv)
    root = Path(args.jobs)
    if args.cmd == "status" and not args.name:
        names = sorted(d.name for d in root.iterdir() if d.is_dir() and not d.is_symlink()) if root.is_dir() else []
        for name in names:
            print("%s: %s" % (name, state(root / name)))
        if not names:
            print("no jobs in " + str(root))
        return 0
    _validate_job_name(root, args.name)
    job = root / args.name
    if args.cmd in ("start", "stop") and not sys.platform.startswith("linux"):
        raise SystemExit("colab_job.py start/stop requires Linux (Colab runtime)")
    if args.cmd == "start":
        _validate_extra_env(args.env)
        if not command and state(job) == "not started":
            ap.error("give the job's command after --, for example: start render -- python render.py")
        start(job, command, args.env, args.nvidia_gl)
    elif args.cmd == "stop":
        stop(job)
    print("%s: %s" % (args.name, state(job)))
    text = tail(job)
    if text:
        print(text.rstrip("\n"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
