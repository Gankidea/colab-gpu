#!/usr/bin/env python3
"""Connect an agent to Google's hosted Colab MCP server, using your own Google sign-in.

Google's server needs a Google sign-in that most agent clients cannot do by themselves. This program sits between the
two. Your agent client starts it as a local MCP server and talks to it over standard input and output. It forwards each
message to https://colaboratory.googleapis.com/mcp with your sign-in attached, and renews that sign-in every hour.

Set up once. The sign-in is Google's own and is kept by gcloud, not by this program:

  gcloud auth application-default login "--scopes=openid,https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/userinfo.email,https://www.googleapis.com/auth/colaboratory"
  gcloud auth application-default set-quota-project YOUR_PROJECT_ID

Check it. This creates nothing and costs nothing:

  python colab_mcp_bridge.py --check

Then add it to your agent client as a local (stdio) MCP server:

  command: python
  args:    ["/path/to/colab_mcp_bridge.py"]

YOUR_PROJECT_ID is a Google Cloud project of yours in which the API colaboratory.googleapis.com is enabled. The second
command saves it beside the sign-in, where this program and colab_files.py both find it. To use another project, pass
--project or set COLAB_QUOTA_PROJECT in the environment. Where `python` is not Python 3, use `python3`.

Python 3.9+ target, standard library only.
"""
import argparse, io, json, math, os, re, sys, threading, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

GOOGLE_MCP_URL = "https://colaboratory.googleapis.com/mcp"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
NEWEST_REVISION = "2025-11-25"     # the newest MCP revision this program speaks; a newer request is answered with this one
READ_TIMEOUT = 660                 # the server itself cuts a call off after 600 seconds
RENEW_BEFORE = 120                 # seconds before a token's end at which a new one is fetched
LOGIN = ('gcloud auth application-default login "--scopes=openid,https://www.googleapis.com/auth/cloud-platform,'
         'https://www.googleapis.com/auth/userinfo.email,https://www.googleapis.com/auth/colaboratory"')
SAVE_PROJECT = "gcloud auth application-default set-quota-project YOUR_PROJECT_ID"
HIDDEN = []                        # every secret this run has held, so that none can appear in anything it prints
HIDDEN_LOCK = threading.Lock()


class SetupError(Exception):
    """Something the person has to fix. The message says what."""


class RenewFailed(Exception):
    """Google could not be reached to renew the token, or was too busy. Worth another try later."""


def remember_secret(*secrets):
    with HIDDEN_LOCK:
        for secret in secrets:
            if secret and secret not in HIDDEN:
                HIDDEN.append(secret)


def scrub(text):
    with HIDDEN_LOCK:
        secrets = list(HIDDEN)
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<hidden>")
            encoded = urllib.parse.quote(secret, safe="")
            if encoded and encoded != secret:
                text = text.replace(encoded, "<hidden>")
    return text


def scrub_payload(value, envelope=False):
    """Redact strings before JSON escaping, without changing numbers or protocol identifiers."""
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, list):
        return [scrub_payload(item, envelope) for item in value]
    if isinstance(value, dict):
        return {scrub(key): item if envelope and key in ("id", "jsonrpc") else scrub_payload(item)
                for key, item in value.items()}
    return value


def log(text):
    sys.stderr.write("[colab-mcp-bridge] %s\n" % scrub(str(text)))
    sys.stderr.flush()


