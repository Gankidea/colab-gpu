# Live runs

Each run was made by an agent that was given the skill folder and a job, and nothing else about Colab. Runtime names, addresses, tokens and local paths are left out. Times are Pacific time.

Runs 1, 2, 2b, 9, 10 and 11: Gemini 4 Neon in Antigravity, reaching Google's hosted Colab MCP server through a bridge that was already set up on the machine. Runs 3 to 8: Claude Code with Claude Sonnet, reaching it through the connection helper that ships with the skill, with a sign-in made for the test. After each run a second client checked the delivered files and called `list_runtimes` independently.

## Run 1, 4 Dec 2026: the smoke test

The skill's first draft. 300 frames at 1920x1080, then an H.264 film at 30 fps.

| | |
|---|---|
| Getting a GPU | 11 requests in 7 minutes. Two rounds of G4, H100, A100 high-memory and A100 standard were refused, then L4 and T4 high-memory. T4 standard was granted. |
| Hardware | Tesla T4 with 15 GB, 2 CPUs, 12 GB RAM, 236 GB of free disk. |
| OpenGL before the setup | `RENDERER: llvmpipe (LLVM 20.1.2, 256 bits)`. One frame took 6.4 s to draw. |
| OpenGL after the setup | `RENDERER: Tesla T4/PCIe/SSE2`. One frame took 18 ms to draw, 132 ms with saving the PNG. |
| Detached render | 60 frames, then the whole job started again: it skipped those 60 and drew 240 in 31 s. |
| An "unavailable" answer | One call answered "The service is currently unavailable." twice. Sent again unchanged after five seconds, it ran once. |
| Encode | `h264_nvenc`, 8 s for the 300 frames. |
| Home | 300 frames, 110,025,187 bytes, in 13 s. The film, 3,625,585 bytes. The log. |
| Checks on the local machine | 300 frames, each the same size as on the runtime. The film: 10.000 s, 300 frames, 1920x1080, decoded from start to end with no errors. |
| Shutdown | Session closed, runtime deleted, `list_runtimes` empty. |
| Time | 17 minutes in all. The runtime existed for 9 of them. |

What this run changed in the skill: files go onto the runtime before the GPU is proven, both shapes of an accelerator are tried, the exact text of the "unavailable" error is listed with the five-second wait, and the detached job makes its own folder and receives the OpenGL settings.

## Run 2, 4 Dec 2026: a 12-minute render, with failures on purpose

The skill's second draft, with the file helper close to its released form. 3,000 frames at 1920x1080, slowed on purpose so that the render lasted more than ten minutes, with a 42 MB asset.

| | |
|---|---|
| Getting a GPU | 22 requests in 20 minutes. Every spec was refused, the T4 included, until 27 minutes after run 1's runtime had been deleted. Then T4 standard was granted. The skill then said to stop when everything is refused. It now says to keep going round. |
| A large upload | 41,955,385 bytes in pieces of 16 MiB. The SHA-256 was the same on both sides. |
| Starting twice | The start code was sent twice. One render ran. |
| A job that fails, a job that is killed | Reported as "ended with exit code 3" and "stopped without an exit code". |
| Syncing during the render | Five syncs as frames landed: 143, 1,720, 479, 217 and 329 files. None failed. |
| An interrupted sync | Stopped by force after 4 seconds: 112 complete frames, none damaged, and 8 empty temporary files left behind. The next run fetched the rest. The helper now reuses and removes such files, which run 2b checked. |
| Render | 3,000 frames in 751 s, exit code 0. All 3,000 reached the local machine with the same sizes as on the runtime. |
| A long call | One call was meant to run past the service's 600-second cutoff. The agent's client gave up after 3 minutes, and after that every Colab tool failed for the rest of that session. The render kept running. The agent could not delete the runtime, so it reported the runtime's name and stopped. |

What this run changed in the skill: every call that runs code is kept under a minute and anything longer runs detached, an agent that loses its tools tells the person the runtime's name at once, and a round of refusals is no longer a reason to stop.

## Run 2b, 4 Dec 2026: a second agent takes over from the notes

A new agent with working tools was given the skill as released and the first agent's notes file. The runtime from run 2 was still running.

