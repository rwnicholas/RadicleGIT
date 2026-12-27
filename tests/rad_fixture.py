"""Hermetic isolated Git + Radicle test environment fixture (never touches ~/.radicle)."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, Optional

from radiclegit_app.runner import CommandRunner
from radiclegit_app.server import AppContext
from radiclegit_app.state import AppState


def has_rad_cli() -> bool:
    return shutil.which("rad") is not None


class IsolatedRadicleEnv:
    """Creates a completely isolated RAD_HOME, ssh-agent, AppState, and Git+Radicle working copy."""

    def __init__(self, init_rad_repo: bool = True, private: bool = False, passphrase: str = "") -> None:
        self.init_rad_repo = init_rad_repo
        self.private = private
        self.passphrase = passphrase
        self._tmp = tempfile.TemporaryDirectory(prefix="radiclegit-test-")
        self.root = Path(self._tmp.name)
        self.rad_home = self.root / "rad_home"
        self.repo_dir = self.root / "demo-project"
        self.state_file = self.root / "state.json"
        self.rad_home.mkdir(parents=True, exist_ok=True)
        self.repo_dir.mkdir(parents=True, exist_ok=True)
        self.env: Dict[str, str] = {"RAD_HOME": str(self.rad_home)}
        self.ssh_agent_pid: Optional[int] = None
        self.rid: Optional[str] = None
        self.did: Optional[str] = None

        self._start_ssh_agent()
        self.runner = CommandRunner(base_env=self.env)
        self.state = AppState(config_path=self.state_file)
        self.ctx = AppContext(state=self.state, runner=self.runner)

        self._setup_git_repo()
        if has_rad_cli():
            self._setup_rad_identity()
            if self.init_rad_repo:
                self._setup_rad_repo()

    def _start_ssh_agent(self) -> None:
        out = subprocess.check_output(["ssh-agent", "-s"], text=True)
        for line in out.splitlines():
            if "=" in line and not line.startswith("echo"):
                k, rest = line.split("=", 1)
                v = rest.split(";", 1)[0]
                self.env[k] = v
        if "SSH_AGENT_PID" in self.env:
            try:
                self.ssh_agent_pid = int(self.env["SSH_AGENT_PID"])
            except ValueError:
                self.ssh_agent_pid = None

    def _setup_git_repo(self) -> None:
        r = self.ctx.git.init_repo(str(self.repo_dir), default_branch="main")
        assert r.ok, r.stderr
        self.runner.git(["config", "user.name", "Test Bot"], cwd=str(self.repo_dir))
        self.runner.git(["config", "user.email", "testbot@example.com"], cwd=str(self.repo_dir))
        (self.repo_dir / "README.md").write_text("# Demo Project\n\nInitial content.\n", encoding="utf-8")
        (self.repo_dir / "app.py").write_text("def greet():\n    return 'hello'\n", encoding="utf-8")
        assert self.ctx.git.stage_files(str(self.repo_dir), [], all_files=True).ok
        assert self.ctx.git.commit(str(self.repo_dir), "Initial commit").ok
        self.state.add_repository(str(self.repo_dir))

    def _setup_rad_identity(self) -> None:
        res = self.ctx.rad.auth(alias="testbot", passphrase=self.passphrase)
        assert res.ok, f"rad auth failed: {res.stdout}\n{res.stderr}"
        me = self.ctx.rad.get_self()
        self.did = me["did"]

    def _setup_rad_repo(self) -> None:
        res = self.ctx.rad.init_repo(
            str(self.repo_dir),
            name="demo-project",
            description="Hermetic test repository",
            default_branch="main",
            visibility="private" if self.private else "public",
            set_upstream=True,
            no_seed=True,
        )
        assert res.ok, f"rad init failed: {res.stdout}\n{res.stderr}"
        insp = self.ctx.rad.inspect(cwd=str(self.repo_dir), mode="rid")
        assert insp["ok"], insp
        self.rid = insp["raw"].strip()

    def cleanup(self) -> None:
        if self.ssh_agent_pid:
            try:
                os.kill(self.ssh_agent_pid, 15)
            except OSError:
                pass
            self.ssh_agent_pid = None
        self._tmp.cleanup()

    def __enter__(self) -> "IsolatedRadicleEnv":
        return self

    def __exit__(self, *_exc) -> None:
        self.cleanup()
