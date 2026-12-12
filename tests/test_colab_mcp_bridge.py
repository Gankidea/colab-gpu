"""Offline tests of skills/colab-gpu/scripts/colab_mcp_bridge.py.

The bridge runs as a real child process, the way an agent client would start it, and talks over its standard input and
output. A stand-in on this machine plays both Google's sign-in service and the hosted Colab MCP server, following what
the real ones were seen to do on 4 Dec 2026: the server answers with whatever protocol revision it is asked for, as
plain JSON or as an event stream, 202 for notifications, 401 for a token that is not accepted, and HTTP 403 with a
JSON-RPC body for a missing project or a sign-in without the Colab permission. It can also misbehave on request, to
show what the bridge does then. Run: python tests/test_colab_mcp_bridge.py
"""
import json, os, queue, shutil, subprocess, sys, tempfile, threading, time, unittest, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BRIDGE = str(Path(__file__).resolve().parents[1] / "skills" / "colab-gpu" / "scripts" / "colab_mcp_bridge.py")
SAVED = {"type": "authorized_user", "client_id": "client-id", "client_secret": "client-s3cret", "refresh_token": "saved-sign-in"}


class Service(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def reset(self):
        self.valid, self.token_calls, self.lifetime = set(), 0, 3600
        self.token_mode = "ok"                          # ok | withdrawn | busy | echo
        self.seen = []                                  # one dict per message that reached the Colab stand-in
        self.elsewhere = 0                              # arrivals at the address a redirect points to
        self.redirect_to = None
        self.scopes_ok, self.api_enabled, self.tools_ok = True, True, True
        self.strict, self.ready = False, False          # strict: refuse requests until `initialized` has arrived
        self.slow_401 = 0.0
        self.gate = threading.Event()
        self.full, self.cancelled = threading.Event(), threading.Event()
        self.hold_slow = False
        self.tools = [{"name": "list_runtime_specs"}, {"name": "execute_code"}]
        self.specs = {"structuredContent": {"runtimeSpecs": [{"key": {"variant": "VARIANT_GPU", "accelerator": "T4"}}]}}
        self.revision = None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", ctype="application/json", extra=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        for k, v in extra:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _stream(self, chunks):
        """An event stream written piece by piece. A callable among the pieces is run when its turn comes."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for c in chunks:
            if callable(c):
                c()
            else:
                self.wfile.write(c if isinstance(c, bytes) else ("event: message\ndata: %s\n\n" % json.dumps(c)).encode())
                self.wfile.flush()

    def do_GET(self):
        self.server.elsewhere += 1
        self._send(405)

    def do_POST(self):
        s = self.server
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path.startswith("http://"):
            return self._send(403, b"test request reached the proxy")
        if self.path == "/token":
            form = urllib.parse.parse_qs(raw.decode())
            s.token_calls += 1
            if s.token_mode == "busy":
                return self._send(503, b'{"error": "backend busy"}')
            if s.token_mode == "echo":
                return self._send(400, json.dumps({"error": "invalid_client", "you_sent": form}).encode())
            if s.token_mode == "withdrawn" or form.get("refresh_token") != ["saved-sign-in"]:
                return self._send(400, b'{"error": "invalid_grant", "error_description": "Token has been expired or revoked."}')
            token = "tok-%d" % s.token_calls
            s.valid.add(token)
            return self._send(200, json.dumps({"access_token": token, "expires_in": s.lifetime, "token_type": "Bearer"}).encode())
        if self.path == "/drop":
            self.close_connection = True  # disconnect before any HTTP response
            return
        if self.path == "/elsewhere":
            s.elsewhere += 1
            return self._send(200, b"{}")
        if self.path == "/moved":
            return self._send(302, extra=[("Location", s.redirect_to)])
        msg = json.loads(raw)
        auth = self.headers.get("Authorization", "")
        first = msg[0] if isinstance(msg, list) else msg
        s.seen.append({"method": first.get("method"), "auth": auth, "project": self.headers.get("x-goog-user-project"),
                       "session": self.headers.get("Mcp-Session-Id"), "revision": self.headers.get("MCP-Protocol-Version"),
                       "asked": (first.get("params") or {}).get("protocolVersion"), "when": time.time(),
                       "name": (first.get("params") or {}).get("name") if isinstance(first.get("params"), dict) else None})
        if auth[7:] not in s.valid:
            time.sleep(s.slow_401)
            return self._send(401, b'{"error": {"code": 401, "status": "UNAUTHENTICATED"}}')
        if isinstance(msg, list):
            if any((m.get("params") or {}).get("name") == "broken" for m in msg):
                return self._send(503, b"busy", "text/plain")
            return self._send(200, json.dumps([{"jsonrpc": "2.0", "id": m["id"], "result": {"n": m["id"]}} for m in msg if "id" in m]).encode())
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        ok = lambda result: {"jsonrpc": "2.0", "id": mid, "result": result}
        refused = lambda text: json.dumps(ok({"content": [{"type": "text", "text": text}], "isError": True})).encode()
        if method == "initialize":
            if not s.api_enabled:
                return self._send(403, json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": 403, "message":
                                  "Colab API has not been used in project 1 before or it is disabled. SERVICE_DISABLED"}}).encode())
            return self._send(200, json.dumps(ok({"protocolVersion": s.revision if s.revision is not None else params.get("protocolVersion"), "serverInfo": {"name": "stand-in"}})).encode(),
                              extra=[("Mcp-Session-Id", "sess-1")])
        if method == "notifications/initialized":
            time.sleep(0.3)
            s.ready = True
            return self._send(202)
        if method == "notifications/cancelled":
            s.cancelled.set()
        if mid is None:
            return self._send(202)
        if s.strict and not s.ready:
            return self._send(400, json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": -32002, "message": "not initialized yet"}}).encode())
        if method == "tools/list":
            if not s.tools_ok:
                return self._send(503, b"busy", "text/plain")
            return self._stream([ok({"tools": s.tools})])
        name, args = params.get("name"), params.get("arguments") or {}
        if name == "list_runtime_specs":
            if not s.scopes_ok:
                return self._send(403, refused("Request had insufficient authentication scopes."))
            if self.headers.get("x-goog-user-project") == "no-such-project":
                return self._send(403, refused("The colaboratory.googleapis.com API requires a quota project, which is not set by default."))
            return self._send(200, json.dumps(ok(s.specs)).encode())
        if name == "echo":
            return self._send(200, json.dumps(ok({"content": [{"type": "text", "text": args.get("text", "")}]}), ensure_ascii=False).encode("utf-8"))
        if name == "slow":
            if s.hold_slow:
                if sum(m["name"] == "slow" for m in s.seen) == 32:
                    s.full.set()
                if not s.gate.wait(15):
                    return self._send(504, b"test gate timed out")
            else:
                time.sleep(1.5)
            return self._send(200, json.dumps(ok({"content": [{"type": "text", "text": "slow done"}]})).encode())
        progress = {"jsonrpc": "2.0", "method": "notifications/progress", "params": {"progress": 1}}
        if name == "two_events":
            return self._stream([progress, lambda: s.gate.wait(10), ok({"content": []})])
        if name == "half":
            return self._stream([progress])
        if name == "cut_off":
            return self._stream([progress, ("data: %s\n" % json.dumps(ok({"content": []}))).encode()])
        if name == "double":
            return self._stream([ok({"content": []}), b"data: this is not json\n\n"])
        if name == "twice":
            return self._stream([ok({"content": [{"type": "text", "text": "first"}]}), ok({"content": [{"type": "text", "text": "second"}]})])
        if name == "odd_endings":                                         # a byte-order mark first, and lines that end in CR alone
            body = chr(0xFEFF) + "data: %s\r\rdata: %s\r\r" % (json.dumps(progress), json.dumps(ok({"content": []})))
            return self._stream([body.encode("utf-8")])
        if name == "accepted":
            return self._send(202)
        if name == "broken":
            return self._send(500, b"backend fell over", "text/plain")
        if name == "rate_limited":                                        # as Google's server refused a burst of calls on 4 Dec 2026
            return self._send(429, b"event: message\ndata: " + refused("Quota exceeded for quota metric 'Execute Code requests'") + b"\n\n",
                              "text/event-stream")
        if name == "session_leak":
            return self._send(500, ("Mcp-Session-Id: " + self.headers["Mcp-Session-Id"]).encode())
        if name == "malformed":
            return self._send(200, b'{"unexpected":"payload"}')
        if name == "leak":
            return self._send(500, ("the caller sent " + auth).encode(), "text/plain")
        if name == "leak_json":
            return self._send(200, json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": -1, "message": "you are " + auth}}).encode())
        self._send(200, json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "unknown tool"}}).encode())


def serve():
    srv = Service(("127.0.0.1", 0), Handler)
    srv.reset()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d" % srv.server_address[1]


class Running:
    """The bridge as a child process, with its answers collected line by line."""

    def __init__(self, env, *args):
        self.p = subprocess.Popen([sys.executable, "-B", BRIDGE, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, env=env)
        self.lines, self.raw = queue.Queue(), []
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for raw in self.p.stdout:
            self.raw.append(raw.decode("utf-8"))
            self.lines.put(json.loads(raw.decode("utf-8")))

    def send(self, obj):
        self.p.stdin.write((obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)).encode("utf-8") + b"\n")
        self.p.stdin.flush()

    def call(self, mid, name, **arguments):
        self.send({"jsonrpc": "2.0", "id": mid, "method": "tools/call", "params": {"name": name, "arguments": arguments}})

    def answer(self, timeout=15):
        return self.lines.get(timeout=timeout)

    def nothing_more(self, wait=0.6):
        try:
            self.lines.get(timeout=wait)
            return False
        except queue.Empty:
            return True

    def stop(self):
        if self.p.stderr.closed:
            return self.p.returncode, ""
        try:
            if not self.p.stdin.closed:
                self.p.stdin.close()
            self.p.wait(timeout=20)
        except Exception:
            self.p.kill()
        err = self.p.stderr.read().decode("utf-8", "replace")
        self.p.stdout.close()
        self.p.stderr.close()
        return self.p.returncode, err


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.url = serve()
        cls.other, cls.other_url = serve()

    @classmethod
    def tearDownClass(cls):
        for s in (cls.srv, cls.other):
            s.shutdown()
            s.server_close()

    def setUp(self):
        self.srv.reset()
        self.other.reset()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.saved = self.tmp / "application_default_credentials.json"
        self.saved.write_text(json.dumps(SAVED))
        self.running = []

    def tearDown(self):
        self.srv.gate.set()
        for r in self.running:
            r.stop()

    def env(self, **over):
        e = {k: v for k, v in os.environ.items() if k not in ("COLAB_QUOTA_PROJECT", "GOOGLE_CLOUD_QUOTA_PROJECT", "CLOUDSDK_CONFIG")}
        e.update(COLAB_MCP_URL=self.url + "/mcp", COLAB_TOKEN_URL=self.url + "/token", GOOGLE_APPLICATION_CREDENTIALS=str(self.saved),
                 NO_PROXY="*", no_proxy="*")
        e.update(over)
        return e

    def start(self, *args, **over):
        r = Running(self.env(**over), *(args or ("--project", "my-project")))
        self.running.append(r)
        return r

    def opened(self, revision="2025-03-26", **over):
        r = self.start(**over)
        r.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": revision, "capabilities": {}}})
        self.assertEqual(r.answer()["result"]["serverInfo"]["name"], "stand-in")
        return r

    def run_once(self, *args, **over):
        p = subprocess.run([sys.executable, "-B", BRIDGE, *args], env=self.env(**over), capture_output=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")

    # the conversation

    def test_messages_carry_the_sign_in_the_project_and_the_session(self):
        r = self.opened()
        r.call(2, "echo", text="hello")
        self.assertEqual(r.answer()["result"]["content"][0]["text"], "hello")
        first, second = self.srv.seen[0], self.srv.seen[1]
        self.assertEqual((first["auth"], first["project"], first["session"]), ("Bearer tok-1", "my-project", None))
        self.assertEqual((second["auth"], second["project"], second["session"]), ("Bearer tok-1", "my-project", "sess-1"))
        self.assertEqual(self.srv.token_calls, 1)

    def test_later_messages_name_the_revision_that_was_agreed(self):
        for asked, sent_up, header in (("2025-03-26", "2025-03-26", None), ("2025-06-18", "2025-06-18", "2025-06-18"),
                                       ("2099-01-01", "2025-11-25", "2025-11-25")):
            with self.subTest(client_asks_for=asked):
                self.srv.reset()
                r = self.start()
                r.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": asked}})
                self.assertEqual(r.answer()["result"]["protocolVersion"], sent_up)      # a newer revision is not claimed
                r.call(2, "echo", text="x")
                r.answer()
                self.assertEqual((self.srv.seen[0]["asked"], self.srv.seen[1]["revision"]), (sent_up, header))
                r.stop()

    def test_a_streamed_answer_is_passed_on_event_by_event(self):
        r = self.opened()
        r.send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual(len(r.answer()["result"]["tools"]), 2)
        r.call(3, "two_events")
        self.assertEqual(r.answer()["method"], "notifications/progress")     # arrives while the server still holds the rest
        self.assertTrue(r.nothing_more(0.3))
        self.srv.gate.set()
        self.assertEqual(r.answer()["id"], 3)

    def test_odd_line_endings_in_a_stream_are_read(self):
        r = self.opened()
        r.call(2, "odd_endings")
        self.assertEqual(r.answer()["method"], "notifications/progress")
        self.assertEqual(r.answer()["id"], 2)

    def test_the_initialized_notification_arrives_before_the_first_request(self):
        self.srv.strict = True
        r = self.opened()
        r.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        r.send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertIn("result", r.answer())
        self.assertEqual([m["method"] for m in self.srv.seen], ["initialize", "notifications/initialized", "tools/list"])
        self.assertTrue(r.nothing_more())

    def test_other_alphabets_survive_both_ways(self):
        r = self.opened()
        r.call(2, "echo", text="résumé 日本 ✓")
        self.assertEqual(r.answer()["result"]["content"][0]["text"], "résumé 日本 ✓")

    def test_a_slow_call_does_not_hold_up_a_quick_one(self):
        r = self.opened()
        r.call(2, "slow", note="the word initialize in the data changes nothing")
        r.call(3, "echo", text="quick")
        self.assertEqual([r.answer()["id"], r.answer()["id"]], [3, 2])

    def test_notifications_get_through_while_every_worker_is_busy(self):
        r = self.opened()
        self.srv.hold_slow = True
        for i in range(40):
            r.call(100 + i, "slow")
        self.assertTrue(self.srv.full.wait(10), "32 workers did not enter the stand-in")
        sent = time.time()
        r.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 100}})
        self.assertTrue(self.srv.cancelled.wait(1.4), "cancellation was queued behind held calls")
        cancelled = [m for m in self.srv.seen if m["method"] == "notifications/cancelled"]
        self.assertEqual(len(cancelled), 1)
        slow_started = sorted(m["when"] for m in self.srv.seen if m["name"] == "slow")
        self.assertEqual(len(slow_started), 32)
        self.assertGreaterEqual(cancelled[0]["when"], sent)
        self.assertLess(cancelled[0]["when"], slow_started[0] + 1.4)
        self.assertTrue(r.lines.empty())
        self.srv.gate.set()
        answers = [r.answer() for _ in range(40)]
        self.assertTrue(all("result" in answer for answer in answers))
        self.assertEqual(sorted(a["id"] for a in answers), list(range(100, 140)))
        self.assertEqual(r.stop()[0], 0)
        self.assertEqual(len(r.raw), 41)  # initialize + 40 replies, none for cancellation
        self.assertEqual(sum(m["method"] == "notifications/cancelled" for m in self.srv.seen), 1)

    def test_a_line_that_is_not_json_is_skipped(self):
        r = self.opened()
        r.send("this is not json")
        r.call(2, "echo", text="still here")
        self.assertEqual(r.answer()["id"], 2)

    # every request gets exactly one answer

    def test_a_request_the_server_never_answers_gets_one_error(self):
        r = self.opened()
        for mid, name in ((2, "half"), (3, "accepted"), (4, "cut_off")):
            with self.subTest(server_behaviour=name):
                r.call(mid, name)
                a = r.answer()
                if name != "accepted":
                    self.assertEqual(a["method"], "notifications/progress")
                    a = r.answer()
                self.assertEqual(a["id"], mid)
                self.assertIn("without a result", a["error"]["message"])
        self.assertTrue(r.nothing_more())

    def test_an_answer_followed_by_rubbish_or_a_second_answer_stays_one_answer(self):
        r = self.opened()
        r.call(2, "double")
        self.assertIn("result", r.answer())
        self.assertTrue(r.nothing_more())
        r.call(3, "twice")
        self.assertEqual(r.answer()["result"]["content"][0]["text"], "first")
        self.assertTrue(r.nothing_more())

    def test_a_failed_batch_answers_each_of_its_requests(self):
        r = self.opened()
        r.send([{"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "echo"}},
                {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "echo"}}])
        self.assertEqual([m["id"] for m in r.answer()], [5, 6])
        r.send([{"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "broken"}},
                {"jsonrpc": "2.0", "method": "notifications/progress"},
                {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "echo"}}])
        got = sorted((r.answer(), r.answer()), key=lambda m: m["id"])
        self.assertEqual([m["id"] for m in got], [7, 8])
        self.assertTrue(all("HTTP 503" in m["error"]["message"] for m in got))

    # the sign-in

    def test_a_token_that_is_not_accepted_is_renewed_once_and_the_call_repeated(self):
        r = self.opened()
        self.srv.valid.clear()                                           # the server stops accepting tok-1
        r.call(2, "echo", text="again")
        self.assertEqual(r.answer()["result"]["content"][0]["text"], "again")
        self.assertEqual([m["auth"] for m in self.srv.seen[-2:]], ["Bearer tok-1", "Bearer tok-2"])

    def test_two_calls_refused_together_cause_one_renewal(self):
        r = self.opened()
        self.srv.valid.clear()
        self.srv.slow_401 = 0.5
        r.call(2, "echo", text="a")
        r.call(3, "echo", text="b")
        self.assertEqual(sorted([r.answer()["id"], r.answer()["id"]]), [2, 3])
        self.assertEqual(self.srv.token_calls, 2)                        # one at the start, one renewal for both

    def test_a_token_near_its_end_is_renewed_before_it_is_used(self):
        self.srv.lifetime = 60                                           # inside the two minutes the bridge keeps in hand
        r = self.opened()
        r.call(2, "echo", text="a")
        r.answer()
        self.assertEqual(self.srv.seen[-1]["auth"], "Bearer tok-%d" % self.srv.token_calls)
        self.assertGreaterEqual(self.srv.token_calls, 3)                 # one at start, one for each message

    def test_calls_carry_on_with_a_good_token_while_google_cannot_renew_it(self):
        self.srv.lifetime = 60
        r = self.opened()
        self.srv.token_mode = "busy"
        before = self.srv.token_calls
        r.call(2, "echo", text="a")
        r.call(3, "echo", text="b")
        self.assertEqual(sorted([r.answer()["id"], r.answer()["id"]]), [2, 3])
        self.assertEqual(self.srv.token_calls, before + 1)               # it tried once, then waited before trying again
        self.assertIn("carrying on", r.stop()[1])

    def test_a_missing_or_unusable_sign_in_says_how_to_sign_in(self):
        cases = {"no file": None, "not json": "{", "a list": "[]", "no client": json.dumps(dict(SAVED, client_secret="")),
                 "a service account": json.dumps({"type": "service_account"})}
        for name, content in cases.items():
            with self.subTest(saved_file=name):
                path = self.tmp / "case.json"
                if content is None:
                    path = self.tmp / "missing.json"
                else:
                    path.write_text(content)
                code, out, err = self.run_once("--project", "p", GOOGLE_APPLICATION_CREDENTIALS=str(path))
                self.assertEqual(code, 1)
                self.assertIn('gcloud auth application-default login "--scopes=', err)
                self.assertNotIn("Traceback", err)
                self.assertEqual(out, "")                                # nothing on the channel the client reads

    def test_a_withdrawn_sign_in_says_to_sign_in_again(self):
        self.srv.token_mode = "withdrawn"
        code, out, err = self.run_once("--project", "p")
        self.assertEqual(code, 1)
        self.assertIn("has ended or was withdrawn", err)

    def test_a_missing_project_is_named_as_the_problem(self):
        code, out, err = self.run_once()
        self.assertEqual(code, 1)
        self.assertIn("--project", err)
        self.assertIn("set-quota-project", err)                          # the way that the file helper reads too
        self.saved.write_text(json.dumps(dict(SAVED, quota_project_id="from-gcloud")))
        code, out, err = self.run_once("--check")                        # a project saved by gcloud is used
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.srv.seen[-1]["project"], "from-gcloud")

    def test_a_message_in_another_alphabet_survives_a_narrow_console(self):
        code, out, err = self.run_once("--project", "p", "--check", PYTHONIOENCODING="cp1252",
                                       GOOGLE_APPLICATION_CREDENTIALS=str(self.tmp / "日本" / "none.json"))
        self.assertEqual(code, 1)
        self.assertIn("NOT CONNECTED: no Google sign-in found", out)
        self.assertNotIn("Traceback", err)

    # the sign-in goes to Google and nowhere else

    def test_the_addresses_cannot_be_pointed_at_another_machine(self):
        for setting in ("COLAB_MCP_URL", "COLAB_TOKEN_URL"):
            for bad in ("https://example.com/mcp", "file://localhost/etc/passwd", "ftp://localhost/x"):
                with self.subTest(setting=setting, bad=bad):
                    code, out, err = self.run_once("--project", "p", **{setting: bad})
                    self.assertEqual(code, 1)
                    self.assertIn("not on this machine", err)
        self.assertEqual(self.srv.token_calls, 0)

    def test_no_redirect_is_followed(self):
        for name, target in (("to another address", self.other_url + "/mcp"), ("to another path", self.url + "/elsewhere")):
            with self.subTest(redirect=name):
                self.srv.reset()
                self.other.reset()
                self.srv.redirect_to = target
                r = self.start(COLAB_MCP_URL=self.url + "/moved")
                r.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
                self.assertIn("redirect, which is refused", r.answer()["error"]["message"])
                self.assertEqual((self.other.seen, self.other.elsewhere, self.srv.elsewhere), ([], 0, 0))
                r.stop()

    def test_no_secret_reaches_anything_the_bridge_prints(self):
        secrets = ("saved-sign-in", "client-s3cret", "tok-1")
        r = self.opened()
        r.call(2, "leak")
        r.call(3, "leak_json")
        answers = [r.answer(), r.answer()]
        r.send({"jsonrpc": "2.0", "method": "notifications/progress", "params": {"name": "x"}})
        code, err = r.stop()
        printed = "".join(r.raw) + err
        self.assertEqual(len(answers), 2)
        self.assertIn("<hidden>", printed)
        self.srv.token_mode = "echo"
        for args in (("--project", "p"), ("--project", "p", "--check")):
            code, out, err2 = self.run_once(*args)
            self.assertEqual(code, 1)
            printed += out + err2
        for secret in secrets:
            self.assertNotIn(secret, printed)

    def test_redaction_keeps_jsonrpc_ids_and_escapes_intact(self):
        import io
        from unittest.mock import patch
        sys.path.insert(0, str(Path(BRIDGE).parent))
        self.addCleanup(sys.path.remove, str(Path(BRIDGE).parent))
        import colab_mcp_bridge as bridge
        output = io.StringIO()
        secret = 'test"quoted'
        with patch.object(bridge, "HIDDEN", ["1234", secret]):
            bridge.Bridge(None, None, None, output).write([
                {"jsonrpc": "2.0", "id": 1234, "result": {"text": secret, secret: "key"}, "debug": secret},
                {"jsonrpc": "2.0", "id": "1234", "error": {"message": "session 1234"}}])
        answers = json.loads(output.getvalue())
        self.assertEqual([m["id"] for m in answers], [1234, "1234"])
        self.assertEqual(answers[0]["result"]["text"], "<hidden>")
        self.assertNotIn(secret, answers[0]["result"])
        self.assertEqual(answers[0]["debug"], "<hidden>")
        self.assertEqual(answers[1]["error"]["message"], "session <hidden>")

    def test_scrub_redacts_url_encoded_secrets(self):
        sys.path.insert(0, str(Path(BRIDGE).parent))
        sys.dont_write_bytecode = True
        self.addCleanup(sys.path.remove, str(Path(BRIDGE).parent))
        import colab_mcp_bridge as bridge
        secret = "tok/with+special=chars"
        bridge.remember_secret(secret)
        encoded = urllib.parse.quote(secret, safe="")
        self.assertNotIn(secret, bridge.scrub("raw=%s enc=%s" % (secret, encoded)))
        self.assertNotIn(encoded, bridge.scrub("raw=%s enc=%s" % (secret, encoded)))

    # refusals and failures reach the client as answers it can read

    def test_a_refusal_from_colab_passes_through_unchanged(self):
        r = self.start("--project", "no-such-project")
        r.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        r.answer()
        r.call(2, "list_runtime_specs")
        a = r.answer()
        self.assertTrue(a["result"]["isError"])
        self.assertIn("requires a quota project", a["result"]["content"][0]["text"])
        r.call(3, "nothing_by_this_name")
        self.assertEqual(r.answer()["error"]["message"], "unknown tool")
        self.assertTrue(r.nothing_more())

    def test_a_rate_limit_sent_as_an_event_stream_arrives_as_the_tools_own_answer(self):
        r = self.opened()
        r.call(5, "rate_limited")
        a = r.answer()
        self.assertEqual(a["id"], 5)
        self.assertTrue(a["result"]["isError"])
        self.assertEqual(a["result"]["content"][0]["text"], "Quota exceeded for quota metric 'Execute Code requests'")
        self.assertTrue(r.nothing_more())
        r.call(6, "echo", text="alive")
        self.assertEqual(r.answer()["id"], 6)

    def test_a_server_failure_becomes_an_error_with_the_callers_id(self):
        r = self.opened()
        r.call(7, "broken")
        a = r.answer()
        self.assertEqual(a["id"], 7)
        self.assertIn("HTTP 500", a["error"]["message"])
        self.assertIn("backend fell over", a["error"]["message"])
        r.call(8, "echo", text="alive")
        self.assertEqual(r.answer()["id"], 8)

    def test_an_unreachable_server_becomes_an_error_and_the_bridge_stays_up(self):
        r = self.start(COLAB_MCP_URL=self.url + "/drop")
        r.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertIn("could not reach Colab", r.answer(timeout=30)["error"]["message"])
        r.send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual(r.answer(timeout=30)["id"], 2)

    def test_input_closed_while_a_call_is_running_still_gets_its_answer(self):
        r = self.opened()
        r.call(2, "slow")
        r.p.stdin.close()
        self.assertEqual(r.answer()["id"], 2)
        self.assertEqual(r.p.wait(timeout=20), 0)

    def test_malformed_reply_produces_only_one_error(self):
        r = self.opened()
        r.call(2, "malformed")
        answer = r.answer()
        self.assertEqual(answer.get("id"), 2)
        self.assertIn("error", answer)
        self.assertTrue(r.nothing_more())

    def test_session_id_is_never_echoed_in_errors(self):
        r = self.opened()
        r.call(2, "session_leak")
        self.assertNotIn("sess-1", r.answer()["error"]["message"])
        self.assertNotIn("sess-1", r.stop()[1])

    def test_invalid_token_lifetime_gets_a_clean_error(self):
        self.srv.lifetime = "not-a-number"
        code, out, err = self.run_once("--project", "p")
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", err)
        self.assertIn("renew", err)

    def test_loopback_overrides_never_send_credentials_to_a_proxy(self):
        code, out, err = self.run_once("--project", "p", "--check", http_proxy=self.other_url,
                                       HTTP_PROXY=self.other_url, NO_PROXY="", no_proxy="")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(self.srv.seen), 4)
        self.assertEqual(self.other.seen, [])

    def test_invalid_override_is_rejected_before_login(self):
        for url in ("http://[::1", "http://localhost:bad/mcp", "http://user@localhost/mcp"):
            with self.subTest(url=url):
                code, out, err = self.run_once("--project", "p", COLAB_MCP_URL=url)
                self.assertEqual(code, 1)
                self.assertNotIn("Traceback", err)
                self.assertEqual(self.srv.token_calls, 0)

    # --check

    def test_check_requires_negotiation(self):
        self.srv.revision = ""
        code, out, err = self.run_once("--project", "p", "--check")
        self.assertEqual(code, 1)
        self.assertIn("protocolVersion", out)

    def test_check_requires_the_specs_tool(self):
        self.srv.tools = [{"name": "execute_code"}]
        code, out, err = self.run_once("--project", "p", "--check")
        self.assertEqual(code, 1)
        self.assertIn("list_runtime_specs", out)
        self.assertNotIn("tools/call", [m["method"] for m in self.srv.seen])

    def test_check_counts_only_gpu_keys_and_reports_eligibility(self):
        data = {"runtimeSpecs": [{"key": {"variant": "VARIANT_CPU"}, "description": "VARIANT_GPU"},
                                 {"key": {"variant": "VARIANT_GPU"}, "eligible": False},
                                 {"key": {"variant": "VARIANT_GPU"}, "eligible": True}]}
        for result in ({"structuredContent": data}, {"content": [{"type": "text", "text": json.dumps(data)}]}):
            self.srv.specs = result
            code, out, err = self.run_once("--project", "p", "--check")
            self.assertEqual(code, 0, out + err)
            self.assertIn("2 GPU options listed", out)
            self.assertIn("1 marked eligible", out)
            self.assertIn("no runtime allocated", out)
        self.srv.specs = {"structuredContent": {"runtimeSpecs": []}}
        code, out, err = self.run_once("--project", "p", "--check")
        self.assertEqual(code, 0, out + err)
        self.assertIn("0 GPU options listed", out)

    def test_check_rejects_unrecognized_specs(self):
        for result in ({"content": [{"type": "text", "text": "VARIANT_GPU"}]},
                       {"structuredContent": {"runtimeSpecs": [None]}}):
            self.srv.specs = result
            code, out, err = self.run_once("--project", "p", "--check")
            self.assertEqual(code, 1)
            self.assertIn("runtimeSpecs", out)


    def test_check_reports_a_working_connection(self):
        code, out, err = self.run_once("--project", "my-project", "--check")
        self.assertEqual(code, 0, out + err)
        self.assertIn("CONNECTED: 2 tools, 1 GPU options listed", out)

    def test_check_fails_when_any_of_its_three_questions_fails(self):
        self.srv.tools_ok = False
        code, out, err = self.run_once("--project", "my-project", "--check")
        self.assertEqual(code, 1)
        self.assertIn("NOT CONNECTED", out)
        self.assertNotIn("CONNECTED: ", out.replace("NOT CONNECTED", ""))

    def test_check_names_the_fix_for_each_refusal(self):
        self.srv.scopes_ok = False
        code, out, err = self.run_once("--project", "my-project", "--check")
        self.assertEqual(code, 1)
        self.assertIn("lacks the Colab permission", out)
        self.assertIn('gcloud auth application-default login "--scopes=', out)
        self.srv.scopes_ok = True
        code, out, err = self.run_once("--project", "no-such-project", "--check")
        self.assertEqual(code, 1)
        self.assertIn("gcloud services enable colaboratory.googleapis.com", out)
        self.srv.api_enabled = False                                      # refused at the very first message
        code, out, err = self.run_once("--project", "my-project", "--check")
        self.assertEqual(code, 1)
        self.assertIn("gcloud services enable colaboratory.googleapis.com", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
