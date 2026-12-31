"""Complete Radicle CLI backend covering all 29 `rad` commands and subcommands."""

from __future__ import annotations

import base64
import json
import os
import re
import sqlite3
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .runner import CommandResult, CommandRunner


def _parse_rad_table(output: str) -> List[Dict[str, str]]:
    """Parse Radicle box-drawing CLI tables (╭─╮ │ ... │ ╰─╯) into row dicts."""
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    data_lines = [ln for ln in lines if ln.startswith("│") and ln.endswith("│")]
    if len(data_lines) < 2:
        return []
    header_raw = data_lines[0].strip("│").strip()
    headers = [h.strip().lower().replace(" ", "_") for h in re.split(r"\s{2,}", header_raw) if h.strip()]
    rows: List[Dict[str, str]] = []
    for ln in data_lines[1:]:
        body = ln.strip("│").strip()
        if not body:
            continue
        cols = [c.strip() for c in re.split(r"\s{2,}", body)]
        row: Dict[str, str] = {}
        for idx, key in enumerate(headers):
            row[key] = cols[idx] if idx < len(cols) else ""
        row["_raw"] = body
        rows.append(row)
    return rows


def _repo_args(rid: Optional[str] = None) -> List[str]:
    return ["--repo", rid] if rid else []


class RadService:
    """Wraps every Radicle 1.10.x CLI command + structured COB JSON + read-only node DB inspection."""

    def __init__(self, runner: CommandRunner) -> None:
        self.runner = runner
        self._watchers_lock = threading.Lock()
        self._watchers: Dict[str, Dict[str, Any]] = {}
        self._watch_seq = 0
        self._watch_listeners: List[Callable[[Dict[str, Any]], None]] = []

    # ── Identity, Profile, Version, Diagnostics ──────────────────────────

    def get_version(self) -> Dict[str, Any]:
        res = self.runner.rad(["version", "--json"], record=False)
        if res.ok:
            try:
                return {"ok": True, **json.loads(res.stdout)}
            except Exception:
                pass
        return {"ok": res.ok, "raw": res.stdout.strip(), "stderr": res.stderr}

    def get_path(self) -> Dict[str, Any]:
        res = self.runner.rad(["path"], record=False)
        return {"ok": res.ok, "path": res.stdout.strip(), "stderr": res.stderr}

    def get_self(self) -> Dict[str, Any]:
        full = self.runner.rad(["self"], record=False)
        did = self.runner.rad(["self", "--did"], record=False).stdout.strip()
        alias = self.runner.rad(["self", "--alias"], record=False).stdout.strip()
        home = self.runner.rad(["self", "--home"], record=False).stdout.strip()
        config_path = self.runner.rad(["self", "--config"], record=False).stdout.strip()
        ssh_key = self.runner.rad(["self", "--ssh-key"], record=False).stdout.strip()
        ssh_fp = self.runner.rad(["self", "--ssh-fingerprint"], record=False).stdout.strip()
        nid = did.removeprefix("did:key:") if did.startswith("did:key:") else did
        return {
            "ok": full.ok,
            "authenticated": bool(did),
            "did": did,
            "nid": nid,
            "alias": alias,
            "home": home or os.path.expanduser("~/.radicle"),
            "config_path": config_path,
            "ssh_key": ssh_key,
            "ssh_fingerprint": ssh_fp,
            "raw": full.stdout,
            "stderr": full.stderr,
        }

    @staticmethod
    def _is_key_encrypted(key_path: Path) -> bool:
        """Return True if an OpenSSH private key file is encrypted with a passphrase."""
        try:
            lines = [
                line.strip()
                for line in key_path.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("-----")
            ]
            raw = base64.b64decode("".join(lines))
            magic = b"openssh-key-v1\x00"
            if not raw.startswith(magic):
                return True
            off = len(magic)
            if len(raw) < off + 4:
                return True
            cipher_len = int.from_bytes(raw[off:off + 4], "big")
            cipher = raw[off + 4:off + 4 + cipher_len]
            return cipher != b"none"
        except Exception:
            return True

    def agent_status(self, self_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        me = self_info if self_info is not None else self.get_self()
        has_profile = bool(me.get("did"))
        fp = (me.get("ssh_fingerprint") or "").strip()
        ssh_key = (me.get("ssh_key") or "").strip()
        rad_home = Path(me.get("home") or os.path.expanduser("~/.radicle"))
        key_path = rad_home / "keys" / "radicle"
        key_encrypted = self._is_key_encrypted(key_path) if (has_profile and key_path.is_file()) else False

        res = self.runner.run(["ssh-add", "-l", "-E", "sha256"], timeout=2.0, record=False)
        # ssh-add exit codes: 0 = keys listed, 1 = agent running but empty, 2 = cannot connect
        if res.returncode == 0:
            agent_available = True
            key_loaded = bool(fp and fp in res.stdout)
            if not key_loaded and ssh_key:
                pub_res = self.runner.run(["ssh-add", "-L"], timeout=2.0, record=False)
                if pub_res.returncode == 0:
                    key_body = " ".join(ssh_key.split()[:2])
                    key_loaded = bool(key_body and key_body in pub_res.stdout)
            err = ""
        elif res.returncode == 1:
            agent_available = True
            key_loaded = False
            err = ""
        else:
            agent_available = False
            key_loaded = False
            err = (res.stderr or res.stdout or "ssh-agent unavailable").strip()
        key_ready = bool(has_profile and (not key_encrypted or key_loaded))
        return {
            "ok": True,
            "has_profile": has_profile,
            "key_encrypted": key_encrypted,
            "agent_available": agent_available,
            "key_loaded": bool(has_profile and key_loaded),
            "key_ready": key_ready,
            "alias": me.get("alias") or "",
            "fingerprint": fp,
            "error": err,
        }

    def auth(self, alias: Optional[str] = None, passphrase: Optional[str] = None) -> CommandResult:
        args = ["auth"]
        if alias and alias.strip():
            args.extend(["--alias", alias.strip()])
        args.append("--stdin")
        stdin_val = (passphrase if passphrase is not None else "") + "\n"
        return self.runner.rad(
            args,
            stdin_text=stdin_val,
            timeout=30.0,
            record=True,
            redact_stdin=True,
        )

    def debug(self) -> CommandResult:
        return self.runner.rad(["debug"], record=True)

    def stats(self) -> Dict[str, Any]:
        res = self.runner.rad(["stats"], record=False)
        if res.ok:
            try:
                return {"ok": True, "data": json.loads(res.stdout)}
            except Exception:
                pass
        return {"ok": res.ok, "raw": res.stdout, "stderr": res.stderr}

    # ── Repository Discovery, Init, Clone, Checkout, Publish, Inspect, Clean ─

    def ls(
        self,
        all_repos: bool = True,
        seeded: bool = False,
        public: bool = False,
        private: bool = False,
        verbose: bool = True,
    ) -> Dict[str, Any]:
        args = ["ls"]
        if all_repos:
            args.append("--all")
        elif seeded:
            args.append("--seeded")
        if public:
            args.append("--public")
        if private:
            args.append("--private")
        if verbose:
            args.append("--verbose")
        res = self.runner.rad(args, record=False)
        repos: List[Dict[str, Any]] = []
        if res.ok:
            # Parse table rows + enrich with rad inspect --identity for complete non-truncated data
            rids_seen = set()
            for m in re.finditer(r"rad:z[A-Za-z0-9]+", res.stdout):
                rid = m.group(0)
                if rid in rids_seen:
                    continue
                rids_seen.add(rid)
                ident = self.inspect(rid, mode="identity")
                vis = self.inspect(rid, mode="visibility")
                pol = self.inspect(rid, mode="policy")
                proj = {}
                delegates = []
                threshold = 1
                if ident.get("json"):
                    proj = ident["json"].get("payload", {}).get("xyz.radicle.project", {})
                    delegates = ident["json"].get("delegates", [])
                    threshold = ident["json"].get("threshold", 1)
                repos.append({
                    "rid": rid,
                    "name": proj.get("name") or rid,
                    "description": proj.get("description", ""),
                    "default_branch": proj.get("defaultBranch", "main"),
                    "visibility": (vis.get("raw") or "").strip() or "public",
                    "policy": (pol.get("raw") or "").strip(),
                    "delegates": delegates,
                    "threshold": threshold,
                })
        return {"ok": res.ok, "repositories": repos, "raw": res.stdout, "stderr": res.stderr}

    def init_repo(
        self,
        path: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        default_branch: Optional[str] = None,
        scope: str = "all",
        visibility: str = "public",
        existing: Optional[str] = None,
        set_upstream: bool = True,
        setup_signing: bool = False,
        no_seed: bool = False,
        verbose: bool = True,
    ) -> CommandResult:
        args = ["init", "--no-confirm"]
        if name and name.strip():
            args.extend(["--name", name.strip()])
        if description is not None and description.strip():
            args.extend(["--description", description.strip()])
        if default_branch and default_branch.strip():
            args.extend(["--default-branch", default_branch.strip()])
        if scope in ("all", "followed"):
            args.extend(["--scope", scope])
        if visibility == "private":
            args.append("--private")
        else:
            args.append("--public")
        if existing and existing.strip():
            args.extend(["--existing", existing.strip()])
        if set_upstream:
            args.append("--set-upstream")
        if setup_signing:
            args.append("--setup-signing")
        if no_seed:
            args.append("--no-seed")
        if verbose:
            args.append("--verbose")
        return self.runner.rad(args, cwd=path, timeout=90.0, record=True)

    def clone_repo(
        self,
        rid: str,
        target_path: Optional[str] = None,
        cwd: Optional[str] = None,
        scope: Optional[str] = None,
        seeds: Optional[List[str]] = None,
        timeout_str: Optional[str] = None,
        signed_refs_feature_level: Optional[str] = None,
        bare: bool = False,
    ) -> CommandResult:
        args = ["clone"]
        if scope in ("all", "followed"):
            args.extend(["--scope", scope])
        for s in seeds or []:
            if s.strip():
                args.extend(["--seed", s.strip()])
        if timeout_str and timeout_str.strip():
            args.extend(["--timeout", timeout_str.strip()])
        if signed_refs_feature_level in ("parent", "root", "none"):
            args.extend(["--signed-refs-feature-level", signed_refs_feature_level])
        if bare:
            args.append("--bare")
        clean_rid = rid.strip()
        if not clean_rid or clean_rid.startswith("-"):
            raise ValueError("Invalid Radicle repository ID")
        args.append(clean_rid)
        if target_path and target_path.strip():
            args.append(os.path.abspath(os.path.expanduser(target_path.strip())))
        return self.runner.rad(args, cwd=cwd, timeout=300.0, record=True)

    def checkout_repo(
        self,
        rid: str,
        target_parent_dir: str,
        remote_did: Optional[str] = None,
    ) -> CommandResult:
        os.makedirs(os.path.expanduser(target_parent_dir), exist_ok=True)
        args = ["checkout", "--no-confirm"]
        if remote_did and remote_did.strip():
            args.extend(["--remote", remote_did.strip()])
        args.append(rid.strip())
        return self.runner.rad(args, cwd=os.path.expanduser(target_parent_dir), timeout=120.0, record=True)

    def publish(self, rid: Optional[str] = None, cwd: Optional[str] = None) -> CommandResult:
        args = ["publish"]
        if rid and rid.strip():
            args.append(rid.strip())
        return self.runner.rad(args, cwd=cwd, record=True)

    def clean(self, rid: str) -> CommandResult:
        return self.runner.rad(["clean", "--no-confirm", rid.strip()], record=True)

    def inspect(
        self,
        target: Optional[str] = None,
        mode: str = "identity",
        cwd: Optional[str] = None,
    ) -> Dict[str, Any]:
        flag_map = {
            "rid": "--rid",
            "identity": "--identity",
            "payload": "--payload",
            "delegates": "--delegates",
            "history": "--history",
            "policy": "--policy",
            "refs": "--refs",
            "sigrefs": "--sigrefs",
            "visibility": "--visibility",
        }
        flag = flag_map.get(mode, "--identity")
        args = ["inspect", flag]
        if target:
            args.append(target)
        res = self.runner.rad(args, cwd=cwd, record=False)
        parsed_json = None
        if res.ok and mode in ("identity", "payload"):
            try:
                parsed_json = json.loads(res.stdout)
            except Exception:
                pass
        return {
            "ok": res.ok,
            "mode": mode,
            "raw": res.stdout,
            "json": parsed_json,
            "stderr": res.stderr,
        }

    def inspect_all(self, target: Optional[str] = None, cwd: Optional[str] = None) -> Dict[str, Any]:
        modes = ["rid", "identity", "payload", "delegates", "history", "policy", "refs", "sigrefs", "visibility"]
        out: Dict[str, Any] = {}
        for m in modes:
            out[m] = self.inspect(target=target, mode=m, cwd=cwd)
        return out

    # ── Radicle Remotes (`rad remote`) ───────────────────────────────────

    def remote_list(self, cwd: str, mode: str = "all") -> Dict[str, Any]:
        args = ["remote", "list"]
        if mode == "tracked":
            args.append("--tracked")
        elif mode == "untracked":
            args.append("--untracked")
        else:
            args.append("--all")
        res = self.runner.rad(args, cwd=cwd, record=False)
        return {
            "ok": res.ok,
            "raw": res.stdout,
            "rows": _parse_rad_table(res.stdout),
            "stderr": res.stderr,
        }

    def remote_add(
        self,
        cwd: str,
        nid: str,
        name: Optional[str] = None,
        fetch: bool = True,
        sync: bool = True,
    ) -> CommandResult:
        args = ["remote", "add"]
        if name and name.strip():
            args.extend(["--name", name.strip()])
        args.append("--fetch" if fetch else "--no-fetch")
        args.append("--sync" if sync else "--no-sync")
        args.append(nid.strip())
        return self.runner.rad(args, cwd=cwd, timeout=90.0, record=True)

    def remote_rm(self, cwd: str, remote_name: str) -> CommandResult:
        return self.runner.rad(["remote", "rm", remote_name.strip()], cwd=cwd, record=True)

    # ── Sync (`rad sync` + `rad sync status`) ────────────────────────────

    def sync(
        self,
        rid: Optional[str] = None,
        cwd: Optional[str] = None,
        fetch: bool = True,
        announce: bool = True,
        inventory: bool = False,
        seeds: Optional[List[str]] = None,
        timeout_str: Optional[str] = None,
        replicas: Optional[int] = None,
        max_replicas: Optional[int] = None,
        signed_refs_feature_level: Optional[str] = None,
        debug: bool = False,
        verbose: bool = True,
    ) -> CommandResult:
        args = ["sync"]
        if inventory:
            args.append("--inventory")
        else:
            if fetch and not announce:
                args.append("--fetch")
            elif announce and not fetch:
                args.append("--announce")
            for s in seeds or []:
                if s.strip():
                    args.extend(["--seed", s.strip()])
            if timeout_str and timeout_str.strip():
                args.extend(["--timeout", timeout_str.strip()])
            if replicas is not None and int(replicas) > 0:
                args.extend(["--replicas", str(int(replicas))])
            if max_replicas is not None and int(max_replicas) > 0:
                args.extend(["--max-replicas", str(int(max_replicas))])
            if signed_refs_feature_level in ("parent", "root", "none"):
                args.extend(["--signed-refs-feature-level", signed_refs_feature_level])
            if debug:
                args.append("--debug")
            if verbose:
                args.append("--verbose")
            if rid and rid.strip():
                args.append(rid.strip())
        return self.runner.rad(args, cwd=cwd, timeout=180.0, record=True)

    def sync_status(self, rid: Optional[str] = None, cwd: Optional[str] = None, sort_by: str = "status") -> Dict[str, Any]:
        args = ["sync", "status"]
        if sort_by in ("nid", "alias", "status"):
            args.extend(["--sort-by", sort_by])
        if rid and rid.strip():
            args.append(rid.strip())
        res = self.runner.rad(args, cwd=cwd, record=False)
        return {
            "ok": res.ok,
            "raw": res.stdout,
            "rows": _parse_rad_table(res.stdout),
            "stderr": res.stderr,
        }

    # ── Watch (`rad watch`) ──────────────────────────────────────────────

    def subscribe_watchers(self, cb: Callable[[Dict[str, Any]], None]) -> Callable[[], None]:
        with self._watchers_lock:
            self._watch_listeners.append(cb)

        def unsub() -> None:
            with self._watchers_lock:
                if cb in self._watch_listeners:
                    self._watch_listeners.remove(cb)

        return unsub

    def _emit_watch_event(self, payload: Dict[str, Any]) -> None:
        with self._watchers_lock:
            listeners = list(self._watch_listeners)
        for cb in listeners:
            try:
                cb(payload)
            except Exception:
                pass

    def start_watch(
        self,
        refstr: str,
        rid: Optional[str] = None,
        cwd: Optional[str] = None,
        target: Optional[str] = None,
        node: Optional[str] = None,
        interval: int = 1000,
        timeout_str: Optional[str] = None,
    ) -> Dict[str, Any]:
        args = ["rad", "watch", "--refstr", refstr.strip(), "--interval", str(max(100, int(interval)))]
        if rid and rid.strip():
            args.extend(["--repo", rid.strip()])
        if target and target.strip():
            args.extend(["--target", target.strip()])
        if node and node.strip():
            args.extend(["--node", node.strip()])
        if timeout_str and timeout_str.strip():
            args.extend(["--timeout", timeout_str.strip()])

        with self._watchers_lock:
            self._watch_seq += 1
            wid = f"watch-{self._watch_seq}"

        env = os.environ.copy()
        if getattr(self.runner, "_base_env", None):
            env.update(self.runner._base_env)
        env["NO_COLOR"] = "1"
        proc = subprocess.Popen(
            args,
            cwd=cwd or None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        meta: Dict[str, Any] = {
            "id": wid,
            "cmd": " ".join(args),
            "rid": rid,
            "refstr": refstr,
            "target": target,
            "node": node,
            "status": "watching",
            "started_at": time.time(),
            "finished_at": None,
            "output": "",
            "returncode": None,
            "_proc": proc,
        }
        with self._watchers_lock:
            self._watchers[wid] = meta

        def _monitor() -> None:
            out, err = proc.communicate()
            with self._watchers_lock:
                meta["returncode"] = proc.returncode
                meta["output"] = (out or "") + (err or "")
                meta["finished_at"] = time.time()
                if meta["status"] == "watching":
                    meta["status"] = "triggered" if proc.returncode == 0 else "exited"
                snapshot = {k: v for k, v in meta.items() if k != "_proc"}
            self._emit_watch_event({"type": "watch_update", "watcher": snapshot})

        threading.Thread(target=_monitor, daemon=True).start()
        return {k: v for k, v in meta.items() if k != "_proc"}

    def list_watches(self) -> List[Dict[str, Any]]:
        with self._watchers_lock:
            return [{k: v for k, v in w.items() if k != "_proc"} for w in self._watchers.values()]

    def stop_watch(self, wid: str) -> Dict[str, Any]:
        with self._watchers_lock:
            meta = self._watchers.get(wid)
            if not meta:
                return {"ok": False, "error": "Watcher not found"}
            proc = meta.get("_proc")
            meta["status"] = "stopped"
        if proc and proc.poll() is None:
            proc.terminate()
        return {"ok": True, "id": wid}

    # ── Patches (`rad patch` — ALL 18 subcommands + COB JSON) ────────────

    def _resolve_rid(self, rid: Optional[str] = None, cwd: Optional[str] = None) -> Optional[str]:
        if rid and rid.strip():
            return rid.strip()
        if cwd:
            r = self.runner.rad(["inspect", "--rid"], cwd=cwd, record=False)
            if r.ok and r.stdout.strip():
                return r.stdout.strip()
        return None

    def list_patches(
        self,
        rid: Optional[str] = None,
        cwd: Optional[str] = None,
        state: str = "all",
        authored: bool = False,
        authors: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        resolved = self._resolve_rid(rid, cwd)
        if not resolved:
            return {"ok": False, "patches": [], "error": "Not a Radicle repository"}

        cob_ids_res = self.runner.rad(
            ["cob", "list", "--repo", resolved, "--type", "xyz.radicle.patch"],
            record=False,
        )
        patches: List[Dict[str, Any]] = []
        self_did = self.get_self().get("did") if authored else None
        author_filters = set(authors or [])
        if self_did:
            author_filters.add(self_did)

        if cob_ids_res.ok:
            for pid in [ln.strip() for ln in cob_ids_res.stdout.splitlines() if ln.strip()]:
                show_res = self.runner.rad(
                    ["cob", "show", "--repo", resolved, "--type", "xyz.radicle.patch", "--object", pid, "--format", "json"],
                    record=False,
                )
                if not show_res.ok:
                    continue
                try:
                    obj = json.loads(show_res.stdout)
                except Exception:
                    continue
                st = (obj.get("state") or {}).get("status", "open")
                if state != "all" and st != state:
                    continue
                author_id = (obj.get("author") or {}).get("id", "")
                if author_filters and author_id not in author_filters:
                    continue
                revs = obj.get("revisions") or {}
                # Order revisions by timestamp
                rev_list = sorted(
                    [r for r in revs.values() if isinstance(r, dict)],
                    key=lambda r: r.get("timestamp", 0),
                )
                latest_rev = rev_list[-1] if rev_list else None
                review_count = sum(len((r.get("reviews") or {})) for r in rev_list)
                comment_count = sum(
                    len([c for c in ((r.get("discussion") or {}).get("comments") or {}).values() if c])
                    for r in rev_list
                )
                patches.append({
                    "id": pid,
                    "short_id": pid[:7],
                    "title": obj.get("title", "(untitled)"),
                    "author": author_id,
                    "state": st,
                    "labels": obj.get("labels") or [],
                    "assignees": obj.get("assignees") or [],
                    "target": obj.get("target", "delegates"),
                    "merges": obj.get("merges") or {},
                    "revision_count": len(rev_list),
                    "latest_revision": latest_rev.get("id") if latest_rev else None,
                    "latest_oid": latest_rev.get("oid") if latest_rev else None,
                    "base": latest_rev.get("base") if latest_rev else None,
                    "timestamp": rev_list[0].get("timestamp", 0) if rev_list else 0,
                    "updated_at": latest_rev.get("timestamp", 0) if latest_rev else 0,
                    "review_count": review_count,
                    "comment_count": comment_count,
                })
        patches.sort(key=lambda p: p.get("updated_at", 0), reverse=True)
        return {"ok": True, "rid": resolved, "patches": patches}

    def get_patch(self, patch_id: str, rid: Optional[str] = None, cwd: Optional[str] = None) -> Dict[str, Any]:
        resolved = self._resolve_rid(rid, cwd)
        if not resolved:
            return {"ok": False, "error": "Not a Radicle repository"}
        show_res = self.runner.rad(
            ["cob", "show", "--repo", resolved, "--type", "xyz.radicle.patch", "--object", patch_id, "--format", "json"],
            record=False,
        )
        cli_show = self.runner.rad(
            ["patch", "show", patch_id, "--verbose", *_repo_args(resolved)],
            cwd=cwd,
            record=False,
        )
        data = None
        if show_res.ok:
            try:
                data = json.loads(show_res.stdout)
            except Exception:
                pass
        return {
            "ok": show_res.ok or cli_show.ok,
            "id": patch_id,
            "rid": resolved,
            "data": data,
            "cli_output": cli_show.stdout,
            "stderr": show_res.stderr or cli_show.stderr,
        }

    def patch_diff(
        self,
        patch_id: str,
        rid: Optional[str] = None,
        cwd: Optional[str] = None,
        revision: Optional[str] = None,
    ) -> Dict[str, Any]:
        args = ["patch", "diff", patch_id]
        if revision and revision.strip():
            args.extend(["--revision", revision.strip()])
        if rid and rid.strip():
            args.extend(["--repo", rid.strip()])
        res = self.runner.rad(args, cwd=cwd, record=False)
        return {"ok": res.ok, "diff": res.stdout, "stderr": res.stderr}

    def patch_action(
        self,
        action: str,
        payload: Dict[str, Any],
        rid: Optional[str] = None,
        cwd: Optional[str] = None,
    ) -> CommandResult:
        """Execute any of the 18 `rad patch` subcommands."""
        args = ["patch"]
        announce = payload.get("announce")
        if announce is True:
            args.append("--announce")
        elif announce is False:
            args.append("--no-announce")
        # `rad patch checkout` and `rad patch set` require operating on cwd and reject `--repo <RID>`.
        if rid and rid.strip() and action not in ("checkout", "set"):
            args.extend(["--repo", rid.strip()])

        pid = (payload.get("patch_id") or "").strip()
        rev = (payload.get("revision_id") or "").strip()

        if action == "checkout":
            args.extend(["checkout", pid])
            if rev:
                args.extend(["--revision", rev])
            if payload.get("name"):
                args.extend(["--name", payload["name"].strip()])
            if payload.get("remote"):
                args.extend(["--remote", payload["remote"].strip()])
            if payload.get("force"):
                args.append("--force")
        elif action == "update":
            args.extend(["update", pid])
            if payload.get("base"):
                args.extend(["--base", payload["base"].strip()])
            msg = (payload.get("message") or "").strip()
            if msg:
                args.extend(["--message", msg])
            else:
                args.append("--no-message")
        elif action == "review":
            args.extend(["review", pid])
            if rev:
                args.extend(["--revision", rev])
            verdict = payload.get("verdict")
            if verdict == "accept":
                args.append("--accept")
            elif verdict == "reject":
                args.append("--reject")
            msg = (payload.get("message") or "").strip()
            if msg:
                args.extend(["--message", msg])
            else:
                args.append("--no-message")
        elif action == "comment":
            args.extend(["comment", rev or pid])
            comment_id = (payload.get("comment_id") or "").strip()
            sub = payload.get("mode", "create")  # create | reply | edit | react | redact
            if sub == "edit":
                args.extend(["--edit", comment_id, "--message", payload.get("message", "")])
            elif sub == "react":
                args.extend(["--react", comment_id, "--emoji", payload.get("emoji", "👍")])
                if payload.get("undo"):
                    args.append("--undo")
            elif sub == "redact":
                args.extend(["--redact", comment_id])
            else:
                if payload.get("reply_to"):
                    args.extend(["--reply-to", payload["reply_to"].strip()])
                args.extend(["--message", payload.get("message", "")])
        elif action == "resolve":
            args.extend([
                "resolve",
                pid,
                "--review", payload["review_id"].strip(),
                "--comment", payload["comment_id"].strip(),
            ])
            if payload.get("unresolve"):
                args.append("--unresolve")
        elif action == "react":
            args.extend(["react", rev or pid, "--emoji", payload.get("emoji", "👍")])
            if payload.get("undo"):
                args.append("--undo")
        elif action == "label":
            args.extend(["label", pid])
            for lb in payload.get("add") or []:
                if lb.strip():
                    args.extend(["--add", lb.strip()])
            for lb in payload.get("delete") or []:
                if lb.strip():
                    args.extend(["--delete", lb.strip()])
        elif action == "assign":
            args.extend(["assign", pid])
            for a in payload.get("add") or []:
                if a.strip():
                    args.extend(["--add", a.strip()])
            for a in payload.get("delete") or []:
                if a.strip():
                    args.extend(["--delete", a.strip()])
        elif action == "ready":
            args.extend(["ready", pid])
            if payload.get("undo"):
                args.append("--undo")
        elif action == "archive":
            args.extend(["archive", pid])
            if payload.get("undo"):
                args.append("--undo")
        elif action == "edit":
            args.extend(["edit", pid])
            if rev:
                args.extend(["--revision", rev])
            msg = (payload.get("message") or "").strip()
            title = (payload.get("title") or "").strip()
            if title:
                args.extend(["--message", title])
            if msg:
                args.extend(["--message", msg])
            elif not title:
                args.append("--no-message")
        elif action == "redact":
            args.extend(["redact", rev or pid])
        elif action == "delete":
            args.extend(["delete", pid])
        elif action == "set":
            args.extend(["set", pid])
            if payload.get("remote"):
                args.extend(["--remote", payload["remote"].strip()])
        elif action == "cache":
            args.append("cache")
            if payload.get("storage"):
                args.append("--storage")
            if pid:
                args.append(pid)
        else:
            raise ValueError(f"Unknown rad patch action: {action}")

        return self.runner.rad(args, cwd=cwd, timeout=90.0, record=True)

    # ── Issues (`rad issue` — ALL 11 subcommands + COB JSON) ─────────────

    def list_issues(
        self,
        rid: Optional[str] = None,
        cwd: Optional[str] = None,
        state: str = "all",
        assigned: Optional[str] = None,
    ) -> Dict[str, Any]:
        resolved = self._resolve_rid(rid, cwd)
        if not resolved:
            return {"ok": False, "issues": [], "error": "Not a Radicle repository"}

        cob_ids_res = self.runner.rad(
            ["cob", "list", "--repo", resolved, "--type", "xyz.radicle.issue"],
            record=False,
        )
        issues: List[Dict[str, Any]] = []
        filter_did = None
        if assigned == "me":
            filter_did = self.get_self().get("did")
        elif assigned:
            filter_did = assigned.strip()

        if cob_ids_res.ok:
            for iid in [ln.strip() for ln in cob_ids_res.stdout.splitlines() if ln.strip()]:
                show_res = self.runner.rad(
                    ["cob", "show", "--repo", resolved, "--type", "xyz.radicle.issue", "--object", iid, "--format", "json"],
                    record=False,
                )
                if not show_res.ok:
                    continue
                try:
                    obj = json.loads(show_res.stdout)
                except Exception:
                    continue
                st_obj = obj.get("state") or {}
                st_status = st_obj.get("status", "open")
                st_reason = st_obj.get("reason")
                effective_state = "solved" if (st_status == "closed" and st_reason == "solved") else st_status
                if state != "all":
                    if state == "solved" and effective_state != "solved":
                        continue
                    elif state == "closed" and st_status != "closed":
                        continue
                    elif state == "open" and st_status != "open":
                        continue
                assignees = obj.get("assignees") or []
                if filter_did and filter_did not in assignees:
                    continue
                comments = ((obj.get("thread") or {}).get("comments") or {})
                root_comment = comments.get(iid) or (next(iter(comments.values()), {}) if comments else {})
                author = (root_comment or {}).get("author", "")
                ts = (root_comment or {}).get("timestamp", 0)
                issues.append({
                    "id": iid,
                    "short_id": iid[:7],
                    "title": obj.get("title", "(untitled)"),
                    "state": st_status,
                    "reason": st_reason,
                    "effective_state": effective_state,
                    "author": author,
                    "timestamp": ts,
                    "labels": obj.get("labels") or [],
                    "assignees": assignees,
                    "comment_count": max(0, len([c for c in comments.values() if c]) - 1),
                })
        issues.sort(key=lambda x: x.get("timestamp", 0), reverse=True)
        return {"ok": True, "rid": resolved, "issues": issues}

    def get_issue(self, issue_id: str, rid: Optional[str] = None, cwd: Optional[str] = None) -> Dict[str, Any]:
        resolved = self._resolve_rid(rid, cwd)
        if not resolved:
            return {"ok": False, "error": "Not a Radicle repository"}
        show_res = self.runner.rad(
            ["cob", "show", "--repo", resolved, "--type", "xyz.radicle.issue", "--object", issue_id, "--format", "json"],
            record=False,
        )
        cli_show = self.runner.rad(
            ["issue", "show", issue_id, *_repo_args(resolved)],
            cwd=cwd,
            record=False,
        )
        data = None
        if show_res.ok:
            try:
                data = json.loads(show_res.stdout)
            except Exception:
                pass
        return {
            "ok": show_res.ok or cli_show.ok,
            "id": issue_id,
            "rid": resolved,
            "data": data,
            "cli_output": cli_show.stdout,
            "stderr": show_res.stderr or cli_show.stderr,
        }

    def issue_action(
        self,
        action: str,
        payload: Dict[str, Any],
        rid: Optional[str] = None,
        cwd: Optional[str] = None,
    ) -> CommandResult:
        """Execute any of the 11 `rad issue` subcommands."""
        args = ["issue"]
        if payload.get("no_announce"):
            args.append("--no-announce")
        if rid and rid.strip():
            args.extend(["--repo", rid.strip()])

        iid = (payload.get("issue_id") or "").strip()

        if action == "open":
            args.extend(["open", "--title", payload.get("title", "").strip()])
            args.extend(["--description", payload.get("description", "")])
            for lb in payload.get("labels") or []:
                if lb.strip():
                    args.extend(["--labels", lb.strip()])
            for a in payload.get("assignees") or []:
                if a.strip():
                    args.extend(["--assignees", a.strip()])
        elif action == "comment":
            args.extend(["comment", iid, "--message", payload.get("message", "")])
            if payload.get("reply_to"):
                args.extend(["--reply-to", payload["reply_to"].strip()])
            if payload.get("edit"):
                args.extend(["--edit", payload["edit"].strip()])
        elif action == "state":
            st = payload.get("state", "open")
            flag = {"open": "--open", "closed": "--closed", "solved": "--solved"}.get(st, "--open")
            args.extend(["state", iid, flag])
        elif action == "label":
            args.extend(["label", iid])
            for lb in payload.get("add") or []:
                if lb.strip():
                    args.extend(["--add", lb.strip()])
            for lb in payload.get("delete") or []:
                if lb.strip():
                    args.extend(["--delete", lb.strip()])
        elif action == "assign":
            args.extend(["assign", iid])
            for a in payload.get("add") or []:
                if a.strip():
                    args.extend(["--add", a.strip()])
            for a in payload.get("delete") or []:
                if a.strip():
                    args.extend(["--delete", a.strip()])
        elif action == "edit":
            args.extend(["edit", iid])
            if payload.get("title") is not None:
                args.extend(["--title", payload["title"]])
            if payload.get("description") is not None:
                args.extend(["--description", payload["description"]])
        elif action == "react":
            # Always pass --to (defaulting to the root issue ID) so rad issue react never blocks on a TUI prompt.
            target_comment = (payload.get("to") or iid).strip()
            args.extend(["react", iid, "--emoji", payload.get("emoji", "👍"), "--to", target_comment])
        elif action == "delete":
            args.extend(["delete", iid])
        elif action == "cache":
            args.append("cache")
            if payload.get("storage"):
                args.append("--storage")
            if iid:
                args.append(iid)
        else:
            raise ValueError(f"Unknown rad issue action: {action}")

        return self.runner.rad(args, cwd=cwd, timeout=90.0, record=True)

    # ── Repository Identity & Governance (`rad id` — ALL 8 subcommands) ──

    def id_overview(self, rid: Optional[str] = None, cwd: Optional[str] = None) -> Dict[str, Any]:
        resolved = self._resolve_rid(rid, cwd)
        if not resolved:
            return {"ok": False, "error": "Not a Radicle repository"}
        identity = self.inspect(target=resolved, mode="identity", cwd=cwd)
        visibility = self.inspect(target=resolved, mode="visibility", cwd=cwd)
        delegates = self.inspect(target=resolved, mode="delegates", cwd=cwd)
        list_res = self.runner.rad(["id", "list", "--verbose", "--repo", resolved], cwd=cwd, record=False)

        # Also fetch structured xyz.radicle.id COB if available
        id_cob = None
        cob_list = self.runner.rad(["cob", "list", "--repo", resolved, "--type", "xyz.radicle.id"], record=False)
        if cob_list.ok and cob_list.stdout.strip():
            oid = cob_list.stdout.strip().splitlines()[0].strip()
            cob_show = self.runner.rad(
                ["cob", "show", "--repo", resolved, "--type", "xyz.radicle.id", "--object", oid, "--format", "json"],
                record=False,
            )
            if cob_show.ok:
                try:
                    id_cob = {"oid": oid, "data": json.loads(cob_show.stdout)}
                except Exception:
                    pass

        return {
            "ok": True,
            "rid": resolved,
            "identity": identity.get("json"),
            "visibility": (visibility.get("raw") or "").strip(),
            "delegates_raw": delegates.get("raw", ""),
            "proposals_raw": list_res.stdout,
            "proposals_rows": _parse_rad_table(list_res.stdout),
            "cob": id_cob,
        }

    def id_action(
        self,
        action: str,
        payload: Dict[str, Any],
        rid: Optional[str] = None,
        cwd: Optional[str] = None,
    ) -> CommandResult:
        args = ["id", "--no-confirm"]
        if rid and rid.strip():
            args.extend(["--repo", rid.strip()])

        rev = (payload.get("revision_id") or "").strip()

        if action == "show":
            args.extend(["show", "--verbose", rev])
        elif action == "accept":
            args.extend(["accept", rev])
        elif action == "reject":
            args.extend(["reject", rev])
        elif action == "redact":
            args.extend(["redact", rev])
        elif action == "edit":
            args.append("edit")
            if payload.get("title"):
                args.extend(["--title", payload["title"].strip()])
            if payload.get("description") is not None:
                args.extend(["--description", payload["description"]])
            args.append(rev)
        elif action == "cache":
            args.append("cache")
            if payload.get("storage"):
                args.append("--storage")
        elif action == "update":
            args.append("update")
            if payload.get("title"):
                args.extend(["--title", payload["title"].strip()])
            if payload.get("description"):
                args.extend(["--description", payload["description"].strip()])
            for d in payload.get("delegates_add") or []:
                if d.strip():
                    args.extend(["--delegate", d.strip()])
            for d in payload.get("delegates_rescind") or []:
                if d.strip():
                    args.extend(["--rescind", d.strip()])
            if payload.get("threshold") is not None and str(payload.get("threshold")).strip():
                args.extend(["--threshold", str(int(payload["threshold"]))])
            if payload.get("visibility") in ("public", "private"):
                args.extend(["--visibility", payload["visibility"]])
            for d in payload.get("allow") or []:
                if d.strip():
                    args.extend(["--allow", d.strip()])
            for d in payload.get("disallow") or []:
                if d.strip():
                    args.extend(["--disallow", d.strip()])
            for item in payload.get("payloads") or []:
                t = (item.get("type") or "").strip()
                k = (item.get("key") or "").strip()
                v = item.get("value")
                if t and k and v is not None:
                    args.extend(["--payload", t, k, str(v)])
        else:
            raise ValueError(f"Unknown rad id action: {action}")

        return self.runner.rad(args, cwd=cwd, timeout=60.0, record=True)

    # ── Inbox (`rad inbox` — list, show, clear + notifications.db) ───────

    def inbox_list(
        self,
        rid: Optional[str] = None,
        all_repos: bool = True,
        sort_by: str = "timestamp",
        reverse: bool = False,
        show_unknown: bool = False,
    ) -> Dict[str, Any]:
        args = ["inbox", "list"]
        if sort_by in ("id", "timestamp"):
            args.extend(["--sort-by", sort_by])
        if reverse:
            args.append("--reverse")
        if show_unknown:
            args.append("--show-unknown")
        if all_repos or not rid:
            args.append("--all")
        else:
            args.extend(["--repo", rid])
        res = self.runner.rad(args, record=False)

        # Also read structured rows from notifications.db (read-only) for exact IDs & read state
        items: List[Dict[str, Any]] = []
        db_path = Path(self.get_self().get("home") or os.path.expanduser("~/.radicle")) / "node" / "notifications.db"
        if db_path.exists():
            try:
                con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
                con.row_factory = sqlite3.Row
                order_col = "rowid" if sort_by == "id" else "timestamp"
                order_dir = "ASC" if reverse else "DESC"
                sql = f'SELECT rowid AS id, repo, ref, status, old, new, timestamp FROM "repository-notifications"'
                params: List[Any] = []
                if not all_repos and rid:
                    sql += " WHERE repo = ?"
                    params.append(rid)
                sql += f" ORDER BY {order_col} {order_dir} LIMIT 500"
                for row in con.execute(sql, params):
                    items.append({
                        "id": row["id"],
                        "repo": row["repo"],
                        "ref": row["ref"],
                        "read": row["status"] is not None,
                        "read_at": row["status"],
                        "old": row["old"],
                        "new": row["new"],
                        "timestamp": row["timestamp"],
                    })
                con.close()
            except Exception:
                pass

        unread = sum(1 for it in items if not it["read"])
        return {
            "ok": res.ok,
            "items": items,
            "unread_count": unread,
            "raw": res.stdout,
            "stderr": res.stderr,
        }

    def inbox_show(self, notification_id: str) -> CommandResult:
        return self.runner.rad(["inbox", "show", str(notification_id).strip()], record=True)

    def inbox_clear(
        self,
        ids: Optional[List[str]] = None,
        rid: Optional[str] = None,
        all_repos: bool = False,
    ) -> CommandResult:
        args = ["inbox", "clear"]
        if ids:
            args.extend([str(i).strip() for i in ids if str(i).strip()])
        elif all_repos:
            args.append("--all")
        elif rid:
            args.extend(["--repo", rid])
        else:
            args.append("--all")
        return self.runner.rad(args, record=True)

    # ── Policies (`rad seed`, `unseed`, `follow`, `unfollow`, `block`, `unblock`) ─

    def policies_overview(self) -> Dict[str, Any]:
        seed_res = self.runner.rad(["seed"], record=False)
        follow_res = self.runner.rad(["follow"], record=False)
        seeding: List[Dict[str, Any]] = []
        following: List[Dict[str, Any]] = []
        db_path = Path(self.get_self().get("home") or os.path.expanduser("~/.radicle")) / "node" / "policies.db"
        if db_path.exists():
            try:
                con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
                con.row_factory = sqlite3.Row
                for r in con.execute("SELECT id, scope, policy FROM seeding ORDER BY id"):
                    seeding.append({"rid": r["id"], "scope": r["scope"], "policy": r["policy"]})
                for r in con.execute("SELECT id, alias, policy FROM following ORDER BY id"):
                    following.append({"nid": r["id"], "alias": r["alias"], "policy": r["policy"]})
                con.close()
            except Exception:
                pass
        return {
            "ok": True,
            "seeding": seeding,
            "following": following,
            "seed_raw": seed_res.stdout,
            "follow_raw": follow_res.stdout,
        }

    def seed(
        self,
        rids: List[str],
        scope: Optional[str] = None,
        from_nodes: Optional[List[str]] = None,
        timeout_str: Optional[str] = None,
        no_fetch: bool = False,
    ) -> CommandResult:
        args = ["seed"]
        if no_fetch:
            args.append("--no-fetch")
        if scope in ("all", "followed"):
            args.extend(["--scope", scope])
        for n in from_nodes or []:
            if n.strip():
                args.extend(["--from", n.strip()])
        if timeout_str and timeout_str.strip():
            args.extend(["--timeout", timeout_str.strip()])
        args.append("--verbose")
        args.extend([r.strip() for r in rids if r.strip()])
        return self.runner.rad(args, timeout=120.0, record=True)

    def unseed(self, rids: List[str]) -> CommandResult:
        args = ["unseed", *[r.strip() for r in rids if r.strip()]]
        return self.runner.rad(args, record=True)

    def follow(self, nid: str, alias: Optional[str] = None) -> CommandResult:
        args = ["follow", "--verbose"]
        if alias and alias.strip():
            args.extend(["--alias", alias.strip()])
        args.append(nid.strip())
        return self.runner.rad(args, record=True)

    def unfollow(self, nid: str) -> CommandResult:
        return self.runner.rad(["unfollow", "--verbose", nid.strip()], record=True)

    def block(self, target: str) -> CommandResult:
        return self.runner.rad(["block", target.strip()], record=True)

    def unblock(self, target: str) -> CommandResult:
        return self.runner.rad(["unblock", target.strip()], record=True)

    # ── Node Control (`rad node` — ALL 11 subcommands) ───────────────────

    def node_status(self) -> Dict[str, Any]:
        nid_res = self.runner.rad(["node", "status", "--only", "nid"], timeout=3.0, record=False)
        running = nid_res.ok and bool(nid_res.stdout.strip())
        if not running:
            return {
                "ok": True,
                "running": False,
                "nid": None,
                "peers": [],
                "peer_count": 0,
                "raw": nid_res.stdout,
                "stderr": nid_res.stderr,
            }
        full_res = self.runner.rad(["node", "status"], timeout=4.0, record=False)
        peers = _parse_rad_table(full_res.stdout) if full_res.ok else []
        return {
            "ok": True,
            "running": running,
            "nid": nid_res.stdout.strip() if running else None,
            "peers": peers,
            "peer_count": len(peers),
            "raw": full_res.stdout,
            "stderr": full_res.stderr,
        }

    def node_start(
        self,
        listen: Optional[str] = None,
        log_level: Optional[str] = None,
        force: bool = False,
        path: Optional[str] = None,
        extra_args: Optional[List[str]] = None,
    ) -> CommandResult:
        args = ["node", "start", "--verbose"]
        if path and path.strip():
            args.extend(["--path", path.strip()])
        node_opts: List[str] = []
        if listen and listen.strip():
            node_opts.extend(["--listen", listen.strip()])
        if log_level and log_level.strip():
            node_opts.extend(["--log-level", log_level.strip()])
        if force:
            node_opts.append("--force")
        for a in extra_args or []:
            if a.strip():
                node_opts.append(a.strip())
        if node_opts:
            args.append("--")
            args.extend(node_opts)
        return self.runner.rad(args, timeout=30.0, record=True)

    def node_stop(self) -> CommandResult:
        return self.runner.rad(["node", "stop"], timeout=30.0, record=True)

    def node_connect(self, addr: str, timeout_str: Optional[str] = None) -> CommandResult:
        args = ["node", "connect"]
        if timeout_str and timeout_str.strip():
            args.extend(["--timeout", timeout_str.strip()])
        args.append(addr.strip())
        return self.runner.rad(args, timeout=60.0, record=True)

    def node_routing(
        self,
        rid: Optional[str] = None,
        nid: Optional[str] = None,
        limit: int = 500,
        search: Optional[str] = None,
    ) -> Dict[str, Any]:
        args = ["node", "routing", "--json"]
        if rid and rid.strip():
            args.extend(["--rid", rid.strip()])
        if nid and nid.strip():
            args.extend(["--nid", nid.strip()])
        res = self.runner.rad(args, timeout=30.0, record=False)
        entries: List[Dict[str, str]] = []
        total = 0
        q = (search or "").strip().lower()
        if res.ok:
            for line in res.stdout.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except Exception:
                    continue
                if q and q not in item.get("rid", "").lower() and q not in item.get("nid", "").lower():
                    continue
                total += 1
                if len(entries) < limit:
                    entries.append(item)
        return {"ok": res.ok, "total": total, "entries": entries, "stderr": res.stderr}

    def node_inventory(self, nid: Optional[str] = None) -> Dict[str, Any]:
        args = ["node", "inventory"]
        if nid and nid.strip():
            args.extend(["--nid", nid.strip()])
        res = self.runner.rad(args, record=False)
        rids = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
        return {"ok": res.ok, "rids": rids, "raw": res.stdout, "stderr": res.stderr}

    def node_logs(self, lines: int = 120) -> Dict[str, Any]:
        res = self.runner.rad(["node", "logs", "--lines", str(max(1, min(5000, int(lines))))], record=False)
        return {"ok": res.ok, "logs": res.stdout, "stderr": res.stderr}

    def node_debug(self) -> Dict[str, Any]:
        res = self.runner.rad(["node", "debug"], record=False)
        data = None
        if res.ok:
            try:
                data = json.loads(res.stdout)
            except Exception:
                pass
        return {"ok": res.ok, "data": data, "raw": res.stdout, "stderr": res.stderr}

    def node_config(self, addresses_only: bool = False) -> Dict[str, Any]:
        args = ["node", "config"]
        if addresses_only:
            args.append("--addresses")
        res = self.runner.rad(args, record=False)
        data = None
        if res.ok and not addresses_only:
            try:
                data = json.loads(res.stdout)
            except Exception:
                pass
        return {"ok": res.ok, "data": data, "raw": res.stdout, "stderr": res.stderr}

    def node_db_exec(self, sql: str) -> CommandResult:
        return self.runner.rad(["node", "db", "exec", sql], record=True)

    def node_db_query_readonly(self, db_name: str, sql: str, max_rows: int = 200) -> Dict[str, Any]:
        """Read-only SQLite query helper for node.db / policies.db / notifications.db."""
        allowed = {"node.db", "policies.db", "notifications.db"}
        if db_name not in allowed:
            return {"ok": False, "error": f"Database must be one of {sorted(allowed)}"}
        home = self.get_self().get("home") or os.path.expanduser("~/.radicle")
        db_path = Path(home) / "node" / db_name
        if not db_path.exists():
            return {"ok": False, "error": f"Database not found: {db_path}"}
        try:
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            cur = con.execute(sql)
            cols = [d[0] for d in (cur.description or [])]
            rows = [list(r) for r in cur.fetchmany(max_rows)]
            con.close()
            return {"ok": True, "columns": cols, "rows": rows, "truncated": len(rows) == max_rows}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def node_db_tables(self, db_name: str) -> Dict[str, Any]:
        return self.node_db_query_readonly(
            db_name,
            "SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name",
        )

    # ── Configuration (`rad config` — show, init, edit, schema + save) ───

    def config_show(self) -> Dict[str, Any]:
        res = self.runner.rad(["config", "show"], record=False)
        data = None
        if res.ok:
            try:
                data = json.loads(res.stdout)
            except Exception:
                pass
        return {"ok": res.ok, "data": data, "raw": res.stdout, "stderr": res.stderr}

    def web_url(self, rid: str, sub_path: str = "") -> Dict[str, Any]:
        """Build the canonical Radicle web explorer URL from rad config (publicExplorer + preferredSeeds)."""
        clean_rid = (rid or "").strip()
        if clean_rid and not clean_rid.startswith("rad:"):
            clean_rid = f"rad:{clean_rid}"
        if not re.match(r"^rad:[A-Za-z0-9]+$", clean_rid):
            return {"ok": False, "error": f"Invalid Radicle repository ID: {rid}"}

        cfg = self.config_show().get("data") or {}
        template = str(cfg.get("publicExplorer") or "https://radicle.network/nodes/$host/$rid$path").strip()
        seeds = cfg.get("preferredSeeds") or []
        host = ""
        fallback_host = ""
        for seed in seeds:
            if not isinstance(seed, str):
                continue
            addr = seed.split("@", 1)[1] if "@" in seed else seed
            addr = addr.strip()
            if not addr:
                continue
            if addr.startswith("["):
                candidate = addr.split("]", 1)[0].lstrip("[")
            else:
                candidate = addr.rsplit(":", 1)[0]
            if not candidate:
                continue
            if not fallback_host:
                fallback_host = candidate
            if not candidate.endswith(".onion"):
                host = candidate
                break
        if not host:
            host = fallback_host or "iris.radicle.network"

        clean_sub = (sub_path or "").strip()
        if clean_sub and not clean_sub.startswith("/"):
            clean_sub = "/" + clean_sub
        url = (
            template.replace("$host", host)
            .replace("$rid", clean_rid)
            .replace("$path", clean_sub)
        )
        if not (url.startswith("https://") or url.startswith("http://")) or any(c.isspace() for c in url):
            return {"ok": False, "error": f"Invalid explorer URL generated: {url}"}
        return {"ok": True, "url": url, "rid": clean_rid, "host": host}

    def config_schema(self) -> Dict[str, Any]:
        res = self.runner.rad(["config", "schema"], record=False)
        data = None
        if res.ok:
            try:
                data = json.loads(res.stdout)
            except Exception:
                pass
        return {"ok": res.ok, "schema": data, "raw": res.stdout, "stderr": res.stderr}

    def config_init(self, alias: str) -> CommandResult:
        return self.runner.rad(["config", "init", "--alias", alias.strip()], record=True)

    def config_save(self, config_obj: Dict[str, Any]) -> Dict[str, Any]:
        """Validate JSON and write safely to `rad self --config` with atomic replace + backup."""
        cfg_path_str = self.get_self().get("config_path") or os.path.expanduser("~/.radicle/config.json")
        cfg_path = Path(cfg_path_str)
        try:
            serialized = json.dumps(config_obj, indent=2) + "\n"
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            if cfg_path.exists():
                backup = cfg_path.with_suffix(".json.bak")
                backup.write_text(cfg_path.read_text(encoding="utf-8"), encoding="utf-8")
            tmp = cfg_path.with_suffix(".json.tmp")
            tmp.write_text(serialized, encoding="utf-8")
            tmp.replace(cfg_path)
            # Verify rad config show parses it cleanly
            verify = self.runner.rad(["config", "show"], record=True)
            if not verify.ok:
                # Rollback to backup if rad rejects the config!
                backup = cfg_path.with_suffix(".json.bak")
                if backup.exists():
                    cfg_path.write_text(backup.read_text(encoding="utf-8"), encoding="utf-8")
                return {
                    "ok": False,
                    "error": f"Radicle rejected config (rolled back): {verify.stderr or verify.stdout}",
                }
            return {"ok": True, "path": str(cfg_path), "data": json.loads(verify.stdout)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ── Collaborative Objects (`rad cob` — ALL 6 subcommands) ────────────

    def cob_list(self, rid: str, typename: str) -> Dict[str, Any]:
        res = self.runner.rad(["cob", "list", "--repo", rid.strip(), "--type", typename.strip()], record=False)
        oids = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
        return {"ok": res.ok, "oids": oids, "raw": res.stdout, "stderr": res.stderr}

    def cob_show(self, rid: str, typename: str, oid: str, fmt: str = "json") -> Dict[str, Any]:
        fmt = fmt if fmt in ("json", "pretty") else "json"
        res = self.runner.rad(
            ["cob", "show", "--repo", rid.strip(), "--type", typename.strip(), "--object", oid.strip(), "--format", fmt],
            record=False,
        )
        parsed = None
        if res.ok and fmt == "json":
            try:
                parsed = json.loads(res.stdout)
            except Exception:
                pass
        return {"ok": res.ok, "data": parsed, "raw": res.stdout, "stderr": res.stderr}

    def cob_log(
        self,
        rid: str,
        typename: str,
        oid: str,
        fmt: str = "json",
        from_oid: Optional[str] = None,
        until_oid: Optional[str] = None,
    ) -> Dict[str, Any]:
        fmt = fmt if fmt in ("json", "pretty") else "json"
        args = ["cob", "log", "--repo", rid.strip(), "--type", typename.strip(), "--object", oid.strip(), "--format", fmt]
        if from_oid and from_oid.strip():
            args.extend(["--from", from_oid.strip()])
        if until_oid and until_oid.strip():
            args.extend(["--until", until_oid.strip()])
        res = self.runner.rad(args, record=False)
        entries = None
        if res.ok and fmt == "json":
            entries = []
            for ln in res.stdout.splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    entries.append(json.loads(ln))
                except Exception:
                    pass
        return {"ok": res.ok, "entries": entries, "raw": res.stdout, "stderr": res.stderr}

    def cob_create(
        self,
        rid: str,
        typename: str,
        message: str,
        actions_jsonl: str,
        embed_files: Optional[List[Dict[str, str]]] = None,
        embed_hashes: Optional[List[Dict[str, str]]] = None,
    ) -> CommandResult:
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as tf:
            tf.write(actions_jsonl)
            tf_path = tf.name
        try:
            args = [
                "cob", "create",
                "--repo", rid.strip(),
                "--type", typename.strip(),
                "--message", message.strip() or "Create COB",
            ]
            for ef in embed_files or []:
                if ef.get("name") and ef.get("path"):
                    args.extend(["--embed-file", ef["name"], ef["path"]])
            for eh in embed_hashes or []:
                if eh.get("name") and eh.get("oid"):
                    args.extend(["--embed-hash", eh["name"], eh["oid"]])
            args.append(tf_path)
            return self.runner.rad(args, record=True)
        finally:
            try:
                os.unlink(tf_path)
            except OSError:
                pass

    def cob_update(
        self,
        rid: str,
        typename: str,
        oid: str,
        message: str,
        actions_jsonl: str,
        fmt: str = "json",
        embed_files: Optional[List[Dict[str, str]]] = None,
        embed_hashes: Optional[List[Dict[str, str]]] = None,
    ) -> CommandResult:
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as tf:
            tf.write(actions_jsonl)
            tf_path = tf.name
        try:
            args = [
                "cob", "update",
                "--repo", rid.strip(),
                "--type", typename.strip(),
                "--object", oid.strip(),
                "--format", fmt if fmt in ("json", "pretty") else "json",
                "--message", message.strip() or "Update COB",
            ]
            for ef in embed_files or []:
                if ef.get("name") and ef.get("path"):
                    args.extend(["--embed-file", ef["name"], ef["path"]])
            for eh in embed_hashes or []:
                if eh.get("name") and eh.get("oid"):
                    args.extend(["--embed-hash", eh["name"], eh["oid"]])
            args.append(tf_path)
            return self.runner.rad(args, record=True)
        finally:
            try:
                os.unlink(tf_path)
            except OSError:
                pass

    def cob_migrate(self) -> CommandResult:
        return self.runner.rad(["cob", "migrate"], record=True)
