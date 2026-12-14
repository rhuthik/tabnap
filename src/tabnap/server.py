"""Local HTTP API for the panel, the CLI and `tabnap top`. 127.0.0.1 only, every request needs the token."""
import asyncio
import html
import json
import os
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources

from tabnap.config import DAEMON_FILE, LOG_FILE, STATE_DIR, TOKEN_FILE
from tabnap.engine import ActionError, log, save_state


def panel_html(token, title):
    page = resources.files("tabnap").joinpath("panel.html").read_text("utf-8")
    return page.replace("__TOKEN__", token).replace("__TITLE__", html.escape(title))


def app_html(token, title):
    page = resources.files("tabnap").joinpath("app.html").read_text("utf-8")
    return page.replace("__TOKEN__", token).replace("__TITLE__", html.escape(title))


def load_token():
    """Same token across restarts, so an open panel just reconnects."""
    try:
        with open(TOKEN_FILE) as fh:
            token = fh.read().strip()
    except OSError:
        token = ""
    if not token:
        os.makedirs(STATE_DIR, exist_ok=True)
        token = secrets.token_urlsafe(18)
        with open(os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as fh:
            fh.write(token)
    return token


def make_handler(engine, loop, token):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def run(self, coro, timeout=60):
            return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=timeout)

        def handle_any(self):
            url = urllib.parse.urlparse(self.path)
            q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
            if not secrets.compare_digest(q.get("t", ""), token):
                return self.reply(403, {"error": "bad token"})
            key = q.get("id", "")
            try:
                if url.path == "/panel":
                    return self.reply(200, panel_html(token, engine.cfg.panel_title).encode(), "text/html; charset=utf-8")
                if url.path == "/app":
                    return self.reply(200, app_html(token, engine.cfg.panel_title).encode(), "text/html; charset=utf-8")
                if url.path == "/api/state":
                    return self.reply(200, engine.snapshot())
                if url.path == "/api/setup" and self.command == "GET":
                    from tabnap import onboard
                    return self.reply(200, {**onboard.checks([t.kind for t in engine.terminals if t.up]),
                                            "onboarded": engine.state.get("onboarded", ""),
                                            "problems": {t.kind: t.problem for t in engine.terminals
                                                         if not t.up and t.problem},
                                            "terminals": engine.cfg.terminals, "panel_title": engine.cfg.panel_title})
                if url.path == "/api/update" and self.command == "GET":
                    return self.reply(200, engine.update_info())
                if url.path == "/api/config" and self.command == "GET":
                    from tabnap import config
                    return self.reply(200, {"settings": [
                        {"key": k, "value": v, "help": h, "restart": r} for k, v, h, r in config.describe(engine.cfg)]})
                if self.command != "POST":
                    return self.reply(405, {"error": "POST only"})
                actions = {"/api/hibernate": engine.hibernate, "/api/wake": engine.wake,
                           "/api/refresh": engine.refresh, "/api/toggle": engine.toggle, "/api/focus": engine.focus}
                if url.path in actions:
                    self.run(actions[url.path](key))
                    self.run(engine.settle())
                elif url.path in ("/api/pin", "/api/unpin"):
                    engine.set_pin(key, url.path == "/api/pin")
                elif url.path == "/api/auto":
                    engine.set_auto(q.get("on") == "1")
                elif url.path == "/api/hibernate_idle":
                    slept, skipped = self.run(engine.hibernate_idle(q.get("group") or None), timeout=900)
                    self.run(engine.settle())
                    return self.reply(200, {"ok": True, "slept": slept, "skipped": skipped})
                elif url.path == "/api/answer":
                    self.run(engine.answer(q.get("ask", ""), q.get("choice", "")))
                    self.run(engine.settle())
                elif url.path == "/api/groups":
                    length = int(self.headers.get("Content-Length") or 0)
                    if length > 1 << 20:
                        return self.reply(413, {"error": "too large"})
                    try:
                        mapping = json.loads(self.rfile.read(length) or b"{}")
                    except ValueError:
                        return self.reply(400, {"error": "body must be JSON"})
                    self.run(engine.assign_groups(mapping))
                elif url.path == "/api/adopt":
                    length = int(self.headers.get("Content-Length") or 0)
                    if length > 1 << 20:
                        return self.reply(413, {"error": "too large"})
                    try:
                        records = json.loads(self.rfile.read(length) or b"{}")
                    except ValueError:
                        return self.reply(400, {"error": "body must be JSON"})
                    engine.adopt(records)
                elif url.path == "/api/config":
                    from tabnap import config
                    try:
                        config.set_value(q.get("key", ""), q.get("value", ""))
                    except (KeyError, ValueError) as e:
                        return self.reply(400, {"error": str(e).strip("'\"")})
                    return self.reply(200, {"ok": True, "restart": self.run(engine.reload())})
                elif url.path == "/api/reload":
                    return self.reply(200, {"ok": True, "restart": self.run(engine.reload())})
                elif url.path == "/api/revert":
                    self.run(engine.revert_all())
                elif url.path == "/api/update/check":
                    return self.reply(200, self.run(engine.check_update(), timeout=30))
                elif url.path == "/api/update/install":
                    return self.reply(200, self.run(engine.install_update(), timeout=700))
                elif url.path == "/api/update/seen":
                    engine.state.pop("just_updated", None)
                    save_state(engine.state)
                elif url.path == "/api/onboarded":
                    from tabnap import __version__
                    engine.state["onboarded"] = __version__
                    save_state(engine.state)
                elif url.path == "/api/setup":
                    return self.reply(200, self.setup_step(q.get("do", "")))
                elif url.path == "/api/open":
                    from tabnap import macapp
                    return self.reply(200, {"ok": True, "opened": macapp.open_page(q.get("page", ""), engine.port, token)})
                else:
                    return self.reply(404, {"error": "unknown endpoint"})
                return self.reply(200, {"ok": True})
            except ActionError as e:
                return self.reply(409, {"error": str(e)})
            except Exception as e:  # pylint: disable=broad-except
                log(f"api {url.path} failed: {type(e).__name__}: {e}")
                return self.reply(500, {"error": f"{type(e).__name__}: {e}"})

        def setup_step(self, step):
            from tabnap import onboard
            if step == "iterm_install":
                return {"ok": True, "started": onboard.start_iterm_install()}
            elif step == "iterm_api":
                onboard.enable_api()
            elif step == "iterm_open":
                onboard.open_iterm()
            elif step in ("iterm_setup", "iterm_setup_keep", "statusbar"):
                return {"ok": True, **self.run(engine.setup_iterm(keep_look=step != "iterm_setup"))}
            elif step == "iterm_claude":
                return {"ok": True, "opened": self.run(engine.open_claude_integration())}
            elif step == "tmux":
                return {"ok": True, "conf": onboard.setup_tmux()}
            elif step == "restart":
                return {"ok": True, "restarting": engine.restart_soon()}
            else:
                raise ActionError(f"unknown setup step {step!r}")
            return {"ok": True}

        do_GET = handle_any
        do_POST = handle_any

    return Handler


def serve(engine, loop, port, token):
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(engine, loop, token))
    except OSError:
        log(f"port {port} busy; using a random one (reopen the panel)")
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(engine, loop, token))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    with open(os.open(DAEMON_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as fh:
        json.dump({"pid": os.getpid(), "port": port, "token": token}, fh)
    return port


def api(path, method="POST", body=None, timeout=None, **params):
    """Call the running daemon. Raises SystemExit with a readable message on failure."""
    try:
        with open(DAEMON_FILE) as fh:
            info = json.load(fh)
    except (OSError, ValueError):
        raise SystemExit("tabnap daemon isn't running. Start it: tabnap install (or tabnap daemon)")
    url = f"http://127.0.0.1:{info['port']}{path}?" + urllib.parse.urlencode({"t": info["token"], **params})
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(url, data=data, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout or (900 if path == "/api/hibernate_idle" else 60)) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            msg = json.load(e).get("error", str(e))
        except ValueError:
            msg = str(e)
        raise SystemExit(msg)
    except urllib.error.URLError as e:
        raise SystemExit(f"tabnap daemon not reachable ({e.reason}); see {LOG_FILE}")