| | |
|---|---|
| Taking over | From the notes it found the runtime, the session and the finished render, and asked nothing. It reported what the notes lacked: where output goes on the local machine, the encode settings, and two lines that were out of date. The skill's list of what to note now has them. |
| Film | Encoded as a detached job with `h264_nvenc`: 75 s for 3,000 frames. 36,906,951 bytes, SHA-256 the same on the runtime and locally, 100.000 s, 3,000 frames, decoded from start to end with no errors. |
| The detached-job code | The released code, before one later change: when a job has just ended, its exit code is read a second time. Sent twice: one job. A folder name with spaces: handled. Exit code 3: reported. With only the wrapper process killed, the state stayed "running", because the worker was still alive. With the whole group ended it was "stopped without an exit code". For a job folder made beforehand it printed "start did not complete" and started nothing. |
| An interrupted sync, with the released helper | Stopped by force after 4 seconds: 107 frames and 8 temporary files. The same command again: 2,893 downloaded, 107 already here, 3,000 frames and no other file. |
| An expired token | After the first token's expiry time, `ls` and `sync` each exited with the helper's token-expired code and the message to call `get_runtime` again. With a new token both exited with 0. That code was 2 on the day and is 3 in the release, because 2 also means a wrong command line. |
| Longest single call | 7 seconds. |
| Shutdown | Both sessions closed, three token files deleted, runtime deleted, `list_runtimes` empty. |

## Run 3, 4 Dec 2026: a first run as a stranger would make it, with Claude Code

A different agent family, the connection helper in place of the private bridge, and the README's first-run request as the only instruction. The skill still told the agent to hunt for a top GPU for ten minutes and to save the file token by hand.

| | |
|---|---|
| Getting a GPU | 17 requests. Four rounds of G4, H100, A100 high-memory and A100 standard were refused over ten minutes, then an L4 was granted in about 3 s. |
| Hardware | NVIDIA L4 with 23 GB, 12 CPUs, 52 GB RAM, 236 GB of free disk, in asia-southeast1. |
| The file token | The agent had to copy the token out of the tool result into a file by hand, character by character. It worked, and it left the token in the conversation twice. |
| Render and encode | 300 frames at 1920x1080 in 36 s, then `h264_nvenc`. Both jobs ended with exit code 0. |
| Home | 300 frames, about 106 MB, in 95 s from the other side of the Pacific. The film and the job files, 45 s. |
| Checks | Film: 10.000 s, 300 frames, SHA-256 the same on both sides, decoded with no errors. `list_runtimes` empty. |
| Time | 18 minutes in all. Ten of them were the hunt for a GPU the test did not need. The GPU was rented for 6. |

What this run changed in the skill: the file helper fetches the runtime's address and token itself (`--runtime`), so no token passes through the agent; `colab_job.py` replaced forty lines of job code that the agent had to resend; the smoke test asks for the smallest GPU first, got exact commands and became smaller; the hunt for a top GPU is sized to the job; the notes file has a fixed place; and the skill says why it goes against the tool's own advice to wait on one long call.

## Run 4, 4 Dec 2026: the same first run after those changes

| | |
|---|---|
| Getting a GPU | One request. T4 standard, granted in about 5 s. |
| Files | Two uploads with `colab_files.py --runtime`. No token was handled by the agent. |
| Render and encode | 150 frames at 1280x720 in 9.8 s on `Tesla T4/PCIe/SSE2`, then `h264_nvenc`. Both jobs ended with exit code 0. |
| Home | 150 frames, the film and the job logs, in 37 s. |
| Checks | Film: 5.000 s, 150 frames, SHA-256 the same on both sides, decoded with no errors. `list_runtimes` empty. |
| Time | 3.4 minutes in all. The GPU was rented for under 3 minutes. |

The agent listed nine places where the text was still unclear, none of which stopped it: which folder the commands run from, shell lines given for a tool that runs Python, a helper that hid errors and exit codes, no commands for checking the film, whether the smoke test replaces step 4, the GPU order for the test, colour tags missing from the test's encode, when the runtime's clock starts, and how long to wait between checks. Each is answered in the text now. Checking the seventh showed a fault in the encode command itself, described below.

## Run 5, 4 Dec 2026: the first run again, after those nine answers

