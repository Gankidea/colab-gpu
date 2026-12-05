---
name: colab-gpu
description: Rent and run a Google Colab GPU through the Colab MCP, from an agent on the person's own machine. Use when a film, render or other heavy job needs a stronger GPU than this machine has and the Colab MCP tools (`create_runtime`, `execute_code`) are available.
license: Apache-2.0
---

# Colab GPU

You work on the person's machine. The GPU comes with a rented Colab **runtime**: a Linux machine that costs the person compute units while it exists and is wiped when it ends. So the source lives here, the runtime is scratch, and finished work comes home as it lands. However the job goes, end with step 7: a runtime left behind keeps spending. If the Colab tools stop answering, tell the person at once: the runtime's name, that it is still spending, and that a new session can finish from your notes.

Keep a **notes file**, `colab-notes.md` in the project folder, from the first call, and write each thing down before you act on it: the runtimes that already existed, each `create_runtime` request you send, the runtime you created, when it was granted and when it ends, each session you open, each job with its command and state, what is still to do and with which settings, where output goes on this machine, and what is already home. Keep every line current. Notes hold names, never tokens. After any restart, read the notes, then check the runtime's sessions and each job's state, before you start anything.

`REFERENCE.md`, beside this file, holds the exact calls, the error meanings and tested facts about these machines. Open the section a step names when you reach that step. To prove a new setup before a real job, run the smoke test (`REFERENCE.md`, "Smoke test").

## 1. Before you spend

Call `list_runtimes` and write down the names. A runtime that is already there may be running the person's other work: use it only when they say so, keep to a session and a folder of your own on it (`REFERENCE.md`, "Sessions"), and leave deleting it to them.

Otherwise call `list_runtime_specs` and note which accelerators are marked eligible. Creating a runtime spends the person's compute units, so ask them once: which accelerators you may try, how long to keep trying for a top one, the longest the runtime may run, and whether to delete it when the job ends, including if it fails (`REFERENCE.md`, "Accelerators", has observed costs). A standing yes from them covers it.

Done when you have a runtime they told you to use, or their answer and the list of eligible accelerators.

## 2. Get the best GPU available now

Skip this step when the person gave you a runtime to use.

Among the accelerators the person allowed, the order is G4, H100, A100, L4, T4, and within one accelerator the high-memory shape first. Make one `create_runtime` call at a time, each with a new UUID as its `requestId`, and write the request in your notes before you send it (`REFERENCE.md`, "Calls").

Capacity changes by the minute. `FAILED_PRECONDITION` ("Precondition check failed") means that one is refused right now: go on to the next. Go round the accelerators above L4 for the time the person agreed, counted from your first request, then take the best of what is left. When they named no time, let the job decide: ten minutes for a render that will run for hours, none for a job of minutes, because a hunt should cost less than the stronger GPU saves. A refusal usually means that no machine is free at that moment, and one can be free a minute later (`REFERENCE.md`, "Accelerators"). When every one is refused, tell the person, and say that it can also mean no compute units left or too many runtimes. Then go round the whole list every ten minutes, for an hour unless they say otherwise.

If a call times out or its reply is lost, repeat it unchanged, with the same `requestId`: that waits for the runtime already being made. When ten minutes of that bring no answer, call `list_runtimes` and tell the person what you see. Hold one GPU at a time. The time the runtime may run counts from when it is granted.

Done when `list_runtimes` shows the runtime you created and your notes name it.

## 3. Put the job on the runtime

Choose one session name, such as `film`, and send your `execute_code` calls to it, or to a second named session while the first is busy (`REFERENCE.md`, "Sessions").

Files travel outside the chat, with `scripts/colab_files.py` beside this file. Run it from the project folder, by its full path: `python <this skill's folder>/scripts/colab_files.py --runtime <the runtime's name> put`, `get` or `sync` (`REFERENCE.md`, "Files"). It fetches the runtime's address and token by itself, so you never copy a token. Where it says this machine has no Google sign-in it can use, take the other way it names.

