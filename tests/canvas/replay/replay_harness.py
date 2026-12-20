"""Deterministic browser replay harness (Python stdlib only).

Drives lesson_replay.html in a real browser so saved lesson JSON can be
replayed and inspected from outside the runtime:

  * ``webkit`` engine: raw W3C WebDriver client (urllib + json) talking to
    safaridriver.  Requires Safari > Develop > Allow Remote Automation.
  * ``chrome`` engine: headless Chrome CLI (``--headless=new``) with an
    explicit readiness marker written by the page probe (``<pre
    id="replay-probe" data-ready="1">``), so no sleeps or flaky DOM polling.
  * A local static HTTP server rooted at the repository on a free port.

Every subprocess and HTTP call has a hard timeout.  ``safaridriver --diagnose``
is never invoked (it hangs on some systems).
"""

from __future__ import annotations

import base64
import html.parser
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
CHROME_PATH = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
SAFARIDRIVER_PATH = "/System/Cryptexes/App/usr/bin/safaridriver"

DEFAULT_VIEWPORT = (1440, 900)


class EngineError(RuntimeError):
    """Raised when a browser engine cannot run a case."""


# --------------------------------------------------------------------------
# Local static server (repo root) + in-memory fixture injection
# --------------------------------------------------------------------------

class _ReplayHandler(SimpleHTTPRequestHandler):
    """Serves the repo; ``/__replay__/<token>.html`` serves an injected copy."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(REPO_ROOT), **kwargs)

    def log_message(self, fmt, *args):  # keep test output clean
        pass

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path.startswith("/__replay__/"):
            token = parsed.path[len("/__replay__/"):]
            if token.endswith(".html"):
                token = token[:-5]
            injected = getattr(self.server, "replay_injected", {})
            page = injected.get(token)
            if page is None:
                self.send_error(404, "unknown replay fixture token")
                return
            body = page.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def end_headers(self):
        # Never let a browser cache a fixture between cases.
        if not self.path.startswith("/__replay__/"):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()


class ReplayServer:
    """Threaded static HTTP server rooted at the repo, on a free port."""

    def __init__(self, root: Path | None = None):
        self.root = Path(root or REPO_ROOT)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _ReplayHandler)
        self.httpd.daemon_threads = True
        self.httpd.replay_injected = {}
        self.port = self.httpd.server_address[1]
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        try:
            self.httpd.shutdown()
        except Exception:
            pass
        try:
            self.httpd.server_close()
        except Exception:
            pass

    def url(self, path: str, params: dict | None = None) -> str:
        base = f"http://127.0.0.1:{self.port}/{path.lstrip('/')}"
        if params:
            clean = {k: v for k, v in params.items() if v is not None}
            if clean:
                base += "?" + urllib.parse.urlencode(clean)
        return base

    def inject_fixture(self, fixture_name: str, fixture_obj: dict, token: str | None = None) -> str:
        """Build an in-memory copy of lesson_replay.html with the fixture
        embedded via ``window.__LESSON_FIXTURES__`` before the main scripts.

        Returns the path (relative URL) to load: ``__replay__/<token>.html``.
        A ``<base href="/">`` keeps the page's relative script/CSS URLs
        resolving against the repository root.
        """
        token = token or f"fx-{fixture_name}-{abs(hash(json.dumps(fixture_obj, sort_keys=True))) % 10**8}"
        template = (self.root / "lesson_replay.html").read_text(encoding="utf-8")
        embedded = json.dumps({fixture_name: fixture_obj}, ensure_ascii=False)
        # Escape "</script>" defensively so embedded text cannot close the tag.
        embedded = embedded.replace("</", "<\\/")
        injection = "<script>window.__LESSON_FIXTURES__ = " + embedded + ";</script>\n"
        marker = '<script src="lesson_contract.js"></script>'
        if marker not in template:
            raise EngineError("lesson_replay.html has no lesson_contract.js script tag to anchor fixture injection")
        page = template.replace(marker, injection + marker, 1)
        # Relative CSS/JS URLs resolve against the repository root even though
        # the injected page is served from /__replay__/.
        page = page.replace("<head>", '<head>\n<base href="/">', 1)
        self.httpd.replay_injected[token] = page
        return f"__replay__/{token}.html"


# --------------------------------------------------------------------------
# Raw W3C WebDriver client (stdlib)
# --------------------------------------------------------------------------

class WebDriverClient:
    """Minimal W3C WebDriver HTTP client."""

    def __init__(self, base_url: str, timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session_id = None

    def _request(self, method: str, path: str, body=None, timeout: float | None = None):
        url = self.base_url + path
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                raw = resp.read()
                return json.loads(raw.decode("utf-8")) if raw else {}
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                payload = json.loads(e.read().decode("utf-8"))
                detail = payload.get("value", {}).get("message") or json.dumps(payload)
            except Exception:
                detail = str(e)
            raise EngineError(f"WebDriver {method} {path} -> HTTP {e.code}: {detail}") from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as e:
            raise EngineError(f"WebDriver {method} {path} failed: {e}") from None

    def new_session(self, capabilities: dict | None = None) -> str:
        body = {"capabilities": {"alwaysMatch": capabilities or {"browserName": "safari"}}}
        res = self._request("POST", "/session", body)
        value = res.get("value") or {}
        sid = value.get("sessionId") or res.get("sessionId")
        if not sid:
            raise EngineError("WebDriver POST /session returned no sessionId")
        self.session_id = sid
        return sid

    def delete_session(self):
        if not self.session_id:
            return
        try:
            self._request("DELETE", f"/session/{self.session_id}", timeout=5.0)
        except EngineError:
            pass
        self.session_id = None

    def set_window_rect(self, width: int, height: int, x: int = 0, y: int = 0):
        self._request("POST", f"/session/{self.session_id}/window/rect",
                      {"x": x, "y": y, "width": width, "height": height})

    def navigate(self, url: str):
        self._request("POST", f"/session/{self.session_id}/url", {"url": url}, timeout=20.0)

    def execute_script(self, script: str, *args, timeout: float = 10.0):
        body = {"script": script, "args": list(args)}
        res = self._request("POST", f"/session/{self.session_id}/execute/sync", body, timeout=timeout)
        return res.get("value")

    def screenshot(self) -> bytes:
        res = self._request("GET", f"/session/{self.session_id}/screenshot", timeout=20.0)
        value = res.get("value")
        if not value:
            raise EngineError("WebDriver screenshot returned no data")
        return base64.b64decode(value)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_for_port(port: int, proc: subprocess.Popen, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                return True
        except OSError:
            time.sleep(0.1)
    return False


# --------------------------------------------------------------------------
# Engines
# --------------------------------------------------------------------------

class ChromeEngine:
    """Headless Chrome via the CLI.

    The page probe runs the requested actions and writes the snapshot trace
    into ``<pre id="replay-probe" data-ready="1">``; ``--dump-dom`` returns it
    after the virtual-time budget.  Readiness is explicit in the DOM, and the
    budget is retried once if the marker has not landed yet.
    """

    name = "chrome"

    def __init__(self, chrome_path: str = CHROME_PATH):
        if not Path(chrome_path).exists():
            raise EngineError(f"Chrome not found at {chrome_path}")
        self.chrome_path = chrome_path

    def _url_with_actions(self, url: str, actions: list) -> str:
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))
        query["probe"] = "1"
        query["actions"] = json.dumps(actions, separators=(",", ":"))
        return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(query), ""))

    def _base_args(self, profile_dir: str, width: int, height: int) -> list[str]:
        return [
            self.chrome_path,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-sync",
            "--disable-component-update",
            "--disable-default-apps",
            "--mute-audio",
            "--force-device-scale-factor=1",
            f"--user-data-dir={profile_dir}",
            f"--window-size={width},{height}",
        ]

    def _run(self, args: list[str], timeout: float) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(args, capture_output=True, timeout=timeout, text=True, errors="replace")
        except subprocess.TimeoutExpired:
            raise EngineError(f"chrome timed out after {timeout}s") from None
        except OSError as e:
            raise EngineError(f"chrome failed to launch: {e}") from None

    def _dump_dom(self, url: str, actions: list, width: int, height: int, timeout: float,
                  budget_ms: int, retries: int = 2) -> dict:
        """Run --dump-dom with a fresh profile per attempt (up to 2 retries).

        Transient Chrome startup failures (missing snapshot, timeout, profile
        lock) are retried with a fresh user-data-dir and a slightly larger
        virtual-time budget before surfacing an EngineError.
        """
        budgets = [budget_ms, int(budget_ms * 1.5), budget_ms * 2]
        last_err = None
        attempts = 0
        for attempt in range(retries + 1):
            attempts += 1
            attempt_budget = budgets[min(attempt, len(budgets) - 1)]
            profile_dir = tempfile.mkdtemp(prefix="replay-chrome-")
            try:
                args = self._base_args(profile_dir, width, height) + [
                    f"--virtual-time-budget={attempt_budget}",
                    "--dump-dom",
                    self._url_with_actions(url, actions),
                ]
                proc = self._run(args, timeout)
                parsed = parse_probe_from_dom(proc.stdout or "")
                if parsed is not None:
                    parsed["attempts"] = attempts
                    return parsed
                stderr = (proc.stderr or "").strip().splitlines()
                last_err = " | ".join(stderr[-2:])[-400:] or f"exit {proc.returncode}"
            except EngineError as e:
                last_err = str(e)
            finally:
                shutil.rmtree(profile_dir, ignore_errors=True)
            if attempt < retries:
                time.sleep(0.25 * (attempt + 1))
        raise EngineError(
            f"chrome dump-dom produced no probe snapshot after {attempts} attempt(s) "
            f"(budgets {budgets[:attempts]}): {last_err}"
        )

    def run_case(self, url: str, actions: list, width: int = DEFAULT_VIEWPORT[0],
                 height: int = DEFAULT_VIEWPORT[1], timeout: float = 30.0,
                 shots_dir: Path | None = None, shot_prefix: str = "case",
                 budget_ms: int = 4000) -> dict:
        shots = []
        trace = self._dump_dom(url, actions, width, height, timeout, budget_ms, retries=2)

        if shots_dir is not None:
            shots_dir = Path(shots_dir)
            shots_dir.mkdir(parents=True, exist_ok=True)
            # The page probe auto-expands compact pins (dense surface), so the
            # stage list is derived from the trace rather than from actions.
            trace_stages = trace.get("trace") or []
            stage_names = [str(s.get("stage") or f"stage{i}") for i, s in enumerate(trace_stages)]
            has_expand = any(s.get("stage") == "expand" for s in trace_stages)
            # One screenshot per stage; each stage is a fresh page load with
            # the action prefix up to that stage (the compact-pin expansion is
            # automatic in the page, so it does not consume an action).
            for k, stage in enumerate(stage_names):
                stage_actions = actions[:max(0, k - (1 if has_expand else 0))]
                shot_path = shots_dir / f"{shot_prefix}-{k}-{stage}.png"
                profile_dir = tempfile.mkdtemp(prefix="replay-chrome-")
                try:
                    args = self._base_args(profile_dir, width, height) + [
                        f"--virtual-time-budget={budget_ms}",
                        f"--screenshot={shot_path}",
                        self._url_with_actions(url, stage_actions),
                    ]
                    self._run(args, timeout)
                finally:
                    shutil.rmtree(profile_dir, ignore_errors=True)
                if shot_path.exists():
                    shots.append(str(shot_path))
        return {"engine": self.name, "trace": trace["trace"], "errors": trace.get("errors", []),
                "screenshots": shots, "attempts": trace.get("attempts", 1)}


class _ProbePreParser(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._in_pre = False
        self._depth = 0
        self._chunks = []
        self._attrs = {}
        self.ready = False

    def handle_starttag(self, tag, attrs):
        if self._in_pre:
            self._depth += 1
            return
        if tag == "pre":
            attr_map = dict(attrs)
            if attr_map.get("id") == "replay-probe":
                self._in_pre = True
                self._depth = 1
                self._attrs = attr_map

    def handle_endtag(self, tag):
        if self._in_pre:
            self._depth -= 1
            if self._depth <= 0:
                self._in_pre = False

    def handle_data(self, data):
        if self._in_pre:
            self._chunks.append(data)

    def text(self) -> str:
        return "".join(self._chunks)


def parse_probe_from_dom(dom: str) -> dict | None:
    """Extract the JSON probe payload from ``--dump-dom`` output."""
    parser = _ProbePreParser()
    try:
        parser.feed(dom)
    except Exception:
        return None
    if parser._attrs.get("data-ready") != "1":
        return None
    text = parser.text().strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


class WebKitEngine:
    """Safari via safaridriver (raw W3C WebDriver over HTTP)."""

    name = "webkit"

    def __init__(self, driver_path: str = SAFARIDRIVER_PATH, start_timeout: float = 4.0):
        self.driver_path = driver_path
        self.start_timeout = start_timeout
        self.proc: subprocess.Popen | None = None
        self.client: WebDriverClient | None = None
        self.port: int | None = None

    def start(self):
        if self.client is not None and self.client.session_id:
            return self
        if not Path(self.driver_path).exists():
            raise EngineError(f"safaridriver not found at {self.driver_path}")
        self.port = _free_port()
        try:
            self.proc = subprocess.Popen(
                [self.driver_path, "-p", str(self.port)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
            )
        except OSError as e:
            raise EngineError(f"safaridriver failed to launch: {e}") from None
        if not _wait_for_port(self.port, self.proc, self.start_timeout):
            self.stop()
            raise EngineError("safaridriver did not start listening")
        client = WebDriverClient(f"http://127.0.0.1:{self.port}", timeout=5.0)
        try:
            client.new_session({"browserName": "safari"})
        except EngineError as e:
            self.stop()
            msg = str(e)
            if "Allow remote automation" in msg or "Allow Remote Automation" in msg or "HTTP 500" in msg:
                raise EngineError(
                    "Safari 'Allow Remote Automation' is not enabled "
                    "(Safari > Settings > Developer > Allow Remote Automation)"
                ) from None
            raise
        self.client = client
        return self

    def stop(self):
        if self.client is not None:
            self.client.delete_session()
            self.client = None
        if self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=2)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None

    def _wait_ready(self, timeout: float):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            val = self.client.execute_script(
                "return !!(window.__replayProbe && window.__replayProbe.ready && !window.__replayProbe.busy);"
            )
            if val:
                return
            time.sleep(0.05)
        raise EngineError("webkit page probe did not become ready in time")

    def run_case(self, url: str, actions: list, width: int = DEFAULT_VIEWPORT[0],
                 height: int = DEFAULT_VIEWPORT[1], timeout: float = 30.0,
                 shots_dir: Path | None = None, shot_prefix: str = "case",
                 budget_ms: int = 4000) -> dict:
        self.start()
        shots = []
        try:
            self.client.set_window_rect(width, height)
            # probe=1 with no page-side actions: the harness drives actions one
            # at a time through executeScript, so each stage has its own shot.
            parts = urllib.parse.urlsplit(url)
            query = dict(urllib.parse.parse_qsl(parts.query))
            query["probe"] = "1"
            query["actions"] = "[]"
            # The harness drives actions (and compact expansion) itself.
            query["autoexpand"] = "0"
            load_url = urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(query), ""))
            self.client.navigate(load_url)
            self._wait_ready(timeout)
            opening = self.client.execute_script("return window.__replayProbe.lastSnapshot;")
            trace = [opening]
            stage_names = ["opening"]
            if shots_dir is not None:
                shots_dir = Path(shots_dir)
                shots_dir.mkdir(parents=True, exist_ok=True)
                p = shots_dir / f"{shot_prefix}-0-opening.png"
                p.write_bytes(self.client.screenshot())
                shots.append(str(p))
            step_actions = list(actions)
            if opening and opening.get("compact"):
                # Expand the compact pin (dense surface) before the action plan.
                step_actions = [{"type": "expand"}] + step_actions
            for i, act in enumerate(step_actions):
                self.client.execute_script("window.__replayProbe.begin(arguments[0]); return true;", act)
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    busy = self.client.execute_script(
                        "return !!(window.__replayProbe && window.__replayProbe.busy);"
                    )
                    if not busy:
                        break
                    time.sleep(0.05)
                else:
                    raise EngineError("webkit probe action did not settle in time")
                snap = self.client.execute_script("return window.__replayProbe.lastSnapshot;")
                trace.append(snap)
                stage = str((act or {}).get("type") or f"action{i}")
                stage_names.append(stage)
                if shots_dir is not None:
                    p = shots_dir / f"{shot_prefix}-{i + 1}-{stage}.png"
                    p.write_bytes(self.client.screenshot())
                    shots.append(str(p))
            errors = self.client.execute_script("return window.__replayProbe.errors || [];")
            return {"engine": self.name, "trace": trace, "errors": errors or [], "screenshots": shots}
        except EngineError:
            # Drop a poisoned session so the next case starts clean.
            self.stop()
            raise


def select_engine(prefer: str = "auto", log=None) -> tuple[object, str]:
    """Return (engine, note).  ``prefer`` is auto|webkit|chrome.

    auto: try WebKit with a short timeout; on failure print one clear line
    naming the reason and fall back to headless Chrome.  Never hangs.
    """
    log = log or (lambda msg: print(msg, file=sys.stderr))
    prefer = (prefer or "auto").lower()
    if prefer == "chrome":
        return ChromeEngine(), "engine=chrome (requested)"
    if prefer == "webkit":
        wk = WebKitEngine()
        wk.start()  # raises EngineError with a clear reason
        return wk, "engine=webkit (requested)"
    if prefer != "auto":
        raise EngineError(f"unknown engine '{prefer}' (expected auto|webkit|chrome)")
    wk = WebKitEngine()
    try:
        wk.start()
        return wk, "engine=webkit"
    except EngineError as e:
        log(f"[replay] webkit unavailable: {e} — falling back to headless chrome")
        wk.stop()
        return ChromeEngine(), f"engine=chrome (webkit unavailable: {e})"
