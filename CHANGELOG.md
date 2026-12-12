# Changelog

## [Unreleased]

- Fork changes include verified installation and recovery, dual MCP onboarding, transfer integrity, job ownership checks and offline first-run tests.

## Upstream baseline

- Initial `colab-gpu` Agent Skill, in `skills/colab-gpu`: `SKILL.md`, `REFERENCE.md` and four scripts in `scripts`.
- Seven steps for renting and using one Colab GPU from an agent on the person's own machine: consent, getting the best GPU available, staging the job, proving the GPU does the work, detached jobs, bringing work home, and finishing.
- `colab_files.py`: upload, download and sync outside the chat. Downloads continue after a dropped connection within one run, uploads go in pieces and are checked against the size the service reports, and an expired runtime token gives exit code 3.
- `colab_mcp_bridge.py`: a local MCP server that passes an agent's messages to Google's hosted Colab server with the person's own `gcloud` sign-in, renewed hourly, and a `--check` that tests the connection.
- `colab_job.py`: runs long work on the runtime as jobs that outlive the call, each with a log and an exit code. A job that exists is never started twice.
- `colab_files.py --runtime`: the file helper fetches the runtime's address and token itself with that sign-in, and replaces a token that expires.
- `smoke_render.py`, a small job for proving a new setup, with the exact commands in `REFERENCE.md`: smallest GPU first, a few minutes end to end.
- The encode line converts and tags colour in one filter chain, after a measurement showed that tags alone left the film's colours shifted.
- Offline tests of both helpers, tests of the job script for Linux, and automated structure and hygiene checks.
