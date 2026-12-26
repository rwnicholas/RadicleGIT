"""Comprehensive hermetic Radicle CLI integration tests using an isolated RAD_HOME."""

from __future__ import annotations

import time
import unittest
from pathlib import Path

from tests.rad_fixture import IsolatedRadicleEnv, has_rad_cli


@unittest.skipUnless(has_rad_cli(), "rad CLI not installed")
class TestRadServiceIsolated(unittest.TestCase):
    def setUp(self) -> None:
        self.env = IsolatedRadicleEnv(init_rad_repo=True, private=False)
        self.rad = self.env.ctx.rad
        self.git = self.env.ctx.git
        self.repo = str(self.env.repo_dir)
        self.rid = self.env.rid
        assert self.rid is not None

    def tearDown(self) -> None:
        self.env.cleanup()

    def test_identity_profile_version_path_ls_and_inspect_all_9_modes(self) -> None:
        ver = self.rad.get_version()
        self.assertTrue(ver["ok"])
        self.assertIn("version", ver)

        path_info = self.rad.get_path()
        self.assertTrue(path_info["ok"])
        self.assertEqual(Path(path_info["path"]).resolve(), self.env.rad_home.resolve())

        me = self.rad.get_self()
        self.assertTrue(me["authenticated"])
        self.assertEqual(me["alias"], "testbot")
        self.assertTrue(me["did"].startswith("did:key:z6Mk"))
        self.assertTrue(me["ssh_key"].startswith("ssh-ed25519 "))

        ls = self.rad.ls(all_repos=True)
        self.assertTrue(ls["ok"])
        self.assertTrue(any(r["rid"] == self.rid and r["name"] == "demo-project" for r in ls["repositories"]))

        insp_all = self.rad.inspect_all(target=self.rid, cwd=self.repo)
        for mode in ["rid", "identity", "payload", "delegates", "history", "policy", "refs", "sigrefs", "visibility"]:
            self.assertIn(mode, insp_all)
            self.assertTrue(insp_all[mode]["ok"], f"inspect --{mode} failed: {insp_all[mode]}")
        self.assertEqual(insp_all["rid"]["raw"].strip(), self.rid)
        self.assertEqual(insp_all["visibility"]["raw"].strip(), "public")
        self.assertEqual(insp_all["identity"]["json"]["payload"]["xyz.radicle.project"]["name"], "demo-project")

        dbg = self.rad.debug()
        self.assertTrue(dbg.ok)

        # Checkout into a fresh directory
        co_parent = self.env.root / "checkouts"
        co_res = self.rad.checkout_repo(self.rid, str(co_parent))
        self.assertTrue(co_res.ok, co_res.stderr)
        self.assertTrue((co_parent / "demo-project" / "README.md").exists())

        # Clean non-delegate remotes
        cl = self.rad.clean(self.rid)
        self.assertTrue(cl.ok, cl.stderr)

    def test_private_repo_publish(self) -> None:
        with IsolatedRadicleEnv(init_rad_repo=True, private=True) as priv_env:
            assert priv_env.rid is not None
            vis_before = priv_env.ctx.rad.inspect(priv_env.rid, mode="visibility")["raw"].strip()
            self.assertEqual(vis_before, "private")
            pub = priv_env.ctx.rad.publish(priv_env.rid, cwd=str(priv_env.repo_dir))
            self.assertTrue(pub.ok, pub.stderr)
            vis_after = priv_env.ctx.rad.inspect(priv_env.rid, mode="visibility")["raw"].strip()
            self.assertEqual(vis_after, "public")

    def test_issues_all_11_subcommands_end_to_end(self) -> None:
        # 1. open
        op = self.rad.issue_action(
            "open",
            {
                "title": "Bug in diff renderer",
                "description": "Initial description",
                "labels": ["bug", "ui"],
                "assignees": [self.env.did],
                "no_announce": True,
            },
            rid=self.rid,
            cwd=self.repo,
        )
        self.assertTrue(op.ok, op.stderr)

        # 2. list (open + assigned)
        lst = self.rad.list_issues(rid=self.rid, state="open", assigned="me")
        self.assertTrue(lst["ok"])
        self.assertEqual(len(lst["issues"]), 1)
        iid = lst["issues"][0]["id"]
        self.assertEqual(lst["issues"][0]["title"], "Bug in diff renderer")
        self.assertIn("bug", lst["issues"][0]["labels"])

        # 3. comment + reply-to + edit comment
        c1 = self.rad.issue_action("comment", {"issue_id": iid, "message": "First comment", "no_announce": True}, rid=self.rid, cwd=self.repo)
        self.assertTrue(c1.ok, c1.stderr)
        show1 = self.rad.get_issue(iid, rid=self.rid, cwd=self.repo)
        self.assertTrue(show1["ok"])
        comments_map = show1["data"]["thread"]["comments"]
        c1_id = [cid for cid in comments_map if cid != iid][0]

        c2 = self.rad.issue_action("comment", {"issue_id": iid, "message": "Nested reply", "reply_to": c1_id, "no_announce": True}, rid=self.rid, cwd=self.repo)
        self.assertTrue(c2.ok, c2.stderr)
        c1_ed = self.rad.issue_action("comment", {"issue_id": iid, "message": "First comment (edited)", "edit": c1_id, "no_announce": True}, rid=self.rid, cwd=self.repo)
        self.assertTrue(c1_ed.ok, c1_ed.stderr)

        # 4. react (on issue + on comment)
        self.assertTrue(self.rad.issue_action("react", {"issue_id": iid, "emoji": "🚀", "no_announce": True}, rid=self.rid, cwd=self.repo).ok)
        self.assertTrue(self.rad.issue_action("react", {"issue_id": iid, "emoji": "👍", "to": c1_id, "no_announce": True}, rid=self.rid, cwd=self.repo).ok)

        # 5. label add/delete & assign add/delete
        self.assertTrue(self.rad.issue_action("label", {"issue_id": iid, "add": ["verified"], "delete": ["ui"], "no_announce": True}, rid=self.rid, cwd=self.repo).ok)
        self.assertTrue(self.rad.issue_action("assign", {"issue_id": iid, "delete": [self.env.did], "no_announce": True}, rid=self.rid, cwd=self.repo).ok)

        # 6. edit title & description
        self.assertTrue(self.rad.issue_action("edit", {"issue_id": iid, "title": "Fixed bug title", "description": "Updated body", "no_announce": True}, rid=self.rid, cwd=self.repo).ok)

        # 7. state transitions: closed -> solved -> open
        self.assertTrue(self.rad.issue_action("state", {"issue_id": iid, "state": "solved", "no_announce": True}, rid=self.rid, cwd=self.repo).ok)
        self.assertEqual(len(self.rad.list_issues(rid=self.rid, state="solved")["issues"]), 1)
        self.assertTrue(self.rad.issue_action("state", {"issue_id": iid, "state": "closed", "no_announce": True}, rid=self.rid, cwd=self.repo).ok)
        self.assertTrue(self.rad.issue_action("state", {"issue_id": iid, "state": "open", "no_announce": True}, rid=self.rid, cwd=self.repo).ok)

        # 8. cache & delete
        self.assertTrue(self.rad.issue_action("cache", {"issue_id": iid, "no_announce": True}, rid=self.rid, cwd=self.repo).ok)
        self.assertTrue(self.rad.issue_action("delete", {"issue_id": iid, "no_announce": True}, rid=self.rid, cwd=self.repo).ok)
        self.assertEqual(len(self.rad.list_issues(rid=self.rid, state="all")["issues"]), 0)

    def test_patches_push_review_comment_checkout_and_merge_end_to_end(self) -> None:
        # Create feature branch & commit
        self.assertTrue(self.git.create_branch(self.repo, "feat/greet", checkout=True).ok)
        (self.env.repo_dir / "app.py").write_text("def greet(name='world'):\n    return f'hello {name}'\n", encoding="utf-8")
        self.assertTrue(self.git.stage_files(self.repo, ["app.py"]).ok)
        self.assertTrue(self.git.commit(self.repo, "Parameterize greet()").ok)

        # Open patch as DRAFT via git-remote-rad push options
        push_res = self.git.push_radicle_patch(
            self.repo,
            title="Parameterize greet function",
            description="Allows passing a custom name.",
            draft=True,
            sync=False,
        )
        self.assertTrue(push_res.ok, f"patch push failed: {push_res.stdout}\n{push_res.stderr}")

        drafts = self.rad.list_patches(rid=self.rid, state="draft", authored=True)
        self.assertTrue(drafts["ok"])
        self.assertEqual(len(drafts["patches"]), 1)
        pid = drafts["patches"][0]["id"]
        rev1 = drafts["patches"][0]["latest_revision"]

        # ready (draft -> open)
        self.assertTrue(self.rad.patch_action("ready", {"patch_id": pid, "announce": False}, rid=self.rid, cwd=self.repo).ok)
        self.assertEqual(len(self.rad.list_patches(rid=self.rid, state="open")["patches"]), 1)

        # diff
        diff = self.rad.patch_diff(pid, rid=self.rid, cwd=self.repo, revision=rev1)
        self.assertTrue(diff["ok"])
        self.assertIn("def greet(name='world'):", diff["diff"])

        # comment + react + review + label + assign + edit
        self.assertTrue(self.rad.patch_action("comment", {"patch_id": pid, "revision_id": rev1, "mode": "create", "message": "Looks clean!", "announce": False}, rid=self.rid, cwd=self.repo).ok)
        self.assertTrue(self.rad.patch_action("react", {"patch_id": pid, "revision_id": rev1, "emoji": "🎉", "announce": False}, rid=self.rid, cwd=self.repo).ok)
        self.assertTrue(self.rad.patch_action("review", {"patch_id": pid, "revision_id": rev1, "verdict": "accept", "message": "LGTM", "announce": False}, rid=self.rid, cwd=self.repo).ok)
        self.assertTrue(self.rad.patch_action("label", {"patch_id": pid, "add": ["enhancement"], "announce": False}, rid=self.rid, cwd=self.repo).ok)
        self.assertTrue(self.rad.patch_action("assign", {"patch_id": pid, "add": [self.env.did], "announce": False}, rid=self.rid, cwd=self.repo).ok)
        self.assertTrue(self.rad.patch_action("edit", {"patch_id": pid, "title": "Parameterize greet()", "message": "Updated summary", "announce": False}, rid=self.rid, cwd=self.repo).ok)

        # archive & unarchive
        self.assertTrue(self.rad.patch_action("archive", {"patch_id": pid, "announce": False}, rid=self.rid, cwd=self.repo).ok)
        self.assertEqual(len(self.rad.list_patches(rid=self.rid, state="archived")["patches"]), 1)
        self.assertTrue(self.rad.patch_action("archive", {"patch_id": pid, "undo": True, "announce": False}, rid=self.rid, cwd=self.repo).ok)

        # Push second revision, then checkout patch branch
        (self.env.repo_dir / "app.py").write_text("def greet(name='radicle'):\n    return f'hello {name}!'\n", encoding="utf-8")
        self.assertTrue(self.git.stage_files(self.repo, ["app.py"]).ok)
        self.assertTrue(self.git.commit(self.repo, "Default name to radicle").ok)
        rev2_push = self.git.push_radicle_patch(self.repo, patch_id=pid, title="Default to radicle", sync=False)
        self.assertTrue(rev2_push.ok, rev2_push.stderr)

        detail = self.rad.get_patch(pid, rid=self.rid, cwd=self.repo)
        self.assertGreaterEqual(len(detail["data"]["revisions"]), 2)

        # Checkout patch branch and merge into main + push to rad -> patch becomes merged!
        self.assertTrue(self.git.checkout(self.repo, "main").ok)
        co = self.rad.patch_action("checkout", {"patch_id": pid, "name": "review-patch", "force": True, "announce": False}, rid=self.rid, cwd=self.repo)
        self.assertTrue(co.ok, co.stderr)
        self.assertTrue(self.git.checkout(self.repo, "main").ok)
        self.assertTrue(self.git.merge(self.repo, "review-patch").ok)
        ps = self.git.push(self.repo, remote="rad", refspec="main", push_options=["no-sync"])
        self.assertTrue(ps.ok, ps.stderr)

        merged = self.rad.list_patches(rid=self.rid, state="merged")
        self.assertEqual(len(merged["patches"]), 1)
        self.assertEqual(merged["patches"][0]["id"], pid)

        # cache
        self.assertTrue(self.rad.patch_action("cache", {"patch_id": pid, "announce": False}, rid=self.rid, cwd=self.repo).ok)

    def test_identity_governance_policies_config_cob_and_watch(self) -> None:
        # rad id overview & update payload
        ov = self.rad.id_overview(rid=self.rid, cwd=self.repo)
        self.assertTrue(ov["ok"])
        upd = self.rad.id_action(
            "update",
            {
                "title": "Update project description",
                "description": "Clarify description",
                "payloads": [{"type": "xyz.radicle.project", "key": "description", "value": '"Updated description"'}],
            },
            rid=self.rid,
            cwd=self.repo,
        )
        self.assertTrue(upd.ok, upd.stderr)
        new_ident = self.rad.inspect(self.rid, mode="identity")["json"]
        self.assertEqual(new_ident["payload"]["xyz.radicle.project"]["description"], "Updated description")
        self.assertTrue(self.rad.id_action("cache", {}, rid=self.rid, cwd=self.repo).ok)

        # Policies: seed/unseed, follow/unfollow, block/unblock
        self.assertTrue(self.rad.seed([self.rid], scope="followed", no_fetch=True).ok)
        pol = self.rad.policies_overview()
        self.assertTrue(any(s["rid"] == self.rid and s["scope"] == "followed" for s in pol["seeding"]))
        self.assertTrue(self.rad.unseed([self.rid]).ok)

        peer_nid = "z6MkrLMMsiPWUcNPHcRajuMi9mDfYckSoJyPwwnknocNYPm7"
        self.assertTrue(self.rad.follow(peer_nid, alias="iris-seed").ok)
        pol2 = self.rad.policies_overview()
        self.assertTrue(any(f["nid"] == peer_nid and f["alias"] == "iris-seed" for f in pol2["following"]))
        self.assertTrue(self.rad.block(peer_nid).ok)
        self.assertTrue(self.rad.unblock(peer_nid).ok)
        self.assertTrue(self.rad.unfollow(peer_nid).ok)

        # Config show, schema, save valid & rollback invalid
        cfg = self.rad.config_show()
        self.assertTrue(cfg["ok"])
        self.assertIsInstance(cfg["data"], dict)
        schema = self.rad.config_schema()
        self.assertTrue(schema["ok"])
        valid_cfg = dict(cfg["data"])
        valid_cfg.setdefault("cli", {})["hints"] = False
        saved = self.rad.config_save(valid_cfg)
        self.assertTrue(saved["ok"], saved)
        self.assertFalse(self.rad.config_show()["data"]["cli"]["hints"])

        bad = self.rad.config_save({"node": {"network": "not-a-valid-network-value"}})
        self.assertFalse(bad["ok"])
        # Rollback preserved previous valid config
        self.assertEqual(self.rad.config_show()["data"]["node"]["alias"], "testbot")

        # COB list / show / log / migrate
        cobs = self.rad.cob_list(self.rid, "xyz.radicle.id")
        self.assertTrue(cobs["ok"] and len(cobs["oids"]) >= 1)
        oid = cobs["oids"][0]
        self.assertTrue(self.rad.cob_show(self.rid, "xyz.radicle.id", oid, fmt="json")["ok"])
        self.assertTrue(self.rad.cob_log(self.rid, "xyz.radicle.id", oid, fmt="json")["ok"])
        self.assertTrue(self.rad.cob_migrate().ok)

        # rad watch: start watcher on refs/heads/main, push new commit to trigger it
        w = self.rad.start_watch(refstr="refs/heads/main", rid=self.rid, cwd=self.repo, interval=200, timeout_str="10s")
        self.assertEqual(w["status"], "watching")
        (self.env.repo_dir / "watch_trigger.txt").write_text("trigger\n", encoding="utf-8")
        self.assertTrue(self.git.stage_files(self.repo, ["watch_trigger.txt"]).ok)
        self.assertTrue(self.git.commit(self.repo, "Trigger watch").ok)
        self.assertTrue(self.git.push(self.repo, remote="rad", refspec="main", push_options=["no-sync"]).ok)

        triggered = False
        for _ in range(30):
            ws = {item["id"]: item for item in self.rad.list_watches()}
            if ws[w["id"]]["status"] != "watching":
                triggered = ws[w["id"]]["status"] == "triggered"
                break
            time.sleep(0.2)
        self.assertTrue(triggered, f"Watcher did not trigger: {self.rad.list_watches()}")


if __name__ == "__main__":
    unittest.main()
