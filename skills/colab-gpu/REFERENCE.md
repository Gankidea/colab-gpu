# Reference: exact calls and tested facts

Reached from `SKILL.md`, one section per need. "Google's text" means the descriptions the Colab MCP tools carry and the reference page at `developers.google.com/colab/api/reference/mcp`. "Observed" means seen on a real runtime on the date given. Where a runtime tells you something different, the runtime is right.

## Calls

The hosted Colab MCP server has ten tools: `list_runtime_specs`, `list_runtimes`, `get_runtime`, `create_runtime`, `delete_runtime`, `create_session`, `list_sessions`, `delete_session`, `execute_code` and `get_subscription`. Each line below is a tool name followed by arguments that worked (observed 4 Dec 2026):

```text
create_runtime  {"requestId": "<new UUID>", "runtime": {"runtimeSpec": {"variant": "VARIANT_GPU", "accelerator": "T4", "shape": "SHAPE_STANDARD"}}}
execute_code    {"session": "runtimes/r-…/sessions/film", "executionId": "<new UUID>", "code": "print(1)"}
get_runtime     {"name": "runtimes/r-…"}
list_sessions   {"parent": "runtimes/r-…"}
delete_session  {"name": "runtimes/r-…/sessions/film"}
delete_runtime  {"name": "runtimes/r-…"}
```

- `list_runtime_specs` returns each spec as a `key` with `variant`, `accelerator` and `shape`, and an `eligible` flag. Copy a key into `runtime.runtimeSpec`.
- `requestId` and `executionId` must be UUIDs, for example from `python -c "import uuid; print(uuid.uuid4())"`. The service accepts a call without one, and then a lost call cannot be repeated safely, so always send one.
- `create_runtime` returns the runtime's `name`, its `runtimeSpec` and its `connectionInfo`. No call reports when a runtime will end (observed 4 Dec 2026).
- The results of `create_runtime`, `get_runtime` and `list_runtimes` carry a token inside `connectionInfo`. Copy names from them into your notes, never the whole result.
- `execute_code` takes exactly one target, `session` or `runtime`. It returns `stdout`, `stderr`, the last expression as `result`, any `executionError`, and `outputTruncated` when the output was cut. It returns text only, so write pictures to disk and fetch them as files.

A different official server, `github.com/googlecolab/colab-mcp`, connects an agent to a notebook open in the person's browser. See `Browser MCP mode` and `Harness setup` below when your harness exposes `open_colab_browser_connection` instead of `create_runtime`.

## Browser MCP mode

`googlecolab/colab-mcp` bridges a local MCP client (via `uvx git+https://github.com/googlecolab/colab-mcp`) to a Google Colab tab running in the person's browser. Observed behaviour and guardrails (7 Dec 2026):

- **Tools**: starts with `open_colab_browser_connection`; once connected, unlocks `get_cells`, `add_code_cell`, `add_text_cell`, `update_cell`, `delete_cell`, `move_cell`, and `run_code_cell`.
- **Session binding**: `open_colab_browser_connection` opens and binds a fresh `/v2/external/notebooks/empty.ipynb` tab (default `cpu` image) in the system default browser. Do **not** call `open_colab_browser_connection` again while notebook tools are active, or you will spawn extra tabs and split sessions; only re-open if notebook tools fail with `Unknown tool`.
- **Account selection**: the MCP server cannot switch Google accounts. Ask the person to confirm the active browser profile is signed into the intended Google/Colab Pro account before connecting.
- **Verify hardware, never assume**: changing runtime type in the browser UI can leave the backend on `cpu` (`COLAB_IMAGE_TYPE=cpu`, `COLAB_GPU=""`, 2 CPUs, 12 GiB RAM) or silently fall back when an accelerator is out of capacity. Always run a quick check (`COLAB_IMAGE_TYPE`, `COLAB_GPU`, `nproc`, `free -h`, `nvidia-smi`). If it stays CPU, tell the person to run **Runtime -> Disconnect and delete runtime**, re-select the GPU, click **Save**, and reconnect.
- **Connection hangs & 3-minute timeouts**: if `run_code_cell` times out after 3 minutes or Colab stays stuck on `"Connecting..."`, check in order:
  1. AdBlock / uBlock / strict browser Tracking Prevention blocking `*.googleusercontent.com` third-party cookies or sandbox traffic;
  2. Proxy/VPN rules failing to tunnel WebSockets (`wss://`);
  3. Excess concurrent Colab sessions (review only sessions you own in **Runtime -> Manage sessions**).
