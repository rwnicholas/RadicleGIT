"""Complete Git service providing GitHub Desktop-level repository operations."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .runner import CommandResult, CommandRunner


class GitService:
    def __init__(self, runner: CommandRunner, state: Any = None) -> None:
        self.runner = runner
        self.state = state

    @staticmethod
    def _validate_arg(value: str, label: str, *, allow_empty: bool = False) -> str:
        val = (value or "").strip()
        if not val:
            if allow_empty:
                return ""
            raise ValueError(f"Missing required {label}")
        if val.startswith("-"):
            raise ValueError(f"Invalid {label}: value cannot start with '-'")
        if "\x00" in val or "\n" in val or "\r" in val:
            raise ValueError(f"Invalid {label}: contains control characters")
        return val

    @classmethod
    def _validate_url(cls, value: str, label: str = "URL") -> str:
        val = cls._validate_arg(value, label)
        if val.lower().startswith("ext::"):
            raise ValueError(f"Invalid {label}: ext:: remote helper protocol is not allowed")
        return val

    # ── Dedicated / Anonymous Git Identity ───────────────────────────────

    def _has_rad_remote(self, path: str) -> bool:
        for r in self.list_remotes(path):
            if r.get("is_rad"):
                return True
        return False

    def _identity_override(self, path: Optional[str]) -> Optional[Tuple[str, str]]:
        if not self.state:
            return None
        st = self.state.get()
        mode = st.get("git_identity_mode") or "system"
        if mode == "system":
            return None
        name = (st.get("git_user_name") or "").strip()
        email = (st.get("git_user_email") or "").strip()
        if not name or not email:
            return None
        if mode == "custom_radicle":
            if not path or not self._has_rad_remote(path):
                return None
        return (name, email)

    def _git_ident(
        self,
        args: List[str],
        cwd: str,
        stdin_text: Optional[str] = None,
        timeout: Optional[float] = 60.0,
        record: bool = True,
    ) -> CommandResult:
        override = self._identity_override(cwd)
        if not override:
            return self.runner.git(args, cwd=cwd, stdin_text=stdin_text, timeout=timeout, record=record)
        name, email = override
        full_args = ["-c", f"user.name={name}", "-c", f"user.email={email}", *args]
        env_extra = {
            "GIT_AUTHOR_NAME": name,
            "GIT_COMMITTER_NAME": name,
            "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_EMAIL": email,
        }
        return self.runner.git(
            full_args,
            cwd=cwd,
            stdin_text=stdin_text,
            env_extra=env_extra,
            timeout=timeout,
            record=record,
        )

    def get_effective_identity(self, path: Optional[str]) -> Dict[str, Any]:
        st = self.state.get() if self.state else {}
        mode = st.get("git_identity_mode") or "system"
        cfg_name = (st.get("git_user_name") or "").strip()
        cfg_email = (st.get("git_user_email") or "").strip()

        override = self._identity_override(path)
        if override:
            return {
                "name": override[0],
                "email": override[1],
                "source": "radiclegit",
                "mode": mode,
                "configured_name": cfg_name,
                "configured_email": cfg_email,
            }

        repo_name = ""
        repo_email = ""
        source = "unset"
        if path and os.path.isdir(path):
            ln = self.runner.git(["config", "--local", "--get", "user.name"], cwd=path, record=False)
            le = self.runner.git(["config", "--local", "--get", "user.email"], cwd=path, record=False)
            if ln.ok or le.ok:
                repo_name = ln.stdout.strip()
                repo_email = le.stdout.strip()
                if repo_name or repo_email:
                    source = "repo"
            gn = self.runner.git(["config", "--get", "user.name"], cwd=path, record=False)
            ge = self.runner.git(["config", "--get", "user.email"], cwd=path, record=False)
            eff_name = repo_name or gn.stdout.strip()
            eff_email = repo_email or ge.stdout.strip()
            if source == "unset" and (eff_name or eff_email):
                source = "global"
        else:
            gn = self.runner.git(["config", "--global", "--get", "user.name"], record=False)
            ge = self.runner.git(["config", "--global", "--get", "user.email"], record=False)
            eff_name = gn.stdout.strip()
            eff_email = ge.stdout.strip()
            if eff_name or eff_email:
                source = "global"

        return {
            "name": eff_name,
            "email": eff_email,
            "source": source,
            "mode": mode,
            "configured_name": cfg_name,
            "configured_email": cfg_email,
        }

    def apply_identity_to_repo(self, path: str, name: str, email: str) -> CommandResult:
        r1 = self.runner.git(["config", "--local", "user.name", name.strip()], cwd=path, record=True)
        if not r1.ok:
            return r1
        return self.runner.git(["config", "--local", "user.email", email.strip()], cwd=path, record=True)

    # ── Repository Discovery & Summary ───────────────────────────────────

    def is_git_repo(self, path: str) -> bool:
        if not path or not os.path.isdir(path):
            return False
        res = self.runner.git(["rev-parse", "--is-inside-work-tree"], cwd=path, record=False)
        return res.ok and res.stdout.strip() == "true"

    def repo_root(self, path: str) -> Optional[str]:
        res = self.runner.git(["rev-parse", "--show-toplevel"], cwd=path, record=False)
        return res.stdout.strip() if res.ok else None

    def get_summary(self, path: str) -> Dict[str, Any]:
        """Fast summary of a local Git working copy (branch, ahead/behind, state, rad remote)."""
        root = self.repo_root(path) or path
        branch_res = self.runner.git(["symbolic-ref", "--short", "HEAD"], cwd=root, record=False)
        detached = False
        if branch_res.ok:
            branch = branch_res.stdout.strip()
        else:
            detached = True
            sha_res = self.runner.git(["rev-parse", "--short", "HEAD"], cwd=root, record=False)
            branch = f"HEAD ({sha_res.stdout.strip()})" if sha_res.ok else "(unborn)"

        head_sha_res = self.runner.git(["rev-parse", "HEAD"], cwd=root, record=False)
        head_sha = head_sha_res.stdout.strip() if head_sha_res.ok else None

        upstream_res = self.runner.git(
            ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"],
            cwd=root,
            record=False,
        )
        upstream = upstream_res.stdout.strip() if upstream_res.ok else None

        ahead, behind = 0, 0
        if upstream:
            ab = self.runner.git(
                ["rev-list", "--left-right", "--count", f"{upstream}...HEAD"],
                cwd=root,
                record=False,
            )
            if ab.ok:
                parts = ab.stdout.strip().split()
                if len(parts) == 2:
                    behind, ahead = int(parts[0]), int(parts[1])

        # Detect in-progress operations (merge, rebase, cherry-pick, revert, bisect)
        git_dir_res = self.runner.git(["rev-parse", "--git-dir"], cwd=root, record=False)
        git_dir = Path(root) / git_dir_res.stdout.strip() if git_dir_res.ok else Path(root) / ".git"
        operation = None
        if (git_dir / "MERGE_HEAD").exists():
            operation = "merge"
        elif (git_dir / "rebase-merge").exists() or (git_dir / "rebase-apply").exists():
            operation = "rebase"
        elif (git_dir / "CHERRY_PICK_HEAD").exists():
            operation = "cherry-pick"
        elif (git_dir / "REVERT_HEAD").exists():
            operation = "revert"
        elif (git_dir / "BISECT_LOG").exists():
            operation = "bisect"

        # Detect Radicle RID via git remote URL (`rad://z...`)
        rad_rid = None
        remotes = self.list_remotes(root)
        for r in remotes:
            url = r.get("fetch_url") or r.get("push_url") or ""
            m = re.match(r"rad://([^/]+)", url)
            if m:
                rid_part = m.group(1)
                rad_rid = rid_part if rid_part.startswith("rad:") else f"rad:{rid_part}"
                break

        # Also check last commit summary for Undo Last Commit UX
        last_commit = None
        if head_sha:
            lc = self.runner.git(["log", "-1", "--format=%H%x1f%h%x1f%s%x1f%an%x1f%ar"], cwd=root, record=False)
            if lc.ok and lc.stdout.strip():
                p = lc.stdout.strip().split("\x1f")
                if len(p) == 5:
                    last_commit = {
                        "sha": p[0],
                        "short_sha": p[1],
                        "subject": p[2],
                        "author": p[3],
                        "relative_date": p[4],
                    }

        return {
            "path": root,
            "name": os.path.basename(root),
            "branch": branch,
            "detached": detached,
            "head_sha": head_sha,
            "upstream": upstream,
            "ahead": ahead,
            "behind": behind,
            "operation": operation,
            "rad_rid": rad_rid,
            "has_rad": rad_rid is not None,
            "remotes": remotes,
            "last_commit": last_commit,
            "git_identity": self.get_effective_identity(root),
        }

    # ── Status & Working Tree Changes ────────────────────────────────────

    def get_status(self, path: str) -> Dict[str, Any]:
        res = self.runner.git(
            ["status", "--porcelain=v1", "-z", "-uall"],
            cwd=path,
            record=False,
        )
        files: List[Dict[str, Any]] = []
        if res.ok and res.stdout:
            tokens = res.stdout.split("\0")
            i = 0
            while i < len(tokens):
                tok = tokens[i]
                if not tok:
                    i += 1
                    continue
                if len(tok) < 4:
                    i += 1
                    continue
                x = tok[0]
                y = tok[1]
                filepath = tok[3:]
                orig_path = None
                if x in ("R", "C") or y in ("R", "C"):
                    if i + 1 < len(tokens):
                        orig_path = tokens[i + 1]
                        i += 1

                conflicted = (
                    (x == "U" or y == "U")
                    or (x == "A" and y == "A")
                    or (x == "D" and y == "D")
                )
                untracked = x == "?" and y == "?"
                staged = (x not in (" ", "?")) and not conflicted
                unstaged = (y not in (" ", "?")) and not conflicted

                if conflicted:
                    status_label = "U"
                elif untracked:
                    status_label = "?"
                else:
                    status_label = x if x != " " else y

                files.append({
                    "path": filepath,
                    "orig_path": orig_path,
                    "x": x,
                    "y": y,
                    "status": status_label,
                    "staged": staged,
                    "unstaged": unstaged,
                    "untracked": untracked,
                    "conflicted": conflicted,
                })
                i += 1

        staged_count = sum(1 for f in files if f["staged"])
        unstaged_count = sum(1 for f in files if f["unstaged"] or f["untracked"])
        conflicted_count = sum(1 for f in files if f["conflicted"])

        return {
            "files": files,
            "total": len(files),
            "staged_count": staged_count,
            "unstaged_count": unstaged_count,
            "conflicted_count": conflicted_count,
        }

    def get_file_diff(
        self,
        path: str,
        filepath: str,
        staged: bool = False,
        untracked: bool = False,
        context_lines: int = 3,
    ) -> Dict[str, Any]:
        if untracked:
            full = os.path.join(path, filepath)
            if not os.path.isfile(full):
                return {"path": filepath, "diff": "", "binary": False, "untracked": True}
            try:
                raw_bytes = Path(full).read_bytes()
                if b"\0" in raw_bytes[:8192]:
                    return {
                        "path": filepath,
                        "diff": "",
                        "binary": True,
                        "size": len(raw_bytes),
                        "untracked": True,
                    }
                text = raw_bytes.decode("utf-8", errors="replace")
                lines = text.splitlines()
                header = [
                    f"diff --git a/{filepath} b/{filepath}",
                    "new file mode 100644",
                    "--- /dev/null",
                    f"+++ b/{filepath}",
                    f"@@ -0,0 +1,{len(lines)} @@",
                ]
                body = [f"+{ln}" for ln in lines]
                return {
                    "path": filepath,
                    "diff": "\n".join(header + body),
                    "binary": False,
                    "untracked": True,
                }
            except Exception as exc:
                return {"path": filepath, "diff": "", "error": str(exc), "untracked": True}

        args = ["diff", f"-U{context_lines}", "--no-color"]
        if staged:
            args.append("--cached")
        args.extend(["--", filepath])
        res = self.runner.git(args, cwd=path, record=False)
        diff_text = res.stdout
        binary = "Binary files " in diff_text and " differ" in diff_text
        return {
            "path": filepath,
            "staged": staged,
            "diff": diff_text,
            "binary": binary,
            "ok": res.ok,
            "stderr": res.stderr,
        }

    # ── Staging, Unstaging, Discarding, Hunk Patching ────────────────────

    def stage_files(self, path: str, files: List[str], all_files: bool = False) -> CommandResult:
        if all_files:
            return self.runner.git(["add", "-A"], cwd=path, record=True)
        return self.runner.git(["add", "--", *files], cwd=path, record=True)

    def unstage_files(self, path: str, files: List[str], all_files: bool = False) -> CommandResult:
        has_head = self.runner.git(["rev-parse", "--verify", "HEAD"], cwd=path, record=False).ok
        if all_files:
            if has_head:
                return self.runner.git(["reset", "HEAD"], cwd=path, record=True)
            return self.runner.git(["rm", "-r", "--cached", "."], cwd=path, record=True)
        if has_head:
            return self.runner.git(["reset", "HEAD", "--", *files], cwd=path, record=True)
        return self.runner.git(["rm", "--cached", "--", *files], cwd=path, record=True)

    def discard_files(self, path: str, files: List[str], untracked: bool = False) -> CommandResult:
        """Discard staged, unstaged, newly added, renamed, and/or untracked changes for the given paths."""
        clean_files = [f for f in files if f]
        if not clean_files:
            return self.runner.git(["status", "--short"], cwd=path, record=False)

        if untracked:
            return self.runner.git(["clean", "-fd", "--", *clean_files], cwd=path, record=True)

        has_head = self.runner.git(["rev-parse", "--verify", "HEAD"], cwd=path, record=False).ok
        st_map = {item["path"]: item for item in self.get_status(path).get("files", [])}

        untracked_paths: List[str] = []
        added_paths: List[str] = []
        tracked_paths: List[str] = []
        renamed_pairs: List[Tuple[str, str]] = []

        for fp in clean_files:
            info = st_map.get(fp)
            if not info:
                tracked_paths.append(fp)
            elif info["untracked"]:
                untracked_paths.append(fp)
            elif info["x"] == "R" and info.get("orig_path"):
                renamed_pairs.append((info["orig_path"], fp))
            elif info["x"] == "A" or not has_head:
                added_paths.append(fp)
            else:
                tracked_paths.append(fp)

        last_res: Optional[CommandResult] = None
        if renamed_pairs:
            new_paths = [new_p for _, new_p in renamed_pairs]
            orig_paths = [orig_p for orig_p, _ in renamed_pairs]
            res = self.runner.git(["rm", "-f", "--", *new_paths], cwd=path, record=True)
            if not res.ok:
                return res
            tracked_paths.extend(orig_paths)
            last_res = res

        if tracked_paths:
            res = self.runner.git(
                ["restore", "--source=HEAD", "--staged", "--worktree", "--", *tracked_paths],
                cwd=path,
                record=True,
            )
            if not res.ok:
                return res
            last_res = res

        if added_paths:
            res = self.runner.git(["rm", "-f", "--", *added_paths], cwd=path, record=True)
            if not res.ok:
                return res
            last_res = res

        if untracked_paths:
            res = self.runner.git(["clean", "-fd", "--", *untracked_paths], cwd=path, record=True)
            if not res.ok:
                return res
            last_res = res

        return last_res or self.runner.git(["status", "--short"], cwd=path, record=False)

    def apply_patch(
        self,
        path: str,
        patch_text: str,
        cached: bool = True,
        reverse: bool = False,
    ) -> CommandResult:
        """Apply a hunk/line patch directly to index (stage/unstage) or working tree (discard)."""
        args = ["apply", "--unidiff-zero", "--recount"]
        if cached:
            args.append("--cached")
        if reverse:
            args.append("--reverse")
        args.append("-")
        if not patch_text.endswith("\n"):
            patch_text += "\n"
        return self.runner.git(args, cwd=path, stdin_text=patch_text, record=True)

    # ── Commits & Undo ───────────────────────────────────────────────────

    def commit(
        self,
        path: str,
        summary: str,
        description: str = "",
        amend: bool = False,
        sign: bool = False,
        allow_empty: bool = False,
    ) -> CommandResult:
        msg = summary.strip()
        if description.strip():
            msg = f"{msg}\n\n{description.strip()}"
        args = ["commit", "-m", msg]
        if amend:
            args.append("--amend")
        if sign:
            args.append("-S")
        if allow_empty:
            args.append("--allow-empty")
        return self._git_ident(args, cwd=path, record=True)

    def undo_last_commit(self, path: str) -> CommandResult:
        """GitHub Desktop-style soft reset of HEAD~1 keeping changes staged."""
        has_parent = self.runner.git(["rev-parse", "--verify", "HEAD~1"], cwd=path, record=False).ok
        if has_parent:
            return self.runner.git(["reset", "--soft", "HEAD~1"], cwd=path, record=True)
        return self.runner.git(["update-ref", "-d", "HEAD"], cwd=path, record=True)

    # ── History & Commit Inspection ──────────────────────────────────────

    def get_history(
        self,
        path: str,
        limit: int = 120,
        skip: int = 0,
        branch: Optional[str] = None,
        search: Optional[str] = None,
        author: Optional[str] = None,
        file_filter: Optional[str] = None,
        all_refs: bool = False,
    ) -> Dict[str, Any]:
        fmt = "%H%x1f%h%x1f%P%x1f%an%x1f%ae%x1f%aI%x1f%ar%x1f%s%x1f%D%x1f%G?"
        args = [
            "log",
            f"--max-count={limit}",
            f"--skip={skip}",
            f"--format={fmt}",
            "--date=iso-strict",
        ]
        if all_refs:
            args.append("--all")
        elif branch:
            args.append(branch)
        if search:
            args.extend(["--grep", search, "-i"])
        if author:
            args.extend(["--author", author])
        if file_filter:
            args.extend(["--", file_filter])

        res = self.runner.git(args, cwd=path, record=False)
        commits: List[Dict[str, Any]] = []
        if res.ok and res.stdout:
            for line in res.stdout.splitlines():
                parts = line.split("\x1f")
                if len(parts) < 10:
                    continue
                refs = [r.strip() for r in parts[8].split(",") if r.strip()] if parts[8] else []
                commits.append({
                    "sha": parts[0],
                    "short_sha": parts[1],
                    "parents": parts[2].split() if parts[2] else [],
                    "author_name": parts[3],
                    "author_email": parts[4],
                    "date": parts[5],
                    "relative_date": parts[6],
                    "subject": parts[7],
                    "refs": refs,
                    "sig_status": parts[9],
                })
        return {"commits": commits, "ok": res.ok, "stderr": res.stderr}

    def get_commit_detail(self, path: str, sha: str) -> Dict[str, Any]:
        sha = self._validate_arg(sha, "commit SHA")
        fmt = "%H%x1f%h%x1f%P%x1f%an%x1f%ae%x1f%aI%x1f%ar%x1f%cn%x1f%ce%x1f%cI%x1f%s%x1f%b%x1f%D%x1f%G?%x1f%GS"
        meta_res = self.runner.git(["show", "-s", f"--format={fmt}", sha], cwd=path, record=False)
        if not meta_res.ok:
            return {"ok": False, "error": meta_res.stderr}
        parts = meta_res.stdout.split("\x1f")
        while len(parts) < 15:
            parts.append("")
        files_res = self.runner.git(
            ["diff-tree", "--no-commit-id", "--name-status", "-r", "--root", sha],
            cwd=path,
            record=False,
        )
        numstat_res = self.runner.git(
            ["diff-tree", "--no-commit-id", "--numstat", "-r", "--root", sha],
            cwd=path,
            record=False,
        )
        stats_map: Dict[str, Tuple[str, str]] = {}
        for line in numstat_res.stdout.splitlines():
            p = line.split("\t")
            if len(p) >= 3:
                stats_map[p[-1]] = (p[0], p[1])

        files = []
        for line in files_res.stdout.splitlines():
            p = line.split("\t")
            if len(p) >= 2:
                st = p[0]
                fp = p[-1]
                ins, dels = stats_map.get(fp, ("0", "0"))
                files.append({"status": st, "path": fp, "insertions": ins, "deletions": dels})

        return {
            "ok": True,
            "sha": parts[0],
            "short_sha": parts[1],
            "parents": parts[2].split() if parts[2] else [],
            "author_name": parts[3],
            "author_email": parts[4],
            "author_date": parts[5],
            "relative_date": parts[6],
            "committer_name": parts[7],
            "committer_email": parts[8],
            "committer_date": parts[9],
            "subject": parts[10],
            "body": parts[11].strip(),
            "refs": [r.strip() for r in parts[12].split(",") if r.strip()],
            "sig_status": parts[13].strip(),
            "sig_signer": parts[14].strip(),
            "files": files,
        }

    def get_commit_diff(self, path: str, sha: str, filepath: Optional[str] = None) -> Dict[str, Any]:
        sha = self._validate_arg(sha, "commit SHA")
        args = ["show", "--format=", "--no-color", sha]
        if filepath:
            args.extend(["--", filepath])
        res = self.runner.git(args, cwd=path, record=False)
        return {"ok": res.ok, "diff": res.stdout, "stderr": res.stderr}

    # ── Branches, Tags, Remotes, Stashes ─────────────────────────────────

    def list_branches(self, path: str) -> Dict[str, Any]:
        fmt = "%(HEAD)%1f%(refname)%1f%(refname:short)%1f%(objectname:short)%1f%(upstream:short)%1f%(upstream:track)%1f%(committerdate:relative)%1f%(subject)"
        res = self.runner.git(
            ["for-each-ref", "--sort=-committerdate", f"--format={fmt}", "refs/heads", "refs/remotes"],
            cwd=path,
            record=False,
        )
        local_branches: List[Dict[str, Any]] = []
        remote_branches: List[Dict[str, Any]] = []
        if res.ok:
            for line in res.stdout.splitlines():
                p = line.split("\x1f")
                if len(p) < 8:
                    continue
                item = {
                    "current": p[0] == "*",
                    "refname": p[1],
                    "name": p[2],
                    "sha": p[3],
                    "upstream": p[4] or None,
                    "track": p[5] or "",
                    "date": p[6],
                    "subject": p[7],
                }
                if p[1].startswith("refs/heads/"):
                    local_branches.append(item)
                else:
                    if not p[1].endswith("/HEAD") and not p[2].endswith("/HEAD"):
                        remote_branches.append(item)
        return {"local": local_branches, "remote": remote_branches, "ok": res.ok}

    def checkout(self, path: str, ref: str, create_branch: Optional[str] = None) -> CommandResult:
        ref = self._validate_arg(ref, "ref")
        if create_branch:
            create_branch = self._validate_arg(create_branch, "branch name")
            return self.runner.git(["checkout", "-b", create_branch, ref], cwd=path, record=True)
        return self.runner.git(["checkout", ref], cwd=path, record=True)

    def create_branch(self, path: str, name: str, start_point: Optional[str] = None, checkout: bool = True) -> CommandResult:
        name = self._validate_arg(name, "branch name")
        sp = self._validate_arg(start_point or "", "start point", allow_empty=True)
        if checkout:
            args = ["checkout", "-b", name]
            if sp:
                args.append(sp)
            return self.runner.git(args, cwd=path, record=True)
        args = ["branch", name]
        if sp:
            args.append(sp)
        return self.runner.git(args, cwd=path, record=True)

    def delete_branch(self, path: str, name: str, force: bool = False) -> CommandResult:
        name = self._validate_arg(name, "branch name")
        return self.runner.git(["branch", "-D" if force else "-d", "--", name], cwd=path, record=True)

    def rename_branch(self, path: str, old_name: str, new_name: str) -> CommandResult:
        old_name = self._validate_arg(old_name, "old branch name")
        new_name = self._validate_arg(new_name, "new branch name")
        return self.runner.git(["branch", "-m", "--", old_name, new_name], cwd=path, record=True)

    def merge(
        self,
        path: str,
        ref: str,
        no_ff: bool = False,
        squash: bool = False,
        ff_only: bool = False,
        abort: bool = False,
        continue_op: bool = False,
    ) -> CommandResult:
        if abort:
            return self.runner.git(["merge", "--abort"], cwd=path, record=True)
        if continue_op:
            return self._git_ident(["merge", "--continue", "--no-edit"], cwd=path, record=True)
        ref = self._validate_arg(ref, "merge ref")
        args = ["merge"]
        if no_ff:
            args.append("--no-ff")
        if squash:
            args.append("--squash")
        if ff_only:
            args.append("--ff-only")
        args.append(ref)
        return self._git_ident(args, cwd=path, record=True)

    def rebase(self, path: str, onto: Optional[str] = None, abort: bool = False, continue_op: bool = False, skip: bool = False) -> CommandResult:
        if abort:
            return self.runner.git(["rebase", "--abort"], cwd=path, record=True)
        if continue_op:
            return self._git_ident(["rebase", "--continue"], cwd=path, record=True)
        if skip:
            return self._git_ident(["rebase", "--skip"], cwd=path, record=True)
        onto_ref = self._validate_arg(onto or "HEAD", "rebase onto ref")
        return self._git_ident(["rebase", onto_ref], cwd=path, record=True)

    def cherry_pick(self, path: str, sha: str, abort: bool = False, continue_op: bool = False) -> CommandResult:
        if abort:
            return self.runner.git(["cherry-pick", "--abort"], cwd=path, record=True)
        if continue_op:
            return self._git_ident(["cherry-pick", "--continue"], cwd=path, record=True)
        sha = self._validate_arg(sha, "commit SHA")
        return self._git_ident(["cherry-pick", sha], cwd=path, record=True)

    def revert(self, path: str, sha: str, abort: bool = False) -> CommandResult:
        if abort:
            return self.runner.git(["revert", "--abort"], cwd=path, record=True)
        sha = self._validate_arg(sha, "commit SHA")
        return self._git_ident(["revert", "--no-edit", sha], cwd=path, record=True)

    def reset(self, path: str, target: str, mode: str = "mixed") -> CommandResult:
        if mode not in ("soft", "mixed", "hard"):
            mode = "mixed"
        target = self._validate_arg(target, "reset target")
        return self.runner.git(["reset", f"--{mode}", target], cwd=path, record=True)

    # ── Tags ─────────────────────────────────────────────────────────────

    def list_tags(self, path: str) -> List[Dict[str, Any]]:
        fmt = "%(refname:short)%1f%(objectname:short)%1f%(creatordate:relative)%1f%(subject)"
        res = self.runner.git(
            ["for-each-ref", "--sort=-creatordate", f"--format={fmt}", "refs/tags"],
            cwd=path,
            record=False,
        )
        tags = []
        if res.ok:
            for line in res.stdout.splitlines():
                p = line.split("\x1f")
                if len(p) >= 4:
                    tags.append({"name": p[0], "sha": p[1], "date": p[2], "subject": p[3]})
        return tags

    def create_tag(self, path: str, name: str, target: str = "HEAD", message: Optional[str] = None) -> CommandResult:
        name = self._validate_arg(name, "tag name")
        target = self._validate_arg(target, "tag target")
        if message:
            return self._git_ident(["tag", "-a", "-m", message, "--", name, target], cwd=path, record=True)
        return self.runner.git(["tag", "--", name, target], cwd=path, record=True)

    def delete_tag(self, path: str, name: str) -> CommandResult:
        name = self._validate_arg(name, "tag name")
        return self.runner.git(["tag", "-d", "--", name], cwd=path, record=True)

    # ── Stash ────────────────────────────────────────────────────────────

    def list_stashes(self, path: str) -> List[Dict[str, Any]]:
        res = self.runner.git(
            ["stash", "list", "--format=%gd%x1f%h%x1f%gs%x1f%cr"],
            cwd=path,
            record=False,
        )
        stashes = []
        if res.ok:
            for line in res.stdout.splitlines():
                p = line.split("\x1f")
                if len(p) >= 4:
                    stashes.append({"ref": p[0], "sha": p[1], "message": p[2], "date": p[3]})
        return stashes

    def stash_push(self, path: str, message: str = "", include_untracked: bool = True) -> CommandResult:
        args = ["stash", "push"]
        if include_untracked:
            args.append("-u")
        if message.strip():
            args.extend(["-m", message.strip()])
        return self._git_ident(args, cwd=path, record=True)

    def stash_action(self, path: str, action: str, ref: str = "stash@{0}") -> CommandResult:
        if action not in ("apply", "pop", "drop", "show"):
            raise ValueError(f"Unsupported stash action: {action}")
        ref = self._validate_arg(ref, "stash ref")
        if action == "show":
            return self.runner.git(["stash", "show", "-p", "--no-color", ref], cwd=path, record=False)
        return self.runner.git(["stash", action, ref], cwd=path, record=True)

    # ── Remotes & Network (Git + git-remote-rad) ─────────────────────────

    def list_remotes(self, path: str) -> List[Dict[str, Any]]:
        res = self.runner.git(["remote", "-v"], cwd=path, record=False)
        remotes: Dict[str, Dict[str, Any]] = {}
        if res.ok:
            for line in res.stdout.splitlines():
                m = re.match(r"^(\S+)\s+(\S+)\s+\((fetch|push)\)$", line.strip())
                if not m:
                    continue
                name, url, kind = m.groups()
                entry = remotes.setdefault(
                    name,
                    {"name": name, "fetch_url": "", "push_url": "", "is_rad": url.startswith("rad://")},
                )
                entry[f"{kind}_url"] = url
                if url.startswith("rad://"):
                    entry["is_rad"] = True
        return list(remotes.values())

    def add_remote(self, path: str, name: str, url: str) -> CommandResult:
        name = self._validate_arg(name, "remote name")
        url = self._validate_url(url, "remote URL")
        return self.runner.git(["remote", "add", "--", name, url], cwd=path, record=True)

    def remove_remote(self, path: str, name: str) -> CommandResult:
        name = self._validate_arg(name, "remote name")
        return self.runner.git(["remote", "remove", name], cwd=path, record=True)

    def fetch(self, path: str, remote: Optional[str] = None, prune: bool = True, tags: bool = False) -> CommandResult:
        args = ["fetch"]
        if prune:
            args.append("--prune")
        if tags:
            args.append("--tags")
        if remote:
            args.append(self._validate_arg(remote, "remote"))
        else:
            args.append("--all")
        return self.runner.git(args, cwd=path, timeout=120.0, record=True)

    def pull(self, path: str, remote: Optional[str] = None, branch: Optional[str] = None, rebase: bool = False) -> CommandResult:
        args = ["pull"]
        if rebase:
            args.append("--rebase")
        if remote:
            args.append(self._validate_arg(remote, "remote"))
            if branch:
                args.append(self._validate_arg(branch, "branch"))
        return self.runner.git(args, cwd=path, timeout=120.0, record=True)

    def push(
        self,
        path: str,
        remote: Optional[str] = None,
        refspec: Optional[str] = None,
        set_upstream: bool = False,
        force_with_lease: bool = False,
        tags: bool = False,
        push_options: Optional[List[str]] = None,
    ) -> CommandResult:
        args = ["push"]
        if set_upstream:
            args.append("-u")
        if force_with_lease:
            args.append("--force-with-lease")
        if tags:
            args.append("--tags")
        for opt in push_options or []:
            args.extend(["-o", opt])
        if remote:
            args.append(self._validate_arg(remote, "remote"))
        if refspec:
            args.append(self._validate_arg(refspec, "refspec"))
        return self.runner.git(args, cwd=path, timeout=120.0, record=True)

    def push_radicle_patch(
        self,
        path: str,
        remote: str = "rad",
        source_ref: str = "HEAD",
        patch_id: Optional[str] = None,
        title: str = "",
        description: str = "",
        base: Optional[str] = None,
        draft: bool = False,
        sync: Optional[bool] = None,
    ) -> CommandResult:
        """Open a new Radicle patch or push a new revision to an existing patch via git-remote-rad."""
        # Updating an existing patch targets refs/heads/patches/<patch_id> (per git-remote-rad);
        # opening a new patch targets refs/patches.
        refspec = f"{source_ref}:refs/heads/patches/{patch_id}" if patch_id else f"{source_ref}:refs/patches"
        opts: List[str] = []
        if title.strip():
            opts.append(f"patch.message={title.strip()}")
        if description.strip():
            for para in re.split(r"\n\s*\n", description.strip()):
                p = para.strip()
                if p:
                    opts.append(f"patch.message={p}")
        if base and base.strip():
            opts.append(f"patch.base={base.strip()}")
        if draft:
            opts.append("patch.draft")
        if sync is True:
            opts.append("sync")
        elif sync is False:
            opts.append("no-sync")
        return self.push(
            path,
            remote=remote,
            refspec=refspec,
            force_with_lease=bool(patch_id),
            push_options=opts,
        )

    # ── Init & Clone ─────────────────────────────────────────────────────

    def init_repo(self, path: str, default_branch: str = "main") -> CommandResult:
        os.makedirs(path, exist_ok=True)
        args = ["init"]
        if default_branch:
            args.extend(["-b", self._validate_arg(default_branch, "default branch")])
        return self.runner.git(args, cwd=path, record=True)

    def clone_repo(self, url: str, target_dir: str, bare: bool = False) -> CommandResult:
        clean_url = self._validate_url(url, "clone URL")
        clean_target = self._validate_arg(target_dir, "target directory")
        args = ["clone"]
        if bare:
            args.append("--bare")
        args.extend(["--", clean_url, clean_target])
        return self.runner.git(args, timeout=300.0, record=True)

    # ── External OS Launchers ────────────────────────────────────────────

    def open_external(self, path: str, kind: str, custom_cmd: str = "") -> Dict[str, Any]:
        if kind not in ("files", "terminal", "editor"):
            return {"ok": False, "error": f"Unknown external launcher: {kind}"}
        real_path = os.path.realpath(os.path.expanduser(path or ""))
        if not os.path.isdir(real_path):
            return {"ok": False, "error": f"Directory does not exist: {path}"}
        try:
            cmd = (custom_cmd or "").strip()
            if cmd and kind in ("editor", "terminal"):
                if "/" in cmd and not os.path.isabs(cmd):
                    return {"ok": False, "error": "Configured launcher command cannot be a relative path"}
                exe = cmd if os.path.isabs(cmd) else shutil.which(cmd)
                if not exe or not os.path.isfile(exe) or not os.access(exe, os.X_OK):
                    return {"ok": False, "error": f"Configured launcher not found or not executable: {cmd}"}
                if kind == "terminal":
                    subprocess.Popen([exe], cwd=real_path)
                else:
                    subprocess.Popen([exe, real_path])
                return {"ok": True, "launched": os.path.basename(exe)}
            if kind == "files":
                subprocess.Popen(["xdg-open", real_path])
                return {"ok": True}
            if kind == "terminal":
                for term in ["kitty", "alacritty", "wezterm", "ghostty", "konsole", "gnome-terminal", "xfce4-terminal", "foot", "xterm"]:
                    exe = shutil.which(term)
                    if exe:
                        if term == "gnome-terminal":
                            subprocess.Popen([exe, "--working-directory", real_path])
                        elif term == "konsole":
                            subprocess.Popen([exe, "--workdir", real_path])
                        else:
                            subprocess.Popen([exe], cwd=real_path)
                        return {"ok": True, "launched": term}
                return {"ok": False, "error": "No supported terminal emulator found"}
            if kind == "editor":
                for ed in ["code", "codium", "cursor", "zed", "subl", "kate", "gedit"]:
                    exe = shutil.which(ed)
                    if exe:
                        subprocess.Popen([exe, real_path])
                        return {"ok": True, "launched": ed}
                subprocess.Popen(["xdg-open", real_path])
                return {"ok": True, "launched": "xdg-open"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": False, "error": f"Unknown external launcher: {kind}"}

    def open_url(self, url: str) -> Dict[str, Any]:
        clean = (url or "").strip()
        if not (clean.startswith("https://") or clean.startswith("http://")):
            return {"ok": False, "error": "Only http:// and https:// URLs can be opened"}
        if any(c.isspace() or ord(c) < 32 for c in clean):
            return {"ok": False, "error": "URL contains invalid whitespace or control characters"}
        try:
            xdg = shutil.which("xdg-open")
            if xdg:
                subprocess.Popen([xdg, clean])
                return {"ok": True, "url": clean, "launched": "xdg-open"}
            import webbrowser

            webbrowser.open(clean)
            return {"ok": True, "url": clean, "launched": "webbrowser"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