The smoke test as four calls on the runtime, with the corrected encode line.

| | |
|---|---|
| Getting a GPU | One request. T4 standard, granted in about 5 s. |
| Render and encode | 150 frames at 1280x720 in 8.0 s on `Tesla T4/PCIe/SSE2`, then `h264_nvenc`. Both jobs ended with exit code 0. No call was refused. |
| Checks | Film: 5.000 s, 150 frames, SHA-256 the same on both sides, decoded with no errors, all four colour tags written. Measured against its own frames, it was written with the BT.709 matrix. `list_runtimes` empty. |
| Time | 2.5 minutes in all. The runtime existed for about 100 seconds. |

The agent listed five small gaps, none of which stopped it: whether the test still wants an estimate of the runtime's end, which session and call ids to use, how to wait before a check when the client blocks waiting, where the grant time comes from, and what to do when all three small GPUs are refused. Each is answered in the text now.

## Runs 6 and 7, 4 Dec 2026: the same request twice more

| | |
|---|---|
| Run 6 | Passed in 2.2 minutes, on a T4 standard granted on the first request. 150 frames in 9.2 s, both jobs with exit code 0, no call refused. The film was the same file as run 5's, byte for byte: the same SHA-256. |
| Run 7 | Did not pass, and showed a failure the skill did not yet name. A T4 standard was granted on the first request, and then every upload failed with `SSL: WRONG_VERSION_NUMBER`. The agent found the cause: a web filter on the test network answered in place of that runtime's address and redirected to a warning page. `execute_code` still worked. The agent did not go around the filter, deleted the runtime and reported, 2.1 minutes after the request. |

What run 7 changed: the reference has a row for this failure, and the file helper names the address it could not reach and says that a TLS error on every command points to a filter. A stand-in that answers a TLS greeting with a plain redirect reproduces it in the tests. The next runtime's address, four minutes later on the same network, was reached.

## Run 8, 4 Dec 2026: the closing run

| | |
|---|---|
| Result | Passed in 2.1 minutes, on a T4 standard granted on the first request. 150 frames, both jobs with exit code 0, no call refused, the same film as runs 5 and 6 byte for byte, `list_runtimes` empty. Running the file helper left nothing behind in the skill's folder. |
| What it still found | Four points of wording, none of which stopped it. The largest: the skill said the agent handles no token, and that is true of the file helper only. Google's own results for `create_runtime`, `get_runtime` and `list_runtimes` carry the runtime's token into the conversation. The skill, the README and SECURITY.md now say exactly that. |

## Run 9, 4 Dec 2026: an A100, and a runtime the agent was given

Gemini 4 Neon in Antigravity again, with the skill folder and the name of a runtime that already existed: an A100 standard that a script had been granted on its fourth request, after the G4, the H100 and the A100 high-memory were refused once each. The agent was told to use it and not to delete it. The machine's Google sign-in had ended by then, so the file helper could not fetch tokens by itself.

| | |
|---|---|
| Hardware | NVIDIA A100-SXM4-40GB, 12 CPUs, 83 GB RAM, 236 GB of free disk, in asia-southeast1. Up for 7 minutes when first read. |
| A runtime that was already there | The agent listed its sessions, found one it had not opened, chose a session and folders of its own, and left the other alone. |
| The file helper without a sign-in | `--runtime` answered in under a second that the sign-in had ended, and named the other way. The agent saved the result of `get_runtime` to a file in the temporary folder, used `--from` for every transfer, and deleted the file at the end. |
| Smoke test | 150 frames at 1280x720 in 8.2 s on `NVIDIA A100-SXM4-40GB/PCIe/SSE2`. A one-second `h264_nvenc` test failed, `OpenEncodeSessionEx failed: unsupported device`, as the reference says of this GPU, so the film was encoded with `libx264`. |
| A longer job | 900 frames at 1920x1080 in 115.5 s. 313 frames came home while it rendered. `libx264` encoded the film at 58 frames a second. |
| Calls | 12 `execute_code` calls in 12 minutes, never more than 3 in a minute, none refused. |
| Transfers from the other side of the Pacific | 328 MB of frames in 233 s. Small things were slow out of proportion: two 6 KB uploads took 57 and 21 s, and a folder of 14 small files took 86 s to come home. |
| Checks | Both films: the right frame count and length, SHA-256 the same on both sides, decoded with no errors, all four colour tags, written with the BT.709 matrix. All 1,050 frames open at the right size. The runtime was left running, as the person had asked. |