- **Single-notebook & quota discipline**: keep **one** primary Colab notebook per workflow and switch hardware in place (CPU for setup/debug -> T4 for standard runs -> L4/A100 for larger models) instead of maintaining separate per-GPU notebooks. Only with explicit permission, persist code, checkpoints, and outputs to Google Drive (`from google.colab import drive; drive.mount('/content/drive')`), keep each `run_code_cell` under ~60s by launching long jobs detached via `colab_job.py`, and disconnect/delete the runtime when done.

## Harness setup

Use `scripts/install_skill.py` (Python 3.9+, standard library only) to install `colab-gpu` globally across agent harnesses on this machine:

```bash
python3 <skill>/scripts/install_skill.py --targets auto
python3 <skill>/scripts/install_skill.py --status
```

Supported `--targets` values: `agents` (`~/.agents/skills`), `gemini` (`~/.gemini/config/skills`), `claude` (`~/.claude/skills`), `codex` (`~/.codex/skills`), `dsh` (`~/.dsh/skills`), `workbuddy` (`~/.workbuddy/skills`), `cursor` (`~/.cursor/skills`), `windsurf` (`~/.codeium/windsurf/skills`), `auto`, or `all`. On Windows use `python` instead of `python3`.

Choose one MCP backend (or keep both configured under distinct names):

- **Route B — Browser Notebook MCP (`googlecolab/colab-mcp`)**: zero GCP project setup; works with free or Pro Colab signed into a Chromium browser.
  - Claude Code (`~/.claude.json`), WorkBuddy (`~/.workbuddy/mcp.json`), and Antigravity (`~/.gemini/config/mcp_config.json`):
    ```json
    {
      "mcpServers": {
        "colab-mcp": {
          "command": "uvx",
          "args": ["git+https://github.com/googlecolab/colab-mcp"],
          "timeout": 30000
        }
      }
    }
    ```
    On macOS GUI clients where `PATH` may omit Homebrew or `~/.local/bin`, set `"command"` to the full path of `uvx` (e.g. `/opt/homebrew/bin/uvx`).
  - Codex (`~/.codex/config.toml`):
    ```toml
    [mcp_servers.colab-mcp]
    command = "/opt/homebrew/bin/uvx"
    args = ["git+https://github.com/googlecolab/colab-mcp"]
    startup_timeout_sec = 60
    ```
  - DeepSeek Harness (`~/.dsh/profiles/desktop/cordis.patch.yml` / `web/cordis.patch.yml`):
    ```yaml
    - insert:
        - id: mcp-colab
          name: "@deepseek-ai/dsh-mcp-client"
          config:
            serverName: colab-mcp
            transport: stdio
            command: /opt/homebrew/bin/uvx
            args:
              - git+https://github.com/googlecolab/colab-mcp
    ```
- **Route A — Hosted Runtime MCP (`colab_mcp_bridge.py`)**: full headless lifecycle (`create_runtime`, `execute_code`, `colab_files.py`), requires `gcloud` ADC login and a Google Cloud project with `colaboratory.googleapis.com` enabled ([docs/connect.md](../../docs/connect.md)). Use the full `python3` / `python` path in GUI client configs.

## Accelerators

`list_runtime_specs` is the authority on what this account can ask for. One paid account was offered these GPU specs (observed 4 Dec 2026): G4 standard, H100 standard, A100 high-memory, A100 standard, L4 standard, T4 high-memory and T4 standard.

