"""Offline tests of skills/colab-gpu/scripts/colab_files.py against a stand-in for a Colab runtime's file service.

The stand-in follows what the Colab MCP tool `get_runtime` documents and what a live runtime showed on 4 Dec 2026: the
token header, 404 for a missing or wrong token, GET /files/<path> with Content-Length, Last-Modified and Range, GET and
PUT /api/contents/<path>, base64 bodies, piece numbers 1, 2, ... then -1, and folders made one level per request.
These tests prove the helper's logic, including the failures a live runtime rarely shows on demand: dropped
connections, an expiring token, a file that changes during a download. Run: python tests/test_colab_files.py
"""
import base64, contextlib, io, json, os, re, shutil, socketserver, sys, tempfile, threading, time, types, unittest, urllib.error, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "colab-gpu" / "scripts"))
import colab_files

HEADER = "X-Colab-Runtime-Proxy-Token"
LONG_AGO = 1_780_000_000


def parent(p):
    return p.rsplit("/", 1)[0] if "/" in p else ""


def http_date(seconds):
    return time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime(seconds))


class Service(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32  # the default backlog of 5 can reset connections in the eight-worker test

    def reset(self):
        self.token, self.lock, self.clock = "tok", threading.Lock(), 0
        self.files, self.dirs, self.written = {}, {"", "content"}, {}       # written: when each file last changed
        self.log, self.pieces = [], []                 # (method, path, token sent, Range sent), (path, piece number)
        self.cuts, self.chunked_cut, self.broken, self.ghosts = {}, set(), set(), set()
        self.no_length, self.broken_dirs = set(), set()
        self.etags = {}
        self.after_cut = None                          # called once after a download is cut short
        self.expire_after, self.downloads = None, 0    # the token changes after this many downloads
        self.redirect_to, self.lose_last_piece, self.lose_uploads = None, False, False
        self.runtime_asks, self.asked_project = 0, None      # what reached the stand-in for Google's own server
        self.no_colab_permission = False               # Google's server refuses the sign-in, as it does one made without the Colab scope
        self.sign_in_withdrawn = False                 # Google's sign-in service no longer renews it

    def add(self, path, data, written=None):
        """Put a file on the stand-in. By default each file was written long ago, ten seconds after the one before."""
        d = parent(path)
        while d and d not in self.dirs:
            self.dirs.add(d)
            d = parent(d)
        self.files[path] = data
        self.clock += 1
        self.written[path] = LONG_AGO + 10 * self.clock if written is None else written

    def stamp(self, path):
        t = self.written[path]
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".%06dZ" % round((t % 1) * 1e6)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", extra=()):
        self.send_response(code)
        for k, v in extra:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _start(self, method):
        u = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(u.path).strip("/")
        s = self.server
        with s.lock:
            s.log.append((method, path, self.headers.get(HEADER), self.headers.get("Range")))
            accepted = self.headers.get(HEADER) == s.token
            if accepted and method == "GET" and path.startswith("files/"):
                s.downloads += 1
                if s.downloads == s.expire_after:
                    s.token = "renewed"
        if not accepted:
            self._send(404, b"{}")
            return None, None
        return path, urllib.parse.parse_qs(u.query)

    def do_GET(self):
        s = self.server
        path, q = self._start("GET")
        if path is None:
            return
        if path.startswith("files/"):
            return self._download(path[6:])
        p = path[len("api/contents"):].strip("/")
        if p in s.broken_dirs:
            return self._send(500, b"{}")
        if p in s.dirs:
            entry = {"type": "directory", "name": p.split("/")[-1], "path": p, "content": None}
            if q.get("content", ["1"])[0] == "1":
                kids = [{"name": d.split("/")[-1], "type": "directory", "size": None} for d in s.dirs if d and parent(d) == p]
                kids += [{"name": f.split("/")[-1], "type": "file", "size": len(b), "last_modified": s.stamp(f)}
                         for f, b in s.files.items() if parent(f) == p]
                entry["content"] = kids
            return self._send(200, json.dumps(entry).encode())
        if p in s.files:
            return self._send(200, json.dumps({"type": "file", "size": len(s.files[p]), "last_modified": s.stamp(p)}).encode())
        self._send(404, b"{}")

    def _download(self, p):
        s = self.server
        if s.redirect_to and p == "content/moved.bin":
            return self._send(302, extra=[("Location", s.redirect_to + "/files/content/moved.bin")])
        if p in s.broken:
            return self._send(500, b"{}")
        data = None if p in s.ghosts else s.files.get(p)
        if data is None:
            return self._send(404, b"{}")
        start, rng = 0, re.fullmatch(r"bytes=(\d+)-", self.headers.get("Range") or "")
        if rng:                                            # like the real service: Range is honoured, If-Range is not read
            start = int(rng.group(1))
            if start >= len(data):
                return self._send(416, b"")
        body = data[start:]
        if p in s.chunked_cut:
            s.chunked_cut.discard(p)
            self.send_response(200)
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"9\r\npartial")
            return
        cut = s.cuts[p].pop(0) if s.cuts.get(p) else None
        self.send_response(206 if start else 200)
        if start:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, len(data) - 1, len(data)))
        if p not in s.no_length:
            self.send_header("Content-Length", str(len(body)))
        if p in s.etags:
            self.send_header("ETag", s.etags[p])
        self.send_header("Last-Modified", http_date(s.written[p]))
        self.end_headers()
        self.wfile.write(body if cut is None else body[:cut])
        if cut is not None and s.after_cut:
            hook, s.after_cut = s.after_cut, None
            hook()

    def do_POST(self):
        """Google's side, for --runtime: the sign-in service, and the hosted server's get_runtime."""
        s = self.server
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/token":
            if s.sign_in_withdrawn:
                return self._send(400, b'{"error": "invalid_grant", "error_description": "Token has been expired or revoked."}')
            return self._send(200, json.dumps({"access_token": "google-token", "expires_in": 3600}).encode())
        msg = json.loads(raw)
        s.runtime_asks += 1
        s.asked_project = self.headers.get("x-goog-user-project")
        name = msg["params"]["arguments"]["name"]
        if s.no_colab_permission:
            refusal = {"content": [{"type": "text", "text": "Request had insufficient authentication scopes."}], "isError": True}
            return self._send(403, json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": refusal}).encode())
        if self.headers.get("Authorization") != "Bearer google-token" or name != "runtimes/r-1":
            result = {"content": [{"type": "text", "text": "Requested entity was not found."}], "isError": True}
        else:
            result = {"structuredContent": {"name": name, "connectionInfo": {"url": s.base, "token": s.token, "expireTime": "2099-01-01T00:00:00Z"}}}
        self._send(200, json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}).encode())

    def do_PUT(self):
        s = self.server
        path, _ = self._start("PUT")
        if path is None:
            return
        p = path[len("api/contents"):].strip("/")
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if parent(p) not in s.dirs:
            return self._send(500, b'{"message": "parent folder missing"}')
        if body["type"] == "directory":
            s.dirs.add(p)
            return self._send(201, b"{}")
        data, piece = base64.b64decode(body["content"]), body.get("chunk")
        s.pieces.append((p, piece))
        if s.lose_last_piece and piece == -1:
            data = b""
        if not s.lose_uploads:
            s.add(p, data if piece in (None, 1) else s.files[p] + data)
        self._send(201, b"{}")


