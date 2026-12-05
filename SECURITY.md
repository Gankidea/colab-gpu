# Security

`colab-gpu` is a plain-text Agent Skill and four Python scripts. It has no server and no telemetry.

## What it touches

- **Your Colab account, through the Colab MCP tools your agent already has.** What that connection may do in your Google account was decided when you set it up. The skill adds nothing to it and never mounts Google Drive. It has the agent ask before it creates a runtime and before it deletes one.
- **Your Google sign-in, when you use the connection helper.** `skills/colab-gpu/scripts/colab_mcp_bridge.py` reads the sign-in that `gcloud` saved on your machine and never writes to it. It makes hourly tokens from it, keeps them in memory, and sends them only to Google's sign-in service and to `colaboratory.googleapis.com`. It follows no redirect, neither address can be changed to another machine, and those tokens and the saved sign-in are taken out of everything it prints. To take the access away, run `gcloud auth application-default revoke`, which also ends every other sign-in for your account made through the same Google client ([docs/connect.md](docs/connect.md) says what was observed).
- **A runtime token.** The Colab MCP tools `create_runtime`, `get_runtime` and `list_runtimes` each return an address and a token for a runtime. The token lasts about an hour, and anyone who holds it can reach that runtime, including its files, until it expires. Google puts it in those results, so it reaches your agent's conversation, and the connection helper passes it on as Google sent it. The skill has the agent keep it out of its notes. Leave such results, and transcripts that hold them, out of anything you share while a runtime is alive.
- **`skills/colab-gpu/scripts/colab_files.py`** fetches that token itself when it is given a runtime's name, using the same sign-in, so the agent never has to copy one or save one to a file. It sends the token to the runtime's address and nowhere else. It refuses a redirect to any other address, accepts plain `http` only for an address on the same machine, which its tests use, and reads the token from a file or the environment so that it does not appear on a command line.

Code that your agent runs on the runtime runs on a rented machine that is wiped when the runtime ends. Keep secrets, credentials and personal data off it, as you would with any machine you do not own.

## Reporting a vulnerability

Report security issues privately through GitHub's private vulnerability reporting on this repository (the Security tab, "Report a vulnerability"), rather than in a public issue. If private reporting is unavailable, open an issue asking for a private contact without disclosing details.
