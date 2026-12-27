"""Comprehensive backend & API integration tests for RadicleGIT."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
import urllib.request
from pathlib import Path

from radiclegit_app.git_service import GitService
from radiclegit_app.rad_service import RadService
from radiclegit_app.runner import CommandRunner
from radiclegit_app.server import AppContext, start_server
from radiclegit_app.state import AppState


class TestGitService(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "demo-repo"
        self.state = AppState(config_path=Path(self.tmp.name) / "state.json")
        self.runner = CommandRunner()
        self.git = GitService(self.runner, state=self.state)
        res = self.git.init_repo(str(self.repo), default_branch="main")
        self.assertTrue(res.ok, res.stderr)
        self.runner.git(["config", "user.name", "Test User"], cwd=str(self.repo))
        self.runner.git(["config", "user.email", "test@example.com"], cwd=str(self.repo))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_full_git_workflow(self) -> None:
        # 1. Create file, check status, stage, commit
        f1 = self.repo / "hello.txt"
        f1.write_text("line 1\nline 2\nline 3\n", encoding="utf-8")
        st = self.git.get_status(str(self.repo))
        self.assertEqual(st["total"], 1)
        self.assertTrue(st["files"][0]["untracked"])

        d_untracked = self.git.get_file_diff(str(self.repo), "hello.txt", untracked=True)
        self.assertIn("+line 1", d_untracked["diff"])

        self.assertTrue(self.git.stage_files(str(self.repo), ["hello.txt"]).ok)
        self.assertTrue(self.git.commit(str(self.repo), "Initial commit", "Body text").ok)

        # 2. Modify file, check diff, stash push & pop
        f1.write_text("line 1\nline 2 modified\nline 3\n", encoding="utf-8")
        d = self.git.get_file_diff(str(self.repo), "hello.txt", staged=False)
        self.assertIn("-line 2", d["diff"])
        self.assertIn("+line 2 modified", d["diff"])

        self.assertTrue(self.git.stash_push(str(self.repo), "wip stash").ok)
        self.assertEqual(len(self.git.list_stashes(str(self.repo))), 1)
        self.assertEqual(self.git.get_status(str(self.repo))["total"], 0)
        self.assertTrue(self.git.stash_action(str(self.repo), "pop").ok)
        self.assertEqual(self.git.get_status(str(self.repo))["total"], 1)

        # 3. Branch, commit, merge, tag, history, undo
        self.assertTrue(self.git.create_branch(str(self.repo), "feat/test", checkout=True).ok)
        branches = self.git.list_branches(str(self.repo))
        self.assertEqual(len(branches["local"]), 2)
        self.assertTrue(any(b["name"] == "feat/test" and b["current"] for b in branches["local"]))
        self.assertTrue(self.git.stage_files(str(self.repo), [], all_files=True).ok)
        self.assertTrue(self.git.commit(str(self.repo), "Feature change").ok)

        self.assertTrue(self.git.checkout(str(self.repo), "main").ok)
        self.assertTrue(self.git.merge(str(self.repo), "feat/test").ok)
        self.assertTrue(self.git.create_tag(str(self.repo), "v0.1.0", "HEAD", "First release").ok)
        self.assertEqual(len(self.git.list_tags(str(self.repo))), 1)

        hist = self.git.get_history(str(self.repo))
        self.assertEqual(len(hist["commits"]), 2)
        detail = self.git.get_commit_detail(str(self.repo), hist["commits"][0]["sha"])
        self.assertTrue(detail["ok"])
        self.assertEqual(detail["subject"], "Feature change")

        # Undo last commit
        self.assertTrue(self.git.undo_last_commit(str(self.repo)).ok)
        self.assertEqual(len(self.git.get_history(str(self.repo))["commits"]), 1)

        # Remotes
        self.assertTrue(self.git.add_remote(str(self.repo), "origin", "https://example.com/repo.git").ok)
        self.assertEqual(len(self.git.list_remotes(str(self.repo))), 1)
        self.assertTrue(self.git.remove_remote(str(self.repo), "origin").ok)
        self.assertEqual(len(self.git.list_remotes(str(self.repo))), 0)

        # Discard selected batch: staged modified + staged newly added + untracked
        f1.write_text("dirty staged change\n", encoding="utf-8")
        f2 = self.repo / "new_staged.txt"
        f2.write_text("added\n", encoding="utf-8")
        f3 = self.repo / "untracked.txt"
        f3.write_text("untracked\n", encoding="utf-8")
        self.assertTrue(self.git.stage_files(str(self.repo), ["hello.txt", "new_staged.txt"]).ok)
        self.assertTrue(self.git.discard_files(str(self.repo), ["hello.txt", "new_staged.txt", "untracked.txt"]).ok)
        self.assertEqual(self.git.get_status(str(self.repo))["total"], 0)
        self.assertFalse(f2.exists())
        self.assertFalse(f3.exists())
        self.assertEqual(f1.read_text(encoding="utf-8"), "line 1\nline 2\nline 3\n")

    def test_dedicated_anonymous_git_identity(self) -> None:
        f = self.repo / "anon.txt"
        f.write_text("v1\n", encoding="utf-8")
        self.assertTrue(self.git.stage_files(str(self.repo), ["anon.txt"]).ok)

        # Enable dedicated identity for all repos
        self.state.update_preferences({
            "git_identity_mode": "custom_all",
            "git_user_name": "rwcochbleidd",
            "git_user_email": "rwcochbleidd@users.noreply.radicle.local",
        })
        eff = self.git.get_effective_identity(str(self.repo))
        self.assertEqual(eff["source"], "radiclegit")
        self.assertEqual(eff["name"], "rwcochbleidd")
        self.assertEqual(eff["email"], "rwcochbleidd@users.noreply.radicle.local")

        self.assertTrue(self.git.commit(str(self.repo), "Anonymous commit").ok)
        detail = self.git.get_commit_detail(str(self.repo), "HEAD")
        self.assertEqual(detail["author_name"], "rwcochbleidd")
        self.assertEqual(detail["author_email"], "rwcochbleidd@users.noreply.radicle.local")
        self.assertEqual(detail["committer_name"], "rwcochbleidd")
        self.assertEqual(detail["committer_email"], "rwcochbleidd@users.noreply.radicle.local")

        # Scope = custom_radicle only applies when a rad:// remote exists
        self.state.update_preferences({"git_identity_mode": "custom_radicle"})
        eff_plain = self.git.get_effective_identity(str(self.repo))
        self.assertEqual(eff_plain["source"], "repo")
        self.assertEqual(eff_plain["name"], "Test User")

        self.assertTrue(self.git.add_remote(str(self.repo), "rad", "rad://z3gqcJUoA1n9HaHKufZs5FCSGgv5").ok)
        eff_rad = self.git.get_effective_identity(str(self.repo))
        self.assertEqual(eff_rad["source"], "radiclegit")
        self.assertEqual(eff_rad["name"], "rwcochbleidd")


class TestRadServiceAndServer(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.state = AppState(config_path=Path(self.tmp.name) / "state.json")
        self.ctx = AppContext(state=self.state)
        self.server, self.port = start_server(self.ctx, host="127.0.0.1", port=0)
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def _get_json(self, path: str):
        req = urllib.request.Request(
            f"{self.base}{path}",
            headers={"X-RadicleGIT-Token": self.server.auth_token},
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            self.assertEqual(r.status, 200)
            return json.loads(r.read().decode("utf-8"))

    def _get_text(self, path: str):
        req = urllib.request.Request(
            f"{self.base}{path}",
            headers={"X-RadicleGIT-Token": self.server.auth_token},
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            self.assertEqual(r.status, 200)
            return r.read().decode("utf-8")

    def test_static_ui_assets_served(self) -> None:
        html = self._get_text("/")
        self.assertIn("RadicleGIT", html)
        for asset in [
            "/styles.css",
            "/icon.svg",
            "/js/api.js",
            "/js/diff.js",
            "/js/view_git.js",
            "/js/view_patches.js",
            "/js/view_issues.js",
            "/js/view_identity.js",
            "/js/view_network.js",
            "/js/view_settings.js",
            "/js/app.js",
        ]:
            txt = self._get_text(asset)
            self.assertGreater(len(txt), 100, f"Asset too small: {asset}")

    def test_live_rad_read_endpoints(self) -> None:
        if not (Path.home() / ".radicle" / "keys").exists():
            self.skipTest("No host ~/.radicle profile configured")
        boot = self._get_json("/api/bootstrap")
        self.assertTrue(boot["ok"])
        self.assertIn("rad_version", boot)

        ver = self._get_json("/api/rad/version")
        self.assertTrue(ver["ok"])
        self.assertIn("version", ver)

        me = self._get_json("/api/rad/self")
        self.assertTrue(me["ok"])
        self.assertTrue(me["did"].startswith("did:key:"))

        stats = self._get_json("/api/rad/stats")
        self.assertTrue(stats["ok"])
        self.assertIn("data", stats)

        cfg = self._get_json("/api/rad/config")
        self.assertTrue(cfg["ok"])
        self.assertIsInstance(cfg["data"], dict)

        schema = self._get_json("/api/rad/config/schema")
        self.assertTrue(schema["ok"])

        pol = self._get_json("/api/rad/policies")
        self.assertTrue(pol["ok"])

        ls = self._get_json("/api/rad/ls?mode=all")
        self.assertTrue(ls["ok"])

        ns = self._get_json("/api/rad/node/status")
        self.assertTrue(ns["ok"])

        rt = self._get_json("/api/rad/node/routing?limit=10")
        self.assertTrue(rt["ok"])

        inv = self._get_json("/api/rad/node/inventory")
        self.assertTrue(inv["ok"])

        ib = self._get_json("/api/rad/inbox?all=1")
        self.assertTrue(ib["ok"])

        # If any repo exists in Radicle storage, verify patches, issues, id, inspect, and cob endpoints!
        repos = ls.get("repositories") or []
        if repos:
            rid = repos[0]["rid"]
            p = self._get_json(f"/api/rad/patches?rid={rid}")
            self.assertTrue(p["ok"])
            i = self._get_json(f"/api/rad/issues?rid={rid}")
            self.assertTrue(i["ok"])
            ident = self._get_json(f"/api/rad/id?rid={rid}")
            self.assertTrue(ident["ok"])
            insp = self._get_json(f"/api/rad/inspect?rid={rid}&mode=identity")
            self.assertTrue(insp["ok"])
            cobs = self._get_json(f"/api/rad/cob/list?rid={rid}&type=xyz.radicle.patch")
            self.assertTrue(cobs["ok"])
            if cobs["oids"]:
                oid = cobs["oids"][0]
                show = self._get_json(f"/api/rad/cob/show?rid={rid}&type=xyz.radicle.patch&oid={oid}&format=json")
                self.assertTrue(show["ok"])
                log = self._get_json(f"/api/rad/cob/log?rid={rid}&type=xyz.radicle.patch&oid={oid}&format=json")
                self.assertTrue(log["ok"])


if __name__ == "__main__":
    unittest.main()
