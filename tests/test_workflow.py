"""First run from an empty home. Only the loopback service owns simulated resources."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

import test_colab_files as files

SOURCE = Path(__file__).resolve().parents[1] / "skills" / "colab-gpu"
CALC = "sum(i*i for i in range(101))"


class Handler(files.Handler):
    def do_POST(self):
        if self.path == "/token":
            return super().do_POST()
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers.get("Authorization") != "Bearer google-token":
            return self._send(401)
        s = self.server
        if msg["method"] == "initialize":
            result = {"protocolVersion": msg["params"]["protocolVersion"]}
        elif msg["method"] == "notifications/initialized":
            return self._send(202)
        else:
            name = msg["params"]["name"]
            args = msg["params"]["arguments"]
            if name == "list_runtimes":
                data = {"runtimes": sorted(s.active)}
            elif name == "create_runtime":
                s.active.add("runtimes/demo")
                data = {"name": "runtimes/demo"}
            elif args.get("name", args.get("runtime")) != "runtimes/demo" or "runtimes/demo" not in s.active:
                return self._send(404)
            elif name == "execute_code" and args["code"] == CALC:
                # Never evaluate incoming code.
                answer = str(sum(i*i for i in range(101)))
                s.add("content/result.txt", answer.encode())
                data = {"stdout": answer}
            elif name == "get_runtime":
                data = {"connectionInfo": {"url": s.base, "token": s.token}}
            elif name == "delete_runtime":
                s.active.remove("runtimes/demo")
                data = {}
            else:
                return self._send(400)
            result = {"structuredContent": data}
        self._send(200, json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}).encode())


class Workflow(unittest.TestCase):
    def test_install_compute_recover_and_release(self):
        with tempfile.TemporaryDirectory() as tmp, files.Service(("127.0.0.1", 0), Handler) as srv:
            srv.reset()
            srv.active = {"existing"}
            srv.base = "http://127.0.0.1:%d" % srv.server_port
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                for agent in ("codex", "claude"):
                    with self.subTest(agent=agent):
                        self.walk(Path(tmp) / agent, agent, srv)
            finally:
                srv.shutdown()

    def walk(self, home, agent, srv):
        home.mkdir()
        adc = home / "fake.json"
        env = dict(os.environ, GOOGLE_APPLICATION_CREDENTIALS=str(adc), COLAB_QUOTA_PROJECT="demo",
                   COLAB_TOKEN_URL=srv.base + "/token", COLAB_MCP_URL=srv.base + "/mcp", NO_PROXY="*", no_proxy="*")

        def run(script, *args, stdin="", expected=0):
            p = subprocess.run([sys.executable, "-B", str(script), *args], cwd=home, env=env,
                               input=stdin, capture_output=True, text=True, timeout=15)
            self.assertEqual(p.returncode, expected, p.stderr)
            return p.stdout

        installer = SOURCE / "scripts/install_skill.py"
        flags = ("--targets", agent, "--home", str(home))
        run(installer, *flags, "--dry-run")
        self.assertEqual(list(home.iterdir()), [])
        run(installer, *flags)
        run(installer, *flags, "--doctor")
        scripts = home / ("." + agent) / "skills/colab-gpu/scripts"
        bridge = scripts / "colab_mcp_bridge.py"
        self.assertIn("no Google sign-in", run(bridge, "--check", expected=1))
        adc.write_text(json.dumps(dict(type="authorized_user", client_id="test-client",
                                       client_secret="test-secret", refresh_token="test-refresh")))

        def call(tool, **arguments):
            # A new bridge on each call simulates reconnecting without an in-memory session.
            messages = [{"method": "initialize", "id": 1, "params": {"protocolVersion": "2025-06-18"}},
                        {"method": "notifications/initialized"},
                        {"id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}]
            lines = run(bridge, stdin="".join(json.dumps(dict(m, jsonrpc="2.0")) + "\n" for m in messages))
            replies = [json.loads(line) for line in lines.splitlines()]
            self.assertEqual([m["id"] for m in replies], [1, 2])
            return replies[1]["result"]["structuredContent"]

        before = call("list_runtimes")
        runtime = call("create_runtime")["name"]
        try:
            self.assertEqual(call("execute_code", runtime=runtime, code=CALC)["stdout"], "338350")
            run(scripts / "colab_files.py", "--runtime", runtime, "get", "content/result.txt", "result.txt")
            self.assertEqual(hashlib.sha256((home / "result.txt").read_bytes()).digest(),
                             hashlib.sha256(b"338350").digest())
        finally:
            call("delete_runtime", name=runtime)
        self.assertEqual(call("list_runtimes"), before)
        run(installer, *flags, "--uninstall")
        self.assertFalse(scripts.exists())
        self.assertTrue(adc.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
