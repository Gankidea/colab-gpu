#!/usr/bin/env python3
"""Move files between this machine and a Colab runtime, outside the chat.

Name the runtime, and the script fetches its address and a token by itself with this machine's Google sign-in, the one
`colab_mcp_bridge.py` beside this file uses. No token passes through your hands, and a token that expires is replaced:

  python colab_files.py --runtime runtimes/r-... ls    content/film
  python colab_files.py --runtime runtimes/r-... mkdir content/film/src
  python colab_files.py --runtime runtimes/r-... put   render.py content/film/src/render.py
  python colab_files.py --runtime runtimes/r-... get   content/film/out/film.mp4 film.mp4
  python colab_files.py --runtime runtimes/r-... sync  content/film/out ./out

Where this machine has no such sign-in, the script says so. Then call the Colab MCP tool `get_runtime` yourself, save
its result as a JSON file in a temporary folder outside the project, because it holds a credential, and pass that
file's path with `--from` in place of `--runtime`. COLAB_URL and COLAB_TOKEN in the environment work too.

Remote paths are absolute without the leading slash: `content/film` is `/content/film`.
`put` makes the folders it needs and checks the size the service reports for what arrived.
`get` and `sync` download to a temporary file (`.<name>.colab-part`) and replace a file only after checking the new copy
against the size the service states. Within one run a dropped connection is retried, and a file that has stopped
changing continues from the bytes already received. A new process starts the file from byte zero.
`sync` copies the files in a folder and in every folder under it to this machine. It skips a file that is already here
with the same size and a modification time within two seconds (the same size alone when the runtime gives no time),
never removes a finished file, and can be run again after any interruption. It leaves unfinished work on the runtime:
names that end in `.tmp` or `.part` or contain `.tmp.`. `--ext .png` limits it to one
kind of file and `--flat` to the top folder. Use `--force` to fetch again even if the metadata matches.

Exit codes: 0 done. 1 something failed. 2 the command line was wrong. 3 the token in a `--from` file has expired: call
`get_runtime` again, save the new result and run the same command again. With `--runtime` that never comes up.

Python 3.9+ target, standard library only.
"""
import argparse, base64, concurrent.futures as cf, datetime, http.client, json, os, re, ssl, stat, sys, tempfile, threading, time
import urllib.error, urllib.parse, urllib.request
from email.utils import parsedate_to_datetime
from pathlib import Path

CHUNK = 16 * 1024 * 1024          # file bytes per upload request; the service accepts under 50 MB
RETRIES = 4
EXPIRED = "the token has expired: call get_runtime again, save the new result and run the same command again"
PROBE_ERROR = "could not verify runtime access; check the connection and try again"
EXPIRED_EXIT = 3                  # 2 is what the command-line parser uses for a wrong command line
WINDOWS_ONLY = {"CON", "PRN", "AUX", "NUL"} | {"%s%d" % (p, i) for p in ("COM", "LPT") for i in range(1, 10)}


class _SameAddressOnly(urllib.request.HTTPRedirectHandler):
    """The token may only reach the runtime's own address, so a redirect to any other address is refused."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        a, b = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if (a.scheme, a.netloc) != (b.scheme, b.netloc):
            raise urllib.error.HTTPError(req.full_url, code, "redirect to another address refused (%s)" % b.netloc, headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _stamp(text):
    """Seconds since 1970 for a time such as 2026-12-04T17:25:01.123456Z, or None when it cannot be read."""
    try:
        t = re.sub(r"\.(\d+)", lambda m: "." + (m.group(1) + "000000")[:6], str(text).strip().replace("Z", "+00:00"))
        d = datetime.datetime.fromisoformat(t)
        return (d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)).timestamp()
    except Exception:
        return None


def _settled(headers):
    """True when the file was last written at least two seconds before this reply. Its Last-Modified time is exact to
    the second, so only then does an unchanged Last-Modified prove that a later reply continues the same bytes."""
    try:
        return (parsedate_to_datetime(headers["Date"]) - parsedate_to_datetime(headers["Last-Modified"])).total_seconds() >= 2
    except Exception:
        return False


def _discard_matching_partial(partial, local):
    """Only discard an old scratch file when all its bytes are present in the finished download."""
    try:
        if partial.is_symlink() or partial.stat().st_size >= local.stat().st_size:
            return
        with partial.open("rb") as old, local.open("rb") as new:
            for block in iter(lambda: old.read(1 << 20), b""):
                if block != new.read(len(block)):
                    return
        partial.unlink()
    except OSError:
        pass  # The download is complete. Leave inaccessible scratch files alone.


def _one_name_per_case(folder):
    """True when this folder's disk treats Frame.png and frame.png as one file."""
    fd, p = tempfile.mkstemp(dir=str(folder), prefix="caseTest")
    os.close(fd)
    try:
        return os.path.exists(os.path.join(os.path.dirname(p), os.path.basename(p).swapcase()))
    finally:
        os.unlink(p)


