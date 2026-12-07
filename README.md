# colab-gpu

An [Agent Skill](https://agentskills.io) for coding agents across harnesses (Antigravity, Claude Code, Codex, DeepSeek Harness, WorkBuddy, Cursor, Windsurf, Gemini CLI): run heavy GPU workloads (ML training, LLM inference/LoRA, rendering, and batch jobs) on Google Colab through either **Google's hosted Colab MCP** or the **official browser `googlecolab/colab-mcp`**.

The master copy of your project stays on your machine (or Google Drive in browser mode). The agent uploads what the job needs to a rented Colab machine, which Colab calls a *runtime*, and you pay for that machine in Colab credits, called *compute units*, for as long as it exists. The skill encodes the guardrails for the parts that go wrong: stronger GPUs being refused or silently falling back to CPU, OpenGL quietly drawing on the CPU, calls cut off after a few minutes, a file token that lasts about an hour, browser AdBlock/WebSocket hangs, and a runtime left running.

It started with film work for [make-the-film](https://github.com/JamesDimachkie/make-the-film), and now supports general CUDA/ML workloads and both Colab MCP backends.

## Install

Use the bundled cross-harness installer (Python 3.7+, standard library only):

```bash
python3 skills/colab-gpu/scripts/install_skill.py --targets auto
```

Or target specific harnesses (`agents`, `gemini`, `claude`, `codex`, `dsh`, `workbuddy`, `cursor`, `windsurf`, or `all`):

```bash
python3 skills/colab-gpu/scripts/install_skill.py --targets agents,gemini,claude,codex,dsh,workbuddy --mode symlink
```

Or with Node.js:

```bash
npx skills add JamesDimachkie/colab-gpu
```

Or copy [skills/colab-gpu](skills/colab-gpu) into your agent's skills directory (`~/.agents/skills/colab-gpu`, `~/.gemini/config/skills/colab-gpu`, `~/.claude/skills/colab-gpu`, `~/.codex/skills/colab-gpu`, `~/.dsh/skills/colab-gpu`, `~/.workbuddy/skills/colab-gpu`, or `.agents/skills/colab-gpu` inside a project). Then start a new agent session and ask it which skills it has.

## Before you start

1. **A Google account with Colab compute units.** [Colab's sign-up page](https://colab.research.google.com/signup) lists the plans. The skill was tested on a paid plan.
2. **A Google Cloud project with the Colab API switched on** (`colaboratory.googleapis.com`). Google's servers for agents are called through a project. The project used for testing had billing switched off, and GPU time came out of the Colab compute units.
3. **The Colab MCP server connected to your agent.** MCP is the standard way an agent gets new tools, and this one is Google's hosted server for Colab. Connecting it needs your Google sign-in, so it is your step. The skill carries a helper for it, and [docs/connect.md](docs/connect.md) has the steps.
4. **Python 3.7 or newer and `ffmpeg` on your machine**, for the file helper and for checking the finished film. The helper uses the standard library only and was tested on Python 3.12.

## First run

The skill carries a smoke test: a small render that exercises the connection, a GPU, the OpenGL setup, a detached job, the file helper and the shutdown. Ask your agent:

> Use colab-gpu to run its smoke test. You may use a T4 or an L4, and keep trying for up to ten minutes if they are refused. The runtime may run for up to half an hour. Delete it when you are done, also if the test fails.

A good run looks like this:

- The log has a line starting `RENDERER:` that names an NVIDIA GPU, not `llvmpipe`.
- 150 PNG frames, a film of 5.0 seconds and the logs are on your machine.
- The agent's last message says that none of its runtimes is still running.

On 4 Dec 2026 the six runs that passed with a T4, the smallest GPU, granted on the first request took between two and six and a half minutes. Four with Claude Code took two to three and a half minutes from the request to the agent's last message, with the GPU rented for one to three of them. Two with Gemini took about six minutes from their first Colab call to their last, with the GPU rented for a little over five. A seventh was stopped after two minutes by a network filter. When the small GPUs are refused, the wait for one comes on top.

## What the agent does

| Step | What the agent does | Done when |
|---|---|---|
| **1. Before you spend** | Looks at what is already running and asks you once: which GPUs it may try, how long it may keep trying, the longest the runtime may run, and whether to delete it at the end. | It has your answer. |
| **2. Get the best GPU available now** | Requests the GPUs you allowed from the strongest down, one at a time, and goes round again while they are refused. | One runtime exists and its name is written down. |
| **3. Put the job on the runtime** | Uploads your source with the bundled file helper, so nothing large passes through the chat and the agent never has to copy a token. | The source is on the runtime. |
| **4. Prove the GPU does the work** | Reads the hardware, makes the renderer name the device it draws on, times one real frame and tries the encoder. | A real frame was drawn on the GPU and encoded. |
| **5. Run work so a dropped call costs nothing** | Starts the render as a job of its own with the bundled job script, with a log and an exit code, so a lost connection does not stop it or start it twice. | The job runs and a fresh call can read its state. |
| **6. Bring work home as it lands** | Copies finished frames to your machine at every check and plans around the runtime's end. | Everything needed to finish without the runtime is on your machine. |
| **7. Finish** | Checks the delivered files, closes its sessions, deletes the runtime if you agreed, unless finished work is still stuck on it, and tells you what is still running. | Its runtime is gone, or you know its name and that it is still spending. |

The agent keeps a notes file on your machine with the runtime's name, its estimated end time and the state of each job, so a new session can pick up where the last one stopped. The full text is in [SKILL.md](skills/colab-gpu/SKILL.md).

One thing does reach the agent's conversation: Google puts each runtime's own token in the results of `create_runtime`, `get_runtime` and `list_runtimes`. [SECURITY.md](SECURITY.md) says what that token opens and for how long.

## What it costs, and stopping it yourself

A runtime spends compute units for as long as it exists, whether or not it is working. Observed rates: L4 2.33 units an hour (28 Nov 2026), A100 standard 9.59 units an hour (3 Dec 2026). Your Colab page shows the current rates and your balance.

If your agent, its Colab connection or your laptop stops in the middle of a job, the runtime keeps going. A render that was running carries on, nothing more comes home, and the runtime keeps spending until it is deleted or reaches its end. On a paid plan that end came about a day after the runtime started (observed Nov to Dec 2026).

To stop a runtime yourself, open any agent session that has the Colab MCP and ask it to list your Colab runtimes and delete the one named in the notes file.

## Connecting the Colab MCP

Google's hosted server is at `https://colaboratory.googleapis.com/mcp`. It needs a Google sign-in that most agent clients cannot do by themselves, so the skill carries a small helper that does it. [docs/connect.md](docs/connect.md) has the steps. In short:

1. Sign in once with Google's own `gcloud` tool, asking for the Colab permission, and save your project beside the sign-in.
2. Run `python scripts/colab_mcp_bridge.py --check` in the skill's folder, which is `skills/colab-gpu` in this repository. A working connection prints `CONNECTED` and costs nothing.
3. Add the helper to your agent client as a local MCP server.

What Google's server insists on, each seen on 4 Dec 2026:

- The header `x-goog-user-project` with a project of yours in which `colaboratory.googleapis.com` is enabled. Without it every call was refused with "requires a quota project".
- A sign-in that carries the `colaboratory` permission. A plain `gcloud auth print-access-token`, which carries `cloud-platform` only, could list the tools and was refused on every call with "insufficient authentication scopes".

The helper was tested with Claude Code. Google's own guides, [Set up authentication for MCP servers](https://docs.cloud.google.com/mcp/set-up-authentication-mcp-servers) and [Configure MCP in an AI application](https://docs.cloud.google.com/mcp/configure-mcp-ai-application), describe other routes, which were not tested here.

A second official route, [googlecolab/colab-mcp](https://github.com/googlecolab/colab-mcp), connects an agent directly to a Colab notebook open in your browser via `uvx` without requiring a Google Cloud project. This skill now supports **both** modes (`SKILL.md` Step 0 and `REFERENCE.md`, "Browser MCP mode" / "Harness setup"). See [docs/connect.md](docs/connect.md) for setup details for both routes.

## What was tested

- **Live runs on 4 Dec 2026**, each by an agent that was given the skill and a job and nothing else about Colab. They showed three things. A first run goes from nothing to a checked film on the person's machine in a few minutes. A 12-minute render of 3,000 frames carried on through a lost connection, and a second agent finished it from the first one's notes, through a real token expiry. And a 900-frame render at 1080p ran on an A100, with the software encoder that GPU needs. One first run failed: a web filter on the test network blocked the runtime's address, which the skill now names. The agents were Gemini in Antigravity and Claude Code. The last two runs were a release check by an agent that had seen none of the work, whose twelve findings are answered, and a first run on the answered text, which passed. [docs/live-runs.md](docs/live-runs.md) has every run, what went wrong and what it changed.
- **The film's colour**, measured with flat test colours on the runtime: the encode line in the reference gives back the frames' colours within 2 steps of 255 and writes all four colour tags.
- **36 offline tests** of the file helper against a stand-in for the runtime's file service, covering dropped connections, an expiring token, a sign-in that has ended, a file that changes during a download, 2,000-file folders and names in other alphabets: `python tests/test_colab_files.py`. Each of 27 deliberate breakages of the helper was caught by a test.
- **31 offline tests** of the connection helper, run as a real child process against a stand-in for Google's sign-in service and server: `python tests/test_colab_mcp_bridge.py`. Each of 23 deliberate breakages was caught by a test.
- **15 tests of the job script**, which need Linux: `python tests/test_colab_job.py`. They passed on a Colab runtime, and each of 19 deliberate breakages was caught there.
- **Long jobs, in film work before this version.** The steps are what making films with [make-the-film](https://github.com/JamesDimachkie/make-the-film) on rented Colab GPUs settled into during November and December 2026. The longest was one film made on an A100 over most of a day, on 3 and 4 Dec 2026. Its renders ran as detached jobs with logs. They and the notes file carried the work through an agent that was cut off, a network outage on the laptop and a pause, and finished frames were pulled home and checked as they landed. That work ran on the film's own scripts, and the helpers here were written after it, from what it taught. So the way of working is proven over a long job, and this text has not yet been followed through one from start to finish.
- **The strongest GPUs, in that film work too.** A film was mastered on a G4 on 29 Nov 2026, and an A100 high-memory was rented on 27 Nov 2026. During the tests above, on 3 and 4 Dec 2026, Colab was short of machines and both were refused on every request, so the runs here are on T4s, an L4 and an A100 standard.
- **Not tested:** the free plan, the H100, agent clients other than the two in the record, and the notebook bridge. Each fact in [REFERENCE.md](skills/colab-gpu/REFERENCE.md) says where it comes from.

## Contributing, security and license

- [CONTRIBUTING.md](CONTRIBUTING.md): changes need evidence, and a new fact needs a source and a date.
- [SECURITY.md](SECURITY.md): what the sign-in and the runtime token open, where each is sent, and how to report a problem.
- [CHANGELOG.md](CHANGELOG.md): changes.
- [LICENSE](LICENSE): Apache-2.0.