What this run changed in the skill: the reference gives the `libx264` options to put in place of the `h264_nvenc` ones, and a one-second encoder test that needs no frames; the smoke test says which call to change on a GPU without an encoder, before the calls and not after them; its check line prints the colour tags too; the smoke renderer's options are listed; step 1 points to the rule for sessions on a runtime that was already there; and the reference says that small files are slow from far away.

## Run 10, 4 Dec 2026: a release check by an agent that had seen none of it

Gemini 4 Neon in Antigravity, given a copy of the whole repository and what it promises a stranger, and nothing else. It read the documents as a stranger would, ran the repository's own checks, made one first run on a small GPU, and searched every file for private details. Another runtime existed on the account, and it was told to leave that one alone.

| | |
|---|---|
| The repository's checks | The structure check passed. The offline tests passed, 35 and 31 of them at the time, and the job tests were skipped on Windows, as they should be. |
| Getting a GPU | T4 standard on the first request, 31 seconds after the first call. |
| The file helper without a sign-in | The machine's Google sign-in had ended. `--runtime` said so in about two seconds and named the other way, and the agent used `--from` with a file in a temporary folder. |
| Smoke test | `RENDERER: Tesla T4/PCIe/SSE2`. 150 frames drawn in 8.8 s. Both jobs ended with exit code 0. |
| Checks on the local machine | 150 frames. The film: 5.000 s, 150 frames, SHA-256 the same on both sides, four colour tags, decoded from start to end with no errors. |
| Shutdown | Session closed, the token file deleted, the runtime's name compared with its notes before it was deleted. The other runtime was untouched. |
| Time | 5 minutes 50 seconds from the first call to the last. The runtime existed for 5 minutes 10 seconds. |
| Private details | No email address, token, project id, runtime name or home-folder path in any file, and no person's name other than the author's. |

It reported twelve findings. What they changed:

- `connect.md` now says where a Google Cloud project comes from, and that `gcloud` itself has to be signed in before it can switch the API on. The command as it stood answered "You do not currently have an active account selected" on a fresh install.
- The root documents say which folder is the skill's folder, and name the scripts by their full path.
- The job script reads a job's exit code a second time when the job has just ended. Before, a status check at that moment could report a finished job as "stopped without an exit code". It also no longer leaves an empty entry in the library path. Each has a test.
- The first-run request in the README answers all four questions of step 1, so an agent has nothing to ask.
- When every small GPU is refused, the smoke test now follows step 2. Its last call no longer asks for the checksum of a film that is not yet written.
- `SKILL.md` points to the reference's section on Blender, and the structure check now fails when the reference has a section that nothing points to.
- Both helpers find the Google Cloud project in the same places and name the same repair.
- A download that a network filter answers says so at once. Before, it retried for twenty seconds and reported a failed download.
- The smoke renderer's `--help` works on a machine without its libraries.

After those changes, outside any agent run: the structure check passed, and so did 36 tests of the file helper and 31 of the connection helper. The job script's 15 tests passed on a Colab CPU runtime, with its files carried there and back by the file helper under `--runtime`, on the machine's own sign-in, which had been made again by then. Each deliberate breakage was caught by a test: 27 of the file helper, 23 of the connection helper and 19 of the job script. `--check` printed a working connection, and the smoke renderer drew its frames on a local GPU.

## Run 11, 4 Dec 2026: the first run on the answered text

Gemini 4 Neon in Antigravity, with the skill folder alone and the request from the README, word for word. The machine's own Google sign-in worked again by then.

| | |
|---|---|
| Getting a GPU | T4 standard on the first request, 35 seconds after the first call. |
| The file helper | `--runtime` for every transfer: two uploads and two syncs, each a plain success. No token file was made. |
| Smoke test | Four `execute_code` calls, none refused. Every check in the "good run" paragraph passed: the renderer line, 150 frames, both jobs with exit code 0, the film at 5.000 s with the same SHA-256 on both sides and all four colour tags, and a clean decode. |
| Shutdown | The runtime's name compared with the notes, then deleted. The other runtime on the account was untouched. |
| Time | 6 minutes 24 seconds from the first call to the last. The runtime existed for a little under 6 minutes. |

