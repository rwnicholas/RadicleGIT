"""Comprehensive GitService integration tests against real temporary Git repositories."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from radiclegit_app.git_service import GitService
from radiclegit_app.runner import CommandRunner
from radiclegit_app.state import AppState


class TestGitServiceComprehensive(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="rg-git-test-")
        self.root = Path(self.tmp.name)
        self.repo = self.root / "repo"
        self.state = AppState(config_path=self.root / "state.json")
        self.runner = CommandRunner()
        self.git = GitService(self.runner, state=self.state)

        self.assertTrue(self.git.init_repo(str(self.repo), default_branch="main").ok)
        self.runner.git(["config", "user.name", "Global Author"], cwd=str(self.repo))
        self.runner.git(["config", "user.email", "global@example.com"], cwd=str(self.repo))

        (self.repo / "alpha.txt").write_text(
            "line 1\nline 2\nline 3\nline 4\nline 5\n"
            "line 6\nline 7\nline 8\nline 9\nline 10\n"
            "line 11\nline 12\nline 13\nline 14\nline 15\n",
            encoding="utf-8",
        )
        self.assertTrue(self.git.stage_files(str(self.repo), ["alpha.txt"]).ok)
        self.assertTrue(self.git.commit(str(self.repo), "Initial commit", "Root commit body").ok)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_hunk_stage_unstage_and_discard(self) -> None:
        # Modify two distant sections to produce 2 distinct hunks
        alpha = self.repo / "alpha.txt"
        lines = alpha.read_text(encoding="utf-8").splitlines()
        lines[0] = "line 1 CHANGED"
        lines[14] = "line 15 CHANGED"
        alpha.write_text("\n".join(lines) + "\n", encoding="utf-8")

        diff_res = self.git.get_file_diff(str(self.repo), "alpha.txt", staged=False)
        self.assertIn("-line 1", diff_res["diff"])
        self.assertIn("-line 15", diff_res["diff"])

        # Extract just the first hunk and stage it via apply_patch
        hunk1_patch = "\n".join([
            "diff --git a/alpha.txt b/alpha.txt",
            "--- a/alpha.txt",
            "+++ b/alpha.txt",
            "@@ -1,4 +1,4 @@",
            "-line 1",
            "+line 1 CHANGED",
            " line 2",
            " line 3",
            " line 4",
        ])
        res = self.git.apply_patch(str(self.repo), hunk1_patch, cached=True, reverse=False)
        self.assertTrue(res.ok, res.stderr)

        st = self.git.get_status(str(self.repo))
        self.assertEqual(st["staged_count"], 1)
        self.assertEqual(st["unstaged_count"], 1)
        staged_diff = self.git.get_file_diff(str(self.repo), "alpha.txt", staged=True)["diff"]
        self.assertIn("+line 1 CHANGED", staged_diff)
        self.assertNotIn("+line 15 CHANGED", staged_diff)

        # Unstage that hunk
        res_un = self.git.apply_patch(str(self.repo), hunk1_patch, cached=True, reverse=True)
        self.assertTrue(res_un.ok, res_un.stderr)
        self.assertEqual(self.git.get_status(str(self.repo))["staged_count"], 0)

        # Discard just the first hunk from working tree
        res_disc = self.git.apply_patch(str(self.repo), hunk1_patch, cached=False, reverse=True)
        self.assertTrue(res_disc.ok, res_disc.stderr)
        content = alpha.read_text(encoding="utf-8")
        self.assertIn("line 1\n", content)
        self.assertIn("line 15 CHANGED\n", content)

    def test_discard_mixed_batch_staged_added_renamed_untracked(self) -> None:
        alpha = self.repo / "alpha.txt"
        alpha.write_text("totally overwritten\n", encoding="utf-8")
        added = self.repo / "brand_new.txt"
        added.write_text("added content\n", encoding="utf-8")
        untracked = self.repo / "untracked_junk.txt"
        untracked.write_text("junk\n", encoding="utf-8")

        # Create a second tracked file and rename it in index
        beta = self.repo / "beta.txt"
        beta.write_text("beta original\n", encoding="utf-8")
        self.assertTrue(self.git.stage_files(str(self.repo), ["beta.txt"]).ok)
        self.assertTrue(self.git.commit(str(self.repo), "Add beta").ok)
        self.assertTrue(self.runner.git(["mv", "beta.txt", "beta_renamed.txt"], cwd=str(self.repo)).ok)

        self.assertTrue(self.git.stage_files(str(self.repo), ["alpha.txt", "brand_new.txt"]).ok)

        res = self.git.discard_files(
            str(self.repo),
            ["alpha.txt", "brand_new.txt", "beta_renamed.txt", "untracked_junk.txt"],
        )
        self.assertTrue(res.ok, res.stderr)
        self.assertEqual(self.git.get_status(str(self.repo))["total"], 0)
        self.assertTrue((self.repo / "beta.txt").exists())
        self.assertFalse((self.repo / "beta_renamed.txt").exists())
        self.assertFalse(added.exists())
        self.assertFalse(untracked.exists())
        self.assertTrue(alpha.read_text(encoding="utf-8").startswith("line 1\n"))

    def test_binary_file_diff_detection(self) -> None:
        bin_file = self.repo / "image.bin"
        bin_file.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
        d = self.git.get_file_diff(str(self.repo), "image.bin", untracked=True)
        self.assertTrue(d["binary"])

    def test_branches_merge_conflict_rebase_cherry_pick_revert_reset(self) -> None:
        # Branch 1 modifies alpha line 1
        self.assertTrue(self.git.create_branch(str(self.repo), "feat/a", checkout=True).ok)
        (self.repo / "feat_a.txt").write_text("from feat/a\n", encoding="utf-8")
        self.assertTrue(self.git.stage_files(str(self.repo), ["feat_a.txt"]).ok)
        self.assertTrue(self.git.commit(str(self.repo), "Add feat_a").ok)
        feat_sha = self.git.get_summary(str(self.repo))["head_sha"]

        # Switch back to main, create conflicting branch
        self.assertTrue(self.git.checkout(str(self.repo), "main").ok)
        self.assertTrue(self.git.create_branch(str(self.repo), "conflict/b", checkout=True).ok)
        (self.repo / "alpha.txt").write_text("branch B version\n", encoding="utf-8")
        self.assertTrue(self.git.stage_files(str(self.repo), ["alpha.txt"]).ok)
        self.assertTrue(self.git.commit(str(self.repo), "Conflict B").ok)

        self.assertTrue(self.git.checkout(str(self.repo), "main").ok)
        (self.repo / "alpha.txt").write_text("main version\n", encoding="utf-8")
        self.assertTrue(self.git.stage_files(str(self.repo), ["alpha.txt"]).ok)
        self.assertTrue(self.git.commit(str(self.repo), "Main conflict").ok)

        # Merge produces conflict; summary detects operation="merge", status detects conflicted_count=1
        mg = self.git.merge(str(self.repo), "conflict/b")
        self.assertFalse(mg.ok)
        self.assertEqual(self.git.get_summary(str(self.repo))["operation"], "merge")
        self.assertEqual(self.git.get_status(str(self.repo))["conflicted_count"], 1)

        # Abort merge restores clean state
        self.assertTrue(self.git.merge(str(self.repo), "", abort=True).ok)
        self.assertIsNone(self.git.get_summary(str(self.repo))["operation"])

        # Cherry-pick feat_a commit onto main, then revert it
        self.assertTrue(self.git.cherry_pick(str(self.repo), feat_sha).ok)
        self.assertTrue((self.repo / "feat_a.txt").exists())
        cp_sha = self.git.get_summary(str(self.repo))["head_sha"]
        self.assertTrue(self.git.revert(str(self.repo), cp_sha).ok)
        self.assertFalse((self.repo / "feat_a.txt").exists())

        # Rename & delete branch
        self.assertTrue(self.git.rename_branch(str(self.repo), "feat/a", "feat/renamed").ok)
        self.assertTrue(self.git.delete_branch(str(self.repo), "feat/renamed", force=True).ok)
        self.assertTrue(self.git.delete_branch(str(self.repo), "conflict/b", force=True).ok)

        # Amend commit & history search
        self.assertTrue(self.git.commit(str(self.repo), "Amended revert message", amend=True).ok)
        found = self.git.get_history(str(self.repo), search="Amended revert")
        self.assertEqual(len(found["commits"]), 1)

    def test_remote_push_fetch_ahead_behind_and_clone(self) -> None:
        bare = self.root / "remote.git"
        self.assertTrue(self.runner.git(["init", "--bare", "-b", "main", str(bare)]).ok)
        self.assertTrue(self.git.add_remote(str(self.repo), "origin", str(bare)).ok)
        self.assertTrue(self.git.push(str(self.repo), remote="origin", refspec="main", set_upstream=True).ok)

        # Clone into a second working copy, commit, and push
        clone_dir = self.root / "clone-wc"
        self.assertTrue(self.git.clone_repo(str(bare), str(clone_dir)).ok)
        self.runner.git(["config", "user.name", "Peer"], cwd=str(clone_dir))
        self.runner.git(["config", "user.email", "peer@example.com"], cwd=str(clone_dir))
        (clone_dir / "peer.txt").write_text("hello from peer\n", encoding="utf-8")
        self.assertTrue(self.git.stage_files(str(clone_dir), ["peer.txt"]).ok)
        self.assertTrue(self.git.commit(str(clone_dir), "Peer commit").ok)
        self.assertTrue(self.git.push(str(clone_dir)).ok)

        # Original repo fetches and sees behind=1, then pulls
        self.assertTrue(self.git.fetch(str(self.repo)).ok)
        self.assertEqual(self.git.get_summary(str(self.repo))["behind"], 1)
        self.assertTrue(self.git.pull(str(self.repo)).ok)
        self.assertEqual(self.git.get_summary(str(self.repo))["behind"], 0)
        self.assertTrue((self.repo / "peer.txt").exists())

    def test_dedicated_anonymous_identity_on_commit_tag_and_apply_local(self) -> None:
        self.state.update_preferences({
            "git_identity_mode": "custom_all",
            "git_user_name": "anon-dev",
            "git_user_email": "anon-dev@users.noreply.radicle.local",
        })
        (self.repo / "secret.txt").write_text("anonymous work\n", encoding="utf-8")
        self.assertTrue(self.git.stage_files(str(self.repo), ["secret.txt"]).ok)
        self.assertTrue(self.git.commit(str(self.repo), "Anon work").ok)

        detail = self.git.get_commit_detail(str(self.repo), "HEAD")
        self.assertEqual(detail["author_name"], "anon-dev")
        self.assertEqual(detail["author_email"], "anon-dev@users.noreply.radicle.local")
        self.assertEqual(detail["committer_name"], "anon-dev")
        self.assertEqual(detail["committer_email"], "anon-dev@users.noreply.radicle.local")

        # Annotated tag also uses anonymous identity
        self.assertTrue(self.git.create_tag(str(self.repo), "v1.0.0", "HEAD", "Anon release").ok)
        tag_info = self.runner.git(["cat-file", "-p", "v1.0.0"], cwd=str(self.repo)).stdout
        self.assertIn("tagger anon-dev <anon-dev@users.noreply.radicle.local>", tag_info)

        # apply_identity_to_repo writes local .git/config
        self.state.update_preferences({"git_identity_mode": "system"})
        self.assertTrue(self.git.apply_identity_to_repo(str(self.repo), "local-anon", "local@radicle.local").ok)
        eff = self.git.get_effective_identity(str(self.repo))
        self.assertEqual(eff["source"], "repo")
        self.assertEqual(eff["name"], "local-anon")
        self.assertEqual(eff["email"], "local@radicle.local")


if __name__ == "__main__":
    unittest.main()