def serve():
    srv = Service(("127.0.0.1", 0), Handler)
    srv.reset()
    srv.base = "http://127.0.0.1:%d" % srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.base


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
        naps = patch.object(colab_files.time, "sleep")
        naps.start()
        self.addCleanup(naps.stop)

    def saved(self, token="tok", name="rt.json", wrap=lambda r: r, encoding="utf-8"):
        f = self.tmp / name
        result = {"name": "runtimes/r-1", "connectionInfo": {"url": self.url, "token": token, "expireTime": "2099-01-01T00:00:00Z"}}
        f.write_text(json.dumps(wrap(result)), encoding=encoding)
        return str(f)

    def cli(self, *args, token="tok", from_file=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = colab_files.main(["--from", from_file or self.saved(token), *args])
            except SystemExit as e:
                code, _ = 1, err.write(str(e))
        return code, out.getvalue() + err.getvalue()

    def gets(self, prefix="files/"):
        return [e for e in self.srv.log if e[0] == "GET" and e[1].startswith(prefix)]

    def fill(self, count, folder="content/out/frames"):
        for i in range(count):
            self.srv.add("%s/f%05d.png" % (folder, i), b"frame %d" % i)

    # folders

    def test_mkdir_makes_each_missing_level_and_only_those(self):
        self.srv.dirs.add("content/film")
        self.assertEqual(self.cli("mkdir", "content/film/src/shaders")[0], 0)
        self.assertEqual([e[1] for e in self.srv.log if e[0] == "PUT"],
                         ["api/contents/content/film/src", "api/contents/content/film/src/shaders"])

    def test_mkdir_says_when_a_file_is_in_the_way(self):
        self.srv.add("content/frames", b"an earlier upload")
        code, text = self.cli("mkdir", "content/frames/v1")
        self.assertEqual(code, 1)
        self.assertIn("is a file", text)

    # uploads

    def test_put_makes_parents_and_get_brings_the_same_bytes_back(self):
        src = self.tmp / "a.py"
        src.write_bytes(b"print('hi')\n" * 10)
        self.assertEqual(self.cli("put", str(src), "content/job/code/a.py")[0], 0)
        self.assertEqual(self.srv.files["content/job/code/a.py"], src.read_bytes())
        back = self.tmp / "back" / "a.py"
        self.assertEqual(self.cli("get", "content/job/code/a.py", str(back))[0], 0)
        self.assertEqual(back.read_bytes(), src.read_bytes())

    def test_put_sends_pieces_in_order_at_the_boundaries(self):
        self.assertLess(colab_files.CHUNK, 50 * 1000 * 1000)             # the service's limit for one request
        with patch.object(colab_files, "CHUNK", 1000):
            for size, pieces in ((0, [None]), (999, [None]), (1000, [None]), (1001, [1, -1]), (3500, [1, 2, 3, -1])):
                with self.subTest(size=size):
                    src = self.tmp / "big.bin"
                    src.write_bytes(os.urandom(size))
                    self.srv.pieces.clear()
                    self.assertEqual(self.cli("put", str(src), "content/job/big.bin")[0], 0)
                    self.assertEqual([n for _, n in self.srv.pieces], pieces)
                    self.assertEqual(self.srv.files["content/job/big.bin"], src.read_bytes())

    def test_put_reports_an_upload_that_arrived_short(self):
        src = self.tmp / "big.bin"
        src.write_bytes(os.urandom(2500))
        self.srv.lose_last_piece = True
        with patch.object(colab_files, "CHUNK", 1000):
            code, text = self.cli("put", str(src), "content/job/big.bin")
        self.assertEqual(code, 1)
        self.assertIn("incomplete on the runtime (2000 of 2500 bytes)", text)

    def test_put_fails_when_the_upload_cannot_be_confirmed(self):
        src = self.tmp / "a.py"
        src.write_bytes(b"x = 1\n")
        self.srv.lose_uploads = True                                     # accepted, yet nothing is there afterwards
        code, text = self.cli("put", str(src), "content/a.py")
        self.assertEqual(code, 1)
        self.assertIn("not found on the runtime", text)
        self.assertNotIn("uploaded", text)

    def test_names_with_spaces_and_other_alphabets_round_trip(self):
        src = self.tmp / "résumé 日本 #1.txt"
        src.write_bytes(b"file bytes")
        self.assertEqual(self.cli("put", str(src), "content/éléments 漢字/" + src.name)[0], 0)
        dst = self.tmp / "copied"
        self.assertEqual(self.cli("sync", "content/éléments 漢字", str(dst))[0], 0)
        self.assertEqual((dst / src.name).read_bytes(), b"file bytes")

    # downloads

    def test_get_resumes_a_dropped_download_from_the_bytes_it_has(self):
        data = b"a" * (1 << 20) + b"b" * (1 << 20) + b"tail"
        self.srv.add("content/film.mp4", data)
        self.srv.cuts["content/film.mp4"] = [1 << 20, 1 << 20]          # two drops in a row
        dst = self.tmp / "film.mp4"
        dst.write_bytes(b"an earlier export")
        code, text = self.cli("get", "content/film.mp4", str(dst))
        self.assertEqual(code, 0, text)
        self.assertEqual(dst.read_bytes(), data)
        self.assertEqual([e[3] for e in self.gets()], [None, "bytes=1048576-", "bytes=2097152-"])

    def test_get_starts_again_for_a_file_written_a_moment_ago(self):
        data = b"old-head" + b"old-tail"
        self.srv.add("content/frame.raw", data, written=time.time())    # too new for its timestamp to prove anything
        self.srv.cuts["content/frame.raw"] = [8]
        dst = self.tmp / "frame.raw"
        self.assertEqual(self.cli("get", "content/frame.raw", str(dst))[0], 0)
        self.assertEqual(dst.read_bytes(), data)
        self.assertEqual([e[3] for e in self.gets()], [None, None])

    def test_get_never_joins_two_versions_of_a_file(self):
        now = time.time()
        self.srv.add("content/frame.raw", b"old-head" + b"old-tail", written=now)
        self.srv.cuts["content/frame.raw"] = [8]
        self.srv.after_cut = lambda: self.srv.add("content/frame.raw", b"new-head" + b"new-tail", written=now)
        dst = self.tmp / "frame.raw"                                    # same size, rewritten in the same second
        self.assertEqual(self.cli("get", "content/frame.raw", str(dst))[0], 0)
        self.assertEqual(dst.read_bytes(), b"new-head" + b"new-tail")

    def test_get_takes_the_new_file_when_it_changed_between_attempts(self):
        for name, new in (("longer", b"new and longer " * 100), ("same length", b"NEW " * 100)):
            with self.subTest(change=name):
                self.srv.reset()
                self.srv.add("content/log.txt", b"old " * 100)
                self.srv.cuts["content/log.txt"] = [100]
                self.srv.after_cut = lambda: self.srv.add("content/log.txt", new)
                dst = self.tmp / "log.txt"
                self.assertEqual(self.cli("get", "content/log.txt", str(dst))[0], 0)
                self.assertEqual(dst.read_bytes(), new)

    def test_get_retries_a_reply_that_ends_mid_piece(self):
        self.srv.add("content/film.mp4", b"complete file")
        self.srv.chunked_cut.add("content/film.mp4")
        dst = self.tmp / "film.mp4"
        self.assertEqual(self.cli("get", "content/film.mp4", str(dst))[0], 0)
        self.assertEqual(dst.read_bytes(), b"complete file")

    def test_get_checks_a_reply_that_states_no_length(self):
        self.srv.add("content/film.mp4", b"complete file")
        self.srv.no_length.add("content/film.mp4")
        self.srv.cuts["content/film.mp4"] = [6]                          # a short body, then the connection closes
        dst = self.tmp / "film.mp4"
        self.assertEqual(self.cli("get", "content/film.mp4", str(dst))[0], 0)
        self.assertEqual(dst.read_bytes(), b"complete file")
        self.assertEqual(len(self.gets()), 2)

    def test_a_failed_get_leaves_the_earlier_copy_and_no_stray_files(self):
        dst = self.tmp / "film.mp4"
        neighbour = self.tmp / "film.mp4.part"
        for name in ("an error reply", "a body cut short every time"):
            with self.subTest(failure=name):
                self.srv.reset()
                self.srv.add("content/film.mp4", b"new export", written=time.time())     # too new to resume
                self.srv.broken = {"content/film.mp4"} if name == "an error reply" else set()
                self.srv.cuts["content/film.mp4"] = [] if name == "an error reply" else [4] * 9
                dst.write_bytes(b"an earlier export")
                neighbour.write_bytes(b"someone else's file")
                code, text = self.cli("get", "content/film.mp4", str(dst))
                self.assertEqual(code, 1)
                self.assertIn("download failed", text)
                self.assertEqual(dst.read_bytes(), b"an earlier export")
                self.assertEqual(neighbour.read_bytes(), b"someone else's file")
                self.assertEqual(sorted(p.name for p in self.tmp.iterdir() if "film" in p.name), ["film.mp4", "film.mp4.part"])

    def test_get_restarts_for_416_and_changed_or_weak_etags(self):
        path = "content/version.bin"
        for name, new, first, second, requests in (
            ("shorter", b"tiny", '"old"', '"new"', [None, "bytes=5-", None]),
            ("changed", b"new contents", '"old"', '"new"', [None, "bytes=5-", None]),
            ("weak", b"new contents", 'W/"same"', 'W/"same"', [None, None]),
        ):
            with self.subTest(name=name):
                self.srv.reset()
                self.srv.add(path, b"old contents", written=LONG_AGO)
                self.srv.etags[path] = first
                self.srv.cuts[path] = [5]

                def change():
                    self.srv.add(path, new, written=LONG_AGO)
                    self.srv.etags[path] = second

                self.srv.after_cut = change
                dst = self.tmp / name
                code, text = self.cli("get", path, str(dst))
                self.assertEqual(code, 0, text)
                self.assertEqual(dst.read_bytes(), new)
                self.assertEqual([x[3] for x in self.gets()], requests)

    def test_unconfirmed_size_cannot_replace_existing_result(self):
        path = "content/large.bin"
        self.srv.add(path, b"replacement")
        self.srv.no_length.add(path)
        dst = self.tmp / "large.bin"
        dst.write_bytes(b"original")
        with patch.object(colab_files.Runtime, "meta", return_value={}):
            code, text = self.cli("get", path, str(dst))
        self.assertEqual(code, 1, text)
        self.assertEqual(dst.read_bytes(), b"original")

    def test_unrelated_partial_is_preserved(self):
        self.srv.add("content/report", b"result")
        neighbour = self.tmp / ".report.colab-part"
        neighbour.write_bytes(b"personal")
        code, text = self.cli("get", "content/report", str(self.tmp / "report"))
        self.assertEqual(code, 0, text)
        self.assertEqual(neighbour.read_bytes(), b"personal")
        self.assertEqual((self.tmp / "report").read_bytes(), b"result")

    def test_failed_malformed_connection_file_does_not_print_credentials(self):
        saved = self.tmp / "unreadable.json"
        saved.write_text('{"token":"test-secret",')
        code, text = self.cli("ls", "content", from_file=str(saved))
        self.assertEqual(code, 1)
        self.assertIn("connection file", text)
        self.assertNotIn("test-secret", text)

    def test_service_echoing_secret_in_filename_is_redacted(self):
        self.srv.add("content/test-secret", b"result")
        self.srv.token = "test-secret"
        code, text = self.cli("ls", "content", token=self.srv.token)
        self.assertEqual(code, 0)
        self.assertNotIn("test-secret", text)

    def test_download_does_not_truncate_a_link_at_the_partial_path(self):
        self.srv.add("content/report", b"result")
        outside = self.tmp / "other"
        outside.write_bytes(b"personal")
        link = self.tmp / ".report.colab-part"
        try:
            link.symlink_to(outside)
        except OSError:
            self.skipTest("symlink creation not permitted here")
        code, text = self.cli("get", "content/report", str(self.tmp / "report"))
        self.assertEqual(code, 1, text)
        self.assertTrue(link.is_symlink())
        self.assertEqual(outside.read_bytes(), b"personal")

    # sync

    def test_force_replaces_equal_size_without_time(self):
        dst = self.tmp / "f"
        dst.write_bytes(b"old")
        self.srv.add("content/f", b"new")
        with patch.object(colab_files.Runtime, "listing", return_value=[{"type": "file", "name": "f", "size": 3}]):
            code, text = self.cli("sync", "content", str(self.tmp))
            self.assertEqual(code, 0, text)
            self.assertIn("metadata only", text)
            self.assertEqual(dst.read_bytes(), b"old")
            code, text = self.cli("sync", "content", str(self.tmp), "--force")
            self.assertEqual(code, 0, text)
            self.assertEqual(dst.read_bytes(), b"new")

    def test_probe_timeout_is_not_a_missing_file_or_confirmed_expiry(self):
        self.fill(3)
        self.srv.ghosts.update(self.srv.files)
        with patch.object(colab_files.Runtime, "meta", side_effect=TimeoutError("test-secret")) as probe:
            self.srv.token = "test-secret"
            code, text = self.cli("sync", "content/out/frames", str(self.tmp / "out"), token="test-secret")
            self.assertEqual(code, 1, text)
            self.assertEqual(probe.call_count, 1)
            self.assertIn("3 files still to fetch", text)
            self.assertIn("could not verify", text)
            self.assertNotIn("test-secret", text)
            self.assertNotIn("no longer", text)
            code, text = self.cli("ls", "missing", token="test-secret")
            self.assertEqual(code, 1, text)
            self.assertIn("could not verify", text)
            self.assertNotIn("not found", text)

    def test_runtime_rejects_malformed_urls_and_headers_without_echoing_them(self):
        for url, token in (("https://", "secret"), ("https://secret@localhost", "token"),
                           (self.url + "?secret", "token"), (self.url, "secret\nBad: value")):
            with self.subTest(url=url):
                with self.assertRaises(SystemExit) as exc:
                    colab_files.Runtime(url, token)
                self.assertNotIn("secret", str(exc.exception))


    def test_sync_copies_the_tree_then_skips_then_repairs(self):
        self.fill(5)
        self.srv.add("content/out/frames/notes.txt", b"x")
        self.srv.add("content/out/frames/v2/g.png", b"deep")
        dst = self.tmp / "frames"
        code, text = self.cli("sync", "content/out/frames", str(dst), "--ext", ".png")
        self.assertEqual(code, 0)
        self.assertIn("6 downloaded, 0 already here, 0 failed", text)
        self.assertEqual((dst / "v2" / "g.png").read_bytes(), b"deep")
        self.assertFalse((dst / "notes.txt").exists())
        self.assertIn("0 downloaded, 6 already here", self.cli("sync", "content/out/frames", str(dst), "--ext", ".png")[1])
        (dst / "f00002.png").write_bytes(b"short")                       # a damaged copy is fetched again
        self.assertIn("1 downloaded, 5 already here", self.cli("sync", "content/out/frames", str(dst), "--ext", ".png")[1])
        self.assertEqual((dst / "f00002.png").read_bytes(), b"frame 2")
        self.assertEqual([p.name for p in dst.rglob("*part")], [])

    def test_sync_clears_what_a_killed_run_left_behind(self):
        self.fill(3)
        dst = self.tmp / "frames"
        dst.mkdir()
        (dst / "f00000.png").write_bytes(b"frame 0")                     # landed before the earlier run was killed
        (dst / ".f00001.png.colab-part").write_bytes(b"fra")             # was arriving when it was killed
        self.assertIn("3 downloaded, 0 already here, 0 failed", self.cli("sync", "content/out/frames", str(dst))[1])
        self.assertEqual(sorted(p.name for p in dst.iterdir()), ["f00000.png", "f00001.png", "f00002.png"])
        self.assertEqual((dst / "f00001.png").read_bytes(), b"frame 1")

    def test_sync_flat_stays_in_the_top_folder(self):
        self.fill(2)
        self.srv.add("content/out/frames/v2/g.png", b"deep")
        dst = self.tmp / "frames"
        self.assertIn("2 downloaded", self.cli("sync", "content/out/frames", str(dst), "--flat")[1])
        self.assertFalse((dst / "v2").exists())

    def test_sync_leaves_unfinished_work_on_the_runtime(self):
        self.fill(2)
        for name in ("f00002.tmp.png", "film.mp4.part", "notes.tmp"):
            self.srv.add("content/out/frames/" + name, b"half")
        dst = self.tmp / "frames"
        self.assertIn("2 downloaded, 0 already here, 0 failed", self.cli("sync", "content/out/frames", str(dst))[1])
        self.assertEqual(sorted(p.name for p in dst.iterdir()), ["f00000.png", "f00001.png"])

    def test_sync_replaces_a_stale_copy_of_the_same_size(self):
        for name, age in (("years older", 280_000_000), ("thirty seconds older", 30)):
            with self.subTest(local_copy=name):
                self.srv.reset()
                self.fill(1)
                remote_time = self.srv.written["content/out/frames/f00000.png"]
                dst = self.tmp / ("frames " + name)
                dst.mkdir()
                (dst / "f00000.png").write_bytes(b"wrong!!")             # same length as b"frame 0", drawn earlier
                os.utime(dst / "f00000.png", (remote_time - age, remote_time - age))
                self.assertIn("1 downloaded, 0 already here", self.cli("sync", "content/out/frames", str(dst))[1])
                self.assertEqual((dst / "f00000.png").read_bytes(), b"frame 0")
                self.assertAlmostEqual((dst / "f00000.png").stat().st_mtime, remote_time, delta=2)
                self.assertIn("0 downloaded, 1 already here", self.cli("sync", "content/out/frames", str(dst))[1])

    def test_sync_of_2000_files_and_a_second_run_that_fetches_nothing(self):
        self.fill(2000)
        dst = self.tmp / "frames"
        code, text = self.cli("sync", "content/out/frames", str(dst))
        self.assertEqual(code, 0)
        self.assertIn("2000 downloaded, 0 already here, 0 failed", text)
        self.assertEqual({p.name: p.read_bytes() for p in dst.iterdir()},
                         {f.split("/")[-1]: b for f, b in self.srv.files.items()})
        self.srv.log.clear()
        self.assertIn("0 downloaded, 2000 already here, 0 failed", self.cli("sync", "content/out/frames", str(dst))[1])
        self.assertEqual(self.gets(), [])

    def test_sync_stops_when_the_token_expires_and_finishes_with_a_new_one(self):
        for workers, most in (("1", 1), ("8", 8)):
            with self.subTest(workers=workers):
                self.srv.reset()
                self.fill(400)
                self.srv.expire_after = 10
                dst = self.tmp / ("frames" + workers)
                code, text = self.cli("sync", "content/out/frames", str(dst), "--workers", workers)
                self.assertEqual(code, 3, text)
                self.assertIn("10 downloaded, 0 already here, 0 failed", text)
                self.assertIn("390 files still to fetch", text)
                self.assertEqual(len([e for e in self.srv.log if e[1] == "api/contents"]), 1)
                self.assertIn("get_runtime", text)
                self.assertEqual(len(list(dst.iterdir())), 10)
                self.assertLessEqual(len(self.gets()) - 10, most)          # requests sent after the token died
                code, text = self.cli("sync", "content/out/frames", str(dst), token="renewed")
                self.assertEqual(code, 0)
                self.assertIn("390 downloaded, 10 already here, 0 failed", text)
                self.assertEqual({p.name: p.read_bytes() for p in dst.iterdir()},
                                 {f.split("/")[-1]: b for f, b in self.srv.files.items()})

    def test_sync_reports_a_file_that_left_the_runtime_and_fetches_the_rest(self):
        self.fill(5)
        self.srv.ghosts.add("content/out/frames/f00003.png")
        code, text = self.cli("sync", "content/out/frames", str(self.tmp / "frames"))
        self.assertEqual(code, 1)
        self.assertIn("4 downloaded, 0 already here, 1 failed", text)
        self.assertIn("f00003.png no longer on the runtime", text)

    def test_sync_copies_the_rest_when_one_folder_cannot_be_listed(self):
        self.srv.add("content/out/a/one.png", b"1")
        self.srv.add("content/out/b/two.png", b"2")
        self.srv.broken_dirs.add("content/out/a")
        dst = self.tmp / "out"
        code, text = self.cli("sync", "content/out", str(dst))
        self.assertEqual(code, 1)
        self.assertIn("content/out/a could not be listed (HTTP 500)", text)
        self.assertEqual((dst / "b" / "two.png").read_bytes(), b"2")

    def test_sync_reports_names_this_disk_cannot_tell_apart(self):
        if not colab_files._one_name_per_case(self.tmp):
            self.skipTest("this disk keeps Frame.png and frame.png apart")
        self.srv.add("content/out/Frame.png", b"one")
        self.srv.add("content/out/frame.png", b"two")
        self.srv.add("content/out/Take/a.png", b"a")
        self.srv.add("content/out/take/b.png", b"b")
        dst = self.tmp / "out"
        code, text = self.cli("sync", "content/out", str(dst))
        self.assertEqual(code, 1)
        self.assertIn("2 failed", text)
        self.assertIn("only by upper and lower case", text)
        self.assertEqual(len(self.gets()), 2)                            # one file and one folder were copied, whole
        self.assertEqual(len([p for p in dst.rglob("*") if p.is_file()]), 2)

    def test_sync_refuses_names_that_would_land_somewhere_else(self):
        self.srv.add("content/out/ok.png", b"fine")
        self.srv.add("content/out/..\\..\\escaped.png", b"no")
        if os.name == "nt":
            self.srv.add("content/out/take.png.", b"alias of take.png on Windows")
        dst = self.tmp / "deep" / "out"
        code, text = self.cli("sync", "content/out", str(dst))
        self.assertEqual(code, 1)
        self.assertIn("its name cannot be used on this machine", text)
        self.assertEqual(sorted(p.name for p in self.tmp.rglob("*.png*")), ["ok.png"])

    # the token and the saved connection file

    def test_an_expired_token_and_a_missing_path_are_told_apart(self):
        code, text = self.cli("ls", "content", token="old")
        self.assertEqual(code, 3)
        self.assertIn("get_runtime", text)
        code, text = self.cli("ls", "content/nope")
        self.assertEqual(code, 1)
        self.assertIn("not found on the runtime", text)
        self.assertNotIn("get_runtime", text)

    def test_local_runtime_token_bypasses_proxies(self):
        with patch.dict(os.environ, {"HTTP_PROXY": self.other_url, "http_proxy": self.other_url,
                                     "NO_PROXY": "", "no_proxy": ""}):
            code, text = self.cli("ls", "content")
        self.assertFalse(self.other.log)
        self.assertEqual(code, 0, text)

    def test_upload_needs_a_confirmed_size(self):
        local = self.tmp / "example"
        local.write_bytes(b"hello")
        with patch.object(colab_files.Runtime, "record", return_value={"type": "file"}):
            code, text = self.cli("put", str(local), "example")
        self.assertEqual(code, 1)
        self.assertIn("verify the upload size", text)

    def test_the_token_is_not_sent_to_another_address(self):
        self.srv.redirect_to = self.other_url
        code, text = self.cli("get", "content/moved.bin", str(self.tmp / "moved.bin"))
        self.assertEqual(code, 1)
        self.assertIn("redirect to another address refused", text)
        self.assertEqual(self.other.log, [])
        with self.assertRaises(SystemExit):
            colab_files.Runtime("http://example.com", "t")

    def test_a_network_that_answers_in_place_of_the_runtime_is_named(self):
        class Filter(socketserver.BaseRequestHandler):          # answers a TLS hello with a plain redirect, as a web filter did on 4 Dec 2026
            def handle(self):
                self.request.recv(4096)
                self.request.sendall(b"HTTP/1.1 302 Found\r\nLocation: https://filter.invalid/warn.html\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")

        srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Filter)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {"COLAB_URL": "https://127.0.0.1:%d" % srv.server_address[1], "COLAB_TOKEN": "tok"}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = colab_files.main(["ls", "content"])
        self.assertEqual(code, 1)
        self.assertIn("could not reach the runtime at 127.0.0.1", err.getvalue())
        self.assertIn("answers in place of the runtime", err.getvalue())
        out, err, began = io.StringIO(), io.StringIO(), time.time()     # a download says the same, and at once, not after its retries
        with patch.dict(os.environ, {"COLAB_URL": "https://127.0.0.1:%d" % srv.server_address[1], "COLAB_TOKEN": "tok"}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = colab_files.main(["get", "content/film.mp4", str(self.tmp / "film.mp4")])
        self.assertEqual(code, 1)
        self.assertIn("answers in place of the runtime", err.getvalue())
        self.assertLess(time.time() - began, 5)

    def test_reads_the_saved_result_in_the_shapes_clients_write(self):
        shapes = {"plain": lambda r: r, "nested": lambda r: {"runtime": r},
                  "as text": lambda r: {"content": [{"type": "text", "text": json.dumps(r)}]}}
        for name, wrap in shapes.items():
            with self.subTest(shape=name):
                self.assertEqual(self.cli("ls", "content", from_file=self.saved(wrap=wrap))[0], 0)
        self.assertEqual(self.cli("ls", "content", from_file=self.saved(encoding="utf-16"))[0], 0)
        two = lambda r: {"runtimes": [r, dict(r, connectionInfo=dict(r["connectionInfo"], url=self.other_url))]}
        code, text = self.cli("ls", "content", from_file=self.saved(wrap=two))
        self.assertEqual(code, 1)
        self.assertIn("more than one runtime", text)
        code, text = self.cli("ls", "content", from_file=self.saved(wrap=lambda r: {"name": r["name"]}))
        self.assertIn("no connectionInfo", text)

    # --runtime: the script fetches the address and the token itself

    def signed_in(self, saved_project="my-project", **more):
        saved = self.tmp / "adc.json"
        fields = {"type": "authorized_user", "client_id": "id", "client_secret": "client-s3cret-value", "refresh_token": "saved-sign-in-token"}
        if saved_project:
            fields["quota_project_id"] = saved_project
        saved.write_text(json.dumps(fields))
        env = {"COLAB_MCP_URL": self.url + "/mcp", "COLAB_TOKEN_URL": self.url + "/token", "GOOGLE_APPLICATION_CREDENTIALS": str(saved)}
        env.update(more)
        return patch.dict(os.environ, env)

    def by_name(self, *args, runtime="runtimes/r-1"):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = colab_files.main(["--runtime", runtime, *args])
            except SystemExit as e:
                code, _ = 1, err.write(str(e))
        return code, out.getvalue() + err.getvalue()

    def test_a_runtime_named_on_the_command_line_needs_no_token_from_the_caller(self):
        self.fill(3)
        with self.signed_in():
            code, text = self.by_name("sync", "content/out/frames", str(self.tmp / "frames"))
        self.assertEqual(code, 0, text)
        self.assertIn("3 downloaded", text)
        self.assertEqual((self.srv.runtime_asks, self.srv.asked_project), (1, "my-project"))

    def test_the_project_comes_from_the_same_places_as_for_the_connection_helper(self):
        with self.signed_in(saved_project=None, GOOGLE_CLOUD_QUOTA_PROJECT="from-the-environment"):
            os.environ.pop("COLAB_QUOTA_PROJECT", None)
            code, text = self.by_name("ls", "content")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.srv.asked_project, "from-the-environment")
        with self.signed_in(saved_project=None):
            os.environ.pop("COLAB_QUOTA_PROJECT", None)
            os.environ.pop("GOOGLE_CLOUD_QUOTA_PROJECT", None)
            code, text = self.by_name("ls", "content")
        self.assertEqual(code, 1)
        self.assertIn("set-quota-project", text)
        self.assertIn("pass it with --from", text)

    def test_a_named_runtime_gets_a_new_token_when_one_expires_and_the_sync_finishes(self):
        self.fill(400)
        self.srv.expire_after = 10
        dst = self.tmp / "frames"
        with self.signed_in():
            code, text = self.by_name("sync", "content/out/frames", str(dst))
        self.assertEqual(code, 0, text)
        self.assertIn("fetching a new one", text)
        self.assertEqual(len(list(dst.iterdir())), 400)
        self.assertEqual(self.srv.runtime_asks, 2)

    def test_a_named_runtime_without_a_usable_sign_in_points_to_the_other_way(self):
        with self.signed_in(GOOGLE_APPLICATION_CREDENTIALS=str(self.tmp / "none.json")):
            code, text = self.by_name("ls", "content")
        self.assertEqual(code, 1)
        self.assertIn("pass it with --from", text)
        with self.signed_in():
            code, text = self.by_name("ls", "content", runtime="runtimes/gone")
        self.assertEqual(code, 1)
        self.assertIn("did not give an address for runtimes/gone", text)

    def test_a_sign_in_without_the_colab_permission_names_the_repair_and_the_other_way(self):
        self.srv.no_colab_permission = True
        with self.signed_in():
            code, text = self.by_name("ls", "content")
        self.assertEqual(code, 1)
        self.assertIn("insufficient authentication scopes", text)
        self.assertIn("gcloud auth application-default login", text)
        self.assertIn("pass it with --from", text)

    def test_a_sign_in_that_was_withdrawn_points_to_the_other_way(self):
        self.srv.sign_in_withdrawn = True
        with self.signed_in():
            code, text = self.by_name("ls", "content")
        self.assertEqual(code, 1)
        self.assertIn("has ended or was withdrawn", text)
        self.assertIn("pass it with --from", text)
        self.assertEqual(self.srv.runtime_asks, 0)

    def test_address_and_token_from_the_environment(self):
        out = io.StringIO()
        with patch.dict(os.environ, {"COLAB_URL": self.url, "COLAB_TOKEN": "tok"}), contextlib.redirect_stdout(out):
            self.assertEqual(colab_files.main(["ls", ""]), 0)
        self.assertIn("content", out.getvalue())

    def test_local_non_http_schemes_are_rejected(self):
        for bad in ("file://localhost/etc/passwd", "ftp://localhost/x", "http://example.com"):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                colab_files.Runtime(bad, "t")

    def test_sync_blocks_symlink_escaping_destination(self):
        outside = self.tmp / "outside.png"
        outside.write_bytes(b"keep-me")
        dst = self.tmp / "out"
        dst.mkdir()
        try:
            (dst / "ok.png").symlink_to(outside)
        except OSError:
            self.skipTest("symlink creation not permitted here")
        self.srv.add("content/out/ok.png", b"overwritten")
        code, text = self.cli("sync", "content/out", str(dst))
        self.assertEqual(code, 1)
        self.assertIn("symlink", text)
        self.assertEqual(outside.read_bytes(), b"keep-me")

    def test_http_401_triggers_expired_exit_code(self):
        rt = colab_files.Runtime(self.url, "secret-proxy-tok")
        err_401 = urllib.error.HTTPError(self.url + "/api/contents/content?secret-proxy-tok", 401, "Unauthorized", {}, io.BytesIO(b""))
        self.addCleanup(err_401.close)
        out, err = io.StringIO(), io.StringIO()
        args = types.SimpleNamespace(cmd="ls", remote="content", runtime=None)
        with patch.object(rt, "listing", side_effect=err_401), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = colab_files.run(rt, args)
        self.assertEqual(code, colab_files.EXPIRED_EXIT)
        self.assertIn("the token has expired", err.getvalue())
        self.assertNotIn("secret-proxy-tok", err.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