Nothing failed. It raised three points about wording, and each is answered: the smoke test now sends the agent to "Files" and "Errors" when a line does not succeed; when every small GPU is refused it waits a minute and goes round again within the time the person gave, where step 2's ten-minute rounds would have allowed one; and the reference says that a job started with `--nvidia-gl` keeps one more file in its folder.

## A cold read, 4 Dec 2026

After the repository was public, GPT-6.2 Astra read its pages without running anything, as an engineer, a hiring manager and a skeptic would. Three of its findings changed the text. Step 7 now says that the person's time limit comes before the rule of keeping a runtime with finished work stuck on it; the two had disagreed. The connection guide warns that the sign-in replaces an existing one before it gives the command, where it used to warn afterwards. And the README now says itself that a runtime's token reaches the agent's conversation, leads its account of the tests with what the runs showed, and gives each client's clock for the first-run times.

## Checks made outside the agent runs, 4 Dec 2026

| | |
|---|---|
| Colour | Thirty frames of ten flat colours, encoded on a T4 with the runtime's `ffmpeg` 6.1.1. With colour tags alone, as the reference then had it, the film was tagged BT.709 and written with the BT.601 matrix: read back as BT.709, pure green was 39 steps of 255 too dark and pure red gained 24 steps of green. With the matrix named to the scaler, every colour came back within 2 steps. The same with `libx264`. The films from runs 3 and 4, measured against their own frames, were written with the BT.601 matrix too. A newer `ffmpeg`, 9.0.2 on another machine, converted correctly with tags alone and left two of the four tags out. The reference and the smoke test now convert and tag in one filter chain, which gave the right values and all four tags on both versions. |
| The job script | Its tests, 12 at the time, need Linux, so they were run on a Colab CPU runtime, uploaded and started through the file helper and the job script themselves: all passed. They found one fault first: options placed after the job's name were taken as part of the command. Fixed, with a test. |
| The connection helper | `--check` printed a working connection, and Claude Code listed the GPU options through it. Google's server keeps no session, answers in whichever MCP revision it is asked for, and accepts the revision header. |
| Call limits | On a runtime with nothing else calling, seven `execute_code` calls were answered back to back and the eighth was refused. Asked every five seconds after that, calls were refused until the minute was over, then seven more were answered, three minutes running. Twelve uploads through the file helper back to back, and forty `get_runtime` calls in six seconds, were all answered. The connection helper first turned the refusal into an error message of its own; it now passes Google's answer through, with a test. |
| Why GPUs are refused | 31 requests in 12 minutes by two routes. A refusal meant that no machine was free at that moment: the same request was refused and granted within a minute, an L4 came on 5 of 10 requests and an A100 on 2 of 4. Deleting a GPU did not bar the next, and one GPU did not block a second. |

## What these runs did not show

- The G4, the H100 and the high-memory shapes, which were refused every time they were asked for on 3 and 4 Dec 2026, when Colab was short of machines. The same account had a G4 on 29 Nov 2026 and an A100 high-memory on 27 Nov 2026, in film work before this version.
- A job of hours. These runs were short on purpose. The long case comes from film work before this version: a film made on an A100 over most of a day on 3 and 4 Dec 2026, which the [README](../README.md) describes. Run 3 made the smoke test on an L4 and run 9 two jobs on an A100; the other runs were on T4s. The other facts about the L4 and A100 in `REFERENCE.md` come from that earlier work and carry their dates.
- The service's own 600-second cutoff and reattaching to a call, because the client gave up first.
- A runtime reaching the end of its life, the free plan, and any client other than the two named above.
- A first run by a person who has never set up the Google sign-in. The sign-in for runs 3 to 8 was made once by hand, as [connect.md](connect.md) describes, and the agents started from there.
- Making a Google Cloud project and switching the API on. The project used here had both already.
- The very last wording in an agent's hands. Run 11 used the text as it stood before its own three points were answered. Those answers are three sentences in the reference.
