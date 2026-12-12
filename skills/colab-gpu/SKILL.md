---
name: colab-gpu
description: Rent and run a Google Colab GPU from any agent harness through either Google's hosted Colab MCP (`create_runtime`, `execute_code`) or the official browser notebook Colab MCP (`open_colab_browser_connection`, `run_code_cell`). Use when ML training, inference, LoRA fine-tuning, rendering, video encoding, or batch GPU compute needs stronger CUDA hardware than the local machine has.
license: Apache-2.0
---

# Colab GPU

You work on the person's machine. The GPU comes with a rented Colab **runtime**: a Linux machine that costs compute units while it exists and is wiped when it ends. Keep authoritative source and final outputs on this machine (or Google Drive in browser mode), treat the runtime as scratch, and always finish cleanly so a left-behind runtime does not keep spending. If the Colab tools stop answering, tell the person at once: the runtime's name or tab, that it may still be spending, and that a new session can continue from your notes.

Keep a **notes file**, `colab-notes.md` in the project folder, from the first call, and write each fact down before you act on it: active mode (`hosted` or `browser`), runtimes or notebook sessions that already existed, each `create_runtime` request and granted runtime name, start/expiry estimates, each session or cell id, each job with its command and state, local output paths, and what is already home. Keep every line current. Notes hold names, never tokens. After any restart, read the notes, then check active sessions and job states before starting anything new.

`REFERENCE.md`, beside this file, holds exact calls, error meanings, browser-mode rules, harness setup, and tested facts. Open the section a step names when you reach that step. To prove a hosted setup before a real job, run the smoke test (`REFERENCE.md`, "Smoke test"). On macOS and Linux, replace `python` with `python3` in local commands when `python` is absent.

## 0. Choose mode and verify harness

Verify authorization before accessing accounts, notebooks or resources. Confirm the specific target and total budget. For browser mode, stop on ambiguous tabs, verify the profile and notebook again after reconnecting, and inspect cell IDs and outputs before any replay. Only mount Drive with explicit permission.

Inspect which Colab MCP tools your current harness exposes before doing anything else:

- **Hosted Runtime Mode** (`list_runtimes`, `list_runtime_specs`, `create_runtime`, `execute_code` available): follow Steps 1 through 7.
- **Browser Notebook Mode** (`open_colab_browser_connection` or `get_cells`, `update_cell`, `run_code_cell` from `googlecolab/colab-mcp` available): follow (`REFERENCE.md`, "Browser MCP mode") for connection, account verification, single-notebook discipline, and hardware switching, while still applying Step 4 hardware verification, Step 5 detached jobs via `colab_job.py`, artifact persistence, and Step 7 cleanup.
- **No Colab MCP tools available**: stop and show the person how to connect either backend (`REFERENCE.md`, "Harness setup").

## 1. Before you spend

Call `list_runtimes` and write down the names. A runtime that is already there may be running the person's other work: use it only when they say so, keep to a session and a folder of your own on it (`REFERENCE.md`, "Sessions"), and leave deleting it to them.

Otherwise call `list_runtime_specs` and note which accelerators are marked eligible. Creating a runtime spends the person's compute units, so ask them once: which accelerators you may try, how long to keep trying for a top one, the longest the runtime may run, and whether to delete it when the job ends, including if it fails (`REFERENCE.md`, "Accelerators", has observed costs). A standing yes from them covers it.

Done when you have a runtime they told you to use, or their answer and the list of eligible accelerators.

## 2. Get the best GPU available now

Skip this step when the person gave you a runtime to use.

Among the accelerators the person allowed, the order is G4, H100, A100, L4, T4, and within one accelerator the high-memory shape first (for general ML/LLM work where budget matters, T4 is best for quick debugging and L4 for 7B-14B BF16 inference or LoRA before escalating to A100+). Make one `create_runtime` call at a time, each with a new UUID as its `requestId`, and write the request in your notes before you send it (`REFERENCE.md`, "Calls").

Capacity changes by the minute. `FAILED_PRECONDITION` ("Precondition check failed") means that one is refused right now: go on to the next. Go round the accelerators above L4 for the time the person agreed, counted from your first request, then take the best of what is left. When they named no time, let the job decide: ten minutes for a run that will take hours, none for a job of minutes, because a hunt should cost less than the stronger GPU saves. A refusal usually means that no machine is free at that moment, and one can be free a minute later (`REFERENCE.md`, "Accelerators"). When every one is refused, tell the person, and say that it can also mean no compute units left or too many runtimes. Then go round the whole list every ten minutes, only within the approved time, budget and attempt count. Stop if any limit is unclear.

If a call times out or its reply is lost, check `list_runtimes` first. If safe, retry once with the same `requestId`: that waits for the runtime already being made. When ten minutes of that bring no answer, call `list_runtimes` and tell the person what you see. Hold one GPU at a time. The time the runtime may run counts from when it is granted.

Done when `list_runtimes` shows the runtime you created and your notes name it.

## 3. Put the job on the runtime

Choose one session name, such as `work` or `film`, and send your `execute_code` calls to it, or to a second named session while the first is busy (`REFERENCE.md`, "Sessions").

