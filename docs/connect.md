# Connecting your agent to Colab

See the [installation and recovery guide](operations.md) first. Merge only the selected entry into existing configuration. Do not replace credentials or unrelated servers.

There are two ways to connect an AI agent harness to Google Colab:

1. **Route A — Hosted Colab MCP (`colab_mcp_bridge.py`)**: talks directly to `https://colaboratory.googleapis.com/mcp` using a `gcloud` sign-in and a Google Cloud project. Supports full headless runtime creation, deletion, and direct file transfer via `colab_files.py`.
2. **Route B — Browser Notebook MCP (`googlecolab/colab-mcp`)**: bridges your local agent to a Colab tab open in Chrome or Edge using `uvx`. Requires no Google Cloud project or `gcloud` CLI.

---

## Route B: Browser Notebook MCP (`googlecolab/colab-mcp`)

1. Install [`uv`](https://docs.astral.sh/uv/) (e.g. `brew install uv` on macOS or `pip install uv`).
2. Add `colab-mcp` to your client's MCP config (on macOS GUI apps, prefer the full `uvx` path such as `/opt/homebrew/bin/uvx`):
   - **Claude Code (`~/.claude.json`)**, **WorkBuddy (`~/.workbuddy/mcp.json`)**, **Antigravity (`~/.gemini/config/mcp_config.json`)**:
     ```json
     {
       "mcpServers": {
         "colab-mcp": {
           "command": "/opt/homebrew/bin/uvx",
           "args": ["git+https://github.com/googlecolab/colab-mcp"],
           "timeout": 30000
         }
       }
     }
     ```
   - **Codex (`~/.codex/config.toml`)**:
     ```toml
     [mcp_servers.colab-mcp]
     command = "/opt/homebrew/bin/uvx"
     args = ["git+https://github.com/googlecolab/colab-mcp"]
     startup_timeout_sec = 60
     ```
   - **DeepSeek Harness (`~/.dsh/profiles/desktop/cordis.patch.yml` / `web/cordis.patch.yml`)**:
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
3. The [external server](https://github.com/googlecolab/colab-mcp) requires a local client supporting notifications/tools/list_changed. Sign into the intended Google account in Chrome or Edge and verify WebSocket access within your network policy.
4. Reload your agent client. Confirm the account and permission for a fresh test notebook. If already connected, verify the target before reading or changing cells. Otherwise calling `open_colab_browser_connection` opens a bridged notebook tab and unlocks `get_cells`, `add_code_cell`, `update_cell`, and `run_code_cell`. Keep one active notebook tab and switch GPU/CPU in place.

---

## Route A: Hosted Colab MCP (`colab_mcp_bridge.py`)

Google's hosted Colab MCP server needs a Google sign-in, and most agent clients cannot do that sign-in by themselves. `colab_mcp_bridge.py` does it for them. It comes with the skill, in its `scripts` folder. Your agent client starts the bridge as a local MCP server, and the bridge passes every message on to Google with your sign-in attached and kept fresh.

"The skill's folder" below is the folder that holds `SKILL.md`: [skills/colab-gpu](../skills/colab-gpu) in this repository, or the place you installed it to, such as `~/.claude/skills/colab-gpu`.

It is one file of standard-library Python. It stores nothing: the sign-in is made and kept by Google's own `gcloud` tool. The skill's file helper uses the same sign-in, so your agent never has to copy a token.

## What you need

- **Python 3.9 or newer.**
- **The Google Cloud CLI**, `gcloud`: [install it](https://cloud.google.com/sdk/docs/install).
- **A Google Cloud project** of yours with the Colab API switched on. `YOUR_PROJECT_ID` below is the project's id, which the [Google Cloud console](https://console.cloud.google.com/) shows in its project picker. If you have no project, make one there: Google's guide is [Creating and managing projects](https://cloud.google.com/resource-manager/docs/creating-managing-projects). Then sign the `gcloud` tool in and switch the API on:

  ```bash
  gcloud auth login
  gcloud services enable colaboratory.googleapis.com --project YOUR_PROJECT_ID
  ```

  `gcloud auth login` is a different sign-in from the one in step 1. It signs in the `gcloud` tool itself, which the second command needs: without it, that command answers "You do not currently have an active account selected" (observed 4 Dec 2026). The sign-in in step 1 is the one programs use, this helper among them.

  The project used for testing existed already, with the API on and billing switched off, so making a project was not part of the tests. GPU time is paid from your Colab compute units, not from the project.

## 1. Sign in, once

Before you run this: it replaces any application-default sign-in that `gcloud` already holds on your machine with one for the account you choose now, carrying the four permissions below. A tool that relied on the old one, for another account or for other permissions, will need its own sign-in again.

```bash
gcloud auth application-default login "--scopes=openid,https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/userinfo.email,https://www.googleapis.com/auth/colaboratory"
gcloud auth application-default set-quota-project YOUR_PROJECT_ID
```

Keep the quotation marks in the first command: without them PowerShell splits the list at its commas.

A browser opens. Sign in with the Google account that has your Colab compute units. On a machine without a browser, add `--no-launch-browser`. The second command saves your project beside the sign-in, so nothing else has to be told which project to use.

This is the sign-in that Google's own Colab command-line tool tells its users to make. The last of the four permissions is the Colab one. Without it every call is refused.

## 2. Check it

From the skill's folder:

```bash
python scripts/colab_mcp_bridge.py --check
```

On macOS and Linux the command is usually `python3`. A working connection prints a line like this, and creates and costs nothing:

```text
CONNECTED: 10 tools, 7 GPU options listed for this account. 4 marked eligible; no runtime allocated by this check.
```

| It prints | What to do |
|---|---|
| `no Google sign-in found` | Run the sign-in command in step 1. |
| `insufficient authentication scopes` | The sign-in was made without the Colab permission. Run the first command in step 1 again, with all four scopes. |
| `name your Google Cloud project` | Run the second command in step 1, or pass `--project YOUR_PROJECT_ID`. |
| `requires a quota project`, `has not been used in project`, or `Project ... not found` | Use a project of your own, and enable the API in it as shown above. |
| `has ended or was withdrawn` | Run the sign-in command in step 1 again. |

Counts above are illustrative. Zero eligible GPU rows means no confirmed eligible GPU in the response. Missing list_runtime_specs or an unrecognized response requires checking the endpoint and protocol version.

For Codex use a separate entry with absolute paths.

```toml
[mcp_servers.colab-hosted]
command = "/absolute/path/to/python3"
args = ["/absolute/path/to/colab-gpu/scripts/colab_mcp_bridge.py"]
```

## 3. Add it to your agent client

Register it as a local MCP server, the kind a client starts as a command. Most clients take an entry of this shape:

```json
{
  "mcpServers": {
    "colab": {
      "command": "python",
      "args": ["/absolute/path/to/colab-gpu/scripts/colab_mcp_bridge.py"]
    }
  }
}
```

The path is the skill's folder, then `scripts/colab_mcp_bridge.py`. Use the Python that passed the check in step 2, by its full path if `python` means something else to your client.

The bridge also takes `--project YOUR_PROJECT_ID` in `args`. The skill's file helper does not see what you put there, so save the project as step 1 says, where both find it.

Then ask your agent to call `list_runtime_specs` on the Colab server and show the result. That creates nothing and costs nothing.

Tested on 4 Dec 2026 with Claude Code, which was given an entry like the one above in a file and started with `claude --mcp-config that-file.json`. Other clients that start local MCP servers should work the same way and were not tested.

## What it does with your sign-in

- It reads the sign-in file that `gcloud` saved and never writes to it. The hourly tokens it makes from that file are kept in memory only.
- It sends them to two addresses and no other: Google's sign-in service, to renew a token, and `colaboratory.googleapis.com`. It follows no redirect, and neither address can be changed to another machine.
- Everything it prints, to your agent or to the error channel, has those tokens and the saved sign-in taken out first. A runtime's own token, which Google puts in the results of `create_runtime`, `get_runtime` and `list_runtimes`, is a different thing and is passed on as Google sent it.
- It speaks the MCP revisions up to 2025-11-25. A client that asks for a newer one is answered with that one.
- It gives your agent the same access to Colab that you have, which includes creating machines that spend your compute units. The [skill](../skills/colab-gpu/SKILL.md) has the agent ask you first.

To take the access away, run `gcloud auth application-default revoke`. It ends more than this one sign-in: Google withdraws every sign-in for your account that was made through the same Google client, and `gcloud`'s application-default sign-in and Google's Colab command-line tool share one. Observed 4 Dec 2026: revoking a sign-in made for a test ended two others on the same machine, and each needed a new sign-in.

## Good to know

- **Agent clients cut long calls off.** One client stopped waiting for a call after three minutes, and every Colab tool then failed for the rest of that session (observed 4 Dec 2026). The skill keeps every call short for this reason.
- **Calls are limited per minute.** A quick run of requests for machines, or of calls that run code, was answered with "Quota exceeded for quota metric 'Create Runtime requests'" or "'Execute Code requests'" (observed 4 Dec 2026). Seven code calls were answered in each minute, and the eighth was refused until that minute was over. The bridge passes the refusal to your agent as it is, and the skill tells the agent how to work within it.
- **You may not need this.** Google's guide, [Configure MCP in an AI application](https://docs.cloud.google.com/mcp/configure-mcp-ai-application), describes clients that can use a Google sign-in directly, and a route with an OAuth client that you create yourself. Those were not tested here.