def address(setting, google):
    """Google's address. The setting exists for the tests and may only name an http(s) address on this machine."""
    url = os.environ.get(setting)
    if not url:
        return google
    try:
        parsed = urllib.parse.urlsplit(url)
        valid = (parsed.scheme in ("http", "https") and parsed.hostname in ("127.0.0.1", "localhost", "::1")
                 and parsed.username is None and parsed.port != 0)
    except ValueError:
        valid = False
    if not valid:
        raise SetupError("%s is set to an address that is not on this machine (or not http/https). It exists for tests only: unset it." % setting)
    return url


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """The sign-in goes to the address it was meant for and nowhere else, so no redirect is followed."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "a redirect, which is refused", headers, fp)


OPENER = urllib.request.build_opener(_NoRedirects)
LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirects)


def opener(url):
    # Loopback overrides must stay local even if the user has a system HTTP proxy.
    return OPENER if url in (GOOGLE_TOKEN_URL, GOOGLE_MCP_URL) else LOCAL_OPENER


def credentials_file():
    """Where gcloud keeps the sign-in made by `gcloud auth application-default login`."""
    named = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if named:
        return Path(named)
    if os.environ.get("CLOUDSDK_CONFIG"):
        return Path(os.environ["CLOUDSDK_CONFIG"]) / "application_default_credentials.json"
    if os.name == "nt":
        return Path(os.environ.get("APPDATA", str(Path.home()))) / "gcloud" / "application_default_credentials.json"
    return Path.home() / ".config" / "gcloud" / "application_default_credentials.json"


class SignIn:
    """Access tokens made from the renewable sign-in that gcloud saved. Nothing is written back to disk."""

    def __init__(self, token_url, path=None):
        self.token_url, self.path = token_url, Path(path) if path else credentials_file()
        self.lock = threading.Lock()
        self.token, self.ends, self.wait_until = None, 0.0, 0.0
        again = "Run:\n  " + LOGIN
        if not self.path.is_file():
            raise SetupError("no Google sign-in found at %s. %s" % (self.path, again))
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (ValueError, OSError):
            saved = None
        wanted = ("client_id", "client_secret", "refresh_token")
        if not isinstance(saved, dict) or saved.get("type") != "authorized_user" or not all(
                isinstance(saved.get(k), str) and saved.get(k) for k in wanted):
            raise SetupError("%s does not hold a personal Google sign-in made by gcloud. %s" % (self.path, again))
        self.saved = saved
        remember_secret(saved["refresh_token"], saved["client_secret"])

    @property
    def project(self):
        return self.saved.get("quota_project_id")

    def _renew(self):
        form = urllib.parse.urlencode({"grant_type": "refresh_token", "client_id": self.saved["client_id"],
                                       "client_secret": self.saved["client_secret"],
                                       "refresh_token": self.saved["refresh_token"]}).encode()
        req = urllib.request.Request(self.token_url, data=form, method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with opener(self.token_url).open(req, timeout=60) as r:
                got = json.loads(r.read())
            token = got["access_token"]
            lifetime = float(got.get("expires_in", 3600))
            if not isinstance(token, str) or not token or not math.isfinite(lifetime) or lifetime <= 0:
                raise ValueError
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            e.close()
            if "invalid_grant" in body:
                raise SetupError("the Google sign-in has ended or was withdrawn. Run again:\n  " + LOGIN)
            if "invalid_client" in body or e.code in (400, 401, 403):
                raise SetupError("Google did not accept the saved sign-in (HTTP %d). Run again:\n  %s" % (e.code, LOGIN))
            raise RenewFailed("Google answered HTTP %d when asked to renew the sign-in" % e.code)
        except (ValueError, TypeError, OverflowError, KeyError):
            raise RenewFailed("could not renew the sign-in: invalid token response from Google")
        except OSError as e:
            raise RenewFailed("could not renew the sign-in with Google: %s" % e)
        remember_secret(token)
        self.token, self.ends = token, time.time() + lifetime

    def get(self, rejected=None):
        """A token to use. `rejected` is a token the server has just refused: it is replaced, once, however many
        calls report it."""
        with self.lock:
            now = time.time()
            if rejected is not None:
                if self.token == rejected:
                    try:
                        self._renew()
                    except RenewFailed as e:
                        raise SetupError(str(e))
                return self.token
            if self.token and now < self.ends - RENEW_BEFORE:
                return self.token
            if self.token and now < self.ends - 5 and now < self.wait_until:
                return self.token                              # renewal failed a moment ago and this one still works
            try:
                self._renew()
            except RenewFailed as e:
                if self.token and now < self.ends - 5:
                    self.wait_until = now + 30
                    log("%s; carrying on with the token that is still good" % e)
                    return self.token
                raise SetupError(str(e))
            return self.token


def events(resp):
    """The JSON messages in an event stream, each handed over as soon as its closing blank line has arrived.
    Lines may end in LF, CR or CRLF. An event that is cut off before its blank line is dropped."""
    buf, data, first = b"", [], True
    while True:
        chunk = resp.read1(65536)
        buf += chunk
        while True:
            m = re.search(rb"\r\n|\n|\r", buf)
            if not m or (chunk and m.group() == b"\r" and m.end() == len(buf)):
                break                                          # a CR at the very end may be half of a CRLF
            text, buf = buf[:m.start()].decode("utf-8", "replace"), buf[m.end():]
            if first:
                text, first = text.lstrip(chr(0xFEFF)), False
            if text == "":
                if data:
                    yield json.loads("\n".join(data))
                data = []
            elif text.startswith("data:"):
                data.append(text[6:] if text[5:6] == " " else text[5:])
        if not chunk:
            return


class Call:
    """One message from the client, and the requests in it that still wait for an answer. Each gets exactly one."""

    def __init__(self, bridge, msg):
        self.bridge = bridge
        members = msg if isinstance(msg, list) else [msg]
        self.waiting = [m["id"] for m in members if isinstance(m, dict) and "method" in m and m.get("id") is not None]
        self.seen = []

    def forward(self, obj):
        """Pass on what the server sent, apart from a second answer to a request that already has one."""
        out = []
        for m in (obj if isinstance(obj, list) else [obj]):
            if not isinstance(m, dict) or m.get("jsonrpc") != "2.0":
                continue
            if "method" not in m:
                if ("result" in m) == ("error" in m) or m.get("id") not in self.waiting:
                    continue
                self.waiting.remove(m["id"])
            out.append(m)
        self.seen.extend(out)
        if out:
            self.bridge.write(out if isinstance(obj, list) else out[0])

    def fail(self, text):
        """Answer every request that is still waiting with one error. Without any, the text goes to the log."""
        if not self.waiting:
            log(text)
        for msg_id in self.waiting:
            err = {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32000, "message": scrub(text)}}
            self.seen.append(err)
            self.bridge.write(err)
        self.waiting = []


class Bridge:
    def __init__(self, sign_in, project, mcp_url, out=None):
        self.sign_in, self.project, self.mcp_url = sign_in, project, mcp_url
        self.out = out or sys.stdout
        self.out_lock, self.state_lock = threading.Lock(), threading.Lock()
        self.session_id, self.revision = None, None

    def write(self, obj):
        line = json.dumps(scrub_payload(obj, envelope=True), ensure_ascii=False, separators=(",", ":"))
        with self.out_lock:
            self.out.write(line + "\n")
            self.out.flush()

    def _send(self, body, token):
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "Authorization": "Bearer " + token, "x-goog-user-project": self.project}
        with self.state_lock:
            if self.session_id:
                headers["Mcp-Session-Id"] = self.session_id
            if self.revision and self.revision >= "2025-06-18":
                headers["MCP-Protocol-Version"] = self.revision
        req = urllib.request.Request(self.mcp_url, data=body, method="POST", headers=headers)
        return opener(self.mcp_url).open(req, timeout=READ_TIMEOUT)

    def post(self, body):
        """One message to the server. A 401 means the token was not accepted: renew it once and send again."""
        token = self.sign_in.get()
        try:
            return self._send(body, token)
        except urllib.error.HTTPError as e:
            if e.code != 401:
                raise
            e.close()
            return self._send(body, self.sign_in.get(rejected=token))

    def handle(self, msg):
        """Forward one message from the client and pass on whatever the server answers. Returns what was passed on."""
        call = Call(self, msg)
        try:
            resp = self.post(json.dumps(msg, ensure_ascii=False).encode("utf-8"))
        except SetupError as e:
            call.fail(str(e))
            return call.seen
        except urllib.error.HTTPError as e:
            try:
                raw = e.read()
            except Exception:
                raw = b""
            e.close()
            body = raw.decode("utf-8", "replace").strip()
            try:                                                # a refusal can itself be a proper answer, plain or as an event stream
                answers = list(events(io.BytesIO(raw))) if body.startswith(("event:", "data:")) else [json.loads(body)]
                for answer in answers:
                    members = answer if isinstance(answer, list) else [answer]
                    if members and all(isinstance(m, dict) and m.get("jsonrpc") == "2.0" for m in members):
                        call.forward(answer)
            except ValueError:
                pass
            if call.waiting or not call.seen:
                call.fail("Colab answered HTTP %d: %s" % (e.code, body[:500] or e.reason))
            return call.seen
        except Exception as e:
            call.fail("could not reach Colab: %s" % e)
            return call.seen
        try:
            with resp:
                sid = resp.headers.get("Mcp-Session-Id")
                if sid:
                    remember_secret(sid)
                    with self.state_lock:
                        self.session_id = sid
                if resp.status not in (202, 204):
                    if "text/event-stream" in (resp.headers.get("Content-Type") or "").lower():
                        for message in events(resp):
                            call.forward(message)
                    else:
                        body = resp.read().decode("utf-8", "replace").strip()
                        if body:
                            call.forward(json.loads(body))
        except ValueError:
            call.fail("Colab sent an answer that is not JSON")
        except Exception as e:
            call.fail("the connection to Colab broke while it was answering: %s" % e)
        if call.waiting:
            call.fail("Colab ended its answer without a result for this request")
        return call.seen

    def initialize(self, msg):
        """The opening message. A revision newer than this program speaks is asked for as the newest it does speak."""
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        if str(params.get("protocolVersion", "")) > NEWEST_REVISION:
            msg = dict(msg, params=dict(params, protocolVersion=NEWEST_REVISION))
        for answer in self.handle(msg):
            agreed = answer.get("result", {}).get("protocolVersion") if isinstance(answer, dict) and isinstance(answer.get("result"), dict) else None
            if agreed:
                with self.state_lock:
                    self.revision = str(agreed)

    def serve(self, lines):
        work, side = ThreadPoolExecutor(max_workers=32), ThreadPoolExecutor(max_workers=4)
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                log("a line that is not JSON was skipped")
                continue
            method = msg.get("method") if isinstance(msg, dict) else None
            if method == "initialize":
                self._guarded(self.initialize, msg)             # alone, so that what follows carries what it agreed
            elif method == "notifications/initialized":
                self._guarded(self.handle, msg)                 # delivered before anything sent after it
            elif isinstance(msg, dict) and ("method" not in msg or "id" not in msg):
                side.submit(self._guarded, self.handle, msg)    # answers and notifications never queue behind long calls
            else:
                work.submit(self._guarded, self.handle, msg)
        work.shutdown(wait=True)
        side.shutdown(wait=True)

    def _guarded(self, do, msg):
        try:
            do(msg)
        except Exception as e:
            log("a message could not be handled: %s" % e)


def fix_for(text):
    """The repair for a refusal, from the words Google uses."""
    if "insufficient authentication scopes" in text:
        return "the sign-in lacks the Colab permission. Run:\n  " + LOGIN
    if "SERVICE_DISABLED" in text or "has not been used in project" in text or "it is disabled" in text:
        return "enable the API in your project:\n  gcloud services enable colaboratory.googleapis.com --project YOUR_PROJECT_ID"
    if "not found or deleted" in text:
        return "Google does not know that project. Check its id, and save the right one:\n  " + SAVE_PROJECT
    if "USER_PROJECT_DENIED" in text or "serviceusage.services.use" in text:
        return "your account may not use that project. Save a project of your own:\n  " + SAVE_PROJECT
    if "quota project" in text:
        return ("save a Google Cloud project of yours beside the sign-in, and enable the API in it:\n  " + SAVE_PROJECT + "\n"
                "  gcloud services enable colaboratory.googleapis.com --project YOUR_PROJECT_ID")
    return None


def project_for(sign_in, named=None):
    """The project to call through: the one named, else one of two environment variables, else the one gcloud saved."""
    return named or os.environ.get("COLAB_QUOTA_PROJECT") or os.environ.get("GOOGLE_CLOUD_QUOTA_PROJECT") or sign_in.project


def check(bridge):
    """Sign in, list the tools and ask what machines the account may request. Creates nothing."""
    class Quiet:
        def write(self, text):
            pass

        def flush(self):
            pass

    bridge.out = Quiet()

    def ask(msg_id, method, params):
        msg = {"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params}
        seen = bridge.handle(msg)
        return next((m for m in seen if isinstance(m, dict) and m.get("id") == msg_id and ("result" in m or "error" in m)), {})

    def refused(answer):
        text = json.dumps(scrub_payload(answer.get("error") or answer.get("result") or "no answer"))
        print("NOT CONNECTED. Colab said: " + text[:300])
        if fix_for(text):
            print("Fix: " + fix_for(text))
        return 1

    first = ask(1, "initialize", {"protocolVersion": NEWEST_REVISION, "capabilities": {},
                                  "clientInfo": {"name": "colab-mcp-bridge-check", "version": "1"}})
    if not isinstance(first.get("result"), dict):
        return refused(first)
    revision = first["result"].get("protocolVersion")
    if not isinstance(revision, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", revision) or revision > NEWEST_REVISION:
        raise SetupError("initialize returned an invalid or unsupported protocolVersion; check the MCP endpoint")
    bridge.revision = revision
    bridge.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
    listed = ask(2, "tools/list", {})
    tools = listed.get("result", {}).get("tools") if isinstance(listed.get("result"), dict) else None
    if "error" in listed:
        return refused(listed)
    if not isinstance(tools, list) or not any(isinstance(t, dict) and t.get("name") == "list_runtime_specs" for t in tools):
        raise SetupError("tools/list did not include list_runtime_specs; check that you selected the hosted Colab MCP")
    specs = ask(3, "tools/call", {"name": "list_runtime_specs", "arguments": {}})
    result = specs.get("result")
    if not isinstance(result, dict) or result.get("isError"):
        return refused(specs)
    data = result.get("structuredContent")
    if data is None and isinstance(result.get("content"), list):
        for part in result["content"]:
            if isinstance(part, dict) and part.get("type") == "text":
                try:
                    data = json.loads(part["text"])
                except (ValueError, TypeError, KeyError):
                    continue
                if isinstance(data, dict) and "runtimeSpecs" in data:
                    break
    rows = data.get("runtimeSpecs") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) and isinstance(row.get("key"), dict)
                                             and isinstance(row["key"].get("variant"), str) for row in rows):
        raise SetupError("list_runtime_specs returned an unrecognized runtimeSpecs structure; check the MCP version")
    gpu = [row for row in rows if row["key"]["variant"] == "VARIANT_GPU"]
    eligible = sum(row.get("eligible") is True for row in gpu)
    print("CONNECTED: %d tools, %d GPU options listed for this account. %d marked eligible; no runtime allocated by this check."
          % (len(tools), len(gpu), eligible))
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", newline="\n")
    ap = argparse.ArgumentParser(description="Connect an agent to Google's hosted Colab MCP server.")
    ap.add_argument("--project", help="a Google Cloud project of yours with colaboratory.googleapis.com enabled, "
                                      "in place of the one gcloud saved")
    ap.add_argument("--check", action="store_true", help="test the sign-in and the connection, then stop")
    args = ap.parse_args(argv)
    try:
        mcp_url, token_url = address("COLAB_MCP_URL", GOOGLE_MCP_URL), address("COLAB_TOKEN_URL", GOOGLE_TOKEN_URL)
        sign_in = SignIn(token_url)
        project = project_for(sign_in, args.project)
        if not project:
            raise SetupError("name your Google Cloud project: run `%s`, or pass --project YOUR_PROJECT_ID" % SAVE_PROJECT)
        bridge = Bridge(sign_in, project, mcp_url)
        if args.check:
            return check(bridge)
        sign_in.get()                                   # fail now, with a clear message, when the sign-in is not usable
    except SetupError as e:
        if args.check:
            print("NOT CONNECTED: %s" % scrub(str(e)))
        else:
            log(str(e))
        return 1
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    bridge.serve(sys.stdin)
    return 0


if __name__ == "__main__":
    sys.exit(main())