Files travel outside the chat, with `scripts/colab_files.py` beside this file. Run it from the project folder, by its full path: `python3 <this skill's folder>/scripts/colab_files.py --runtime <the runtime's name> put`, `get` or `sync` (`REFERENCE.md`, "Files"). It fetches the runtime's address and token by itself, so you never copy a token. Where it says this machine has no Google sign-in it can use, take the other way it names.

Upload the job's source, and with it `scripts/colab_job.py`, which step 5 uses. Edit source on this machine and upload it again, so the copy here is always the newest. Install what the job needs on the runtime and write the versions in your notes (`REFERENCE.md`, "Blender", when a shot needs it).

Done when a listing shows the job's source on the runtime.

## 4. Prove the GPU does the work

Always verify actual runtime allocation before running heavy jobs — never assume UI state or requested specs succeeded:

- Check `nvidia-smi`, `COLAB_IMAGE_TYPE`, `COLAB_GPU`, CPU count (`nproc`), RAM (`free -h`), free disk (`df -h`), and uptime, and estimate when the runtime ends (`REFERENCE.md`, "Lifetime").
- For PyTorch / ML workloads, verify `torch.cuda.is_available()`, device name, VRAM, and dtype/BF16 support.
- For OpenGL / rendering / video workloads: make your renderer print the device it draws on because headless OpenGL starts on the CPU (`REFERENCE.md`, "OpenGL on the GPU"), draw one real frame at delivery size and time it, and encode a one-second test with the encoder you plan to use (`REFERENCE.md`, "Encoders").
- Check that this machine (or Drive) has enough free space for what will come home.

Done when the GPU is verified on the target workload (CUDA check or rendered + encoded test frame), throughput is measured, and the estimated end time is in your notes.

## 5. Run work so a dropped call costs nothing

Keep every call to `execute_code` (or `run_code_cell`) short. The hosted service cuts a call off after 600 seconds while its code keeps running, and agent clients often time out after three minutes and lose Colab tools for the rest of the session, with the runtime still spending (`REFERENCE.md`, "Errors"). Anything that can take more than a minute runs as a detached **job**: training, evaluation, rendering, encoding, large installs, or large downloads.

Calls are also rate-limited: hosted Colab answered seven `execute_code` calls a minute and refused the eighth until the minute was over, so group related lines into one call and poll a job at most a few times a minute (`REFERENCE.md`, "Errors").

Run jobs with `colab_job.py` on the runtime: one short call starts a job and returns at once, and one short call reads its state and the end of its log (`REFERENCE.md`, "Jobs"). Starting a job that already exists only reports it, so a repeated start is harmless. A reply can be lost after its code has run, so write setup steps to be idempotent too.

In hosted mode, every call you send on purpose gets a new UUID as its `executionId`, a repeated check included. Only the retry of a call that was cut off or lost reuses its id: check job status and output first. Retry once only if safe. Never replay an uncertain write.

Make long outputs resumable: write output files or checkpoints under a temporary name (such as `f00010.tmp.png` or `ckpt.tmp.pt`) and atomically rename when complete; skip completed work on resume; give each run version its own folder. `colab_files.py sync` leaves `.tmp`, `.part`, and `.tmp.` files on the runtime.

Done when the job is running and a fresh call shows its state and the end of its log.

## 6. Bring work home as it lands

Each time you check on a job, sync finished outputs, checkpoints, and logs to this machine (or Google Drive in browser mode). Until you do, the runtime's scratch disk holds the only copy.

The end time from step 4 is an estimate, and an idle runtime can be taken back sooner. Start a long run only when it can finish and reach this machine inside the time the person allowed and an hour before the runtime's estimated end. Count the sync in, and time the first one: bringing work home from a far-away runtime can take longer than running the compute.

If the runtime is gone (`NOT_FOUND`, and `list_runtimes` no longer shows it), what was on its scratch disk is lost. Return to step 2, put the job on the new runtime, and resume from the checkpoints or frames already saved.

Done when everything needed to finish without this runtime is safely stored off the runtime, and the notes file would let a fresh agent carry on without asking.

## 7. Finish

Do this step however the job ended: finished, failed or called off. Do each part of it even when an earlier part failed, and say what failed.

Stop your jobs and sync what they finished. Verify delivered files on this machine: check counts, SHA-256 checksums, or full media decode when producing video. In hosted mode close your own sessions with `delete_session`, and delete any temporary file holding a token.

Delete the runtime when you created it and the person agreed to that, in step 1 or now, because deletion cannot be undone (in browser mode, ask the person to disconnect and delete the runtime if you cannot do it via UI/MCP). One case is different: when finished work is still only on the runtime and you cannot bring it home, keep the runtime and tell the person at once what is stuck on it. Their limit still comes first: keep it no longer than the longest run they allowed in step 1, then delete it and say what was lost. Finally call `list_runtimes` (in hosted mode) and tell the person what is still running: its name, what is still on it, that it is spending, and when it will end.

Done when no unintended runtime remains running, or the person knows its name and that it is still spending.
