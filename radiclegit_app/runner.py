"""Safe subprocess execution layer for `git` and `rad` with live command history."""

from __future__ import annotations

import collections
import os
import shlex
import subprocess
import threading
import time
from dataclasses import dataclass, asdict
from typing import Any, Callable, Deque, Dict, List, Optional


@dataclass
class CommandResult:
    id: int
    cmd: List[str]
    display_cmd: str
    cwd: Optional[str]
    returncode: int
    stdout: str
    stderr: str
    duration_ms: int
    timestamp: float
    ok: bool

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class CommandRunner:
    """Executes `git` and `rad` CLI commands and records an auditable activity log."""

    def __init__(self, max_history: int = 300, base_env: Optional[Dict[str, str]] = None) -> None:
        self._lock = threading.Lock()
        self._seq = 0
        self._history: Deque[Dict[str, Any]] = collections.deque(maxlen=max_history)
        self._listeners: List[Callable[[Dict[str, Any]], None]] = []
        self._base_env: Dict[str, str] = dict(base_env or {})

    def subscribe(self, cb: Callable[[Dict[str, Any]], None]) -> Callable[[], None]:
        with self._lock:
            self._listeners.append(cb)

        def unsubscribe() -> None:
            with self._lock:
                if cb in self._listeners:
                    self._listeners.remove(cb)

        return unsubscribe

    def history(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._history)
        return items[-limit:]

    def clear_history(self) -> None:
        with self._lock:
            self._history.clear()

    def _record(self, entry: Dict[str, Any]) -> None:
        with self._lock:
            self._history.append(entry)
            listeners = list(self._listeners)
        for cb in listeners:
            try:
                cb(entry)
            except Exception:
                pass

    def _next_id(self) -> int:
        with self._lock:
            self._seq += 1
            return self._seq

    def run(
        self,
        cmd: List[str],
        cwd: Optional[str] = None,
        stdin_text: Optional[str] = None,
        env_extra: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = 60.0,
        record: bool = True,
        redact_stdin: bool = False,
    ) -> CommandResult:
        cmd_id = self._next_id()
        env = os.environ.copy()
        if self._base_env:
            env.update(self._base_env)
        env.setdefault("LC_ALL", "C.UTF-8")
        env["NO_COLOR"] = "1"
        env["CLICOLOR"] = "0"
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GIT_PAGER"] = "cat"
        env["PAGER"] = "cat"
        if env_extra:
            env.update(env_extra)

        # Build display command (never expose secrets in env_extra like RAD_PASSPHRASE)
        display_cmd = " ".join(shlex.quote(c) for c in cmd)
        if redact_stdin:
            display_cmd += "  # [stdin redacted]"

        start = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                cwd=cwd or None,
                input=stdin_text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                timeout=timeout,
            )
            rc = proc.returncode
            stdout = proc.stdout or ""
            stderr = proc.stderr or ""
        except subprocess.TimeoutExpired as exc:
            rc = 124
            stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
            stderr = f"Command timed out after {timeout}s"
        except FileNotFoundError as exc:
            rc = 127
            stdout = ""
            stderr = f"Executable not found: {exc.filename or cmd[0]}"
        except Exception as exc:
            rc = 1
            stdout = ""
            stderr = str(exc)

        duration_ms = int((time.monotonic() - start) * 1000)
        res = CommandResult(
            id=cmd_id,
            cmd=cmd,
            display_cmd=display_cmd,
            cwd=cwd,
            returncode=rc,
            stdout=stdout,
            stderr=stderr,
            duration_ms=duration_ms,
            timestamp=time.time(),
            ok=(rc == 0),
        )

        if record:
            log_entry = {
                "id": res.id,
                "display_cmd": res.display_cmd,
                "cwd": res.cwd,
                "returncode": res.returncode,
                "duration_ms": res.duration_ms,
                "timestamp": res.timestamp,
                "ok": res.ok,
                "stdout": res.stdout[:4000],
                "stderr": res.stderr[:4000],
            }
            self._record(log_entry)

        return res

    def git(
        self,
        args: List[str],
        cwd: Optional[str] = None,
        stdin_text: Optional[str] = None,
        env_extra: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = 60.0,
        record: bool = False,
    ) -> CommandResult:
        return self.run(
            ["git", *args],
            cwd=cwd,
            stdin_text=stdin_text,
            env_extra=env_extra,
            timeout=timeout,
            record=record,
        )

    def rad(
        self,
        args: List[str],
        cwd: Optional[str] = None,
        stdin_text: Optional[str] = None,
        env_extra: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = 60.0,
        record: bool = True,
        redact_stdin: bool = False,
    ) -> CommandResult:
        return self.run(
            ["rad", *args],
            cwd=cwd,
            stdin_text=stdin_text,
            env_extra=env_extra,
            timeout=timeout,
            record=record,
            redact_stdin=redact_stdin,
        )