| Accelerator | What it is | Hardware video encoder |
|---|---|---|
| G4 | NVIDIA RTX PRO 6000 Blackwell Server Edition, 96 GB, 48 CPUs, 177 GB RAM (observed 29 Nov 2026) | yes |
| H100 | 80 GB (Colab's catalogue) | no |
| A100 high-memory | Granted on 27 Nov 2026, not measured then, and refused on every request on 3 and 4 Dec 2026. The shape adds system RAM. | no |
| A100 standard | 40 GB, 12 CPUs, 83 GB RAM, 236 GB disk (observed 3 and 4 Dec 2026) | no |
| L4 | 23 GB, 12 CPUs, 53 GB RAM, 235 GB disk (observed 28 Nov and 4 Dec 2026) | yes |
| T4 high-memory | Not observed here. The shape adds system RAM. | yes |
| T4 standard | 15 GB, 2 CPUs, 12 GB RAM, 236 GB disk (observed 4 Dec 2026) | yes |

- Each shape is granted or refused separately. A standard shape was granted while its high-memory shape was refused, for the A100 (observed 3 Dec 2026) and the T4 (observed 4 Dec 2026).
- Machines come and go within a minute, so the same request can be refused and then granted. Around midday on 4 Dec 2026 an L4 was granted on 5 of 10 requests and an A100 standard on 2 of 4, in the same quarter of an hour in which the G4, the H100 and the A100 high-memory were refused every time. That morning 37 requests had brought only a T4, and on 3 Dec 2026 an A100 came on the sixteenth request. Going round again is what works.
- A shortage can be Colab-wide. From 2 Dec 2026 Colab's issue tracker (`github.com/googlecolab/colabtools`) carried a pinned notice, "Compute capacity is limited and subject to ongoing constraints", and paying users reported getting only a T4. When every strong GPU is refused, look there before you look for a fault of your own.
- A grant arrived in 3 or 4 seconds when a machine was free, and after about 30 seconds when one had just been released. A refusal usually took 30 to 40 seconds (observed 3 and 4 Dec 2026). Ten minutes is about three rounds of the top four.
- Colab's other way of asking, its command-line tool, answered the same refusals with HTTP 503, "Service Unavailable", and was granted and refused the same GPUs as the agent route within the same minutes (observed 4 Dec 2026). In these trials a refusal meant that no machine was free, not that the account was barred: the same GPU was granted within the minute. A refusal can also mean that no compute units are left or that too many runtimes are active ("Errors").
- The region cannot be chosen. Within ten minutes machines came from us-west1, us-east1 and asia-southeast1 (observed 4 Dec 2026).
- Deleting a GPU does not by itself bar the next one: a T4 was granted 53 seconds after an L4 was deleted (observed 4 Dec 2026). Twice, on 3 and 4 Dec 2026, every GPU was refused for 20 to 30 minutes after a deletion, during the shortage above. A GPU you delete may be hard to replace, so keep the one you hold until the job is done.
- Holding one runtime did not block another: two T4s and a CPU runtime were held together (observed 4 Dec 2026). They all spend.
- Compute units an hour, observed: L4 2.33 (28 Nov 2026), A100 standard 9.59 (3 Dec 2026). The person's Colab page has the current rates and their balance. `get_subscription` returns only their plan.

## Errors

| What you see | What it means | What to do |
|---|---|---|
| `FAILED_PRECONDITION`, "Precondition check failed." on `create_runtime` | No capacity for that spec now, the usage quota is used up, or too many runtimes are active (Google's text) | Try the next spec. When every spec is refused, tell the person. |
| `RESOURCE_EXHAUSTED`, HTTP 429, "Quota exceeded for quota metric 'Execute Code requests'" or "'Create Runtime requests'" | A limit on calls per minute for each user. Nothing was created and no code ran (Google's text). Observed 4 Dec 2026: seven `execute_code` calls were answered in each minute, and the eighth was refused until that minute was over. Four `create_runtime` requests within ten seconds brought the same refusal | Wait until the minute is over, 60 seconds at most, and repeat the call. Spend `execute_code` calls with care: several shell lines in one call, and a job checked no more than three times a minute |
| `DEADLINE_EXCEEDED` on `create_runtime` | The runtime is still being created | Check list_runtimes first. Only retry the identical request ID within the approved limit |
| `DEADLINE_EXCEEDED` on `execute_code` | The service's 600-second cutoff. The code is still running and keeps its session busy (Google's text) | Repeat the call unchanged to reattach, or read the job's log from another session |
| `UNAVAILABLE`, "The service is currently unavailable." | The call may or may not have started. Observed 4 Dec 2026: an immediate repeat failed too, and a repeat after five seconds worked | Check effects before retrying. Never replay an uncertain write |
| Your client reports a timeout of its own | The client's limit for one tool call, which can be far below 600 seconds. Observed 4 Dec 2026: a client gave up after three minutes, and every Colab call after that failed for the rest of the session | Keep calls under a minute. When the Colab tools are gone, tell the person the runtime's name and that it is spending; a new session can carry on from the notes |
| `ABORTED` on `execute_code` | The kernel died or restarted, often from running out of memory. The session's variables are gone (Google's text) | Find the cause, then check each job's state before starting anything |
| `NOT_FOUND` | The runtime does not exist or has stopped | Confirm with `list_runtimes`, then `SKILL.md` step 6 |
| 404 from the file service | The token is missing or has expired, or the path does not exist. `colab_files.py` tells them apart, and with `--runtime` it replaces an expired token by itself | With `--from`, exit code 3 means the token: call `get_runtime` again |
| 500 on an upload | The folder above the file does not exist (observed 3 Dec 2026) | Create the folders first. `colab_files.py` does. |
| `colab_files.py` cannot reach the runtime, with a TLS error such as `SSL: WRONG_VERSION_NUMBER`, while `execute_code` still works | Something on this machine's network answers in place of the runtime's address, which ends in `prod.r.colab.dev`. Observed 4 Dec 2026: a home network's web filter did this to one runtime's address, while the runtimes before and after it that day were reached | Tell the person which address is blocked: allowing it is their decision. Do not work around the filter. With their yes, delete this runtime and request another, which gets a new address |

## Sessions

- A session's name is `<runtime name>/sessions/<id>`. The id is yours to choose: lower-case letters, digits and hyphens, starting with a letter. The session is created the first time you use it.
- A `runtime` target opens a new session on every call. One day of that left 168 idle kernels and remote calls stopped working (observed 3 Dec 2026). One session name, passed every time, avoids it.
- Calls to one session run one at a time, so a long call blocks the next. A second session name gives you a second lane.
- Cancelling a call interrupts whatever that session's kernel is running, which may be another call's code (Google's text).
- Once a call's result has come back, sending the same `executionId` again runs the code again (Google's text).
- `list_sessions` also shows sessions you did not open, such as the person's notebooks. On a runtime you did not create, choose a session id that `list_sessions` does not show and a work folder that does not exist yet. Close only your own sessions.

## Lifetime

`cat /proc/uptime` gives the seconds since the runtime started. That start is earlier than the grant: on four grants the machine had already been up for 2 to 10 minutes (observed 4 Dec 2026). On a paid plan the runtime ended at about 24 hours of uptime, whatever was running (observed several times, Nov to Dec 2026), so estimate the end as 23 hours 55 minutes after the start, from the uptime. The time the person allowed counts from the grant. No call reports that time, so write down your own clock's time when `create_runtime` answers. Colab publishes shorter limits for the free plan, and an idle runtime can be taken back sooner; neither was measured here. Treat the end time as an estimate and keep finished work synced.

## OpenGL on the GPU

On these headless machines an OpenGL context opens on the CPU renderer (`llvmpipe`) even though `nvidia-smi` shows the GPU. Before the rendering process starts:

1. Write a file containing `{"file_format_version":"1.0.0","ICD":{"library_path":"libEGL_nvidia.so.0"}}`.
2. Set `__EGL_VENDOR_LIBRARY_FILENAMES` to that file's absolute path.
3. Put `/usr/lib64-nvidia` at the front of `LD_LIBRARY_PATH`.

`colab_job.py start --nvidia-gl` does these three for a job. Then print the renderer string and check that it names the NVIDIA GPU. The difference is large: one ray-marched 1080p frame took 6.4 seconds to draw on the CPU renderer and 18 ms on a T4 (observed 4 Dec 2026). CUDA code is not affected by this.

## Encoders

`ffmpeg -hide_banner -encoders` lists what `ffmpeg` was built with, and `h264_nvenc` can be listed on a GPU that has no encoder. So encode a one-second test before you rely on one: `h264_nvenc` where the table above says the GPU has an encoder, `libx264` on the A100 and H100. The test needs no frames of yours: `ffmpeg -y -f lavfi -i testsrc=size=1920x1080:rate=30 -t 1 -c:v h264_nvenc /tmp/test.mp4` exits with 0 where the encoder works. On an A100 it failed with `OpenEncodeSessionEx failed: unsupported device` (observed 4 Dec 2026).

Colour needs the matrix named to the scaler and the tags set in the same filter chain, as in the line below. Tags given only as output options (`-colorspace bt709` and the rest) are not enough. The runtime's `ffmpeg` (6.1.1) then wrote the tags but converted the RGB frames with the BT.601 matrix, so the film played with shifted colour: pure green came back 39 steps of 255 too dark. A newer `ffmpeg` (9.0.2, on another machine) converted correctly and left two of the four tags out. With the chain below, on the runtime, ten test colours came back within 2 steps and all four tags were written, with `h264_nvenc` and with `libx264`; 9.0.2 wrote all four tags with it too (observed 4 Dec 2026). For ordinary HD video, run in the folder that holds `frames/`:

```
ffmpeg -y -framerate 30 -i frames/f%05d.png -vf scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv -c:v h264_nvenc -preset p5 -rc vbr -cq 18 -movflags +faststart film.tmp.mp4 && mv film.tmp.mp4 film.mp4
```

`ffprobe -v error -select_streams v:0 -show_entries stream=color_space,color_primaries,color_transfer,color_range -of default=nw=1 film.mp4` prints the four tags: three times `bt709`, and `tv`.

Where the GPU has no encoder, write `-c:v libx264 -preset medium -crf 18` in place of `-c:v h264_nvenc -preset p5 -rc vbr -cq 18`: those three options belong to `h264_nvenc`. On an A100's 12 CPUs that encoded 1080p at 58 frames a second (observed 4 Dec 2026).

The film gets its final name only when `ffmpeg` exits with 0, and `-y` lets a second try replace what a failed one left. A film decodes cleanly when `ffmpeg -v error -i film.mp4 -f null -` exits with 0 and prints nothing.

## Jobs

`scripts/colab_job.py` runs long work on the runtime so that it outlives the call that started it. Upload it beside the job's source. `execute_code` runs Python, so define a helper for shell lines once in your session, with `WORK` set to the folder the job works in. It prints what the line printed, its errors and the shell's own exit code, and it stays defined until the kernel restarts (observed 4 Dec 2026):

```python
import subprocess
WORK = "/content/film"
def sh(line):
    r = subprocess.run(line, shell=True, cwd=WORK, capture_output=True, text=True)
    print(r.stdout + r.stderr + "[shell exit %d]" % r.returncode)
```

Then each line below is a short call, or part of one: Colab answered only seven `execute_code` calls a minute ("Errors"), so put lines that belong together into one call.

```python
sh("python colab_job.py start render_v1 --nvidia-gl -- python render.py --out out/v1/frames")
sh("python colab_job.py status render_v1")
sh("python colab_job.py status")
sh("python colab_job.py stop render_v1")
```

- `start` returns at once and prints the job's state. A job that already exists is not started again, so a repeated or replayed `start` is harmless. To run something again, give it a new name. A new version of a shot is a new job.
- `status` with a name prints the state and the end of the log. Without a name it lists every job. Between checks, wait: twenty seconds for a short job, minutes for a long render. A short wait can go inside the call that checks, as `import time; time.sleep(20)` before the `sh` line, which works in any client. Keep it to half a minute, because every call has to stay under a minute.
- If stop cannot verify the job marker in the live process group it refuses to signal it. Check older jobs manually.
- The states: "running", "ended with exit code 0" (it finished), "ended with" any other code (it failed: read the log), "stopped without an exit code" (it was killed, or the machine restarted), "start did not complete".
- A command of several words runs as it stands. Put a command in one pair of quotes when it needs the shell, for `&&`, `|` or `>`.
- `--nvidia-gl` makes OpenGL in the job draw on the GPU. `--env NAME=VALUE` adds a variable.
- Each job has a folder under `jobs/` with its `log`, `pid`, `cmd` and, when it has ended, `exit`. A job started with `--nvidia-gl` has `nvidia_icd.json` there too. Sync that folder home with the output.
- On the runtime, `python` is the kernel's own interpreter and sees the packages you install from a call. `python3` was a different interpreter without them (observed 4 Dec 2026). Start jobs with `python`.
- Jobs started this way kept running through the 600-second cutoff, a dropped connection and a restart of the agent (observed 3 Dec 2026), and a render ran to its end after the agent had lost its Colab tools (observed 4 Dec 2026).

## Files

`scripts/colab_files.py` moves files between this machine and the runtime. Run it with this machine's Python, 3.9 or newer, from the project folder, so that a local path such as `./out` lands in the project. `<skill>` below stands for this skill's folder. `--help` lists the commands, and so does the top of the file.

```
python <skill>/scripts/colab_files.py --runtime runtimes/r-... put  render.py content/film/render.py
python <skill>/scripts/colab_files.py --runtime runtimes/r-... sync content/film/out ./out
```

- With `--runtime` the script fetches the runtime's address and token itself, using the Google sign-in that `colab_mcp_bridge.py` uses, and replaces a token that expires. You never copy a token and there is no file to delete.
- Where this machine has no such sign-in, the script says so. Then call `get_runtime`, save its result to a file in a temporary folder outside the project, pass it with `--from` in place of `--runtime`, and delete the file when you finish. That token lasts about an hour: exit code 3 means it expired, so call `get_runtime` again, save the new result and run the same command.
- `sync` copies the files of a folder and of every folder under it, and can be run again after any interruption. It skips a file that is already here with the same size and a modification time within two seconds, or the same size alone when the runtime gives no time. It leaves unfinished work on the runtime: names that end in `.tmp` or `.part` or contain `.tmp.`.
- Metadata matches do not prove content equality. Use `sync --force` to refetch. Range recovery is within one process. A new run restarts incomplete files. An inconclusive token probe exits 1 and leaves work pending.
- For a folder of source or assets, zip it here, upload the one file and unzip it on the runtime.
- For a file that must be exact, such as the delivered film, compare a SHA-256 made on the runtime with one made here.
- A runtime can be on another continent. 106 MB came home from asia-southeast1 in 95 seconds and 110 MB from us-west1 in 13 (observed 4 Dec 2026, from the west coast of the United States). Small files are slow out of proportion from far away, because every request costs a second or two: a 6 KB upload took 12 to 57 seconds and a folder of 14 small files 86 seconds, while 214 MB of frames came home in 135 (observed 4 Dec 2026, asia-southeast1). `sync` prints nothing until it has finished, so count the files that have arrived if you need to see it move.

The raw calls, from Google's text and observed 4 Dec 2026:

- `get_runtime` returns `connectionInfo.url` and `connectionInfo.token`. Send the token in the header `X-Colab-Runtime-Proxy-Token`, and only to that address. It expires at `connectionInfo.expireTime`, about an hour after it is issued.
- Paths are absolute without the leading slash: `content/film/out/film.mp4`.
- Download: `GET {url}/files/{path}`. The reply carries `Content-Length` and `Last-Modified`, and a `Range` header is honoured.
- Upload: `PUT {url}/api/contents/{path}` with the JSON body `{"type": "file", "format": "base64", "content": "…"}`. Keep each request under 50 MB of file data. A larger file goes in pieces with `"chunk": 1`, `2`, and so on, and `"chunk": -1` on the last.
- Folder: `PUT {url}/api/contents/{path}` with `{"type": "directory"}`, one level per request.
- List a folder: `GET {url}/api/contents/{path}?content=1`. Each entry has `name`, `type`, `size` and `last_modified`.
- Rename: `PATCH {url}/api/contents/{path}` with `{"path": "<new path>"}`. Remove: `DELETE {url}/api/contents/{path}`.

## Smoke test

`scripts/smoke_render.py` is a small job that proves a new setup end to end before a real one. It draws a five-second animation with OpenGL, 150 frames at 1280x720, one PNG per frame. It prints the device it draws on (`RENDERER: ...`) before the first frame, writes each frame under a temporary name, and skips the frames that exist. `--width`, `--height`, `--seconds` and `--fps` change the size and length, and `--start` and `--end` choose a section of frames.

Steps 1, 2 and 7 of `SKILL.md` apply as written, with one change to step 2: request the smallest GPU first, T4 standard, then T4 high-memory, then L4. The test needs no more, and hunting for a stronger one only adds waiting. When all three are refused, wait a minute and go round them again, for as long as the person allowed, or once more when they named no time. If none is granted then, tell the person, as step 2 says.

The lines below replace steps 3 to 6 for this test: do only these, keep your notes as always, and use one session name and a new `executionId` for each call. The render's `RENDERER:` line and the encode are the proof that step 4 asks for, and a test of a few minutes needs no estimate of the runtime's end. When a line here answers with anything but a plain success, read "Files" for the file helper and "Errors" for a call.

On this machine, from the project folder, with `<skill>` this skill's folder and `<name>` the runtime's name:

```
python <skill>/scripts/colab_files.py --runtime <name> put <skill>/scripts/smoke_render.py content/smoke/smoke_render.py
python <skill>/scripts/colab_files.py --runtime <name> put <skill>/scripts/colab_job.py content/smoke/colab_job.py
```

On the runtime, four short calls. On an A100 or H100, which have no video encoder, write `-c:v libx264` in place of `-c:v h264_nvenc` in the third. The first defines `sh`, the helper from "Jobs". Each job has to have ended before the next call, which its `status` shows as `render: ended with exit code 0`. So the two `status` calls wait first, and are sent again while the job is still running.

```python
import subprocess
WORK = "/content/smoke"
def sh(line):
    r = subprocess.run(line, shell=True, cwd=WORK, capture_output=True, text=True)
    print(r.stdout + r.stderr + "[shell exit %d]" % r.returncode)
sh("pip install moderngl && python colab_job.py start render --nvidia-gl -- python smoke_render.py --out out/frames")
```
```python
import time; time.sleep(20)
sh("python colab_job.py status render")
```
```python
sh('python colab_job.py start encode -- "ffmpeg -y -framerate 30 -i out/frames/f%05d.png -vf scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv -c:v h264_nvenc -movflags +faststart out/film.tmp.mp4 && mv out/film.tmp.mp4 out/film.mp4"')
```
```python
import time; time.sleep(10)
sh("python colab_job.py status encode; if [ -f out/film.mp4 ]; then sha256sum out/film.mp4; else echo 'out/film.mp4 is not written yet'; fi")
```

Back on this machine, bring the work home and check the film: its SHA-256, its frame count and length, and a full decode.

```
python <skill>/scripts/colab_files.py --runtime <name> sync content/smoke/out ./smoke-out
python <skill>/scripts/colab_files.py --runtime <name> sync content/smoke/jobs ./smoke-out/jobs
python -c "import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" smoke-out/film.mp4
ffprobe -v error -count_frames -select_streams v:0 -show_entries stream=nb_read_frames,color_space,color_primaries,color_transfer,color_range:format=duration -of default=nw=1 smoke-out/film.mp4
ffmpeg -v error -i smoke-out/film.mp4 -f null -
```

A good run: the render's log has a `RENDERER:` line that names an NVIDIA GPU, and its last line starts with `DONE drew 150 frames`; both jobs ended with exit code 0; `./smoke-out/frames` holds 150 frames; the two SHA-256 values are the same; `ffprobe` prints `nb_read_frames=150`, `duration=5.000000`, `bt709` for three colour tags and `tv` for the range; the last line prints nothing; and none of your runtimes is left. On a machine without `ffmpeg`, run the last two lines on the runtime, on `out/film.mp4`: a matching SHA-256 says the copy here is that same file.

## Blender

Read this only when a shot needs Blender. The official Linux build ran without extra system packages, and Cycles rendered on the GPU through OptiX on an L4 (Nov 2026) and an A100 (3 Dec 2026). Denoise with OpenImageDenoise: the OptiX denoiser failed on an L4 because its library is missing from the image (observed Nov 2026). When `download.blender.org` answers with a challenge page, a university mirror serves the same build (observed 20 Nov 2026).
