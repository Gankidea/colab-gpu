# Contributing

`colab-gpu` is a procedure that spends someone's money on a rented machine, so it changes on evidence.

## What makes a good change

- **A fact needs a source and a date.** `REFERENCE.md` marks its statements as Google's text or as observed on a real runtime on a given day. A new fact needs the same, and a corrected fact replaces the old one.
- **A new instruction prevents a failure that happened.** Describe the failure: what the agent did, what it cost, and how the change stops it.
- **`SKILL.md` stays short.** It holds the steps and their checks. Exact calls, error texts and machine facts belong in `REFERENCE.md`, which the agent opens one section at a time.
- **Nothing tied to one client or one machine.** The skill has to work for any agent that has the Colab MCP tools.

## Checks before opening a pull request

Run these from the repository root:

```bash
python .github/scripts/check_skill.py
python tests/test_colab_files.py
python tests/test_colab_mcp_bridge.py
python tests/test_colab_job.py
```

The last one tests the script that runs on the Colab runtime. It needs Linux and is skipped elsewhere.

CI runs them on Linux, macOS and Windows for pull requests and for pushes to `main`. A change to a script needs a test that fails without it.

## Privacy

Never commit a file that holds a runtime token, and never commit credentials, account identifiers, personal data or media you do not have the right to publish.

## License

By contributing, you agree that your contributions are licensed under Apache-2.0, the license of this repository.