def _usable(name):
    """Can this name from the runtime be one file or folder name on this machine?"""
    if name in ("", ".", "..") or "/" in name or "\\" in name or "\0" in name:
        return False
    if os.name == "nt":
        return not (name[-1] in ". " or set(name) & set('<>:"|?*') or name.split(".")[0].upper() in WINDOWS_ONLY)
    return True


def _unfinished(name):
    return name.endswith((".tmp", ".part")) or ".tmp." in name


class Runtime:
    def __init__(self, url, token):
        try:
            if not isinstance(url, str):
                raise ValueError
            u = urllib.parse.urlsplit(url)
            if not u.hostname or u.username is not None or u.query or u.fragment or u.port == 0:
                raise ValueError
        except (TypeError, ValueError):
            raise SystemExit("invalid runtime address") from None
        if not isinstance(token, str) or not token or not token.isascii() or not token.isprintable():
            raise SystemExit("invalid runtime token")
        is_local = u.hostname in ("127.0.0.1", "localhost", "::1")
        if u.scheme != "https" and not (is_local and u.scheme == "http"):
            raise SystemExit("the runtime's address must start with https://")
        self.url = url.rstrip("/")
        self.token = token
        self.headers = {"X-Colab-Runtime-Proxy-Token": token}
        proxy = urllib.request.ProxyHandler({}) if is_local else urllib.request.ProxyHandler()
        self.opener = urllib.request.build_opener(proxy, _SameAddressOnly)

    def scrub(self, text):
        text = str(text)
        if self.token:
            text = text.replace(self.token, "<hidden>")
            encoded = urllib.parse.quote(self.token, safe="")
            if encoded and encoded != self.token:
                text = text.replace(encoded, "<hidden>")
        return text

    def _open(self, path, *, method="GET", body=None, timeout=300, query="", headers=None):
        url = "%s/%s%s" % (self.url, urllib.parse.quote(path.strip("/")), query)
        h = dict(self.headers, **(headers or {}))
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        return self.opener.open(urllib.request.Request(url, data=data, method=method, headers=h), timeout=timeout)

    def record(self, remote):
        """The service's record of a path: its `type`, and `size` for a file. A missing path raises HTTP 404."""
        with self._open("api/contents/" + remote.strip("/"), query="?content=0", timeout=60) as r:
            return json.loads(r.read())

    def meta(self, remote):
        """Like `record`, but None when nothing answers at the path."""
        try:
            return self.record(remote)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                e.close()
                return None
            raise

    def token_expired(self):
        """A 404 can mean a missing file or a dead token. The runtime's root folder always exists, so ask for that."""
        try:
            root = self.meta("")
            if root is None:
                return True
            if isinstance(root, dict) and root.get("type") == "directory":
                return False
        except urllib.error.HTTPError as e:
            e.close()
            if e.code == 401:
                return True
        except (OSError, http.client.HTTPException, ValueError):
            pass
        return None  # A failed probe cannot confirm either expiry or a missing path.

    def listing(self, remote_dir):
        with self._open("api/contents/" + remote_dir.strip("/"), query="?content=1", timeout=120) as r:
            entry = json.loads(r.read())
        if entry.get("type") != "directory":
            raise SystemExit("not a folder: " + remote_dir)
        return entry.get("content") or []

    def mkdir(self, remote_dir):
        """Create a folder and any missing parents. The service makes one level per request."""
        parts = [p for p in remote_dir.strip("/").split("/") if p]
        for i in range(1, len(parts) + 1):
            cur = "/".join(parts[:i])
            found = self.meta(cur)
            if found is None:
                with self._open("api/contents/" + cur, method="PUT", body={"type": "directory"}, timeout=60) as r:
                    r.read()
            elif found.get("type") != "directory":
                raise SystemExit("cannot make the folder %s: %s is a file" % (remote_dir, cur))

    def put(self, local, remote):
        local = Path(local)
        remote = remote.strip("/")
        if "/" in remote:
            self.mkdir(remote.rsplit("/", 1)[0])
        size = local.stat().st_size
        pieces = max(1, -(-size // CHUNK))
        with open(local, "rb") as f:
            for i in range(1, pieces + 1):
                body = {"type": "file", "format": "base64", "content": base64.b64encode(f.read(CHUNK)).decode("ascii")}
                if pieces > 1:
                    body["chunk"] = -1 if i == pieces else i
                with self._open("api/contents/" + remote, method="PUT", body=body, timeout=600) as r:
                    r.read()
        arrived = self.record(remote).get("size")            # no record at all is an error, raised as HTTP 404
        if type(arrived) is not int:
            raise SystemExit("could not verify the upload size on the runtime")
        if arrived != size:
            raise SystemExit("%s is incomplete on the runtime (%d of %d bytes): upload it again" % (remote, arrived, size))
        return size

    def get(self, remote, local, mtime=None, expect=None):
        """Download to a temporary file beside the destination and move it into place only when it is complete.
        `expect` is the size to insist on when the reply itself does not state one."""
        local = Path(local)
        local.parent.mkdir(parents=True, exist_ok=True)
        partial = local.with_name("." + local.name + ".colab-part")
        try:
            with partial.open("xb"):
                pass
            tmp = partial
        except FileExistsError:
            if partial.is_symlink() or not partial.is_file() or partial.stat().st_nlink != 1:
                raise IOError("unsafe partial download path: %s" % partial)
            # An interrupted run may have left bytes here. Never truncate an unknown file.
            fd, name = tempfile.mkstemp(dir=str(local.parent), suffix=".colab-part")
            os.close(fd)
            tmp = Path(name)
        have, total, tag, resume, last = 0, None, None, False, None
        try:
            for attempt in range(RETRIES):
                try:
                    ask = {"Range": "bytes=%d-" % have} if have and resume else {}
                    with self._open("files/" + remote.strip("/"), headers=ask, timeout=600) as r:
                        now = r.headers.get("ETag") or r.headers.get("Last-Modified")
                        if r.status == 206:
                            expected = "bytes %d-%d/%d" % (have, total - 1, total) if ask else None
                            if not ask or r.headers.get("Content-Range") != expected or now != tag:
                                have = 0                      # not the rest of the file we were fetching
                                raise IOError("the file changed on the runtime during the download")
                        else:                                 # the whole file, from its first byte
                            have = 0
                            length = r.headers.get("Content-Length")
                            total, tag = (int(length) if length else None), now
                            stable = tag.startswith('"') if r.headers.get("ETag") else _settled(r.headers)
                            resume = total is not None and bool(tag) and stable
                        with open(tmp, "r+b") as out:
                            out.truncate(have)
                            out.seek(have)
                            while True:
                                block = r.read(1 << 20)
                                if not block:
                                    break
                                out.write(block)
                                have += len(block)
                    if total is None and expect is None:      # a reply without a length: ask the service for the size
                        expect = (self.meta(remote) or {}).get("size")
                    goal = total if total is not None else expect
                    if goal is None:
                        raise IOError("could not verify the download size")
                    if have != goal:
                        raise IOError("received %d of %d bytes" % (have, goal))
                    if mtime:
                        try:
                            os.utime(tmp, (mtime, mtime))
                        except OSError:
                            pass                              # the copy is good; it will be fetched again next time
                    os.replace(tmp, local)
                    if tmp != partial:
                        _discard_matching_partial(partial, local)
                    return have
                except urllib.error.HTTPError as e:
                    if e.code == 416:                         # the file is now shorter than what we hold: start again
                        have = 0
                    elif e.code in (401, 403, 404):
                        raise
                    e.close()
                    last = e
                except urllib.error.URLError as e:
                    if isinstance(e.reason, ssl.SSLError):    # no dropped connection: something answers in place of the runtime
                        raise
                    last = e
                except (OSError, http.client.HTTPException) as e:
                    last = e
                if attempt + 1 < RETRIES:
                    time.sleep(2 * (attempt + 1))
            raise IOError("download failed: %s (%s)" % (remote, last))
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def sync(self, remote_dir, local_dir, ext=None, workers=8, flat=False, force=False):
        """Copy the files of a remote folder to this machine. Returns counts and the list of failures."""
        local_dir = Path(local_dir)
        local_dir.mkdir(parents=True, exist_ok=True)
        local_root = local_dir.resolve()
        folds = _one_name_per_case(local_dir)
        todo, failed, names, kept = [], [], {}, 0

        def claim(rpath, dst):
            """One local path per remote path. False, with the reason recorded, when this machine cannot hold it."""
            name, key = rpath.rsplit("/", 1)[-1], (str(dst).casefold() if folds else str(dst))
            if not _usable(name):
                failed.append((rpath, "its name cannot be used on this machine"))
            elif dst.is_symlink():
                failed.append((rpath, "target path is a symlink escaping or shadowing destination"))
            else:
                candidate = dst.parent.resolve() / name
                if local_root not in candidate.parents and candidate != local_root:
                    failed.append((rpath, "target path escapes local destination"))
                elif key in names:
                    failed.append((rpath, "differs from %s only by upper and lower case, which this disk cannot hold" % names[key]))
                else:
                    names[key] = rpath
                    return True
            return False

        def walk(rdir, ldir, top=False):
            nonlocal kept
            try:
                entries = self.listing(rdir)
            except urllib.error.HTTPError as e:
                if top or e.code == 401:
                    raise
                e.close()
                if e.code in (403, 404):
                    expired = self.token_expired()
                    if expired is None:
                        raise IOError(PROBE_ERROR) from None
                    if expired:
                        raise
                failed.append((rdir, "could not be listed (HTTP %d)" % e.code))
                return
            for e in entries:
                rpath, dst = rdir.strip("/") + "/" + e["name"], ldir / e["name"]
                if e["type"] == "directory":
                    if not flat and claim(rpath, dst):
                        walk(rpath, dst)
                elif e["type"] == "file" and (not ext or e["name"].endswith(ext)) and not _unfinished(e["name"]):
                    if not claim(rpath, dst):
                        continue
                    size, when = e.get("size"), _stamp(e.get("last_modified"))
                    here = dst.stat() if dst.exists() else None
                    if (not force and here and stat.S_ISREG(here.st_mode) and here.st_size == size
                            and (when is None or abs(here.st_mtime - when) < 2)):
                        kept += 1
                    else:
                        todo.append((rpath, dst, size, when))

        walk(remote_dir, local_dir, top=True)
        skipped = len(failed)
        stopped, lock = threading.Event(), threading.Lock()
        expired = False

        def pull(item):
            nonlocal expired
            rpath, dst, size, when = item
            if stopped.is_set():
                return 0
            try:
                self.get(rpath, dst, mtime=when, expect=size)
                return 1
            except urllib.error.HTTPError as e:
                e.close()
                with lock:
                    if e.code in (401, 403, 404):
                        if stopped.is_set():
                            return 0
                        expired = e.code == 401 or self.token_expired()
                        if expired is not False:
                            stopped.set()
                            return 0
                    failed.append((rpath, "no longer on the runtime" if e.code == 404 else "HTTP %d" % e.code))
            except Exception as e:                           # one bad file must not stop the rest
                with lock:
                    failed.append((rpath, self.scrub(e)))
            return 0

        with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            done = sum(ex.map(pull, todo))
        return {"downloaded": done, "kept": kept, "failed": failed, "expired": expired,
                "left": len(todo) - done - (len(failed) - skipped)}


def _connection_info(data):
    """Find the connectionInfo inside whatever a client saved as the result of get_runtime."""
    found = []

    def look(x):
        if isinstance(x, dict):
            info = x.get("connectionInfo")
            if isinstance(info, dict) and info.get("url") and info.get("token"):
                found.append(info)
            for v in x.values():
                look(v)
        elif isinstance(x, list):
            for v in x:
                look(v)
        elif isinstance(x, str) and "connectionInfo" in x:    # a result stored as text inside the saved file
            try:
                look(json.loads(x))
            except ValueError:
                pass

    look(data)
    if isinstance(data, dict) and data.get("url") and data.get("token"):
        found.append(data)
    if len({i["url"] for i in found}) > 1:
        raise SystemExit("that file describes more than one runtime: save the result of get_runtime for the one you want")
    return found[0] if found else None


def from_sign_in(runtime_name, project):
    """The runtime's address and a fresh token, fetched with this machine's Google sign-in."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.dont_write_bytecode = True                        # leave no __pycache__ folder in the skill
    try:
        import colab_mcp_bridge as bridge
    except ImportError:
        raise SystemExit("--runtime needs colab_mcp_bridge.py beside this script. Without it, use --from.")

    class Quiet:
        def write(self, text):
            pass

        def flush(self):
            pass

    use_from = ("Carry on without it: call get_runtime yourself, save its result to a file outside the project and pass it "
                "with --from. Signing in is the person's step, not yours.")
    try:
        sign_in = bridge.SignIn(bridge.address("COLAB_TOKEN_URL", bridge.GOOGLE_TOKEN_URL))
        project = bridge.project_for(sign_in, project)
        if not project:
            raise bridge.SetupError("no Google Cloud project is named: run `%s`, which the connection helper reads too, "
                                    "or pass --project" % bridge.SAVE_PROJECT)
        sign_in.get()                                     # a sign-in that has ended fails here, with its reason
        link = bridge.Bridge(sign_in, project, bridge.address("COLAB_MCP_URL", bridge.GOOGLE_MCP_URL), out=Quiet())
        seen = link.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                            "params": {"name": "get_runtime", "arguments": {"name": runtime_name}}})
    except bridge.SetupError as e:
        raise SystemExit("this machine's Google sign-in cannot be used: %s\n%s" % (e, use_from))
    answer = next((m for m in seen if isinstance(m, dict) and m.get("id") == 1), {})
    result = answer.get("result") if isinstance(answer.get("result"), dict) else {}
    info = _connection_info(result)                       # a refusal carries no address, so it ends up below
    if not info:
        said = bridge.scrub(json.dumps(answer.get("error") or result.get("content") or "no answer"))[:300]
        fix = bridge.fix_for(said)
        if fix:                                           # the sign-in or its project is refused, whatever the runtime
            raise SystemExit("this machine's Google sign-in cannot be used for Colab: %s\n%s\nThe repair, for the person: %s" % (said, use_from, fix))
        raise SystemExit("Colab did not give an address for %s: %s" % (runtime_name, said))
    return Runtime(info["url"], info["token"])


def connect(args):
    """The runtime to talk to, and a way to get a fresh token for it when there is one."""
    if args.runtime:
        return from_sign_in(args.runtime, args.project), lambda: from_sign_in(args.runtime, args.project)
    url, token = os.environ.get("COLAB_URL"), os.environ.get("COLAB_TOKEN")
    if args.from_file:
        from_path = Path(args.from_file)
        if os.name == "posix":
            try:
                if stat.S_IMODE(from_path.stat().st_mode) & 0o077:
                    print("note: %s is readable by group/others; run chmod 600 and delete it when done" % args.from_file, file=sys.stderr)
            except OSError:
                pass
        try:
            raw = from_path.read_bytes()
            text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8-sig")
            info = _connection_info(json.loads(text))
        except (OSError, ValueError, TypeError):
            raise SystemExit("cannot read the connection file; save get_runtime as JSON and try again") from None
        if not info:
            raise SystemExit("no connectionInfo with a url and a token in " + args.from_file)
        url, token = info["url"], info["token"]
        end = _stamp(info.get("expireTime"))
        if end and end < time.time():
            print("note: the token in %s is past its expiry time; if this fails, %s" % (args.from_file, EXPIRED), file=sys.stderr)
    if not url or not token:
        raise SystemExit("name the runtime: --runtime runtimes/r-..., or --from <file holding the result of get_runtime>")
    return Runtime(url, token), None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Move files to and from a Colab runtime.")
    ap.add_argument("--runtime", help="the runtime's name, runtimes/r-...; its address and token are fetched with this machine's Google sign-in")
    ap.add_argument("--project", help="with --runtime: your Google Cloud project, when gcloud has none saved")
    ap.add_argument("--from", dest="from_file", help="JSON file holding the result of the Colab MCP tool get_runtime")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ls"); p.add_argument("remote")
    p = sub.add_parser("mkdir"); p.add_argument("remote")
    p = sub.add_parser("put"); p.add_argument("local"); p.add_argument("remote")
    p = sub.add_parser("get"); p.add_argument("remote"); p.add_argument("local")
    p = sub.add_parser("sync"); p.add_argument("remote"); p.add_argument("local")
    p.add_argument("--ext"); p.add_argument("--workers", type=int, default=8); p.add_argument("--flat", action="store_true")
    p.add_argument("--force", action="store_true", help="download even when local metadata matches")
    args = ap.parse_args(argv)
    rt, renew = connect(args)
    code = run(rt, args)
    for _ in range(3):                                       # with --runtime an expired token is replaced and the work goes on
        if code != EXPIRED_EXIT or renew is None:
            break
        rt = renew()
        code = run(rt, args)
    if code == EXPIRED_EXIT and renew is not None:
        print("the runtime refuses each new token. Check with list_runtimes that it still exists.", file=sys.stderr)
        return 1
    return code


def run(rt, args):
    """One command against the runtime. Returns the exit code."""
    renewable = bool(args.runtime)
    try:
        if args.cmd == "ls":
            for e in sorted(rt.listing(args.remote), key=lambda e: e["name"]):
                print(rt.scrub("%-9s %12s  %s" % (e["type"], e.get("size") if e.get("size") is not None else "", e["name"])))
        elif args.cmd == "mkdir":
            rt.mkdir(args.remote)
            print("folder ready:", args.remote)
        elif args.cmd == "put":
            print("uploaded %s (%d bytes) -> %s" % (args.local, rt.put(args.local, args.remote), args.remote))
        elif args.cmd == "get":
            print("downloaded %s (%d bytes) -> %s" % (args.remote, rt.get(args.remote, args.local), args.local))
        elif args.cmd == "sync":
            r = rt.sync(args.remote, args.local, args.ext, args.workers, args.flat, args.force)
            print("synced %s: %d downloaded, %d already here, %d failed" % (args.remote, r["downloaded"], r["kept"], len(r["failed"])))
            if r["kept"]:
                print("Skipped files match metadata only. Use --force to download again.")
            for rpath, why in r["failed"]:
                print("  FAILED", rt.scrub(rpath), rt.scrub(why))
            if r["expired"] is None:
                print("%d files still to fetch; %s" % (r["left"], PROBE_ERROR), file=sys.stderr)
                return 1
            if r["expired"]:
                print("%d files still to fetch; %s" % (r["left"], "the token expired, fetching a new one" if renewable else EXPIRED))
                return EXPIRED_EXIT
            return 1 if r["failed"] else 0
    except urllib.error.HTTPError as e:
        where = rt.scrub(urllib.parse.unquote(e.url.split("?")[0]))
        e.close()
        expired = e.code == 401 or (e.code in (403, 404) and rt.token_expired())
        if expired is None:
            print(PROBE_ERROR, file=sys.stderr)
            return 1
        if expired:
            if not renewable:
                print("HTTP %d on %s; %s" % (e.code, where, EXPIRED), file=sys.stderr)
            return EXPIRED_EXIT
        if e.code == 404:
            print("not found on the runtime: " + where, file=sys.stderr)
            return 1
        print("HTTP %d on %s: %s" % (e.code, where, rt.scrub(e.reason)), file=sys.stderr)
        return 1
    except urllib.error.URLError as e:
        print("could not reach the runtime at %s: %s" % (urllib.parse.urlsplit(rt.url).hostname, rt.scrub(e.reason)), file=sys.stderr)
        if isinstance(e.reason, ssl.SSLError):
            print("A TLS error on every command means that something on this network answers in place of the runtime, such as a "
                  "web filter that blocks its address. Allowing that address is the person's decision: tell them, and do not "
                  "work around the filter.", file=sys.stderr)
        return 1
    except IOError as e:
        print(rt.scrub(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
