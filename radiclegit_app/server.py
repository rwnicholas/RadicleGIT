"""Local ThreadingHTTPServer API + SSE streams for RadicleGIT."""

from __future__ import annotations

import hmac
import json
import mimetypes
import os
import queue
import secrets
import subprocess
import threading
import time
import urllib.parse
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .git_service import GitService
from .rad_service import RadService
from .runner import CommandResult, CommandRunner
from .state import AppState


WEB_DIR = Path(__file__).parent / "web"


def _cmd_to_payload(res: CommandResult) -> Dict[str, Any]:
    return {
        "ok": res.ok,
        "returncode": res.returncode,
        "stdout": res.stdout,
        "stderr": res.stderr,
        "display_cmd": res.display_cmd,
        "duration_ms": res.duration_ms,
    }


class AppContext:
    def __init__(
        self,
        state: Optional[AppState] = None,
        runner: Optional[CommandRunner] = None,
        folder_picker: Optional[Callable[[str, str], Optional[str]]] = None,
    ) -> None:
        self.runner = runner or CommandRunner()
        self.state = state or AppState()
        self.git = GitService(self.runner, state=self.state)
        self.rad = RadService(self.runner)
        self.folder_picker = folder_picker

    def resolve_repo_path(self, explicit: Optional[str] = None) -> Optional[str]:
        if explicit and explicit.strip():
            return os.path.abspath(os.path.expanduser(explicit.strip()))
        st = self.state.get()
        return st.get("active_repo")


class RadicleGITServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        ctx: AppContext,
        auth_token: Optional[str] = None,
    ) -> None:
        self.ctx = ctx
        self.auth_token: str = auth_token or secrets.token_urlsafe(32)
        super().__init__(server_address, RadicleGITHandler)

    @property
    def launch_url(self) -> str:
        host, port = self.server_address[0], self.server_address[1]
        token_q = urllib.parse.quote(self.auth_token, safe="")
        return f"http://{host}:{port}/?token={token_q}"


class RadicleGITHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    _COOKIE_NAME = "radiclegit_session"
    _TOKEN_HEADER = "X-RadicleGIT-Token"

    def log_message(self, format: str, *args: Any) -> None:
        # Keep stdout clean unless debugging
        if os.environ.get("RADICLEGIT_DEBUG"):
            super().log_message(format, *args)

    @property
    def ctx(self) -> AppContext:
        return self.server.ctx  # type: ignore[attr-defined]

    @property
    def auth_token(self) -> str:
        return self.server.auth_token  # type: ignore[attr-defined]

    def _allowed_hosts(self) -> set[str]:
        port = self.server.server_address[1]
        return {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}

    def _allowed_origins(self) -> set[str]:
        port = self.server.server_address[1]
        return {f"http://127.0.0.1:{port}", f"http://localhost:{port}", f"http://[::1]:{port}"}

    def _validate_request_origin(self) -> Optional[str]:
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in self._allowed_hosts():
            return "Forbidden Host header"
        origin = (self.headers.get("Origin") or "").strip().lower()
        if origin and origin not in self._allowed_origins():
            return "Forbidden Origin header"
        sec_fetch_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if sec_fetch_site and sec_fetch_site not in ("same-origin", "none"):
            return "Forbidden cross-site request"
        return None

    def _token_matches(self, candidate: Optional[str]) -> bool:
        if not candidate:
            return False
        return hmac.compare_digest(candidate, self.auth_token)

    def _header_token(self) -> str:
        return (self.headers.get(self._TOKEN_HEADER) or "").strip()

    def _cookie_token(self) -> str:
        raw_cookie = self.headers.get("Cookie") or ""
        if not raw_cookie:
            return ""
        jar = SimpleCookie()
        try:
            jar.load(raw_cookie)
        except Exception:
            return ""
        morsel = jar.get(self._COOKIE_NAME)
        return morsel.value if morsel else ""

    def _send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")

    def _send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if status >= 400:
            self.close_connection = True
            self.send_header("Connection", "close")
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            return None, "Invalid Content-Length header"
        if length < 0 or length > 20 * 1024 * 1024:
            return None, "Request body size out of bounds"
        if length == 0:
            return {}, None
        raw = self.rfile.read(length)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception:
            return None, "Invalid JSON request body"
        if not isinstance(parsed, dict):
            return None, "JSON body must be an object"
        return parsed, None

    def _query_params(self) -> Dict[str, str]:
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        return {k: v[-1] for k, v in qs.items()}

    def _serve_static(self, url_path: str, set_session_cookie: bool = False) -> None:
        rel = url_path.lstrip("/") or "index.html"
        web_root = WEB_DIR.resolve()
        target = (WEB_DIR / rel).resolve()
        try:
            target.relative_to(web_root)
        except ValueError:
            self._send_json({"ok": False, "error": "Forbidden"}, status=HTTPStatus.FORBIDDEN)
            return
        if not target.is_file():
            target = web_root / "index.html"
        is_index = target == (web_root / "index.html")
        content = target.read_bytes()
        if is_index:
            token_meta = f'  <meta name="radiclegit-token" content="{self.auth_token}" />\n</head>'
            html = content.decode("utf-8").replace("</head>", token_meta, 1)
            content = html.encode("utf-8")
        mime, _ = mimetypes.guess_type(str(target))
        if target.suffix == ".js":
            mime = "application/javascript; charset=utf-8"
        elif target.suffix == ".css":
            mime = "text/css; charset=utf-8"
        elif target.suffix == ".svg":
            mime = "image/svg+xml"
        elif not mime:
            mime = "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store" if is_index else "no-cache")
        self._send_security_headers()
        if set_session_cookie:
            self.send_header(
                "Set-Cookie",
                f"{self._COOKIE_NAME}={self.auth_token}; HttpOnly; SameSite=Strict; Path=/",
            )
        self.end_headers()
        self.wfile.write(content)

    # ── SSE Streaming ────────────────────────────────────────────────────

    def _stream_activity(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        q: queue.Queue[Dict[str, Any]] = queue.Queue(maxsize=200)

        def on_cmd(entry: Dict[str, Any]) -> None:
            try:
                q.put_nowait({"type": "command", "entry": entry})
            except queue.Full:
                pass

        def on_watch(evt: Dict[str, Any]) -> None:
            try:
                q.put_nowait(evt)
            except queue.Full:
                pass

        unsub_cmd = self.ctx.runner.subscribe(on_cmd)
        unsub_watch = self.ctx.rad.subscribe_watchers(on_watch)
        try:
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=15.0)
                    data = json.dumps(msg, ensure_ascii=False)
                    self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            unsub_cmd()
            unsub_watch()

    def _stream_node_events(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        env = os.environ.copy()
        if getattr(self.ctx.runner, "_base_env", None):
            env.update(self.ctx.runner._base_env)
        env["NO_COLOR"] = "1"
        proc: Optional[subprocess.Popen[str]] = None
        try:
            proc = subprocess.Popen(
                ["rad", "node", "events"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                env=env,
            )
            self.wfile.write(b": rad node events stream started\n\n")
            self.wfile.flush()
            assert proc.stdout is not None
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                payload: Dict[str, Any] = {"timestamp": time.time(), "raw": line}
                try:
                    payload["event"] = json.loads(line)
                except Exception:
                    pass
                self.wfile.write(f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        except Exception as exc:
            try:
                err_payload = json.dumps({"error": str(exc)})
                self.wfile.write(f"data: {err_payload}\n\n".encode("utf-8"))
                self.wfile.flush()
            except Exception:
                pass
        finally:
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except Exception:
                    proc.kill()

    # ── OPTIONS / GET Router ─────────────────────────────────────────────

    def do_OPTIONS(self) -> None:
        # Never allow cross-origin CORS preflights on the local loopback API.
        self._send_json({"ok": False, "error": "CORS preflight not allowed"}, status=HTTPStatus.FORBIDDEN)

    def do_GET(self) -> None:
        origin_err = self._validate_request_origin()
        if origin_err:
            self._send_json({"ok": False, "error": origin_err}, status=HTTPStatus.FORBIDDEN)
            return

        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        q = self._query_params()

        if not path.startswith("/api/"):
            authed_via_query = self._token_matches(q.get("token"))
            authed = (
                authed_via_query
                or self._token_matches(self._cookie_token())
                or self._token_matches(self._header_token())
            )
            if not authed:
                self._send_json(
                    {"ok": False, "error": "Unauthorized: missing or invalid RadicleGIT session token"},
                    status=HTTPStatus.UNAUTHORIZED,
                )
                return
            self._serve_static(path, set_session_cookie=authed_via_query)
            return

        if path in ("/api/stream/activity", "/api/stream/node-events"):
            authed = (
                self._token_matches(self._header_token())
                or self._token_matches(self._cookie_token())
                or self._token_matches(q.get("token"))
            )
            if not authed:
                self._send_json({"ok": False, "error": "Unauthorized"}, status=HTTPStatus.UNAUTHORIZED)
                return
            if path == "/api/stream/activity":
                self._stream_activity()
            else:
                self._stream_node_events()
            return

        if not self._token_matches(self._header_token()):
            self._send_json({"ok": False, "error": "Unauthorized"}, status=HTTPStatus.UNAUTHORIZED)
            return

        try:
            data = self._handle_get(path, q)
            self._send_json(data)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=500)

    def _handle_get(self, path: str, q: Dict[str, str]) -> Any:
        ctx = self.ctx
        repo_path = ctx.resolve_repo_path(q.get("path"))
        rid = q.get("rid") or None

        if path == "/api/bootstrap":
            st = ctx.state.get()
            local_repos = []
            for r in st.get("repositories", []):
                p = r.get("path")
                if p and ctx.git.is_git_repo(p):
                    local_repos.append(ctx.git.get_summary(p))
            active_summary = None
            if repo_path and ctx.git.is_git_repo(repo_path):
                active_summary = ctx.git.get_summary(repo_path)
            rad_self = ctx.rad.get_self()
            return {
                "ok": True,
                "state": st,
                "local_repos": local_repos,
                "active_repo": active_summary,
                "rad_self": rad_self,
                "rad_auth": ctx.rad.agent_status(rad_self),
                "rad_version": ctx.rad.get_version(),
                "node_status": ctx.rad.node_status(),
                "inbox_unread": ctx.rad.inbox_list(all_repos=True).get("unread_count", 0),
                "has_native_picker": ctx.folder_picker is not None,
            }

        if path == "/api/activity":
            return {"ok": True, "entries": ctx.runner.history(int(q.get("limit", "120")))}

        # ── Git GET endpoints ──
        if path == "/api/git/summary":
            if not repo_path or not ctx.git.is_git_repo(repo_path):
                return {"ok": False, "error": "No active Git repository"}
            return {"ok": True, "summary": ctx.git.get_summary(repo_path)}

        if path == "/api/git/identity":
            return {"ok": True, "identity": ctx.git.get_effective_identity(repo_path)}

        if path == "/api/git/status":
            if not repo_path or not ctx.git.is_git_repo(repo_path):
                return {"ok": False, "files": [], "error": "No active Git repository"}
            return {"ok": True, **ctx.git.get_status(repo_path)}

        if path == "/api/git/diff":
            if not repo_path:
                return {"ok": False, "error": "No active repository"}
            return ctx.git.get_file_diff(
                repo_path,
                q.get("file", ""),
                staged=q.get("staged") == "1",
                untracked=q.get("untracked") == "1",
                context_lines=int(q.get("context", "3")),
            )

        if path == "/api/git/history":
            if not repo_path:
                return {"ok": False, "commits": []}
            return ctx.git.get_history(
                repo_path,
                limit=int(q.get("limit", "120")),
                skip=int(q.get("skip", "0")),
                branch=q.get("branch") or None,
                search=q.get("search") or None,
                author=q.get("author") or None,
                file_filter=q.get("file") or None,
                all_refs=q.get("all") == "1",
            )

        if path == "/api/git/commit":
            if not repo_path:
                return {"ok": False, "error": "No active repository"}
            return ctx.git.get_commit_detail(repo_path, q.get("sha", "HEAD"))

        if path == "/api/git/commit/diff":
            if not repo_path:
                return {"ok": False, "error": "No active repository"}
            return ctx.git.get_commit_diff(repo_path, q.get("sha", "HEAD"), q.get("file") or None)

        if path == "/api/git/branches":
            if not repo_path:
                return {"ok": False, "local": [], "remote": []}
            return ctx.git.list_branches(repo_path)

        if path == "/api/git/tags":
            if not repo_path:
                return {"ok": False, "tags": []}
            return {"ok": True, "tags": ctx.git.list_tags(repo_path)}

        if path == "/api/git/remotes":
            if not repo_path:
                return {"ok": False, "remotes": []}
            return {"ok": True, "remotes": ctx.git.list_remotes(repo_path)}

        if path == "/api/git/stashes":
            if not repo_path:
                return {"ok": False, "stashes": []}
            return {"ok": True, "stashes": ctx.git.list_stashes(repo_path)}

        if path == "/api/git/stash/show":
            if not repo_path:
                return {"ok": False, "diff": ""}
            res = ctx.git.stash_action(repo_path, "show", q.get("ref", "stash@{0}"))
            return {"ok": res.ok, "diff": res.stdout, "stderr": res.stderr}

        # ── Radicle GET endpoints ──
        if path == "/api/rad/self":
            return ctx.rad.get_self()

        if path == "/api/rad/auth-status":
            return ctx.rad.agent_status()

        if path == "/api/rad/web-url":
            resolved = ctx.rad._resolve_rid(rid, cwd=repo_path)
            if not resolved:
                return {"ok": False, "error": "No Radicle repository ID available"}
            return ctx.rad.web_url(resolved, sub_path=q.get("sub_path", ""))
        if path == "/api/rad/version":
            return ctx.rad.get_version()
        if path == "/api/rad/path":
            return ctx.rad.get_path()
        if path == "/api/rad/stats":
            return ctx.rad.stats()
        if path == "/api/rad/ls":
            return ctx.rad.ls(
                all_repos=q.get("mode", "all") == "all",
                seeded=q.get("mode") == "seeded",
                public=q.get("visibility") == "public",
                private=q.get("visibility") == "private",
            )
        if path == "/api/rad/inspect":
            mode = q.get("mode", "all")
            target = rid or repo_path
            if mode == "all":
                return {"ok": True, "data": ctx.rad.inspect_all(target=rid, cwd=repo_path)}
            return ctx.rad.inspect(target=rid, mode=mode, cwd=repo_path)

        if path == "/api/rad/remote/list":
            if not repo_path:
                return {"ok": False, "error": "No active working copy"}
            return ctx.rad.remote_list(repo_path, mode=q.get("mode", "all"))

        if path == "/api/rad/sync/status":
            return ctx.rad.sync_status(rid=rid, cwd=repo_path, sort_by=q.get("sort_by", "status"))

        if path == "/api/rad/watch/list":
            return {"ok": True, "watchers": ctx.rad.list_watches()}

        if path == "/api/rad/patches":
            authors = [a for a in (q.get("author") or "").split(",") if a.strip()]
            return ctx.rad.list_patches(
                rid=rid,
                cwd=repo_path,
                state=q.get("state", "all"),
                authored=q.get("authored") == "1",
                authors=authors or None,
            )

        if path == "/api/rad/patch":
            return ctx.rad.get_patch(q.get("id", ""), rid=rid, cwd=repo_path)

        if path == "/api/rad/patch/diff":
            return ctx.rad.patch_diff(q.get("id", ""), rid=rid, cwd=repo_path, revision=q.get("revision") or None)

        if path == "/api/rad/issues":
            return ctx.rad.list_issues(
                rid=rid,
                cwd=repo_path,
                state=q.get("state", "all"),
                assigned=q.get("assigned") or None,
            )

        if path == "/api/rad/issue":
            return ctx.rad.get_issue(q.get("id", ""), rid=rid, cwd=repo_path)

        if path == "/api/rad/id":
            return ctx.rad.id_overview(rid=rid, cwd=repo_path)

        if path == "/api/rad/inbox":
            return ctx.rad.inbox_list(
                rid=rid,
                all_repos=q.get("all", "1") == "1",
                sort_by=q.get("sort_by", "timestamp"),
                reverse=q.get("reverse") == "1",
                show_unknown=q.get("show_unknown") == "1",
            )

        if path == "/api/rad/policies":
            return ctx.rad.policies_overview()

        if path == "/api/rad/node/status":
            return ctx.rad.node_status()

        if path == "/api/rad/node/routing":
            return ctx.rad.node_routing(
                rid=q.get("rid") or None,
                nid=q.get("nid") or None,
                limit=int(q.get("limit", "500")),
                search=q.get("search") or None,
            )

        if path == "/api/rad/node/inventory":
            return ctx.rad.node_inventory(nid=q.get("nid") or None)

        if path == "/api/rad/node/logs":
            return ctx.rad.node_logs(lines=int(q.get("lines", "150")))

        if path == "/api/rad/node/debug":
            return ctx.rad.node_debug()

        if path == "/api/rad/node/config":
            return ctx.rad.node_config(addresses_only=q.get("addresses") == "1")

        if path == "/api/rad/node/db/tables":
            return ctx.rad.node_db_tables(q.get("db", "node.db"))

        if path == "/api/rad/config":
            return ctx.rad.config_show()

        if path == "/api/rad/config/schema":
            return ctx.rad.config_schema()

        if path == "/api/rad/cob/list":
            return ctx.rad.cob_list(rid=q.get("rid", ""), typename=q.get("type", "xyz.radicle.patch"))

        if path == "/api/rad/cob/show":
            return ctx.rad.cob_show(
                rid=q.get("rid", ""),
                typename=q.get("type", "xyz.radicle.patch"),
                oid=q.get("oid", ""),
                fmt=q.get("format", "json"),
            )

        if path == "/api/rad/cob/log":
            return ctx.rad.cob_log(
                rid=q.get("rid", ""),
                typename=q.get("type", "xyz.radicle.patch"),
                oid=q.get("oid", ""),
                fmt=q.get("format", "json"),
                from_oid=q.get("from") or None,
                until_oid=q.get("until") or None,
            )

        return {"ok": False, "error": f"Unknown GET endpoint: {path}"}

    # ── POST Router ──────────────────────────────────────────────────────

    def do_POST(self) -> None:
        origin_err = self._validate_request_origin()
        if origin_err:
            self._send_json({"ok": False, "error": origin_err}, status=HTTPStatus.FORBIDDEN)
            return

        if not self._token_matches(self._header_token()):
            self._send_json({"ok": False, "error": "Unauthorized"}, status=HTTPStatus.UNAUTHORIZED)
            return

        ctype = (self.headers.get_content_type() or "").strip().lower()
        if ctype != "application/json":
            self._send_json(
                {"ok": False, "error": "Content-Type must be application/json"},
                status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
            )
            return

        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        body, read_err = self._read_json()
        if read_err is not None or body is None:
            self._send_json({"ok": False, "error": read_err or "Invalid JSON body"}, status=HTTPStatus.BAD_REQUEST)
            return
        try:
            data = self._handle_post(path, body)
            self._send_json(data)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=500)

    def _handle_post(self, path: str, body: Dict[str, Any]) -> Any:
        ctx = self.ctx
        repo_path = ctx.resolve_repo_path(body.get("path"))
        rid = body.get("rid") or None

        # ── Workspace & Preferences ──
        if path == "/api/workspace/add":
            p = os.path.abspath(os.path.expanduser(body.get("path", "")))
            if not os.path.isdir(p):
                return {"ok": False, "error": f"Directory not found: {p}"}
            root = ctx.git.repo_root(p)
            if not root:
                return {"ok": False, "error": f"Not a Git repository: {p}"}
            entry = ctx.state.add_repository(root, body.get("name"))
            return {"ok": True, "repository": entry, "summary": ctx.git.get_summary(root)}

        if path == "/api/workspace/remove":
            ctx.state.remove_repository(body.get("path", ""))
            return {"ok": True, "state": ctx.state.get()}

        if path == "/api/workspace/select":
            ctx.state.set_active_repo(body.get("path"))
            return {"ok": True, "state": ctx.state.get()}

        if path == "/api/preferences":
            return {"ok": True, "state": ctx.state.update_preferences(body)}

        if path == "/api/activity/clear":
            ctx.runner.clear_history()
            return {"ok": True}

        if path == "/api/dialog/pick":
            if ctx.folder_picker is None:
                return {"ok": False, "native": False, "error": "Native file picker unavailable in web mode"}
            selected = ctx.folder_picker(body.get("mode", "folder"), body.get("title", "Select Directory"))
            return {"ok": True, "native": True, "path": selected}

        if path == "/api/external/open":
            target = body.get("path") or repo_path or ""
            kind = str(body.get("kind", "files")).strip().lower()
            if kind == "radicle-web":
                resolved = ctx.rad._resolve_rid(rid, cwd=target or repo_path)
                if not resolved:
                    return {"ok": False, "error": "Active repository is not initialized on Radicle"}
                web = ctx.rad.web_url(resolved, sub_path=str(body.get("sub_path") or ""))
                if not web.get("ok"):
                    return web
                return ctx.git.open_url(web["url"])
            prefs = ctx.state.get()
            configured_cmd = ""
            if kind == "editor":
                configured_cmd = str(prefs.get("external_editor") or "")
            elif kind == "terminal":
                configured_cmd = str(prefs.get("external_terminal") or "")
            return ctx.git.open_external(target, kind, configured_cmd)

        # ── Git POST endpoints ──
        if path == "/api/git/init":
            target = os.path.abspath(os.path.expanduser(body.get("path", "")))
            res = ctx.git.init_repo(target, body.get("default_branch", "main"))
            if res.ok:
                ctx.state.add_repository(target)
                if body.get("also_rad_init"):
                    # Make an initial commit if requested so rad init has a branch
                    if body.get("initial_readme"):
                        readme = Path(target) / "README.md"
                        if not readme.exists():
                            readme.write_text(f"# {body.get('name') or os.path.basename(target)}\n", encoding="utf-8")
                            ctx.git.stage_files(target, ["README.md"])
                            ctx.git.commit(target, "Initial commit")
                    rad_res = ctx.rad.init_repo(
                        target,
                        name=body.get("name") or os.path.basename(target),
                        description=body.get("description", ""),
                        default_branch=body.get("default_branch", "main"),
                        visibility=body.get("visibility", "public"),
                        scope=body.get("scope", "all"),
                        set_upstream=True,
                    )
                    return {
                        **_cmd_to_payload(rad_res),
                        "git_init": _cmd_to_payload(res),
                        "path": target,
                    }
            return {**_cmd_to_payload(res), "path": target}

        if path == "/api/git/clone":
            url = (body.get("url") or "").strip()
            target = os.path.abspath(os.path.expanduser(body.get("target_dir", "")))
            res = ctx.git.clone_repo(url, target, bare=bool(body.get("bare")))
            if res.ok and not body.get("bare") and os.path.isdir(target):
                ctx.state.add_repository(target)
            return {**_cmd_to_payload(res), "path": target}

        if path == "/api/git/stage":
            assert repo_path
            return _cmd_to_payload(ctx.git.stage_files(repo_path, body.get("files") or [], all_files=bool(body.get("all"))))

        if path == "/api/git/unstage":
            assert repo_path
            return _cmd_to_payload(ctx.git.unstage_files(repo_path, body.get("files") or [], all_files=bool(body.get("all"))))

        if path == "/api/git/discard":
            assert repo_path
            return _cmd_to_payload(ctx.git.discard_files(repo_path, body.get("files") or [], untracked=bool(body.get("untracked"))))

        if path == "/api/git/apply-patch":
            assert repo_path
            return _cmd_to_payload(
                ctx.git.apply_patch(
                    repo_path,
                    body.get("patch", ""),
                    cached=bool(body.get("cached", True)),
                    reverse=bool(body.get("reverse", False)),
                )
            )

        if path == "/api/git/commit":
            assert repo_path
            return _cmd_to_payload(
                ctx.git.commit(
                    repo_path,
                    body.get("summary", ""),
                    body.get("description", ""),
                    amend=bool(body.get("amend")),
                    sign=bool(body.get("sign")),
                    allow_empty=bool(body.get("allow_empty")),
                )
            )

        if path == "/api/git/undo-commit":
            assert repo_path
            return _cmd_to_payload(ctx.git.undo_last_commit(repo_path))

        if path == "/api/git/identity/apply-local":
            if not repo_path:
                return {"ok": False, "error": "No active local repository"}
            name = (body.get("name") or "").strip()
            email = (body.get("email") or "").strip()
            if not name or not email:
                return {"ok": False, "error": "Both Git name and email are required"}
            return _cmd_to_payload(ctx.git.apply_identity_to_repo(repo_path, name, email))

        if path == "/api/git/checkout":
            assert repo_path
            return _cmd_to_payload(ctx.git.checkout(repo_path, body.get("ref", ""), body.get("create_branch")))

        if path == "/api/git/branch/create":
            assert repo_path
            return _cmd_to_payload(
                ctx.git.create_branch(repo_path, body.get("name", ""), body.get("start_point"), checkout=bool(body.get("checkout", True)))
            )

        if path == "/api/git/branch/delete":
            assert repo_path
            return _cmd_to_payload(ctx.git.delete_branch(repo_path, body.get("name", ""), force=bool(body.get("force"))))

        if path == "/api/git/branch/rename":
            assert repo_path
            return _cmd_to_payload(ctx.git.rename_branch(repo_path, body.get("old_name", ""), body.get("new_name", "")))

        if path == "/api/git/merge":
            assert repo_path
            return _cmd_to_payload(
                ctx.git.merge(
                    repo_path,
                    body.get("ref", ""),
                    no_ff=bool(body.get("no_ff")),
                    squash=bool(body.get("squash")),
                    ff_only=bool(body.get("ff_only")),
                    abort=bool(body.get("abort")),
                    continue_op=bool(body.get("continue")),
                )
            )

        if path == "/api/git/rebase":
            assert repo_path
            return _cmd_to_payload(
                ctx.git.rebase(
                    repo_path,
                    onto=body.get("onto"),
                    abort=bool(body.get("abort")),
                    continue_op=bool(body.get("continue")),
                    skip=bool(body.get("skip")),
                )
            )

        if path == "/api/git/cherry-pick":
            assert repo_path
            return _cmd_to_payload(
                ctx.git.cherry_pick(repo_path, body.get("sha", ""), abort=bool(body.get("abort")), continue_op=bool(body.get("continue")))
            )

        if path == "/api/git/revert":
            assert repo_path
            return _cmd_to_payload(ctx.git.revert(repo_path, body.get("sha", ""), abort=bool(body.get("abort"))))

        if path == "/api/git/reset":
            assert repo_path
            return _cmd_to_payload(ctx.git.reset(repo_path, body.get("target", "HEAD"), body.get("mode", "mixed")))

        if path == "/api/git/tag/create":
            assert repo_path
            return _cmd_to_payload(ctx.git.create_tag(repo_path, body.get("name", ""), body.get("target", "HEAD"), body.get("message")))

        if path == "/api/git/tag/delete":
            assert repo_path
            return _cmd_to_payload(ctx.git.delete_tag(repo_path, body.get("name", "")))

        if path == "/api/git/stash/push":
            assert repo_path
            return _cmd_to_payload(ctx.git.stash_push(repo_path, body.get("message", ""), include_untracked=bool(body.get("include_untracked", True))))

        if path == "/api/git/stash/action":
            assert repo_path
            return _cmd_to_payload(ctx.git.stash_action(repo_path, body.get("action", "apply"), body.get("ref", "stash@{0}")))

        if path == "/api/git/remote/add":
            assert repo_path
            return _cmd_to_payload(ctx.git.add_remote(repo_path, body.get("name", ""), body.get("url", "")))

        if path == "/api/git/remote/remove":
            assert repo_path
            return _cmd_to_payload(ctx.git.remove_remote(repo_path, body.get("name", "")))

        if path == "/api/git/fetch":
            assert repo_path
            return _cmd_to_payload(ctx.git.fetch(repo_path, body.get("remote"), prune=bool(body.get("prune", True)), tags=bool(body.get("tags"))))

        if path == "/api/git/pull":
            assert repo_path
            return _cmd_to_payload(ctx.git.pull(repo_path, body.get("remote"), body.get("branch"), rebase=bool(body.get("rebase"))))

        if path == "/api/git/push":
            assert repo_path
            return _cmd_to_payload(
                ctx.git.push(
                    repo_path,
                    remote=body.get("remote"),
                    refspec=body.get("refspec"),
                    set_upstream=bool(body.get("set_upstream")),
                    force_with_lease=bool(body.get("force_with_lease")),
                    tags=bool(body.get("tags")),
                    push_options=body.get("push_options"),
                )
            )

        if path == "/api/git/push-patch":
            assert repo_path
            return _cmd_to_payload(
                ctx.git.push_radicle_patch(
                    repo_path,
                    remote=body.get("remote", "rad"),
                    source_ref=body.get("source_ref", "HEAD"),
                    patch_id=body.get("patch_id") or None,
                    title=body.get("title", ""),
                    description=body.get("description", ""),
                    base=body.get("base") or None,
                    draft=bool(body.get("draft")),
                    sync=body.get("sync"),
                )
            )

        # ── Radicle POST endpoints ──
        if path == "/api/rad/auth":
            return _cmd_to_payload(ctx.rad.auth(alias=body.get("alias"), passphrase=body.get("passphrase")))

        if path == "/api/rad/debug":
            return _cmd_to_payload(ctx.rad.debug())

        if path == "/api/rad/init":
            assert repo_path
            return _cmd_to_payload(
                ctx.rad.init_repo(
                    repo_path,
                    name=body.get("name"),
                    description=body.get("description"),
                    default_branch=body.get("default_branch"),
                    scope=body.get("scope", "all"),
                    visibility=body.get("visibility", "public"),
                    existing=body.get("existing"),
                    set_upstream=bool(body.get("set_upstream", True)),
                    setup_signing=bool(body.get("setup_signing", False)),
                    no_seed=bool(body.get("no_seed", False)),
                )
            )

        if path == "/api/rad/clone":
            target_path = body.get("target_path")
            parent_dir = body.get("parent_dir")
            res = ctx.rad.clone_repo(
                rid=body.get("rid", ""),
                target_path=target_path,
                cwd=os.path.expanduser(parent_dir) if parent_dir else None,
                scope=body.get("scope"),
                seeds=body.get("seeds"),
                timeout_str=body.get("timeout"),
                signed_refs_feature_level=body.get("signed_refs_feature_level"),
                bare=bool(body.get("bare")),
            )
            cloned_path = None
            if res.ok and not body.get("bare"):
                if target_path:
                    cand = os.path.abspath(os.path.expanduser(target_path))
                    if os.path.isdir(cand):
                        cloned_path = cand
                elif parent_dir:
                    # Try to find newly cloned dir from rad output or repo name
                    ident = ctx.rad.inspect(body.get("rid", ""), mode="identity")
                    name = (ident.get("json") or {}).get("payload", {}).get("xyz.radicle.project", {}).get("name")
                    if name:
                        cand = os.path.abspath(os.path.join(os.path.expanduser(parent_dir), name))
                        if os.path.isdir(cand):
                            cloned_path = cand
                if cloned_path and ctx.git.is_git_repo(cloned_path):
                    ctx.state.add_repository(cloned_path)
            return {**_cmd_to_payload(res), "cloned_path": cloned_path}

        if path == "/api/rad/checkout":
            parent_dir = os.path.abspath(os.path.expanduser(body.get("parent_dir", "~")))
            res = ctx.rad.checkout_repo(
                rid=body.get("rid", ""),
                target_parent_dir=parent_dir,
                remote_did=body.get("remote_did"),
            )
            checked_path = None
            if res.ok:
                ident = ctx.rad.inspect(body.get("rid", ""), mode="identity")
                name = (ident.get("json") or {}).get("payload", {}).get("xyz.radicle.project", {}).get("name")
                if name:
                    cand = os.path.join(parent_dir, name)
                    if os.path.isdir(cand) and ctx.git.is_git_repo(cand):
                        checked_path = cand
                        ctx.state.add_repository(cand)
            return {**_cmd_to_payload(res), "checked_path": checked_path}

        if path == "/api/rad/publish":
            return _cmd_to_payload(ctx.rad.publish(rid=rid, cwd=repo_path))

        if path == "/api/rad/clean":
            return _cmd_to_payload(ctx.rad.clean(body.get("rid", "")))

        if path == "/api/rad/remote/add":
            assert repo_path
            return _cmd_to_payload(
                ctx.rad.remote_add(
                    repo_path,
                    nid=body.get("nid", ""),
                    name=body.get("name"),
                    fetch=bool(body.get("fetch", True)),
                    sync=bool(body.get("sync", True)),
                )
            )

        if path == "/api/rad/remote/rm":
            assert repo_path
            return _cmd_to_payload(ctx.rad.remote_rm(repo_path, body.get("name", "")))

        if path == "/api/rad/sync":
            return _cmd_to_payload(
                ctx.rad.sync(
                    rid=rid,
                    cwd=repo_path,
                    fetch=bool(body.get("fetch", True)),
                    announce=bool(body.get("announce", True)),
                    inventory=bool(body.get("inventory", False)),
                    seeds=body.get("seeds"),
                    timeout_str=body.get("timeout"),
                    replicas=body.get("replicas"),
                    max_replicas=body.get("max_replicas"),
                    signed_refs_feature_level=body.get("signed_refs_feature_level"),
                    debug=bool(body.get("debug")),
                    verbose=bool(body.get("verbose", True)),
                )
            )

        if path == "/api/rad/watch/start":
            w = ctx.rad.start_watch(
                refstr=body.get("refstr", ""),
                rid=rid,
                cwd=repo_path,
                target=body.get("target"),
                node=body.get("node"),
                interval=int(body.get("interval", 1000)),
                timeout_str=body.get("timeout"),
            )
            return {"ok": True, "watcher": w}

        if path == "/api/rad/watch/stop":
            return ctx.rad.stop_watch(body.get("id", ""))

        if path == "/api/rad/patch/action":
            return _cmd_to_payload(ctx.rad.patch_action(body.get("action", ""), body, rid=rid, cwd=repo_path))

        if path == "/api/rad/issue/action":
            return _cmd_to_payload(ctx.rad.issue_action(body.get("action", ""), body, rid=rid, cwd=repo_path))

        if path == "/api/rad/id/action":
            return _cmd_to_payload(ctx.rad.id_action(body.get("action", ""), body, rid=rid, cwd=repo_path))

        if path == "/api/rad/inbox/show":
            return _cmd_to_payload(ctx.rad.inbox_show(str(body.get("id", ""))))

        if path == "/api/rad/inbox/clear":
            return _cmd_to_payload(
                ctx.rad.inbox_clear(ids=body.get("ids"), rid=rid, all_repos=bool(body.get("all", False)))
            )

        if path == "/api/rad/seed":
            return _cmd_to_payload(
                ctx.rad.seed(
                    rids=body.get("rids") or ([body["rid"]] if body.get("rid") else []),
                    scope=body.get("scope"),
                    from_nodes=body.get("from_nodes"),
                    timeout_str=body.get("timeout"),
                    no_fetch=bool(body.get("no_fetch", False)),
                )
            )

        if path == "/api/rad/unseed":
            return _cmd_to_payload(ctx.rad.unseed(body.get("rids") or ([body["rid"]] if body.get("rid") else [])))

        if path == "/api/rad/follow":
            return _cmd_to_payload(ctx.rad.follow(body.get("nid", ""), body.get("alias")))

        if path == "/api/rad/unfollow":
            return _cmd_to_payload(ctx.rad.unfollow(body.get("nid", "")))

        if path == "/api/rad/block":
            return _cmd_to_payload(ctx.rad.block(body.get("target", "")))

        if path == "/api/rad/unblock":
            return _cmd_to_payload(ctx.rad.unblock(body.get("target", "")))

        if path == "/api/rad/node/start":
            return _cmd_to_payload(
                ctx.rad.node_start(
                    listen=body.get("listen"),
                    log_level=body.get("log_level"),
                    force=bool(body.get("force")),
                    path=body.get("binary_path"),
                    extra_args=body.get("extra_args"),
                )
            )

        if path == "/api/rad/node/stop":
            return _cmd_to_payload(ctx.rad.node_stop())

        if path == "/api/rad/node/connect":
            return _cmd_to_payload(ctx.rad.node_connect(body.get("addr", ""), body.get("timeout")))

        if path == "/api/rad/node/db/exec":
            return _cmd_to_payload(ctx.rad.node_db_exec(body.get("sql", "")))

        if path == "/api/rad/node/db/query":
            return ctx.rad.node_db_query_readonly(
                body.get("db", "node.db"),
                body.get("sql", ""),
                max_rows=int(body.get("max_rows", 200)),
            )

        if path == "/api/rad/config/init":
            return _cmd_to_payload(ctx.rad.config_init(body.get("alias", "")))

        if path == "/api/rad/config/save":
            return ctx.rad.config_save(body.get("config") or {})

        if path == "/api/rad/cob/create":
            return _cmd_to_payload(
                ctx.rad.cob_create(
                    rid=body.get("rid", ""),
                    typename=body.get("type", ""),
                    message=body.get("message", "Create COB"),
                    actions_jsonl=body.get("actions_jsonl", ""),
                    embed_files=body.get("embed_files"),
                    embed_hashes=body.get("embed_hashes"),
                )
            )

        if path == "/api/rad/cob/update":
            return _cmd_to_payload(
                ctx.rad.cob_update(
                    rid=body.get("rid", ""),
                    typename=body.get("type", ""),
                    oid=body.get("oid", ""),
                    message=body.get("message", "Update COB"),
                    actions_jsonl=body.get("actions_jsonl", ""),
                    fmt=body.get("format", "json"),
                    embed_files=body.get("embed_files"),
                    embed_hashes=body.get("embed_hashes"),
                )
            )

        if path == "/api/rad/cob/migrate":
            return _cmd_to_payload(ctx.rad.cob_migrate())

        return {"ok": False, "error": f"Unknown POST endpoint: {path}"}


def start_server(
    ctx: AppContext,
    host: str = "127.0.0.1",
    port: int = 0,
    auth_token: Optional[str] = None,
) -> tuple[RadicleGITServer, int]:
    server = RadicleGITServer((host, port), ctx, auth_token=auth_token)
    actual_port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, actual_port
