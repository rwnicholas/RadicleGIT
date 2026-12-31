"""End-to-end HTTP JSON API and SSE streaming integration tests."""

from __future__ import annotations

import json
import threading
import time
import unittest
import urllib.error
import urllib.request

from radiclegit_app.server import start_server
from tests.rad_fixture import IsolatedRadicleEnv, has_rad_cli


class TestApiServerEndToEnd(unittest.TestCase):
    def setUp(self) -> None:
        self.env = IsolatedRadicleEnv(init_rad_repo=has_rad_cli(), passphrase="test-rad-pass")
        self.server, self.port = start_server(self.env.ctx, host="127.0.0.1", port=0)
        self.base = f"http://127.0.0.1:{self.port}"
        self.token = self.server.auth_token

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.env.cleanup()

    def _get(self, path: str):
        req = urllib.request.Request(
            f"{self.base}{path}",
            headers={"X-RadicleGIT-Token": self.token},
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read().decode("utf-8"))

    def _post(self, path: str, body: dict):
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base}{path}",
            data=data,
            headers={
                "Content-Type": "application/json",
                "X-RadicleGIT-Token": self.token,
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read().decode("utf-8"))

    def test_bootstrap_preferences_workspace_and_security(self) -> None:
        st, boot = self._get("/api/bootstrap")
        self.assertEqual(st, 200)
        self.assertTrue(boot["ok"])
        self.assertIsNotNone(boot["active_repo"])
        self.assertEqual(boot["active_repo"]["name"], "demo-project")

        # Update preferences including dedicated Git identity
        st, pref = self._post("/api/preferences", {
            "theme": "light",
            "diff_mode": "split",
            "git_identity_mode": "custom_all",
            "git_user_name": "api-anon",
            "git_user_email": "api-anon@radicle.local",
        })
        self.assertEqual(st, 200)
        self.assertTrue(pref["ok"])
        self.assertEqual(pref["state"]["theme"], "light")
        self.assertEqual(pref["state"]["git_user_name"], "api-anon")

        # Verify /api/git/identity reflects saved dedicated identity
        _, gi = self._get("/api/git/identity")
        self.assertTrue(gi["ok"])
        self.assertEqual(gi["identity"]["source"], "radiclegit")
        self.assertEqual(gi["identity"]["name"], "api-anon")

        # Path traversal attempt on static file server must NOT leak files outside web/
        try:
            req = urllib.request.Request(
                f"{self.base}/../../pyproject.toml",
                headers={"X-RadicleGIT-Token": self.token},
            )
            with urllib.request.urlopen(req, timeout=5) as r:
                body = r.read().decode("utf-8")
                self.assertNotIn("[project]", body)
        except urllib.error.HTTPError as e:
            self.assertIn(e.code, (400, 403, 404))

        # Unknown endpoints return ok=False cleanly
        _, unk_get = self._get("/api/does/not/exist")
        self.assertFalse(unk_get["ok"])
        _, unk_post = self._post("/api/does/not/exist", {})
        self.assertFalse(unk_post["ok"])

    def test_loopback_security_auth_origin_content_type_and_hardening(self) -> None:
        import http.client

        # 1. Missing token rejected with 401 on /, /api/* GET, /api/* POST, and SSE
        for method, path, headers, body in [
            ("GET", "/", {}, None),
            ("GET", "/api/bootstrap", {}, None),
            ("GET", "/api/stream/activity", {}, None),
            ("POST", "/api/preferences", {"Content-Type": "application/json"}, b'{"theme":"light"}'),
        ]:
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            resp.read()
            conn.close()
            self.assertEqual(resp.status, 401, f"Expected 401 for unauthenticated {method} {path}")

        # 2. Wrong token rejected with 401
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/api/bootstrap", headers={"X-RadicleGIT-Token": "wrong-token"})
        resp = conn.getresponse()
        resp.read()
        conn.close()
        self.assertEqual(resp.status, 401)

        # 3. Cookie-only POST (without X-RadicleGIT-Token header) rejected with 401
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request(
            "POST",
            "/api/preferences",
            body=b'{"theme":"light"}',
            headers={
                "Content-Type": "application/json",
                "Cookie": f"radiclegit_session={self.token}",
            },
        )
        resp = conn.getresponse()
        resp.read()
        conn.close()
        self.assertEqual(resp.status, 401)

        # 4. CORS simple request (Content-Type: text/plain) rejected with 415 even with valid token
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request(
            "POST",
            "/api/preferences",
            body=b'{"theme":"light"}',
            headers={
                "Content-Type": "text/plain",
                "X-RadicleGIT-Token": self.token,
            },
        )
        resp = conn.getresponse()
        resp.read()
        conn.close()
        self.assertEqual(resp.status, 415)

        # 5. Foreign Origin, cross-site Sec-Fetch-Site, DNS-rebinding Host, and OPTIONS rejected with 403
        for method, path, extra_headers in [
            ("GET", "/api/bootstrap", {"Origin": "https://evil.example", "X-RadicleGIT-Token": self.token}),
            ("POST", "/api/preferences", {"Origin": "null", "Content-Type": "application/json", "X-RadicleGIT-Token": self.token}),
            ("GET", "/api/bootstrap", {"Sec-Fetch-Site": "cross-site", "X-RadicleGIT-Token": self.token}),
            ("GET", "/api/bootstrap", {"Host": f"evil.example:{self.port}", "X-RadicleGIT-Token": self.token}),
            ("OPTIONS", "/api/preferences", {"Origin": "https://evil.example"}),
        ]:
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            conn.request(method, path, body=b"{}" if method == "POST" else None, headers=extra_headers)
            resp = conn.getresponse()
            resp.read()
            self.assertIsNone(resp.getheader("Access-Control-Allow-Origin"))
            conn.close()
            self.assertEqual(resp.status, 403, f"Expected 403 for {method} {path} with {extra_headers}")

        # 6. Initial launch URL sets HttpOnly SameSite=Strict session cookie and embeds meta token
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", f"/?token={self.token}")
        resp = conn.getresponse()
        html = resp.read().decode("utf-8")
        cookie_hdr = resp.getheader("Set-Cookie") or ""
        conn.close()
        self.assertEqual(resp.status, 200)
        self.assertIn(f'content="{self.token}"', html)
        self.assertIn("HttpOnly", cookie_hdr)
        self.assertIn("SameSite=Strict", cookie_hdr)

        # 7. git clone option injection & ext:: protocol are blocked
        marker = self.env.repo_dir.parent / "should_not_exist"
        for bad_url in [f"--upload-pack=touch {marker}", f"ext::sh -c touch\\ {marker}"]:
            req = urllib.request.Request(
                f"{self.base}/api/git/clone",
                data=json.dumps({"url": bad_url, "target_dir": str(self.env.repo_dir.parent / "cloned")}).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-RadicleGIT-Token": self.token},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    res = json.loads(r.read().decode("utf-8"))
                    self.assertFalse(res.get("ok"))
            except urllib.error.HTTPError as e:
                self.assertGreaterEqual(e.code, 400)
            self.assertFalse(marker.exists(), f"Option injection executed for {bad_url}")

        # 8. /api/external/open ignores request-supplied custom_cmd and rejects relative editor paths
        # Set an invalid relative external_editor in prefs; request-body custom_cmd must NOT override it
        self._post("/api/preferences", {"external_editor": "./relative-evil-script.sh"})
        _, ext_res = self._post(
            "/api/external/open",
            {"path": str(self.env.repo_dir), "kind": "editor", "custom_cmd": "/bin/true"},
        )
        self.assertFalse(ext_res["ok"])
        self.assertIn("relative path", ext_res["error"].lower())
        # Reject opening non-directory files
        file_path = self.env.repo_dir / "README.md"
        file_path.write_text("hi\n", encoding="utf-8")
        _, file_res = self._post("/api/external/open", {"path": str(file_path), "kind": "files"})
        self.assertFalse(file_res["ok"])

    def test_git_api_full_cycle_and_sse_activity_stream(self) -> None:
        received = []
        ready = threading.Event()

        def listen_sse() -> None:
            try:
                req = urllib.request.Request(
                    f"{self.base}/api/stream/activity",
                    headers={"X-RadicleGIT-Token": self.token},
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    ready.set()
                    for raw_line in resp:
                        line = raw_line.decode("utf-8", errors="replace").strip()
                        if line.startswith("data: "):
                            received.append(json.loads(line[6:]))
                            if len(received) >= 1:
                                break
            except Exception:
                ready.set()

        t = threading.Thread(target=listen_sse, daemon=True)
        t.start()
        ready.wait(timeout=5)
        time.sleep(0.15)

        # Create file, stage, commit through HTTP API (triggers SSE command event!)
        (self.env.repo_dir / "api_test.txt").write_text("hello api\n", encoding="utf-8")
        _, st_res = self._get("/api/git/status")
        self.assertTrue(any(f["path"] == "api_test.txt" for f in st_res["files"]))

        _, stage_res = self._post("/api/git/stage", {"files": ["api_test.txt"]})
        self.assertTrue(stage_res["ok"])
        _, commit_res = self._post("/api/git/commit", {"summary": "API commit"})
        self.assertTrue(commit_res["ok"])

        t.join(timeout=5)
        self.assertGreaterEqual(len(received), 1)
        self.assertEqual(received[0]["type"], "command")

        # Verify commit appears in /api/git/history & /api/activity
        _, hist = self._get("/api/git/history?limit=5")
        self.assertEqual(hist["commits"][0]["subject"], "API commit")
        _, act = self._get("/api/activity?limit=20")
        self.assertTrue(len(act["entries"]) >= 2)

        # Undo commit via API, then discard file via API
        _, undo = self._post("/api/git/undo-commit", {})
        self.assertTrue(undo["ok"])
        _, disc = self._post("/api/git/discard", {"files": ["api_test.txt"]})
        self.assertTrue(disc["ok"])
        self.assertFalse((self.env.repo_dir / "api_test.txt").exists())

    @unittest.skipUnless(has_rad_cli(), "rad CLI not installed")
    def test_rad_api_issue_and_patch_endpoints(self) -> None:
        # Open issue via POST /api/rad/issue/action
        _, op = self._post("/api/rad/issue/action", {
            "action": "open",
            "rid": self.env.rid,
            "title": "API Issue",
            "description": "Created via HTTP API",
            "labels": ["api"],
            "no_announce": True,
        })
        self.assertTrue(op["ok"], op)

        _, lst = self._get(f"/api/rad/issues?rid={self.env.rid}&state=open")
        self.assertEqual(len(lst["issues"]), 1)
        iid = lst["issues"][0]["id"]

        _, detail = self._get(f"/api/rad/issue?rid={self.env.rid}&id={iid}")
        self.assertTrue(detail["ok"])
        self.assertEqual(detail["data"]["title"], "API Issue")

        # Open patch via POST /api/git/push-patch
        _, br = self._post("/api/git/branch/create", {"name": "api-patch-br", "checkout": True})
        self.assertTrue(br["ok"])
        (self.env.repo_dir / "README.md").write_text("# Updated via API\n", encoding="utf-8")
        self._post("/api/git/stage", {"all": True})
        self._post("/api/git/commit", {"summary": "Update README for API patch"})
        _, pp = self._post("/api/git/push-patch", {
            "title": "API Patch",
            "description": "Patch opened via API",
            "sync": False,
        })
        self.assertTrue(pp["ok"], pp)

        _, plist = self._get(f"/api/rad/patches?rid={self.env.rid}&state=open")
        self.assertEqual(len(plist["patches"]), 1)
        pid = plist["patches"][0]["id"]
        _, pdiff = self._get(f"/api/rad/patch/diff?rid={self.env.rid}&id={pid}")
        self.assertTrue(pdiff["ok"])
        self.assertIn("Updated via API", pdiff["diff"])

        # Verify /api/rad/auth-status detects unlocked vs locked ssh-agent state
        _, st_unlocked = self._get("/api/rad/auth-status")
        self.assertTrue(st_unlocked["has_profile"])
        self.assertTrue(st_unlocked["key_encrypted"])
        self.assertTrue(st_unlocked["agent_available"])
        self.assertTrue(st_unlocked["key_loaded"])
        self.assertTrue(st_unlocked["key_ready"])

        self.env.runner.run(["ssh-add", "-D"], record=False)
        _, st_locked = self._get("/api/rad/auth-status")
        self.assertTrue(st_locked["has_profile"])
        self.assertTrue(st_locked["key_encrypted"])
        self.assertTrue(st_locked["agent_available"])
        self.assertFalse(st_locked["key_loaded"])
        self.assertFalse(st_locked["key_ready"])

        _, auth_res = self._post("/api/rad/auth", {"alias": None, "passphrase": "test-rad-pass"})
        self.assertTrue(auth_res["ok"], auth_res)
        _, st_reloaded = self._get("/api/rad/auth-status")
        self.assertTrue(st_reloaded["key_loaded"])
        self.assertTrue(st_reloaded["key_ready"])

        # Verify /api/rad/web-url generates canonical Radicle explorer URL and rejects bad RIDs
        _, web_u = self._get(f"/api/rad/web-url?rid={self.env.rid}")
        self.assertTrue(web_u["ok"], web_u)
        self.assertTrue(web_u["url"].startswith("https://"))
        self.assertIn(self.env.rid, web_u["url"])
        _, bad_u = self._get("/api/rad/web-url?rid=javascript:alert(1)")
        self.assertFalse(bad_u["ok"])


if __name__ == "__main__":
    unittest.main()