Upload the job's source, and with it `scripts/colab_job.py`, which step 5 uses. Edit source on this machine and upload it again, so the copy here is always the newest. Install what the job needs on the runtime and write the versions in your notes (`REFERENCE.md`, "Blender", when a shot needs it).

Done when a listing shows the job's source on the runtime.

## 4. Prove the GPU does the work

- Read the GPU's name and memory, the CPU count, RAM, free disk and uptime, and estimate when the runtime ends (`REFERENCE.md`, "Lifetime").
- Make your renderer print the device it draws on. Headless OpenGL starts on the CPU until you set it up (`REFERENCE.md`, "OpenGL on the GPU").
- Draw one real frame of this job at delivery size and time it.
- Encode a one-second test with the encoder you plan to use (`REFERENCE.md`, "Encoders").
- Check that this machine has room for what will come home.

Done when a real frame has been drawn on the GPU and encoded, you know how long a frame takes, and the estimated end time is in your notes.

## 5. Run work so a dropped call costs nothing

Keep every call to `execute_code` short. The service cuts a call off after 600 seconds while its code keeps running, and your own client may stop waiting much sooner: one client gave up after three minutes and then lost the Colab tools for the rest of the session, with the runtime still spending (`REFERENCE.md`, "Errors"). The tool's own text advises waiting on one long call and reattaching to it. This skill does not, for that reason. Anything that can take more than a minute runs as a **job**: a render, an encode, a large install or download.

Calls are also scarce: Colab answered seven `execute_code` calls a minute and refused the eighth until the minute was over, so put lines that belong together into one call, and check a job a few times a minute at most (`REFERENCE.md`, "Errors").

Run jobs with `colab_job.py` on the runtime: one short call starts a job and returns at once, and one short call reads its state and the end of its log (`REFERENCE.md`, "Jobs"). Starting a job that already exists only reports it, so a repeated start is harmless. A reply can be lost after its code has run, and repeating the call then runs the code again, so write every other call to be harmless the second time too.

Every call you send on purpose gets a new UUID as its `executionId`, a repeated check included. Only the retry of a call that was cut off or lost reuses its id: wait a few seconds and send it unchanged.

Render so the job can resume: one output file per frame, written under a temporary name such as `f00010.tmp.png` and renamed when complete; skip the frames that exist; give each version of a shot its own folder so a changed shot is drawn again. Encode the film the same way, under a temporary name first. `colab_files.py sync` leaves such names on the runtime.

Done when the job is running and a fresh call shows its state and the end of its log.

## 6. Bring work home as it lands

Each time you check on a job, sync what it has finished to this machine: frames, cuts and logs. Until you do, the runtime's disk holds the only copy.

The end time from step 4 is an estimate, and an idle runtime can be taken back sooner. Start a render only when it can finish and reach this machine inside the time the person allowed and an hour before the runtime's estimated end. Count the sync in, and time the first one: bringing work home from a far-away runtime can take longer than drawing it.

If the runtime is gone (`NOT_FOUND`, and `list_runtimes` no longer shows it), what was on it is lost. Return to step 2, put the job on the new runtime, render only the frames that are not home, and encode where all the frames are together.

Done when everything needed to finish the job without this runtime is on this machine, and the notes file would let a fresh agent carry on without asking.

## 7. Finish

Do this step however the job ended: finished, failed or called off. Do each part of it even when an earlier part failed, and say what failed.

Stop your jobs and sync what they finished. Check the delivered files on this machine: count the frames, and for the film compare its SHA-256 with the one on the runtime and decode it from start to end. Close your sessions with `delete_session`, and delete any file you made that holds a token.

Delete the runtime when you created it and the person agreed to that, in step 1 or now, because deletion cannot be undone. One case is different: when finished work is still only on the runtime and you cannot bring it home, keep the runtime and tell the person at once what is stuck on it. Their limit still comes first: keep it no longer than the longest run they allowed in step 1, then delete it and say what was lost. Then call `list_runtimes` and tell the person what is still running: for a runtime of yours, its name, what is still on it, that it is spending and when it will end.

Done when `list_runtimes` no longer shows your runtime, or the person knows its name and that it is still spending.
